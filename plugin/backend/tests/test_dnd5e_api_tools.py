import json
import unittest

import httpx

from services.Dnd5eApiService import Dnd5eApiService
from services.ToolRegistry import ToolRegistry
from services.tools.Dnd5eApiTools import register_dnd5e_api_tools


def _make_mock_client() -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = dict(request.url.params)

        if path == "/api/2014/monsters/goblin":
            return httpx.Response(
                200,
                json={
                    "index": "goblin",
                    "name": "Goblin",
                    "size": "Small",
                    "type": "humanoid",
                    "alignment": "neutral evil",
                    "armor_class": [{"type": "armor", "value": 15}],
                    "hit_points": 7,
                    "hit_dice": "2d6",
                    "speed": {"walk": "30 ft."},
                    "strength": 8,
                    "dexterity": 14,
                    "constitution": 10,
                    "intelligence": 10,
                    "wisdom": 8,
                    "charisma": 8,
                    "proficiencies": [
                        {"value": 6, "proficiency": {"index": "skill-stealth", "name": "Skill: Stealth"}}
                    ],
                    "damage_vulnerabilities": [],
                    "damage_resistances": [],
                    "damage_immunities": [],
                    "condition_immunities": [],
                    "senses": {"darkvision": "60 ft.", "passive_perception": 9},
                    "languages": "Common, Goblin",
                    "challenge_rating": 0.25,
                    "proficiency_bonus": 2,
                    "xp": 50,
                    "special_abilities": [{"name": "Nimble Escape", "desc": "Disengage or Hide as bonus action."}],
                    "actions": [{"name": "Scimitar", "desc": "Melee Weapon Attack: +4 to hit, 5 (1d6 + 2)."}],
                },
            )

        if path == "/api/2014/monsters" and params.get("name") == "dragon":
            return httpx.Response(
                200,
                json={
                    "count": 2,
                    "results": [
                        {"index": "adult-red-dragon", "name": "Adult Red Dragon"},
                        {"index": "young-red-dragon", "name": "Young Red Dragon"},
                    ],
                },
            )

        if path == "/api/2014/spells/fireball":
            return httpx.Response(
                200,
                json={
                    "index": "fireball",
                    "name": "Fireball",
                    "level": 3,
                    "school": {"name": "Evocation"},
                    "casting_time": "1 action",
                    "range": "150 feet",
                    "duration": "Instantaneous",
                    "components": ["V", "S", "M"],
                    "material": "A tiny ball of bat guano and sulfur.",
                    "concentration": False,
                    "ritual": False,
                    "classes": [{"name": "Sorcerer"}, {"name": "Wizard"}],
                    "desc": ["A bright streak flashes from your pointing finger..."],
                    "higher_level": ["When you cast this spell using a spell slot of 4th level or higher..."],
                },
            )

        if path == "/api/2014/conditions/stunned":
            return httpx.Response(
                200,
                json={
                    "index": "stunned",
                    "name": "Stunned",
                    "desc": ["- A stunned creature is incapacitated."],
                },
            )

        if path == "/api/2014/rules/cover":
            return httpx.Response(
                200,
                json={
                    "index": "cover",
                    "name": "Cover",
                    "desc": "Walls, trees, creatures, and other obstacles can provide cover.",
                },
            )

        if path == "/api/2014/magic-items/bag-of-holding":
            return httpx.Response(
                200,
                json={
                    "index": "bag-of-holding",
                    "name": "Bag of Holding",
                    "rarity": {"name": "Uncommon"},
                    "desc": ["This bag has an interior space considerably larger than its outside dimensions."],
                },
            )

        if path == "/api/2014/classes/wizard":
            return httpx.Response(
                200,
                json={
                    "index": "wizard",
                    "name": "Wizard",
                    "hit_die": 6,
                },
            )

        return httpx.Response(404, json={"error": "Not found"})

    return httpx.Client(transport=httpx.MockTransport(handler))


class Dnd5eApiToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = Dnd5eApiService(client=_make_mock_client())
        self.registry = ToolRegistry()
        register_dnd5e_api_tools(self.registry, self.service)

    def test_lookup_monster_exact_and_list(self) -> None:
        goblin = self.registry.execute("lookup_dnd5e_monster", json.dumps({"query": "Goblin"}))
        self.assertIn("# Goblin (goblin)", goblin)
        self.assertIn("AC: 15 (armor) | HP: 7 (2d6)", goblin)
        self.assertIn("Nimble Escape", goblin)

        dragons = self.registry.execute("lookup_dnd5e_monster", json.dumps({"query": "dragon"}))
        self.assertIn("Found 2 monsters", dragons)
        self.assertIn("adult-red-dragon", dragons)

    def test_lookup_spell_formats_details(self) -> None:
        res = self.registry.execute("lookup_dnd5e_spell", json.dumps({"query": "Fireball"}))
        self.assertIn("# Fireball (fireball)", res)
        self.assertIn("Level 3 Evocation", res)
        self.assertIn("Sorcerer, Wizard", res)

    def test_lookup_rule_and_condition(self) -> None:
        cond = self.registry.execute("lookup_dnd5e_rule_or_condition", json.dumps({"query": "Stunned"}))
        self.assertIn("# Condition: Stunned (stunned)", cond)
        self.assertIn("incapacitated", cond)

        rule = self.registry.execute(
            "lookup_dnd5e_rule_or_condition",
            json.dumps({"query": "cover", "ruleset": "2024"}),
        )
        self.assertIn("# Rule: Cover (cover)", rule)
        self.assertIn("Walls, trees", rule)

    def test_lookup_item_falls_back_to_magic_items(self) -> None:
        res = self.registry.execute("lookup_dnd5e_item", json.dumps({"query": "Bag of Holding"}))
        self.assertIn("Bag of Holding", res)
        self.assertIn("Uncommon", res)

    def test_lookup_srd_category(self) -> None:
        res = self.registry.execute("lookup_dnd5e_srd", json.dumps({"category": "classes", "query": "Wizard"}))
        self.assertIn('"name": "Wizard"', res)
        self.assertIn('"hit_die": 6', res)

    def test_invalid_inputs_return_clear_errors(self) -> None:
        bad_rs = self.registry.execute("lookup_dnd5e_monster", json.dumps({"query": "goblin", "ruleset": "3.5"}))
        self.assertIn("Invalid ruleset", bad_rs)

        bad_cat = self.registry.execute("lookup_dnd5e_srd", json.dumps({"category": "unknown-cat"}))
        self.assertIn("Unsupported category", bad_cat)


if __name__ == "__main__":
    unittest.main()
