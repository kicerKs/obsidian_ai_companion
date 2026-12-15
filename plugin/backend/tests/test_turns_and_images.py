import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from controllers.ChatController import create_chat_router
from controllers.HistoryController import create_history_router
from models.conversation_storage.ConversationStore import ConversationStore
from models.conversation_storage.ProposalStore import ProposalStore
from services.AgentService import AgentService, MAX_IMAGES_IN_CONTEXT
from services.ImageAttachmentService import ImageAttachmentService, MAX_SIDE
from services.ToolRegistry import ToolRegistry
from services.VaultService import VaultService


class Msg:
    def __init__(self, content=None, tool_calls=None):
        self.content, self.tool_calls = content, tool_calls

    def model_dump(self, exclude_none=True):
        d = {"role": "assistant"}
        if self.content is not None:
            d["content"] = self.content
        if self.tool_calls:
            d["tool_calls"] = [
                {"id": t.id, "type": "function", "function": {"name": t.function.name, "arguments": t.function.arguments}}
                for t in self.tool_calls
            ]
        return d


def reply(text=None, tool_calls=None):
    return SimpleNamespace(choices=[SimpleNamespace(message=Msg(content=text, tool_calls=tool_calls))])


class ScriptedProvider:
    """Plays back a list of responses; an Exception in the list is raised. Remembers what it was sent."""

    config = SimpleNamespace(max_history_messages=40)

    def __init__(self, *script):
        self.script = list(script)
        self.sent: list[list[dict]] = []

    def complete(self, messages, tools=None):
        self.sent.append(json.loads(json.dumps(messages)))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def png_bytes(size=(40, 30), color=(200, 30, 30), mode="RGB") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, "PNG")
    return out.getvalue()


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.vault_root = Path(self.tmp.name) / "vault"
        (self.vault_root / "z_Assets").mkdir(parents=True)
        self.vault = VaultService(vault_path=str(self.vault_root))
        self.store = ConversationStore(db_path=":memory:")
        self.proposals = ProposalStore(self.store.conn)
        self.images = ImageAttachmentService(self.vault)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def image(self, rel="z_Assets/a.png", data=None) -> str:
        path = self.vault_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if data is not None else png_bytes())
        return rel

    def agent(self, provider) -> AgentService:
        return AgentService(
            provider, ToolRegistry(), self.store, images=self.images,
            on_turn_rolled_back=self.proposals.delete_for_turn,
        )

    def stored(self, session="s1") -> list[dict]:
        rows = self.store.conn.execute("SELECT payload FROM messages WHERE session_id = ? ORDER BY id", (session,)).fetchall()
        return [json.loads(r[0]) for r in rows]


class FailedTurnTests(Base):
    def test_model_error_leaves_nothing_behind(self) -> None:
        agent = self.agent(ScriptedProvider(RuntimeError("LLM request failed after 3 attempts")))
        with self.assertRaises(RuntimeError):
            agent.run_turn("s1", "Hej")
        self.assertEqual(self.stored(), [])
        self.assertIsNone(self.store.get_conversation("s1"))
        self.assertEqual(self.store.list_conversations(), [])  # a chat whose only message failed does not exist

    def test_earlier_turns_survive_and_the_message_can_be_resent(self) -> None:
        provider = ScriptedProvider(reply("Pierwsza odpowiedź"), RuntimeError("boom"), reply("Druga odpowiedź"))
        agent = self.agent(provider)
        agent.run_turn("s1", "pierwsze")
        with self.assertRaises(RuntimeError):
            agent.run_turn("s1", "drugie")
        self.assertEqual([m["content"] for m in self.stored()], ["pierwsze", "Pierwsza odpowiedź"])

        self.assertEqual(agent.run_turn("s1", "drugie"), "Druga odpowiedź")  # same text, sent again
        self.assertEqual([m["content"] for m in self.stored()], ["pierwsze", "Pierwsza odpowiedź", "drugie", "Druga odpowiedź"])
        # the model never saw the failed attempt as a separate message
        users = [m["content"] for m in provider.sent[2] if m["role"] == "user"]
        self.assertEqual(users, ["pierwsze", "drugie"])

    def test_failure_after_tool_calls_removes_the_tool_traffic_and_proposals(self) -> None:
        registry = ToolRegistry()
        proposal_store = self.proposals
        from services.TurnContext import current_turn

        def make_proposal() -> str:
            turn = current_turn()
            proposal_store.create(turn.session_id, turn.turn_id, "append", "A.md", {"content": "x"}, "diff")
            return "Proposal created"

        registry.register(
            {"type": "function", "function": {"name": "propose_something", "description": "x", "parameters": {"type": "object", "properties": {}}}},
            make_proposal,
        )
        call = SimpleNamespace(id="c1", function=SimpleNamespace(name="propose_something", arguments="{}"))
        agent = AgentService(
            ScriptedProvider(reply(tool_calls=[call]), RuntimeError("model went away")),
            registry, self.store, on_turn_rolled_back=self.proposals.delete_for_turn,
        )
        with self.assertRaises(RuntimeError):
            agent.run_turn("s1", "dopisz")
        self.assertEqual(self.stored(), [])
        self.assertEqual(self.proposals.list_for_session("s1"), [])

    def test_rollback_only_touches_the_failed_turn(self) -> None:
        agent = self.agent(ScriptedProvider(reply("ok"), RuntimeError("boom")))
        agent.run_turn("s1", "pierwsze")
        self.proposals.create("s1", self.store.conn.execute("SELECT MIN(id) FROM messages").fetchone()[0], "append", "A.md", {}, "d")
        with self.assertRaises(RuntimeError):
            agent.run_turn("s1", "drugie")
        self.assertEqual(len(self.proposals.list_for_session("s1")), 1)  # from the earlier, successful turn

    def test_other_sessions_are_not_affected(self) -> None:
        provider = ScriptedProvider(reply("a"), RuntimeError("boom"))
        agent = self.agent(provider)
        agent.run_turn("s1", "hej")
        with self.assertRaises(RuntimeError):
            agent.run_turn("s2", "hej")
        self.assertEqual(len(self.stored("s1")), 2)
        self.assertEqual(self.stored("s2"), [])

    def test_empty_reply_counts_as_failure(self) -> None:
        for empty in (reply(""), reply("   \n"), reply(None)):
            agent = self.agent(ScriptedProvider(empty))
            with self.assertRaisesRegex(RuntimeError, "pustą odpowiedź"):
                agent.run_turn("s1", "hej")
            self.assertEqual(self.stored(), [])


class ChatEndpointTests(Base):
    def client(self, provider) -> TestClient:
        app = FastAPI()
        app.include_router(create_chat_router(self.agent(provider), self.proposals, self.images))
        app.include_router(create_history_router(self.store, self.proposals))
        return TestClient(app)

    def test_failed_turn_returns_a_readable_502_and_stores_nothing(self) -> None:
        client = self.client(ScriptedProvider(RuntimeError("LLM request failed after 3 attempts: 503 overloaded")))
        res = client.post("/chat", json={"session_id": "s1", "message": "hej"})
        self.assertEqual(res.status_code, 502)
        self.assertIn("Nie udało się uzyskać odpowiedzi od modelu", res.json()["detail"])
        self.assertIn("503 overloaded", res.json()["detail"])
        self.assertEqual(client.get("/conversations").json(), [])

    def test_retry_after_failure_works(self) -> None:
        client = self.client(ScriptedProvider(RuntimeError("boom"), reply("Teraz działa")))
        self.assertEqual(client.post("/chat", json={"session_id": "s1", "message": "hej"}).status_code, 502)
        ok = client.post("/chat", json={"session_id": "s1", "message": "hej"})
        self.assertEqual(ok.json()["reply"], "Teraz działa")
        history = client.get("/conversations/s1").json()["messages"]
        self.assertEqual([(m["role"], m["content"]) for m in history], [("user", "hej"), ("assistant", "Teraz działa")])

    def test_empty_message_without_images_is_refused(self) -> None:
        client = self.client(ScriptedProvider())
        self.assertEqual(client.post("/chat", json={"session_id": "s1", "message": "  "}).status_code, 400)

    def test_bad_image_is_refused_before_anything_is_saved(self) -> None:
        provider = ScriptedProvider()
        client = self.client(provider)
        res = client.post("/chat", json={"session_id": "s1", "message": "patrz", "images": ["z_Assets/missing.png"]})
        self.assertEqual(res.status_code, 400)
        self.assertIn("Nie znaleziono obrazu", res.json()["detail"])
        self.assertEqual(self.stored(), [])
        self.assertEqual(provider.sent, [])

    def test_images_round_trip_through_history(self) -> None:
        rel = self.image("z_Assets/statblock.png")
        client = self.client(ScriptedProvider(reply("Widzę goblina.")))
        res = client.post("/chat", json={"session_id": "s1", "message": "", "images": [rel]})  # image only, no text
        self.assertEqual(res.status_code, 200)
        history = client.get("/conversations/s1").json()["messages"]
        self.assertEqual(history[0]["images"], ["z_Assets/statblock.png"])
        self.assertEqual(history[1]["images"], [])


class ImageValidationTests(Base):
    def check(self, paths):
        return self.images.validate(paths)

    def test_valid_image_is_normalized(self) -> None:
        self.image("z_Assets/a.png")
        self.assertEqual(self.check(["/z_Assets/a.png", "z_Assets/a.png"]), ["z_Assets/a.png"])  # slash dropped, duplicate removed

    def test_rejects_unsafe_or_unsupported_files(self) -> None:
        self.image("z_Assets/a.png")
        (self.vault_root / "Notes").mkdir()
        (self.vault_root / "Notes" / "n.md").write_text("x")
        (self.vault_root / ".obsidian").mkdir()
        self.image(".obsidian/secret.png")
        outside = Path(self.tmp.name) / "outside.png"
        outside.write_bytes(png_bytes())
        for bad in ["../outside.png", "Notes/n.md", ".obsidian/secret.png", "nope.png", "", "z_Assets"]:
            with self.assertRaises(Exception, msg=bad):
                self.check([bad])

    def test_fake_image_with_png_extension_is_rejected(self) -> None:
        self.image("z_Assets/fake.png", data=b"this is not an image")
        with self.assertRaisesRegex(Exception, "poprawnym obrazem"):
            self.check(["z_Assets/fake.png"])

    def test_too_many_images(self) -> None:
        paths = [self.image(f"z_Assets/{i}.png") for i in range(5)]
        with self.assertRaisesRegex(Exception, "maksymalnie"):
            self.check(paths)
        self.assertEqual(len(self.check(paths[:4])), 4)


class ImagesForTheModelTests(Base):
    def user_content(self, sent_messages: list[dict], index=-1):
        users = [m for m in sent_messages if m["role"] == "user"]
        return users[index]["content"]

    def test_model_gets_the_image_and_its_vault_path(self) -> None:
        rel = self.image("z_Assets/statblock.png")
        provider = ScriptedProvider(reply("ok"))
        self.agent(provider).run_turn("s1", "Przepisz to", images=[rel])
        content = self.user_content(provider.sent[0])
        self.assertIsInstance(content, list)
        self.assertEqual(content[0]["type"], "text")
        self.assertIn("Przepisz to", content[0]["text"])
        self.assertIn("z_Assets/statblock.png", content[0]["text"])  # so transcribe_statblock_image can be called
        self.assertEqual(content[1]["type"], "image_url")
        url = content[1]["image_url"]["url"]
        self.assertTrue(url.startswith("data:image/png;base64,"))
        self.assertEqual(base64.b64decode(url.split(",", 1)[1]), (self.vault_root / "z_Assets/statblock.png").read_bytes())

    def test_stored_message_keeps_paths_not_pixels(self) -> None:
        rel = self.image()
        self.agent(ScriptedProvider(reply("ok"))).run_turn("s1", "hej", images=[rel])
        stored_user = self.stored()[0]
        self.assertEqual(stored_user, {"role": "user", "content": "hej", "images": ["z_Assets/a.png"]})

    def test_text_only_messages_are_sent_as_before(self) -> None:
        provider = ScriptedProvider(reply("ok"))
        self.agent(provider).run_turn("s1", "samo tekst")
        self.assertEqual(self.user_content(provider.sent[0]), "samo tekst")

    def test_only_the_newest_images_are_shown_and_the_old_ones_are_mentioned(self) -> None:
        provider = ScriptedProvider(*[reply(f"r{i}") for i in range(4)])
        agent = self.agent(provider)
        paths = [self.image(f"z_Assets/{i}.png", data=png_bytes(color=(i * 40, 0, 0))) for i in range(3)]
        agent.run_turn("s1", "m0", images=[paths[0], paths[1]])
        agent.run_turn("s1", "m1", images=[paths[2]])
        agent.run_turn("s1", "m2", images=[self.image("z_Assets/x.png"), self.image("z_Assets/y.png")])
        agent.run_turn("s1", "m3", images=[self.image("z_Assets/z.png")])

        users = [m for m in provider.sent[3] if m["role"] == "user"]
        shown = [sum(1 for p in u["content"] if p["type"] == "image_url") if isinstance(u["content"], list) else 0 for u in users]
        self.assertEqual(sum(shown), MAX_IMAGES_IN_CONTEXT)
        self.assertEqual(shown[-1], 1)  # the newest message always keeps its image
        self.assertIsInstance(users[0]["content"], str)  # the oldest is text only...
        self.assertIn("z_Assets/0.png", users[0]["content"])  # ...but its paths are still there
        self.assertIn("no longer shown", users[0]["content"])

    def test_image_deleted_from_the_vault_later_does_not_break_the_chat(self) -> None:
        rel = self.image()
        provider = ScriptedProvider(reply("a"), reply("b"))
        agent = self.agent(provider)
        agent.run_turn("s1", "patrz", images=[rel])
        (self.vault_root / rel).unlink()
        self.assertEqual(agent.run_turn("s1", "i jak?"), "b")
        first = self.user_content(provider.sent[1], 0)
        self.assertIsInstance(first, str)
        self.assertIn("no longer shown", first)

    def test_large_images_are_shrunk_and_small_ones_untouched(self) -> None:
        big = self.image("z_Assets/big.png", data=png_bytes(size=(4200, 3000), color=(10, 120, 200)))
        small = self.image("z_Assets/small.png")
        for rel, expect_same in ((big, False), (small, True)):
            url = self.images.to_data_url(rel)
            data = base64.b64decode(url.split(",", 1)[1])
            sent = Image.open(io.BytesIO(data))
            if expect_same:
                self.assertEqual(data, (self.vault_root / rel).read_bytes())
            else:
                self.assertEqual(max(sent.size), MAX_SIDE)
                self.assertEqual(sent.size, (2000, 1429))  # aspect ratio kept

    def test_gif_and_transparent_png_are_converted_to_something_the_model_accepts(self) -> None:
        out = io.BytesIO()
        Image.new("P", (20, 20), 3).save(out, "GIF")
        gif = self.image("z_Assets/g.gif", data=out.getvalue())
        url = self.images.to_data_url(gif)
        self.assertTrue(url.startswith("data:image/png;base64,"))
        rgba = self.image("z_Assets/t.png", data=png_bytes(size=(5000, 100), color=(1, 2, 3, 0), mode="RGBA"))
        self.assertTrue(self.images.to_data_url(rgba).startswith("data:image/png;base64,"))


if __name__ == "__main__":
    unittest.main()
