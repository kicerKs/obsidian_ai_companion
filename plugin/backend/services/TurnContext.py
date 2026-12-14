"""Tells tools which chat turn they are running in (tools have no other way to know)."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator


@dataclass(frozen=True)
class TurnContext:
    session_id: str
    turn_id: int  # id of the user's message that started the turn


_current: ContextVar[TurnContext | None] = ContextVar("current_turn", default=None)


@contextmanager
def turn_scope(session_id: str, turn_id: int) -> Iterator[TurnContext]:
    ctx = TurnContext(session_id=session_id, turn_id=turn_id)
    token = _current.set(ctx)
    try:
        yield ctx
    finally:
        _current.reset(token)


def current_turn() -> TurnContext | None:
    return _current.get()
