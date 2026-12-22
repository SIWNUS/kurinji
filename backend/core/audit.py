"""Before and after values for every change, written by model signals so that no code path can skip it."""
import datetime
import hashlib
from decimal import Decimal

from django.db.models.fields.files import FieldFile
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_save

from .context import actor, muted
from .fields import EncryptedField, mask

SECRET = {"secret", "mfa_secret", "data"}
SKIP = {"id", "created_at", "updated_at", "password", "last_login", "search", "preferences"}


def plain(value):
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time, Decimal)):
        return str(value)
    if isinstance(value, FieldFile):
        return value.name
    if isinstance(value, (str, int, float, bool, list, dict)) or value is None:
        return value[:2000] if isinstance(value, str) else value
    return str(value)


def snapshot(obj):
    out = {}
    for f in obj._meta.concrete_fields:
        if f.name in SKIP:
            continue
        v = getattr(obj, f.attname)
        if isinstance(f, EncryptedField):
            # Keys and tokens show only that they changed. Bank and tax numbers show the last four digits.
            out[f.name] = "" if not v else f"hidden {hashlib.sha256(v.encode()).hexdigest()[:8]}" if f.name in SECRET else mask(v)
        else:
            out[f.name] = plain(v)
    return out


def record(obj, action, changes=None, label=None):
    from .models import AuditLog

    a = actor.get()
    AuditLog.objects.create(
        user_id=a.user_id, ip=a.ip, agent=a.agent[:200], source=a.source, action=action, model=obj._meta.label,
        object_id=str(obj.pk or ""), label=(label if label is not None else str(obj))[:200], changes=changes or {},
        restricted=getattr(obj, "RESTRICTED", False) or getattr(obj, "restricted", False) is True)


def note(action, label, changes=None, model="system", object_id="", restricted=False):
    """An audit entry that is not about one saved row, for example an export or a sign-in."""
    from .models import AuditLog

    a = actor.get()
    AuditLog.objects.create(user_id=a.user_id, ip=a.ip, agent=a.agent[:200], source=a.source, action=action, model=model,
                            object_id=str(object_id), label=label[:200], changes=changes or {}, restricted=restricted)


def tracked(sender):
    return getattr(sender, "AUDIT", False)


def before(sender, instance, raw=False, **kw):
    if tracked(sender) and not raw and instance.pk and not instance._state.adding:
        old = sender._base_manager.filter(pk=instance.pk).first()
        instance._before = snapshot(old) if old else None


def after(sender, instance, created, raw=False, **kw):
    if not tracked(sender) or raw:
        return
    if created and muted.get():
        return
    now = snapshot(instance)
    if created:
        record(instance, "create", {k: [None, v] for k, v in now.items() if v not in (None, "", [], {})})
        return
    old = getattr(instance, "_before", None) or {}
    diff = {k: [old.get(k), v] for k, v in now.items() if old.get(k) != v}
    if diff:
        record(instance, "update", diff)


def deleted(sender, instance, **kw):
    if tracked(sender):
        record(instance, "delete", {k: [v, None] for k, v in snapshot(instance).items() if v not in (None, "", [], {})})


def m2m(sender, instance, action, pk_set, model, **kw):
    if action in ("post_add", "post_remove") and pk_set and tracked(type(instance)) and not muted.get():
        ids = sorted(pk_set)
        record(instance, "update", {str(model._meta.verbose_name_plural): [None, ids] if action == "post_add" else [ids, None]})


def connect():
    pre_save.connect(before, dispatch_uid="audit_before")
    post_save.connect(after, dispatch_uid="audit_after")
    post_delete.connect(deleted, dispatch_uid="audit_delete")
    m2m_changed.connect(m2m, dispatch_uid="audit_m2m")
