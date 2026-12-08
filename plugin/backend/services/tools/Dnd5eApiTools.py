from services.Dnd5eApiService import Dnd5eApiService, SRD_CATEGORIES
from services.ToolRegistry import ToolRegistry


def register_dnd5e_api_tools(registry: ToolRegistry, dnd5e_service: Dnd5eApiService) -> None:
    def lookup_dnd5e_monster(
        query: str | None = None,
        challenge_rating: str | None = None,
        ruleset: str = "2014",
    ) -> str:
        return dnd5e_service.lookup_monster(
            query=query,
            challenge_rating=challenge_rating,
            ruleset=ruleset,
        )

    def lookup_dnd5e_spell(
        query: str | None = None,
        level: int | None = None,
        school: str | None = None,
        ruleset: str = "2014",
    ) -> str:
        return dnd5e_service.lookup_spell(
            query=query,
            level=level,
            school=school,
            ruleset=ruleset,
        )

    def lookup_dnd5e_rule_or_condition(
        query: str,
        kind: str = "auto",
        ruleset: str = "2014",
    ) -> str:
        return dnd5e_service.lookup_rule_or_condition(
            query=query,
            kind=kind,
            ruleset=ruleset,
        )

    def lookup_dnd5e_item(
        query: str,
        kind: str = "auto",
        ruleset: str = "2014",
    ) -> str:
        return dnd5e_service.lookup_item(
            query=query,
            kind=kind,
            ruleset=ruleset,
        )

    def lookup_dnd5e_srd(
        category: str,
        query: str | None = None,
        ruleset: str = "2014",
    ) -> str:
        return dnd5e_service.lookup_srd_resource(
            category=category,
            query=query,
            ruleset=ruleset,
        )

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "lookup_dnd5e_monster",
                "description": (
                    "Search or fetch a D&D 5e SRD monster statblock (AC, HP, abilities, CR, actions, "
                    "traits, senses) by name/index or Challenge Rating."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Monster name or index, e.g. 'goblin', 'adult red dragon', 'owlbear'.",
                        },
                        "challenge_rating": {
                            "type": "string",
                            "description": "Optional CR filter, e.g. '0.25', '1', '5', '15'.",
                        },
                        "ruleset": {
                            "type": "string",
                            "enum": ["2014", "2024"],
                            "description": "SRD ruleset version (defaults to '2014').",
                        },
                    },
                },
            },
        },
        lookup_dnd5e_monster,
    )

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "lookup_dnd5e_spell",
                "description": (
                    "Search or fetch D&D 5e SRD spell details (casting time, range, components, "
                    "duration, concentration, description, higher-level scaling)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Spell name or index, e.g. 'fireball', 'shield', 'cure wounds'.",
                        },
                        "level": {
                            "type": "integer",
                            "description": "Optional spell level filter (0 for cantrips, 1-9 for leveled spells).",
                        },
                        "school": {
                            "type": "string",
                            "description": "Optional magic school filter, e.g. 'evocation', 'abjuration'.",
                        },
                        "ruleset": {
                            "type": "string",
                            "enum": ["2014", "2024"],
                            "description": "SRD ruleset version (defaults to '2014').",
                        },
                    },
                },
            },
        },
        lookup_dnd5e_spell,
    )

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "lookup_dnd5e_rule_or_condition",
                "description": (
                    "Look up official D&D 5e SRD rules (e.g. 'cover', 'grappling', 'falling', "
                    "'underwater combat') or status conditions (e.g. 'stunned', 'prone', 'poisoned')."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Rule topic or condition name, e.g. 'cover', 'blinded', 'exhaustion'.",
                        },
                        "kind": {
                            "type": "string",
                            "enum": ["auto", "rule", "condition"],
                            "description": "Restrict lookup to rules or conditions, or 'auto' to check both.",
                        },
                        "ruleset": {
                            "type": "string",
                            "enum": ["2014", "2024"],
                            "description": "SRD ruleset version (defaults to '2014').",
                        },
                    },
                    "required": ["query"],
                },
            },
        },
        lookup_dnd5e_rule_or_condition,
    )

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "lookup_dnd5e_item",
                "description": (
                    "Search or fetch D&D 5e SRD mundane equipment (weapons, armor, gear) "
                    "and magic items (rarity, attunement, effects)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Item name or index, e.g. 'longsword', 'plate', 'bag of holding'.",
                        },
                        "kind": {
                            "type": "string",
                            "enum": ["auto", "equipment", "magic-item"],
                            "description": "Restrict to mundane equipment or magic items, or 'auto' for both.",
                        },
                        "ruleset": {
                            "type": "string",
                            "enum": ["2014", "2024"],
                            "description": "SRD ruleset version (defaults to '2014').",
                        },
                    },
                    "required": ["query"],
                },
            },
        },
        lookup_dnd5e_item,
    )

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "lookup_dnd5e_srd",
                "description": (
                    "General D&D 5e SRD lookup for classes, subclasses, features, races/species, "
                    "traits, feats, backgrounds, skills, damage types, languages, poisons, or weapon properties."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "enum": SRD_CATEGORIES,
                            "description": "SRD resource category to query.",
                        },
                        "query": {
                            "type": "string",
                            "description": "Optional name or index to fetch or filter within the category.",
                        },
                        "ruleset": {
                            "type": "string",
                            "enum": ["2014", "2024"],
                            "description": "SRD ruleset version (defaults to '2014').",
                        },
                    },
                    "required": ["category"],
                },
            },
        },
        lookup_dnd5e_srd,
    )
