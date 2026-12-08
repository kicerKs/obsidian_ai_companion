import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont

from models.conversation_storage.ConversationStore import ConversationStore
from services.AgentService import AgentService
from services.StatblockService import StatblockService
from services.ToolRegistry import ToolRegistry
from services.VaultService import VaultService
from services.tools.StatblockTools import register_statblock_tools
from services.tools.VaultTools import register_vault_tools


def _create_synthetic_statblock_image(path: Path) -> None:
    lines = [
        "Goblin",
        "Small Humanoid, Neutral Evil",
        "Armor Class 15",
        "Hit Points 7 (2d6)",
        "Speed 30 ft.",
        "STR DEX CON INT WIS CHA",
        "8 (-1) 14 (+2) 10 (+0) 10 (+0) 8 (-1) 8 (-1)",
        "Senses Darkvision 60 ft.",
        "Languages Common, Goblin",
        "Challenge 1/4 (50 XP)",
    ]
    img = Image.new("RGB", (900, 560), color=(248, 244, 232))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=24)

    y = 20
    for line in lines:
        draw.text((24, y), line, fill=(20, 20, 20), font=font)
        y += 50

    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


class StatblockToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.vault_root = Path(self.tmp.name)
        (self.vault_root / ".obsidian").mkdir(parents=True, exist_ok=True)
        (self.vault_root / ".obsidian" / "ignored.png").write_bytes(b"not-real")
        (self.vault_root / "3. Bestiariusz").mkdir(parents=True, exist_ok=True)

        self.vault = VaultService(vault_path=str(self.vault_root))
        self.statblock_service = StatblockService(self.vault, output_folder="3. Bestiariusz")
        self.registry = ToolRegistry()
        register_vault_tools(self.registry, self.vault)
        register_statblock_tools(self.registry, self.statblock_service)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_list_vault_images_finds_assets_and_skips_obsidian(self) -> None:
        img_path = self.vault_root / "z_Assets" / "Monsters" / "goblin.png"
        _create_synthetic_statblock_image(img_path)

        output = self.registry.execute("list_vault_images", json.dumps({"query": "goblin"}))
        self.assertEqual(output, "z_Assets/Monsters/goblin.png")

        all_images = self.vault.list_images()
        self.assertEqual(all_images, ["z_Assets/Monsters/goblin.png"])

    def test_transcribe_statblock_image_saves_note_and_returns_payload(self) -> None:
        img_path = self.vault_root / "z_Assets" / "goblin.png"
        _create_synthetic_statblock_image(img_path)

        raw = self.registry.execute(
            "transcribe_statblock_image",
            json.dumps({"image_path": "z_Assets/goblin.png", "monster_name": "Goblin"}),
        )
        payload = json.loads(raw)

        self.assertEqual(payload["output_folder"], "3. Bestiariusz")
        self.assertEqual(payload["source_image_path"], "z_Assets/goblin.png")
        self.assertEqual(payload["saved_note_path"], "3. Bestiariusz/Goblin.md")
        self.assertIn("```statblock", payload["statblock"])
        self.assertIn("image: \"[[goblin.png]]\"", payload["statblock"])
        self.assertEqual(payload["data"]["name"], "Goblin")
        self.assertTrue(len(payload["ocr_lines"]) > 0)

        saved_file = self.vault_root / "3. Bestiariusz" / "Goblin.md"
        self.assertTrue(saved_file.is_file())
        self.assertEqual(saved_file.read_text(encoding="utf-8").strip(), payload["statblock"])

        note_text = self.registry.execute(
            "read_vault_note",
            json.dumps({"relative_path": payload["saved_note_path"]}),
        )
        self.assertIn("name: \"Goblin\"", note_text)

    def test_resolves_bare_filename_and_handles_collisions(self) -> None:
        img_path = self.vault_root / "z_Assets" / "goblin_scout.png"
        _create_synthetic_statblock_image(img_path)

        first = json.loads(
            self.registry.execute(
                "transcribe_statblock_image",
                json.dumps({"image_path": "[[goblin_scout.png]]", "monster_name": "Goblin Scout"}),
            )
        )
        second = json.loads(
            self.registry.execute(
                "transcribe_statblock_image",
                json.dumps({"image_path": "goblin_scout.png", "monster_name": "Goblin Scout"}),
            )
        )

        self.assertEqual(first["saved_note_path"], "3. Bestiariusz/Goblin Scout.md")
        self.assertEqual(second["saved_note_path"], "3. Bestiariusz/Goblin Scout_2.md")

    def test_rejects_path_traversal_and_ambiguous_filenames(self) -> None:
        traversal_res = self.registry.execute(
            "transcribe_statblock_image",
            json.dumps({"image_path": "../secret.png"}),
        )
        self.assertIn("Tool execution error", traversal_res)

        _create_synthetic_statblock_image(self.vault_root / "z_Assets" / "dup.png")
        _create_synthetic_statblock_image(self.vault_root / "1. Kampanie" / "dup.png")
        ambiguous_res = self.registry.execute(
            "transcribe_statblock_image",
            json.dumps({"image_path": "dup.png"}),
        )
        self.assertIn("Multiple images named 'dup.png'", ambiguous_res)

    def test_agent_service_receives_transcribed_statblock_from_tool(self) -> None:
        img_path = self.vault_root / "z_Assets" / "ogre.png"
        _create_synthetic_statblock_image(img_path)

        captured_tool_messages: list[str] = []

        class FakeMessage:
            def __init__(self, content=None, tool_calls=None):
                self.content = content
                self.tool_calls = tool_calls

            def model_dump(self, exclude_none=True):
                data = {"role": "assistant"}
                if self.content is not None:
                    data["content"] = self.content
                if self.tool_calls is not None:
                    data["tool_calls"] = [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in self.tool_calls
                    ]
                return data

        class FakeProvider:
            def __init__(self):
                self.config = SimpleNamespace(max_history_messages=10)
                self.step = 0

            def complete(self, messages, tools=None):
                self.step += 1
                if self.step == 1:
                    tc = SimpleNamespace(
                        id="call_1",
                        function=SimpleNamespace(
                            name="transcribe_statblock_image",
                            arguments=json.dumps({"image_path": "z_Assets/ogre.png", "monster_name": "Ogre"}),
                        ),
                    )
                    return SimpleNamespace(choices=[SimpleNamespace(message=FakeMessage(tool_calls=[tc]))])
                tool_msgs = [m["content"] for m in messages if m.get("role") == "tool"]
                captured_tool_messages.extend(tool_msgs)
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=FakeMessage(content="Zapisano statblock w 3. Bestiariusz/Ogre.md"))]
                )

        store = ConversationStore(db_path=":memory:")
        agent = AgentService(provider=FakeProvider(), tools=self.registry, store=store)
        reply = agent.run_turn("test-session", "Przepisz statblock z z_Assets/ogre.png")

        self.assertIn("3. Bestiariusz/Ogre.md", reply)
        self.assertEqual(len(captured_tool_messages), 1)
        tool_payload = json.loads(captured_tool_messages[0])
        self.assertEqual(tool_payload["saved_note_path"], "3. Bestiariusz/Ogre.md")
        self.assertTrue((self.vault_root / "3. Bestiariusz" / "Ogre.md").is_file())


if __name__ == "__main__":
    unittest.main()
