"""Who is making the current change. Read by the audit log."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class Actor:
    user_id: int | None = None
    ip: str = ""
    agent: str = ""
    source: str = "system"


actor: ContextVar[Actor] = ContextVar("actor", default=Actor())  # noqa: B039  (frozen)
muted: ContextVar[bool] = ContextVar("muted", default=False)


@contextmanager
def acting(user=None, source="system", ip="", agent=""):
    token = actor.set(Actor(getattr(user, "pk", None), ip, agent, source))
    try:
        yield
    finally:
        actor.reset(token)


@contextmanager
def audit_muted():
    """For bulk loads: one summary entry instead of one per new row. Changes to existing records are still recorded one by one."""
    token = muted.set(True)
    try:
        yield
    finally:
        muted.reset(token)
