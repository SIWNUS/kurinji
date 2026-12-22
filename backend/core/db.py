"""Practice mode routing. Every query goes to the database named by a context variable."""
from contextlib import contextmanager
from contextvars import ContextVar

from django.db import transaction

_db: ContextVar[str] = ContextVar("db", default="default")


def current_db() -> str:
    return _db.get()


def in_practice() -> bool:
    return _db.get() == "practice"


@contextmanager
def use_db(alias: str):
    token = _db.set(alias)
    try:
        yield
    finally:
        _db.reset(token)


def atomic():
    """transaction.atomic on whichever database this request is using."""
    return transaction.atomic(using=current_db())


def on_commit(fn):
    transaction.on_commit(fn, using=current_db())


class PracticeRouter:
    def db_for_read(self, model, **hints):
        return _db.get()

    def db_for_write(self, model, **hints):
        return _db.get()

    def allow_relation(self, a, b, **hints):
        return a._state.db == b._state.db or None in (a._state.db, b._state.db)

    def allow_migrate(self, db, app_label, **hints):
        return True
