from dataclasses import dataclass


@dataclass
class EditProposal:
    """A change to a note that the assistant proposed and the user has to approve."""

    id: int
    session_id: str
    turn_id: int
    operation: str  # "create" | "append" | "replace"
    path: str  # vault-relative, forward slashes
    diff: str  # unified diff, shown to the user
    status: str = "pending"  # "pending" | "applied" | "rejected" | "failed"
    error: str | None = None
    created_at: float = 0.0
