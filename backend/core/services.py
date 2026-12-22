"""Create, change and delete through a resource, with every access check in one place."""
import datetime
import re

from django.db import models
from django.db.models import Q
from django.http import Http404
from django.utils import timezone

from . import workflow
from .access import Access
from .db import atomic
from .errors import Problem
from .fields import EncryptedField
from .models import Document
from .resources import BY_MODEL, REGISTRY, low
from .serializers import serializer_for

LOOKUPS = {"gte", "lte", "gt", "lt", "in", "isnull", "icontains", "ne"}


def resource(key):
    try:
        return REGISTRY[key]
    except KeyError:
        raise Http404


def get(r, pk, user, action="view"):
    obj = Access.of(user).filter(r, action).filter(pk=pk).first()
    if obj is None:
        raise Http404
    return obj


def search_q(r, text):
    q = Q()
    for word in text.split()[:6]:
        part = Q()
        for f in r.search:
            part |= Q(**{f"{f}__icontains": word})
        q &= part
    return q


def apply_filters(r, qs, params, access):
    """Filters come from the address bar, so unknown and hidden fields are refused instead of ignored."""
    blocked = {n for n, c in r.sensitive.items() if not access.sees(c)}
    for key, value in params.items():
        name, _, op = key.partition("__")
        path = key
        if name not in r.fields:
            raise Problem(f"Cannot filter by {name}.")
        if name in blocked or isinstance(r.fields[name], EncryptedField):
            raise Problem(f"You cannot filter by {name.replace('_', ' ')}.", code=403)
        if op and op not in LOOKUPS:
            rel = getattr(r.fields[name], "related_model", None)
            target = BY_MODEL.get(rel)
            sub, _, tail = op.partition("__")
            if not target or sub not in target.fields or (tail and tail not in LOOKUPS) or sub in target.sensitive or isinstance(target.fields[sub], EncryptedField):
                raise Problem(f"Cannot filter by {key}.")
            op = tail
        if op == "in":
            value = [v for v in str(value).split(",") if v]
        elif op == "isnull":
            value = str(value).lower() in ("1", "true")
        elif str(value).lower() in ("true", "false") and isinstance(r.fields[name], models.BooleanField):
            value = str(value).lower() == "true"
        try:
            qs = qs.exclude(**{path[:-4]: value}) if op == "ne" else qs.filter(**{path: value})
        except (ValueError, TypeError):
            raise Problem(f"{value} is not a valid value for {name.replace('_', ' ')}.")
        except Exception as e:
            if type(e).__name__ in ("ValidationError", "FieldError"):
                raise Problem(f"{value} is not a valid value for {name.replace('_', ' ')}.")
            raise
    return qs


def sort(r, qs, order, access):
    if order:
        name = order.lstrip("-")
        if name in r.fields and not r.fields[name].many_to_many and access.sees(r.sensitive.get(name)) and not isinstance(r.fields[name], EncryptedField):
            return qs.order_by(order, "-pk")
    return qs.order_by(*r.ordering) if r.ordering else qs


def check_links(r, values, access, obj, action):
    """A linked record must be one this person could reach, or changing an ID in a form would leak or misfile data."""
    old = obj
    for name, value in values.items():
        f = r.fields.get(name)
        if f is None or not f.is_relation or value is None:
            continue
        for item in value if isinstance(value, (list, tuple)) else [value]:
            if old is not None and getattr(old, f.attname if not f.many_to_many else "pk", None) == item.pk and not f.many_to_many:
                continue
            if isinstance(item, Document):
                if item.created_by_id != access.user.pk or (item.owner_resource and (item.owner_resource, item.owner_id) != (r.key, getattr(old, "pk", None))):
                    raise Problem("Upload the file again. It belongs to another record.", name)
                continue
            target = BY_MODEL.get(type(item))
            if target is None or target.lookup or item == old:
                continue
            if name == r.emp_path:
                continue  # checked against the scope of this action below
            if name in r.colleague_fields and access.user.employee_id and item.status in ("active", "on_notice"):
                continue  # everyone can already see colleagues in the directory
            if not access.filter(target, "view").filter(pk=item.pk).exists():
                raise Problem(f"Choose a {low(target.label)} from the list.", name)


def check_place(r, obj, access, action):
    """After the change, the record must still be inside this person's scope."""
    if not access.filter(r, action, r.model.objects.all()).filter(pk=obj.pk).exists():
        raise Problem("You can only do this for people and places assigned to you.", code=403)


def editable_now(r, obj):
    if r.workflow and r.immutable_after_submit and obj.status not in ("draft", "returned"):
        raise Problem("This request has been sent for approval, so it can no longer be edited. Withdraw it first.", code=409)


def save(r, user, data, obj=None, submit=True, action=None):
    access = Access.of(user)
    created = obj is None
    action = action or ("create" if created else "update")
    if not access.can(r, action) or not (r.creatable if created else r.editable):
        raise Problem("You do not have permission to do this.", code=403)
    data = {k: v for k, v in dict(data).items() if not (isinstance(v, str) and "•" in v and isinstance(r.fields.get(k), EncryptedField))}
    if created:
        for k, v in r.defaults(user).items():
            data.setdefault(k, v)
        if r.emp_path and r.emp_path in r.fields and (not data.get(r.emp_path) or not access.beyond_own(r, action)):
            if access.employee_id and (access.employee_id in access.own_ids):
                data[r.emp_path] = access.employee_id
    else:
        editable_now(r, obj)
    ser = serializer_for(r.key)(obj, data=data, partial=not created)
    ser.is_valid(raise_exception=True)
    values = dict(ser.validated_data)
    emp = values.get(r.emp_path) if r.emp_path else None
    if emp is None and r.emp_path and "__" in r.emp_path:  # a part of another record, such as a proof of a declaration
        first, *rest = r.emp_path.split("__")
        emp = values.get(first)
        for step in rest:
            emp = getattr(emp, step, None)
    emp_id = emp.pk if emp is not None else (r.employee_of(obj) if obj is not None and r.emp_path is not None else None)
    own = not access.beyond_own(r, action) or (emp_id is not None and emp_id in access.own_ids)
    if own:
        for n in r.staff_fields:
            values.pop(n, None)
    for n, cls in r.sensitive.items():
        if n in values and not access.sees(cls, emp_id):
            raise Problem(f"You cannot change {n.replace('_', ' ')}.", n, 403)
    check_links(r, values, access, obj, action)
    many = {n: values.pop(n) for n in list(values) if n in r.m2m}
    with atomic():
        if created:
            obj = r.model(**values)
            obj.created_by = user
        else:
            obj = r.model.objects.select_for_update(of=("self",)).get(pk=obj.pk)
            editable_now(r, obj)
            for k, v in values.items():
                setattr(obj, k, v)
        r.clean(obj, user, created)
        obj.save()
        for k, v in many.items():
            getattr(obj, k).set(v)
        check_place(r, obj, access, action)
        attach_files(r, obj, user)
        r.saved(obj, user, created)
        if created and r.workflow and r.auto_submit and submit:
            workflow.submit(r.workflow, obj, user)
        elif created:
            from .automation import emit

            emit(f"{r.key}.created", obj)
    obj.refresh_from_db()
    return obj


def attach_files(r, obj, user):
    for n in r.fks:
        doc = getattr(obj, n)
        if isinstance(doc, Document) and not doc.owner_resource:
            Document.objects.filter(pk=doc.pk, created_by=user).update(owner_resource=r.key, owner_id=obj.pk, employee_id=r.employee_of(obj))


def delete(r, user, obj):
    if not r.deletable:
        raise Problem("These records are kept for history and cannot be deleted.", code=409)
    if r.workflow and obj.status not in ("draft", "returned", "withdrawn"):
        raise Problem("A request that has been sent cannot be deleted. Withdraw it instead.", code=409)
    with atomic():
        obj.delete()


def run_action(r, name, user, obj, data):
    access = Access.of(user)
    a = next((x for x in r.all_actions if x.name == name and x.collection == (obj is None)), None)
    if a is None:
        raise Http404
    if not access.can(r, a.perm):
        raise Problem("You do not have permission to do this.", code=403)
    if obj is not None and a.when and not a.when(obj):
        raise Problem(f"“{a.label}” is not possible at this stage.", code=409)
    values = {f.name: f.clean(data.get(f.name)) for f in a.fields}
    with atomic():
        if obj is not None:
            obj = r.model.objects.select_for_update(of=("self",)).get(pk=obj.pk)
            if a.when and not a.when(obj):
                raise Problem("Someone has just changed this record. Reload it and try again.", code=409)
        for f in a.fields:
            if f.target and values[f.name]:
                t = REGISTRY[f.target]
                qs = t.queryset() if t.lookup else access.filter(t)
                values[f.name] = qs.filter(pk=values[f.name]).first()
                if values[f.name] is None:
                    raise Problem("Choose one from the list.", f.name)
            elif f.type == "file" and values[f.name]:
                doc = Document.objects.filter(pk=values[f.name], created_by=user, owner_resource="").first()
                if not doc:
                    raise Problem("Upload the file again.", f.name)
                values[f.name] = doc
        result = a.run(obj, user, values)
    return result if isinstance(result, dict) else {"detail": result or "Done."}


# ---------------------------------------------------------------- files

ALLOWED = {
    "pdf": (b"%PDF",), "png": (b"\x89PNG",), "jpg": (b"\xff\xd8\xff",), "jpeg": (b"\xff\xd8\xff",), "webp": (b"RIFF",),
    "docx": (b"PK\x03\x04",), "xlsx": (b"PK\x03\x04",), "csv": (), "txt": (),
}
TYPES = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "csv": "text/csv", "txt": "text/plain",
         "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def store_file(upload, user, name=None, allowed=None, **extra):
    import hashlib

    from django.conf import settings

    ext = upload.name.rsplit(".", 1)[-1].lower() if "." in upload.name else ""
    kinds = allowed or ALLOWED.keys()
    if ext not in ALLOWED or ext not in kinds:
        raise Problem(f"This kind of file is not accepted. Use {', '.join(sorted(kinds))}.", "file")
    if upload.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise Problem(f"The file is larger than {settings.MAX_UPLOAD_MB} MB. Use a smaller scan.", "file")
    head = upload.read(16)
    upload.seek(0)
    if ALLOWED[ext] and not head.startswith(ALLOWED[ext]) or not ALLOWED[ext] and b"\x00" in head:
        raise Problem("The contents do not match the file type. Save the file again and retry.", "file")
    digest = hashlib.sha256()
    for chunk in upload.chunks():
        digest.update(chunk)
    upload.seek(0)
    safe = re.sub(r"[^\w. ()-]", "_", name or upload.name)[-180:]
    return Document.objects.create(name=safe, file=upload, content_type=TYPES[ext], size=upload.size, sha256=digest.hexdigest(), created_by=user if getattr(user, "pk", None) else None, **extra)


def can_open(doc, user):
    """A file follows the rules of the record it is attached to."""
    access = Access.of(user)
    if not doc.owner_resource:
        return doc.created_by_id == user.pk
    r = REGISTRY.get(doc.owner_resource)
    if r is None:
        return False
    if doc.owner_resource == "employees":  # profile photographs
        return bool(access.employee_id) and not access.has_role("candidate")
    return access.filter(r, "view").filter(pk=doc.owner_id).exists()


def today():
    return timezone.localdate(timezone=timezone.get_fixed_timezone(datetime.timedelta(hours=5, minutes=30)))
