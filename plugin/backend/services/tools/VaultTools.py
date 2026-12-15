from services.ToolRegistry import ToolRegistry
from services.VaultService import VaultService
from services.RagService import RagService


def hybrid_search(
    vault: VaultService,
    rag: RagService,
    query: str,
    folder: str | None = None,
    limit: int = 3,
) -> str:
    #  Wyniki wektorowe
    vec_hits = rag.semantic_search(query=query, folder=folder, limit=limit)

    # Wyniki leksykalne
    kw_raw = vault.search(query=query, folder=folder, limit=limit)

    # Jeśli keyword search nic nie znalazł, zwróć samo wektorowe
    if kw_raw.startswith("No notes matched") or kw_raw.startswith("Please provide"):
        if not vec_hits:
            return kw_raw
        return "\n\n".join(f"--- [{path}] (semantic) ---\n{doc}" for path, doc in vec_hits)

    # Połączenie wyników (wektorowe + leksykalne)
    parts = [f"--- [{path}] (semantic) ---\n{doc}" for path, doc in vec_hits]
    parts.append(f"--- [Keyword matches] ---\n{kw_raw}")
    return "\n\n".join(parts)

def register_vault_tools(
    registry: ToolRegistry,
    vault: VaultService,
    rag: RagService | None = None,
) -> None:
    def search_vault(
        query: str,
        folder: str | None = None,
        limit: int | None = 5,
    ) -> str:
        clean_folder = folder.strip("/") if folder else None
        clean_limit = max(1, min(int(limit or 5), 15))

        if rag is not None:
            return hybrid_search(
                vault=vault,
                rag=rag,
                query=query,
                folder=clean_folder,
                limit=clean_limit,
            )
        return vault.search(query=query, folder=clean_folder, limit=clean_limit)

    def read_vault_note(relative_path: str, offset: int = 0) -> str:
        return vault.read_note(relative_path=relative_path, offset=offset)

    def list_vault_notes(folder: str | None = None) -> str:
        return vault.list_notes(folder=folder)

    def list_vault_images(query: str | None = None, folder: str | None = None) -> str:
        return vault.format_image_list(query=query, folder=folder)

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "search_vault",
                "description": (
                    "Hybrid search (semantic + keyword) across the D&D campaign Markdown vault "
                    "for NPCs, sessions, world lore, mechanics, or monsters. "
                    "Works with both exact names/keywords and natural-language concepts or questions. "
                    "Returns matching note snippets and relative paths. Needs real words: wildcards such as '*' do not work "
                    "(use list_vault_notes to browse a folder)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Keywords, character name, location, or natural-language question/concept to search for",
                        },
                        "folder": {
                            "type": "string",
                            "description": (
                                "Optional top-level folder filter, e.g. '1. Kampanie', "
                                "'2. Drużyna', '2. Świat', '3. Bestiariusz'"
                            ),
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Optional max number of results (1-15, default 5)",
                            "default": 5,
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
                "name": "list_vault_notes",
                "description": (
                    "List the notes (and sub-folders) inside a vault folder. Use it to browse a category "
                    "(e.g. all gods, all NPCs) when you need every note of a kind: search_vault only finds "
                    "notes by words, it cannot enumerate a folder. Then read the relevant notes with "
                    "read_vault_note. Without `folder` it shows the top level of the vault."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "folder": {
                            "type": "string",
                            "description": "Folder relative to the vault root, e.g. '2. Świat/Panteon'",
                        },
                    },
                },
            },
        },
        list_vault_notes,
    )

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "read_vault_note",
                "description": (
                    "Read a note using its relative path from search_vault. Long notes are returned in parts "
                    "of about 12000 characters; the reply says which `offset` to use for the next part."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "relative_path": {
                            "type": "string",
                            "description": "Path relative to vault root, e.g. '2. Drużyna/Aragorn.md'",
                        },
                        "offset": {
                            "type": "integer",
                            "description": "Optional character position to start reading from (default 0).",
                            "default": 0,
                        },
                    },
                    "required": ["relative_path"],
                },
            },
        },
        read_vault_note,
    )

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "list_vault_images",
                "description": (
                    "List image files available in the Obsidian vault (including z_Assets). "
                    "Use this to locate an image path before transcribing a statblock image."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Optional filename or path keyword filter, e.g. 'goblin' or 'dragon'",
                        },
                        "folder": {
                            "type": "string",
                            "description": "Optional folder inside the vault to restrict the search, e.g. 'z_Assets'",
                        },
                    },
                },
            },
        },
        list_vault_images,
    )
