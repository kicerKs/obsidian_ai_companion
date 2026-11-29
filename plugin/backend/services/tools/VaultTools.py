from services.ToolRegistry import ToolRegistry
from services.VaultService import VaultService


def register_vault_tools(registry: ToolRegistry, vault: VaultService) -> None:
    def search_vault(query: str, folder: str | None = None) -> str:
        return vault.search(query=query, folder=folder)

    def read_vault_note(relative_path: str) -> str:
        return vault.read_note(relative_path=relative_path)

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "search_vault",
                "description": (
                    "Search the D&D campaign Markdown vault for NPCs, sessions, world lore, "
                    "mechanics, or monsters. Returns matching note snippets and paths."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Keywords, character name, location, or topic to search for",
                        },
                        "folder": {
                            "type": "string",
                            "description": (
                                "Optional top-level folder filter, e.g. '1. Kampanie', "
                                "'2. Drużyna', '2. Świat', '3. Bestiariusz'"
                            ),
                        },
                    },
                    "required": ["query"],
                },
            },
        },
        search_vault,
    )

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "read_vault_note",
                "description": "Read the full contents of a specific note using its relative path from search_vault.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "relative_path": {
                            "type": "string",
                            "description": "Path relative to vault root, e.g. '2. Drużyna/Aragorn.md'",
                        }
                    },
                    "required": ["relative_path"],
                },
            },
        },
        read_vault_note,
    )