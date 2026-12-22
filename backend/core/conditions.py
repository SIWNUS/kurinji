"""One condition language for workflows, automation, eligibility rules and reports.

A condition is {"field": "days", "op": "gt", "value": 3}. Fields may follow links: "employee.grade.code".
"""
import datetime
from decimal import Decimal, InvalidOperation

from .fields import EncryptedField

BLOCKED = {"password", "mfa_secret", "secret", "token_hash", "data", "consent_text", "oidc_subject"}
OPS = {"eq": "is", "ne": "is not", "gt": "is more than", "gte": "is at least", "lt": "is less than", "lte": "is at most",
       "in": "is one of", "contains": "contains", "blank": "is empty", "filled": "is filled in"}


def safe_get(obj, path):
    """Follow a dotted path through fields and links. Private and encrypted values are never returned."""
    for part in path.split("."):
        if obj is None:
            return None
        if part.startswith("_") or part in BLOCKED:
            return None
        if isinstance(obj, dict):
            obj = obj.get(part)
            continue
        meta = getattr(obj, "_meta", None)
        if meta:
            field = next((f for f in meta.get_fields() if f.name == part), None)
            if isinstance(field, EncryptedField):
                return None
            if field is None and part not in {"name", "pk", "score", "progress", "average", "title"}:
                display = part.startswith("get_") and part.endswith("_display")
                if not display:
                    return None
        obj = getattr(obj, part, None)
        if callable(obj) and part.startswith("get_"):
            obj = obj()
    return obj


def _norm(v):
    if hasattr(v, "_meta"):
        return v.pk
    if isinstance(v, (datetime.date, datetime.datetime)):
        return v.isoformat()
    return v


def compare(actual, op, value):
    if op == "blank":
        return actual in (None, "", [], {})
    if op == "filled":
        return actual not in (None, "", [], {})
    if hasattr(actual, "_meta") and isinstance(value, str) and not value.isdigit():
        actual = getattr(actual, "code", None) or str(actual)
    a = _norm(actual)
    if op == "in":
        return str(a) in [str(x) for x in (value if isinstance(value, list) else str(value).split(","))]
    if op == "contains":
        return str(value).lower() in str(a or "").lower()
    if isinstance(a, bool):
        a, value = str(a).lower(), str(value).lower()
    try:
        x, y = Decimal(str(a)), Decimal(str(value))
    except (InvalidOperation, ValueError):
        x, y = str(a if a is not None else ""), str(value if value is not None else "")
    return {"eq": x == y, "ne": x != y, "gt": x > y, "gte": x >= y, "lt": x < y, "lte": x <= y}[op]


def match(obj, conditions, extra=None):
    """`extra` holds facts about the event itself, such as the overtime hours reached this month."""
    extra = extra or {}
    return all(compare(extra[c["field"]] if c["field"] in extra else safe_get(obj, c["field"]), c.get("op", "eq"), c.get("value")) for c in conditions or [])


def subject_of(obj):
    """The employee a record is about."""
    from people.models import Employee

    if isinstance(obj, Employee):
        return obj
    for name in ("employee", "worker", "subject", "requested_by"):
        e = getattr(obj, name, None)
        if isinstance(e, Employee):
            return e
    for name in ("checklist", "loan", "enrolment", "payslip"):
        inner = getattr(obj, name, None)
        if inner is not None:
            return subject_of(inner)
    return None


def fill(text, obj, extra=None):
    """Replace {{ field }} placeholders."""
    import re

    ctx = extra or {}

    def sub(m):
        key = m.group(1)
        if key in ctx:
            v = ctx[key]
        elif key == "employee_name":
            s = subject_of(obj)
            v = s.name if s else ""
        else:
            v = safe_get(obj, key)
        if isinstance(v, datetime.datetime):
            return f"{v:%d %b %Y %H:%M}"
        if isinstance(v, datetime.date):
            return f"{v:%d %b %Y}"
        return "" if v is None else str(v)

    return re.sub(r"\{\{\s*([\w.]+)\s*\}\}", sub, text or "")
