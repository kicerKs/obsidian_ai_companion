import difflib
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from models.conversation_storage.ProposalStore import ProposalStore
from models.dataclasses.EditProposal import EditProposal
from services.VaultService import VaultService

logger = logging.getLogger("uvicorn.error")

MAX_CONTENT_CHARS = 100_000
MAX_DIFF_LINES = 400
INVALID_NAME_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')
OPERATIONS = ("create", "append", "replace")


class NoteEditError(ValueError):
    """The edit can't be done. The message is meant to be read by the model, so it says how to fix the call."""


class NoteEditService:
    """Edits to notes are never applied directly: they are stored as proposals, and only
    `apply` (called after the user clicks the button) touches the vault."""

    def __init__(
        self,
        vault: VaultService,
        proposals: ProposalStore,
        backup_dir: str | Path | None = None,
        on_note_changed: Callable[[], Any] | None = None,
    ):
        self.vault = vault
        self.proposals = proposals
        configured = backup_dir or os.getenv("NOTE_BACKUP_DIR") or (vault.vault_root.parent / ".edit_backups")
        self.backup_root = Path(configured).resolve()
        self.on_note_changed = on_note_changed
        self._apply_lock = threading.Lock()

    # ------------------------------------------------------------------ paths

    def _resolve_note_path(self, raw: str) -> tuple[Path, str]:
        cleaned = (raw or "").strip()
        if cleaned.startswith("[[") and cleaned.endswith("]]"):
            cleaned = cleaned[2:-2].split("|", 1)[0].strip()
        parts = [p for p in cleaned.replace("\\", "/").split("/") if p]
        if not parts:
            raise NoteEditError("path cannot be empty.")
        if any(p.startswith(".") for p in parts):
            raise NoteEditError("Paths with '..' or hidden folders/files (starting with '.') are not allowed.")
        if any(INVALID_NAME_CHARS.search(p) for p in parts):
            raise NoteEditError('A note path cannot contain any of < > : " | ? * or control characters.')
        if not parts[-1].lower().endswith(".md"):
            raise NoteEditError("Only Markdown notes can be edited: the path must end with '.md'.")

        target = (self.vault.vault_root.joinpath(*parts)).resolve()
        if self.vault.vault_root not in target.parents:
            raise NoteEditError("The path points outside of the vault.")
        return target, target.relative_to(self.vault.vault_root).as_posix()

    @staticmethod
    def _read(path: Path) -> tuple[str, bool]:
        """Returns the text with normalized newlines and whether the file used CRLF."""
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise NoteEditError(f"'{path.name}' is not a UTF-8 text file.") from exc
        return text.replace("\r\n", "\n"), "\r\n" in text

    # ---------------------------------------------------------------- building

    @staticmethod
    def _normalize(text: Any, field: str, allow_empty: bool = False) -> str:
        if not isinstance(text, str):
            raise NoteEditError(f"{field} must be a string.")
        text = text.replace("\r\n", "\n")
        if not allow_empty and not text.strip():
            raise NoteEditError(f"{field} cannot be empty.")
        if len(text) > MAX_CONTENT_CHARS:
            raise NoteEditError(f"{field} is too long (max {MAX_CONTENT_CHARS} characters).")
        return text

    def _compute(self, operation: str, path: Path, payload: dict[str, Any]) -> tuple[str, str, bool]:
        """Returns (text before, text after, file uses CRLF) for the current state of the note."""
        if operation == "create":
            if path.exists():
                raise NoteEditError(
                    "A note with this path already exists. Use propose_append_to_note or "
                    "propose_replace_in_note to change it."
                )
            content = payload["content"]
            return "", content if content.endswith("\n") else content + "\n", False

        if not path.is_file():
            raise NoteEditError(
                "This note does not exist. Check the path with search_vault, or use propose_create_note."
            )
        before, crlf = self._read(path)

        if operation == "append":
            content = payload["content"]
            joiner = "" if not before or before.endswith("\n") else "\n"
            after = before + joiner + content
            return before, after if after.endswith("\n") else after + "\n", crlf

        if operation == "replace":
            old, new = payload["old_text"], payload["new_text"]
            if old == new:
                raise NoteEditError("old_text and new_text are identical, there is nothing to change.")
            count = before.count(old)
            if count == 0:
                raise NoteEditError(
                    "old_text was not found in the note. It has to match the note exactly (including "
                    "punctuation and line breaks): read the note again with read_vault_note and copy the text."
                )
            if count > 1:
                raise NoteEditError(
                    f"old_text occurs {count} times in the note. Include more surrounding text so it is unique."
                )
            return before, before.replace(old, new, 1), crlf

        raise NoteEditError(f"Unknown operation '{operation}'.")

    @staticmethod
    def _make_diff(rel_path: str, before: str, after: str, is_new: bool) -> str:
        lines = list(
            difflib.unified_diff(
                before.splitlines(),
                after.splitlines(),
                fromfile="/dev/null" if is_new else f"a/{rel_path}",
                tofile=f"b/{rel_path}",
                n=3,
                lineterm="",
            )
        )
        if len(lines) > MAX_DIFF_LINES:
            hidden = len(lines) - MAX_DIFF_LINES
            lines = lines[:MAX_DIFF_LINES] + [f"... ({hidden} more lines not shown)"]
        return "\n".join(lines)

    # ---------------------------------------------------------------- proposing

    def propose(
        self,
        session_id: str,
        turn_id: int,
        operation: str,
        raw_path: str,
        **fields: Any,
    ) -> EditProposal:
        if operation not in OPERATIONS:
            raise NoteEditError(f"Unknown operation '{operation}'.")
        path, rel_path = self._resolve_note_path(raw_path)

        if operation == "replace":
            payload = {
                "old_text": self._normalize(fields.get("old_text"), "old_text"),
                "new_text": self._normalize(fields.get("new_text"), "new_text", allow_empty=True),
            }
        else:
            payload = {"content": self._normalize(fields.get("content"), "content")}

        # validated against the current note now, and again when the user applies it
        before, after, _ = self._compute(operation, path, payload)
        diff = self._make_diff(rel_path, before, after, is_new=operation == "create")
        return self.proposals.create(session_id, turn_id, operation, rel_path, payload, diff)

    # ----------------------------------------------------------------- deciding

    def reject(self, proposal_id: int) -> EditProposal:
        proposal, _ = self._get_pending(proposal_id)
        self.proposals.set_status(proposal.id, "rejected")
        return self._refreshed(proposal.id)

    def apply(self, proposal_id: int) -> EditProposal:
        with self._apply_lock:  # a double click must not apply twice
            proposal, payload = self._get_pending(proposal_id)
            try:
                self._apply(proposal, payload)
            except (NoteEditError, OSError) as exc:
                logger.warning(f"[NoteEditService] Proposal #{proposal.id} failed: {exc}")
                message = str(exc) if isinstance(exc, NoteEditError) else f"Nie udało się zapisać notatki: {exc}"
                self.proposals.set_status(proposal.id, "failed", message)
                return self._refreshed(proposal.id)
            self.proposals.set_status(proposal.id, "applied")

        if self.on_note_changed is not None:
            try:
                self.on_note_changed()
            except Exception as exc:  # the note is saved; a stale search index must not look like a failed edit
                logger.warning(f"[NoteEditService] Re-indexing after edit failed: {exc}")
        return self._refreshed(proposal.id)

    def _apply(self, proposal: EditProposal, payload: dict[str, Any]) -> None:
        path, rel_path = self._resolve_note_path(proposal.path)
        # recomputed from the file as it is now, so edits made in the meantime are not overwritten
        try:
            before, after, crlf = self._compute(proposal.operation, path, payload)
        except NoteEditError as exc:
            # shown to the user (not the model), so it is in Polish like the rest of the UI
            logger.info(f"[NoteEditService] Proposal #{proposal.id} is out of date: {exc}")
            raise NoteEditError(
                "Notatka zmieniła się od czasu propozycji, więc nic nie zapisano. "
                "Poproś asystenta o nową propozycję."
            ) from exc

        if path.exists():
            self._backup(path, rel_path)

        data = (after.replace("\n", "\r\n") if crlf else after).encode("utf-8")
        self._write_atomic(path, data)
        logger.info(f"[NoteEditService] Applied proposal #{proposal.id}: {proposal.operation} '{rel_path}'")

    def _backup(self, path: Path, rel_path: str) -> None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = self.backup_root / stamp / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)

    @staticmethod
    def _write_atomic(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            if path.exists():
                shutil.copymode(path, tmp_name)
            os.replace(tmp_name, path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    # ------------------------------------------------------------------ helpers

    def _get_pending(self, proposal_id: int) -> tuple[EditProposal, dict[str, Any]]:
        found = self.proposals.get(proposal_id)
        if found is None:
            raise LookupError(f"Proposal {proposal_id} not found.")
        proposal, payload = found
        if proposal.status != "pending":
            raise PermissionError(f"Proposal {proposal_id} is already {proposal.status}.")
        return proposal, payload

    def _refreshed(self, proposal_id: int) -> EditProposal:
        found = self.proposals.get(proposal_id)
        assert found is not None
        return found[0]
