import json
import sqlite3
import time
from typing import Any

from models.dataclasses.EditProposal import EditProposal

_COLUMNS = "id, session_id, turn_id, operation, path, diff, status, error, created_at, payload"


class ProposalStore:
    """Persists edit proposals. Shares the SQLite connection of the conversation store."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS proposals ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, turn_id INTEGER NOT NULL, "
            "operation TEXT NOT NULL, path TEXT NOT NULL, payload TEXT NOT NULL, diff TEXT NOT NULL, "
            "status TEXT NOT NULL DEFAULT 'pending', error TEXT, created_at REAL NOT NULL)"
        )
        self.conn.commit()

    @staticmethod
    def _to_proposal(row: tuple) -> EditProposal:
        return EditProposal(
            id=row[0], session_id=row[1], turn_id=row[2], operation=row[3], path=row[4],
            diff=row[5], status=row[6], error=row[7], created_at=row[8],
        )

    def create(
        self,
        session_id: str,
        turn_id: int,
        operation: str,
        path: str,
        payload: dict[str, Any],
        diff: str,
    ) -> EditProposal:
        now = time.time()
        cursor = self.conn.execute(
            "INSERT INTO proposals (session_id, turn_id, operation, path, payload, diff, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
            (session_id, turn_id, operation, path, json.dumps(payload), diff, now),
        )
        self.conn.commit()
        return EditProposal(
            id=int(cursor.lastrowid), session_id=session_id, turn_id=turn_id, operation=operation,
            path=path, diff=diff, status="pending", error=None, created_at=now,
        )

    def get(self, proposal_id: int) -> tuple[EditProposal, dict[str, Any]] | None:
        row = self.conn.execute(
            f"SELECT {_COLUMNS} FROM proposals WHERE id = ?", (proposal_id,)
        ).fetchone()
        if row is None:
            return None
        return self._to_proposal(row), json.loads(row[9])

    def list_for_session(self, session_id: str) -> list[EditProposal]:
        rows = self.conn.execute(
            f"SELECT {_COLUMNS} FROM proposals WHERE session_id = ? ORDER BY id ASC", (session_id,)
        ).fetchall()
        return [self._to_proposal(r) for r in rows]

    def list_for_latest_turn(self, session_id: str) -> list[EditProposal]:
        """Proposals created while answering the most recent user message of a session."""
        rows = self.conn.execute(
            f"SELECT {_COLUMNS} FROM proposals WHERE session_id = ? AND turn_id = ("
            "  SELECT MAX(id) FROM messages WHERE session_id = ? AND json_extract(payload, '$.role') = 'user'"
            ") ORDER BY id ASC",
            (session_id, session_id),
        ).fetchall()
        return [self._to_proposal(r) for r in rows]

    def set_status(self, proposal_id: int, status: str, error: str | None = None) -> None:
        self.conn.execute(
            "UPDATE proposals SET status = ?, error = ? WHERE id = ?", (status, error, proposal_id)
        )
        self.conn.commit()

    def delete_for_turn(self, session_id: str, turn_id: int) -> None:
        self.conn.execute(
            "DELETE FROM proposals WHERE session_id = ? AND turn_id >= ?", (session_id, turn_id)
        )
        self.conn.commit()

    def delete_for_session(self, session_id: str) -> None:
        self.conn.execute("DELETE FROM proposals WHERE session_id = ?", (session_id,))
        self.conn.commit()
