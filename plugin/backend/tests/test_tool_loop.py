import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from models.conversation_storage.ConversationStore import ConversationStore
from services.AgentService import AgentService, EmptyModelResponse, MAX_TOOL_STEPS
from services.ToolRegistry import ToolRegistry
from services.VaultService import VaultService
from services.tools.VaultTools import register_vault_tools
from tests.test_turns_and_images import ScriptedProvider, reply


def call(name, **args):
    return SimpleNamespace(id=f"c-{name}-{json.dumps(args, sort_keys=True)}", function=SimpleNamespace(name=name, arguments=json.dumps(args)))


class ListNotesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        for rel in ("2. Świat/Panteon/Bóstwa/Tyr.md", "2. Świat/Panteon/Bóstwa/Lolth.md", "2. Świat/Panteon/Intro.md", "z_Assets/x.md"):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text("# x", encoding="utf-8")
        self.vault = VaultService(vault_path=str(root))

    def tearDown(self):
        self.tmp.cleanup()

    def test_lists_notes_and_subfolders(self):
        out = self.vault.list_notes("2. Świat/Panteon")
        self.assertIn("2. Świat/Panteon/Bóstwa/", out)
        self.assertIn("2. Świat/Panteon/Bóstwa/Tyr.md", out)
        self.assertIn("2. Świat/Panteon/Intro.md", out)
        self.assertIn("3 total", out)

    def test_root_hides_ignored_folders(self):
        out = self.vault.list_notes()
        self.assertIn("2. Świat/", out)
        self.assertNotIn("z_Assets", out)

    def test_unknown_folder_and_escape(self):
        self.assertIn("not found", self.vault.list_notes("Nie ma"))
        self.assertIn("not found", self.vault.list_notes("../.."))

    def test_wildcard_query_points_to_listing(self):
        self.assertIn("list_vault_notes", self.vault.search("*"))
        self.assertIn("list_vault_notes", self.vault.search(".md"))

    def test_tool_registered(self):
        registry = ToolRegistry()
        register_vault_tools(registry, self.vault)
        out = registry.execute("list_vault_notes", json.dumps({"folder": "2. Świat/Panteon/Bóstwa"}))
        self.assertIn("Tyr.md", out)


class StepLimitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name) / "vault"
        root.mkdir()
        (root / "Tyr.md").write_text("# Tyr\nbóg", encoding="utf-8")
        self.vault = VaultService(vault_path=str(root))
        self.store = ConversationStore(db_path=":memory:")
        self.registry = ToolRegistry()
        register_vault_tools(self.registry, self.vault)

    def tearDown(self):
        self.tmp.cleanup()

    def agent(self, provider):
        return AgentService(provider, self.registry, self.store)

    def test_step_limit_ends_with_a_real_stored_answer(self):
        script = [reply(tool_calls=[call("read_vault_note", relative_path="Tyr.md", offset=i)]) for i in range(MAX_TOOL_STEPS)]
        script.append(reply("Znalazłem tylko Tyra; resztę trzeba sprawdzić."))
        provider = ScriptedProvider(*script)
        text = self.agent(provider).run_turn("s", "lista bogów")
        self.assertEqual(text, "Znalazłem tylko Tyra; resztę trzeba sprawdzić.")
        self.assertNotIn("Stopped", text)
        stored = self.store.get_conversation("s").messages
        self.assertEqual([m.role for m in stored], ["user", "assistant"])
        self.assertEqual(stored[-1].content, text)

    def test_final_request_has_no_tools_and_says_so(self):
        script = [reply(tool_calls=[call("list_vault_notes", folder=f"f{i}")]) for i in range(MAX_TOOL_STEPS)] + [reply("ok")]
        provider = ScriptedProvider(*script)
        seen_tools = []
        original = provider.complete
        provider.complete = lambda messages, tools=None: (seen_tools.append(tools), original(messages, tools))[1]
        self.agent(provider).run_turn("s", "x")
        self.assertIsNone(seen_tools[-1])
        self.assertTrue(all(t is not None for t in seen_tools[:-1]))
        self.assertIn("can no longer call tools", provider.sent[-1][0]["content"])

    def test_empty_final_answer_rolls_the_turn_back(self):
        script = [reply(tool_calls=[call("list_vault_notes", folder=f"f{i}")]) for i in range(MAX_TOOL_STEPS)] + [reply("  ")]
        with self.assertRaises(EmptyModelResponse):
            self.agent(ScriptedProvider(*script)).run_turn("s", "x")
        self.assertIsNone(self.store.get_conversation("s"))

    def test_identical_repeat_call_is_not_executed_again(self):
        executed = []
        self.registry.register(
            {"type": "function", "function": {"name": "probe", "description": "", "parameters": {"type": "object", "properties": {}}}},
            lambda: executed.append(1) or "result",
        )
        c1 = SimpleNamespace(id="1", function=SimpleNamespace(name="probe", arguments="{}"))
        c2 = SimpleNamespace(id="2", function=SimpleNamespace(name="probe", arguments="{}"))
        provider = ScriptedProvider(reply(tool_calls=[c1]), reply(tool_calls=[c2]), reply("gotowe"))
        self.agent(provider).run_turn("s", "x")
        self.assertEqual(len(executed), 1)
        tool_msgs = [m for m in provider.sent[-1] if m.get("role") == "tool"]
        self.assertIn("already made exactly this call", tool_msgs[-1]["content"])


if __name__ == "__main__":
    unittest.main()


class RenameTests(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from controllers.HistoryController import create_history_router

        self.store = ConversationStore(db_path=":memory:")
        self.store.append("s1", {"role": "user", "content": "Pierwsza wiadomość"})
        app = FastAPI()
        app.include_router(create_history_router(self.store))
        self.client = TestClient(app)

    def test_rename_is_stored_and_listed(self):
        r = self.client.patch("/conversations/s1", json={"title": "  Bogowie   kampanii "})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["title"], "Bogowie kampanii")
        listed = self.client.get("/conversations").json()
        self.assertEqual(listed[0]["title"], "Bogowie kampanii")
        self.assertEqual(listed[0]["preview"], "Pierwsza wiadomość")

    def test_second_rename_replaces_first(self):
        self.client.patch("/conversations/s1", json={"title": "A"})
        self.client.patch("/conversations/s1", json={"title": "B"})
        self.assertEqual(self.client.get("/conversations").json()[0]["title"], "B")

    def test_validation(self):
        self.assertEqual(self.client.patch("/conversations/s1", json={"title": "   "}).status_code, 400)
        self.assertEqual(self.client.patch("/conversations/s1", json={"title": "x" * 81}).status_code, 400)
        self.assertEqual(self.client.patch("/conversations/nope", json={"title": "x"}).status_code, 404)
        self.assertIsNone(self.client.get("/conversations").json()[0]["title"])

    def test_delete_removes_title(self):
        self.client.patch("/conversations/s1", json={"title": "A"})
        self.client.delete("/conversations/s1")
        self.store.append("s1", {"role": "user", "content": "nowa"})
        self.assertIsNone(self.client.get("/conversations").json()[0]["title"])
