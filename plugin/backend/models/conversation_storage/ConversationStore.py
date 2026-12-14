import json
import sqlite3
from typing import Any
from models.dataclasses.ChatConversation import (
    ChatConversation,
    ConversationMessage,
    ConversationSummary,
)

class ConversationStore:
    def __init__(self, db_path: str = "sessions.db"):
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, session_id TEXT, payload TEXT)"
        )

    def append(self, session_id: str, message: dict[str, Any]) -> int:
        """Stores a message and returns its row id."""
        cursor = self.conn.execute(
            "INSERT INTO messages (session_id, payload) VALUES (?, ?)",
            (session_id, json.dumps(message)),
        )
        self.conn.commit()
        return int(cursor.lastrowid)

    def get_window(self, session_id: str, limit: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, payload FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, limit),
        ).fetchall()
        rows.reverse()
        messages = [json.loads(p) for _, p in rows]

        # Start the window at a user message
        start = next((i for i, m in enumerate(messages) if m.get("role") == "user"), None)

        if start is None:
            # The whole window is mid-turn: extend back to the latest user message
            last_user_id = self.conn.execute(
                "SELECT MAX(id) FROM messages WHERE session_id = ? "
                "AND json_extract(payload, '$.role') = 'user'",
                (session_id,),
            ).fetchone()[0]
            if last_user_id is None:
                return []
            rows = self.conn.execute(
                "SELECT payload FROM messages WHERE session_id = ? AND id >= ? ORDER BY id ASC",
                (session_id, last_user_id),
            ).fetchall()
            return [json.loads(r[0]) for r in rows]
        
        return messages[start:]

    def list_conversations(self, preview_length: int = 40) -> list[ConversationSummary]:
        rows = self.conn.execute(
            "SELECT id, session_id, payload FROM messages ORDER BY id ASC"
        ).fetchall()

        sessions: dict[str, dict[str, Any]] = {}

        for row_id, session_id, payload_text in rows:
            payload = json.loads(payload_text)
            role = payload.get("role")
            content = payload.get("content")

            if session_id not in sessions:
                sessions[session_id] = {
                    "latest_id": row_id,
                    "preview": "",
                }

            sessions[session_id]["latest_id"] = row_id

            if not sessions[session_id]["preview"] and role in ("user", "assistant"):
                if isinstance(content, str) and content:
                    preview = content.strip().replace("\n", " ")
                    sessions[session_id]["preview"] = (
                        preview[:preview_length] + "..."
                        if len(preview) > preview_length
                        else preview
                    )

        ordered = sorted(
            sessions.items(),
            key=lambda item: item[1]["latest_id"],
            reverse=True,
        )

        return [
            ConversationSummary(id=session_id, preview=data["preview"])
            for session_id, data in ordered
        ]

    def get_conversation(self, session_id: str) -> ChatConversation | None:
        rows = self.conn.execute(
            "SELECT id, payload FROM messages "
            "WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        ).fetchall()

        if not rows:
            return None

        messages: list[ConversationMessage] = []
        turn_id: int | None = None  # a turn starts with the user's message

        for row_id, payload_text in rows:
            payload = json.loads(payload_text)
            role = payload.get("role")
            content = payload.get("content")

            if role == "user":
                turn_id = row_id

            if role in ("user", "assistant") and isinstance(content, str):
                messages.append(ConversationMessage(role=role, content=content, turn_id=turn_id))

        return ChatConversation(id=session_id, messages=messages)

    def delete_conversation(self, session_id: str) -> bool:
        cursor = self.conn.execute(
            "DELETE FROM messages WHERE session_id = ?",
            (session_id,),
        )
        self.conn.commit()
        return cursor.rowcount > 0