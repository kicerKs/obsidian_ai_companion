from services.NoteEditService import NoteEditError, NoteEditService
from services.ToolRegistry import ToolRegistry
from services.TurnContext import current_turn

_NOT_APPLIED = (
    "NOT applied yet: the user sees the change in the chat and has to click Apply. "
    "Tell the user that you PROPOSED the change and that it waits for their approval; "
    "never say that the note was already created or changed."
)


def register_note_edit_tools(registry: ToolRegistry, service: NoteEditService) -> None:
    def _propose(operation: str, path: str, **fields) -> str:
        turn = current_turn()
        if turn is None:
            raise NoteEditError("Edits can only be proposed while answering a chat message.")
        proposal = service.propose(turn.session_id, turn.turn_id, operation, path, **fields)
        return f"Proposal #{proposal.id} created: {operation} '{proposal.path}'. {_NOT_APPLIED}"

    def propose_create_note(path: str, content: str) -> str:
        return _propose("create", path, content=content)

    def propose_append_to_note(path: str, content: str) -> str:
        return _propose("append", path, content=content)

    def propose_replace_in_note(path: str, old_text: str, new_text: str) -> str:
        return _propose("replace", path, old_text=old_text, new_text=new_text)

    path_description = (
        "Path relative to the vault root, ending with '.md', e.g. '2. Świat/Miasta/Aldaria.md'."
    )

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "propose_create_note",
                "description": (
                    "Propose a NEW Markdown note. Nothing is written until the user approves it in the chat. "
                    "Fails if the note already exists. Missing folders are created on approval."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": path_description},
                        "content": {"type": "string", "description": "Full Markdown content of the new note."},
                    },
                    "required": ["path", "content"],
                },
            },
        },
        propose_create_note,
    )

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "propose_append_to_note",
                "description": (
                    "Propose adding text at the END of an existing note. Nothing is written until the user "
                    "approves it in the chat. Start `content` with a blank line if you want it separated "
                    "from the existing text."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": path_description},
                        "content": {"type": "string", "description": "Markdown to add at the end of the note."},
                    },
                    "required": ["path", "content"],
                },
            },
        },
        propose_append_to_note,
    )

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "propose_replace_in_note",
                "description": (
                    "Propose replacing one exact piece of text in an existing note (also usable to insert "
                    "text next to it, or to delete it with an empty new_text). Nothing is written until the "
                    "user approves it in the chat. Read the note with read_vault_note first: old_text must "
                    "match it exactly and occur exactly once."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": path_description},
                        "old_text": {
                            "type": "string",
                            "description": "The exact text to replace, copied from the note. Must be unique in it.",
                        },
                        "new_text": {"type": "string", "description": "The replacement (empty string deletes old_text)."},
                    },
                    "required": ["path", "old_text", "new_text"],
                },
            },
        },
        propose_replace_in_note,
    )
