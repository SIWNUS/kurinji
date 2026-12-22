from decimal import Decimal
from functools import lru_cache

from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings
from django.db import models


def choices(*values):
    return [(v, v.replace("_", " ").capitalize().replace("Hr ", "HR ").replace(" hr", " HR")) for v in values]


@lru_cache
def _fernet():
    return MultiFernet([Fernet(k.encode()) for k in settings.FIELD_ENCRYPTION_KEYS])


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


class EncryptedField(models.TextField):
    """Text encrypted at rest. The API layer always masks it, so it is never sent back in full."""

    def from_db_value(self, value, expression, connection):
        return decrypt(value) if value else value

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        return encrypt(value) if value else value


def mask(value, keep=4):
    value = str(value or "")
    return "•" * max(len(value) - keep, 4) + value[-keep:] if value else ""


class Money(models.DecimalField):
    def __init__(self, *args, **kw):
        kw.setdefault("max_digits", 14)
        kw.setdefault("decimal_places", 2)
        if not kw.get("null"):
            kw.setdefault("default", Decimal("0"))
        super().__init__(*args, **kw)


class Qty(models.DecimalField):
    """Days and hours."""

    def __init__(self, *args, **kw):
        kw.setdefault("max_digits", 8)
        kw.setdefault("decimal_places", 2)
        if not kw.get("null"):
            kw.setdefault("default", Decimal("0"))
        super().__init__(*args, **kw)
