import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from controllers.ChatController import create_chat_router
from controllers.HistoryController import create_history_router
from controllers.ProposalController import create_proposal_router
from models.conversation_storage.ConversationStore import ConversationStore
from models.conversation_storage.ProposalStore import ProposalStore
from services.AgentService import AgentService
from services.NoteEditService import NoteEditService
from services.ToolRegistry import ToolRegistry
from services.TurnContext import turn_scope
from services.VaultService import VaultService
from services.tools.NoteEditTools import register_note_edit_tools
from services.tools.VaultTools import register_vault_tools


class NoteEditTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.vault_root = base / "vault"
        (self.vault_root / "Notes").mkdir(parents=True)
        (self.vault_root / ".obsidian").mkdir()
        self.backups = base / "backups"

        self.vault = VaultService(vault_path=str(self.vault_root))
        self.store = ConversationStore(db_path=":memory:")
        self.proposals = ProposalStore(self.store.conn)
        self.reindexed = 0

        def on_changed() -> None:
            self.reindexed += 1

        self.service = NoteEditService(
            self.vault, self.proposals, backup_dir=self.backups, on_note_changed=on_changed
        )
        self.registry = ToolRegistry()
        register_vault_tools(self.registry, self.vault)
        register_note_edit_tools(self.registry, self.service)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, rel: str, text: str, newline: str = "\n") -> Path:
        path = self.vault_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace("\n", newline).encode("utf-8"))
        return path

    def call(self, name: str, **args) -> str:
        with turn_scope("s1", 1):
            return self.registry.execute(name, json.dumps(args))

    def propose(self, operation: str, path: str, **fields):
        return self.service.propose("s1", 1, operation, path, **fields)


class ProposalTests(NoteEditTestCase):
    def test_proposing_never_touches_the_vault(self) -> None:
        note = self.write("Notes/Aldaria.md", "# Aldaria\nA city.\n")
        before = note.read_bytes()

        out1 = self.call("propose_append_to_note", path="Notes/Aldaria.md", content="More.")
        out2 = self.call("propose_replace_in_note", path="Notes/Aldaria.md", old_text="A city.", new_text="A port.")
        out3 = self.call("propose_create_note", path="Notes/New.md", content="# New")

        self.assertEqual(note.read_bytes(), before)
        self.assertFalse((self.vault_root / "Notes" / "New.md").exists())
        for out in (out1, out2, out3):
            self.assertIn("NOT applied", out)
        self.assertEqual([p.status for p in self.proposals.list_for_session("s1")], ["pending"] * 3)

    def test_diff_shows_the_change(self) -> None:
        self.write("Notes/Aldaria.md", "# Aldaria\nA city.\n")
        p = self.propose("replace", "Notes/Aldaria.md", old_text="A city.", new_text="A port.")
        self.assertIn("-A city.", p.diff)
        self.assertIn("+A port.", p.diff)
        self.assertIn("b/Notes/Aldaria.md", p.diff)

        created = self.propose("create", "Notes/New.md", content="line1\nline2")
        self.assertIn("--- /dev/null", created.diff)
        self.assertIn("+line1", created.diff)

    def test_tool_outside_a_chat_turn_is_refused(self) -> None:
        out = self.registry.execute("propose_create_note", json.dumps({"path": "A.md", "content": "x"}))
        self.assertIn("Tool execution error", out)
        self.assertEqual(self.proposals.list_for_session("s1"), [])


class ValidationTests(NoteEditTestCase):
    def test_rejects_paths_outside_the_vault_and_hidden_places(self) -> None:
        self.write("Notes/A.md", "x\n")
        for bad in ["../outside.md", "Notes/../../outside.md", ".obsidian/app.md", "Notes/.hidden.md",
                    "Notes/A.txt", "Notes/A", "", "Notes/bad|name.md"]:
            with self.assertRaises(Exception, msg=bad):
                self.propose("create", bad, content="x")
        self.assertEqual(self.proposals.list_for_session("s1"), [])

    def test_absolute_looking_path_stays_inside_the_vault(self) -> None:
        p = self.propose("create", "/etc/passwd.md", content="x")  # leading slash is just dropped
        self.assertEqual(p.path, "etc/passwd.md")
        self.service.apply(p.id)
        self.assertTrue((self.vault_root / "etc" / "passwd.md").is_file())

    def test_symlink_pointing_outside_is_refused(self) -> None:
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (outside / "secret.md").write_text("secret\n")
        link = self.vault_root / "Notes" / "link"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks not available")
        with self.assertRaises(Exception):
            self.propose("append", "Notes/link/secret.md", content="x")

    def test_create_fails_for_existing_note_and_append_for_missing_note(self) -> None:
        self.write("Notes/A.md", "x\n")
        with self.assertRaisesRegex(Exception, "already exists"):
            self.propose("create", "Notes/A.md", content="y")
        with self.assertRaisesRegex(Exception, "does not exist"):
            self.propose("append", "Notes/Missing.md", content="y")

    def test_replace_needs_a_unique_exact_match(self) -> None:
        self.write("Notes/A.md", "foo\nbar\nfoo\n")
        with self.assertRaisesRegex(Exception, "not found"):
            self.propose("replace", "Notes/A.md", old_text="baz", new_text="x")
        with self.assertRaisesRegex(Exception, "2 times"):
            self.propose("replace", "Notes/A.md", old_text="foo", new_text="x")
        with self.assertRaisesRegex(Exception, "identical"):
            self.propose("replace", "Notes/A.md", old_text="bar", new_text="bar")

    def test_empty_and_oversized_content_is_refused(self) -> None:
        with self.assertRaisesRegex(Exception, "empty"):
            self.propose("create", "Notes/E.md", content="   \n")
        with self.assertRaisesRegex(Exception, "too long"):
            self.propose("create", "Notes/E.md", content="x" * 100_001)

    def test_wikilink_style_path_is_accepted(self) -> None:
        p = self.propose("create", "[[Notes/Linked.md]]", content="x")
        self.assertEqual(p.path, "Notes/Linked.md")


class ApplyTests(NoteEditTestCase):
    def test_apply_replace_writes_backs_up_and_reindexes(self) -> None:
        note = self.write("Notes/A.md", "# A\nold line\nend\n")
        p = self.propose("replace", "Notes/A.md", old_text="old line", new_text="new line")

        done = self.service.apply(p.id)

        self.assertEqual(done.status, "applied")
        self.assertEqual(note.read_text(encoding="utf-8"), "# A\nnew line\nend\n")
        backups = list(self.backups.rglob("A.md"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "# A\nold line\nend\n")
        self.assertEqual(self.reindexed, 1)
        self.assertEqual([f.name for f in note.parent.iterdir()], ["A.md"])  # no temp files left

    def test_apply_append_and_create(self) -> None:
        note = self.write("Notes/A.md", "line without newline")
        a = self.service.apply(self.propose("append", "Notes/A.md", content="\n## Added\ntext").id)
        self.assertEqual(a.status, "applied")
        self.assertEqual(note.read_text(encoding="utf-8"), "line without newline\n\n## Added\ntext\n")

        c = self.service.apply(self.propose("create", "New Folder/Deep/B.md", content="# B").id)
        self.assertEqual(c.status, "applied")
        self.assertEqual((self.vault_root / "New Folder/Deep/B.md").read_text(encoding="utf-8"), "# B\n")
        self.assertEqual(list(self.backups.rglob("B.md")), [])  # nothing to back up for a new note

    def test_polish_text_and_crlf_line_endings_are_preserved(self) -> None:
        note = self.write("Notes/PL.md", "# Gwardia\nŁódź i żółw\nkoniec\n", newline="\r\n")
        p = self.propose("replace", "Notes/PL.md", old_text="Łódź i żółw", new_text="Gdańsk i ćma")
        self.service.apply(p.id)
        raw = note.read_bytes()
        self.assertEqual(raw.decode("utf-8"), "# Gwardia\r\nGdańsk i ćma\r\nkoniec\r\n")
        self.assertNotIn(b"\r\r", raw)

    def test_multiline_old_text_matches_crlf_notes(self) -> None:
        note = self.write("Notes/M.md", "a\nb\nc\n", newline="\r\n")
        p = self.propose("replace", "Notes/M.md", old_text="a\nb", new_text="X")
        self.service.apply(p.id)
        self.assertEqual(note.read_bytes().decode(), "X\r\nc\r\n")

    def test_apply_is_checked_against_the_note_as_it_is_now(self) -> None:
        note = self.write("Notes/A.md", "keep\nold line\n")
        p = self.propose("replace", "Notes/A.md", old_text="old line", new_text="new line")
        note.write_text("keep\nuser rewrote this\n", encoding="utf-8")  # the user edited the note meanwhile

        done = self.service.apply(p.id)

        self.assertEqual(done.status, "failed")
        self.assertIn("zmieniła się", done.error)
        self.assertEqual(note.read_text(encoding="utf-8"), "keep\nuser rewrote this\n")  # untouched

    def test_apply_keeps_edits_the_user_made_elsewhere_in_the_note(self) -> None:
        note = self.write("Notes/A.md", "top\nold line\n")
        p = self.propose("replace", "Notes/A.md", old_text="old line", new_text="new line")
        note.write_text("USER ADDED\ntop\nold line\n", encoding="utf-8")
        self.assertEqual(self.service.apply(p.id).status, "applied")
        self.assertEqual(note.read_text(encoding="utf-8"), "USER ADDED\ntop\nnew line\n")

    def test_create_fails_if_the_note_appeared_meanwhile(self) -> None:
        p = self.propose("create", "Notes/N.md", content="mine")
        self.write("Notes/N.md", "theirs\n")
        done = self.service.apply(p.id)
        self.assertEqual(done.status, "failed")
        self.assertEqual((self.vault_root / "Notes/N.md").read_text(encoding="utf-8"), "theirs\n")

    def test_a_proposal_can_only_be_decided_once(self) -> None:
        self.write("Notes/A.md", "x\n")
        p = self.propose("append", "Notes/A.md", content="y")
        self.service.apply(p.id)
        with self.assertRaises(PermissionError):
            self.service.apply(p.id)
        with self.assertRaises(PermissionError):
            self.service.reject(p.id)
        self.assertEqual((self.vault_root / "Notes/A.md").read_text(encoding="utf-8"), "x\ny\n")

    def test_reject_leaves_the_vault_alone(self) -> None:
        note = self.write("Notes/A.md", "x\n")
        p = self.propose("append", "Notes/A.md", content="y")
        self.assertEqual(self.service.reject(p.id).status, "rejected")
        self.assertEqual(note.read_text(encoding="utf-8"), "x\n")
        self.assertEqual(self.reindexed, 0)

    def test_reindex_failure_does_not_undo_a_saved_edit(self) -> None:
        self.write("Notes/A.md", "x\n")
        self.service.on_note_changed = lambda: (_ for _ in ()).throw(RuntimeError("index down"))
        p = self.propose("append", "Notes/A.md", content="y")
        self.assertEqual(self.service.apply(p.id).status, "applied")
        self.assertEqual((self.vault_root / "Notes/A.md").read_text(encoding="utf-8"), "x\ny\n")


class ReadNoteTests(NoteEditTestCase):
    def test_long_notes_are_paged(self) -> None:
        text = "".join(f"line {i:04d}\n" for i in range(3000))  # ~30k chars
        self.write("Notes/Long.md", text)
        first = self.call("read_vault_note", relative_path="Notes/Long.md")
        self.assertIn("truncated", first)
        self.assertIn("offset=12000", first)
        self.assertTrue(first.startswith("line 0000"))
        rest = self.call("read_vault_note", relative_path="Notes/Long.md", offset=24000)
        self.assertNotIn("truncated", rest)
        self.assertTrue(rest.endswith("line 2999\n"))

    def test_short_notes_come_back_whole(self) -> None:
        self.write("Notes/S.md", "short\n")
        self.assertEqual(self.call("read_vault_note", relative_path="Notes/S.md"), "short\n")


class EndpointTests(NoteEditTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.note = self.write("Notes/A.md", "alpha\n")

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

        class Provider:
            config = SimpleNamespace(max_history_messages=20)

            def __init__(self):
                self.calls = 0

            def complete(self, messages, tools=None):
                self.calls += 1
                if self.calls % 2 == 1:  # every odd call: ask for an edit
                    tc = SimpleNamespace(id=f"c{self.calls}", function=SimpleNamespace(
                        name="propose_append_to_note",
                        arguments=json.dumps({"path": "Notes/A.md", "content": "beta"})))
                    return SimpleNamespace(choices=[SimpleNamespace(message=Msg(tool_calls=[tc]))])
                return SimpleNamespace(choices=[SimpleNamespace(message=Msg(content="Zaproponowałem zmianę."))])

        self.provider = Provider()
        self.agent = AgentService(provider=self.provider, tools=self.registry, store=self.store)
        app = FastAPI()
        app.include_router(create_chat_router(self.agent, self.proposals))
        app.include_router(create_history_router(self.store, self.proposals))
        app.include_router(create_proposal_router(self.service))
        self.client = TestClient(app)

    def test_full_flow_chat_to_apply(self) -> None:
        res = self.client.post("/chat", json={"session_id": "s1", "message": "dopisz beta"})
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["reply"], "Zaproponowałem zmianę.")
        self.assertEqual(len(body["proposals"]), 1)
        proposal = body["proposals"][0]
        self.assertEqual((proposal["status"], proposal["operation"], proposal["path"]),
                         ("pending", "append", "Notes/A.md"))
        self.assertIn("+beta", proposal["diff"])
        self.assertEqual(self.note.read_text(encoding="utf-8"), "alpha\n")  # still untouched

        applied = self.client.post(f"/proposals/{proposal['id']}/apply")
        self.assertEqual(applied.status_code, 200)
        self.assertEqual(applied.json()["status"], "applied")
        self.assertEqual(self.note.read_text(encoding="utf-8"), "alpha\nbeta\n")

        again = self.client.post(f"/proposals/{proposal['id']}/apply")
        self.assertEqual(again.status_code, 409)
        self.assertEqual(self.client.post("/proposals/9999/apply").status_code, 404)

    def test_reply_without_edits_has_no_proposals_even_after_earlier_ones(self) -> None:
        self.client.post("/chat", json={"session_id": "s1", "message": "dopisz beta"})
        self.provider.calls = 1  # next call answers directly
        res = self.client.post("/chat", json={"session_id": "s1", "message": "dzięki"})
        self.assertEqual(res.json()["proposals"], [])

    def test_history_attaches_proposals_to_the_reply_of_their_turn(self) -> None:
        self.client.post("/chat", json={"session_id": "s1", "message": "dopisz beta"})
        self.provider.calls = 1
        self.client.post("/chat", json={"session_id": "s1", "message": "dzięki"})

        conv = self.client.get("/conversations/s1").json()
        assistant = [m for m in conv["messages"] if m["role"] == "assistant"]
        self.assertEqual(len(assistant), 2)
        self.assertEqual(len(assistant[0]["proposals"]), 1)
        self.assertEqual(assistant[1]["proposals"], [])
        self.assertTrue(all(m["proposals"] == [] for m in conv["messages"] if m["role"] == "user"))

    def test_status_survives_reload_and_deleting_the_chat_removes_proposals(self) -> None:
        pid = self.client.post("/chat", json={"session_id": "s1", "message": "dopisz"}).json()["proposals"][0]["id"]
        self.client.post(f"/proposals/{pid}/reject")
        conv = self.client.get("/conversations/s1").json()
        self.assertEqual(conv["messages"][-1]["proposals"][0]["status"], "rejected")

        self.assertEqual(self.client.delete("/conversations/s1").status_code, 200)
        self.assertEqual(self.proposals.list_for_session("s1"), [])
        self.assertEqual(self.client.post(f"/proposals/{pid}/apply").status_code, 404)


if __name__ == "__main__":
    unittest.main()
