"""The report builder. A report is a small validated description, never SQL, and it always runs with the reader's own access."""
import datetime
from decimal import Decimal

from django.db import models
from django.db.models import Avg, Count, Max, Min, Q, Sum
from django.db.models.functions import TruncMonth, TruncYear

from .access import Access
from .errors import Problem
from .fields import EncryptedField
from .resources import BY_MODEL, REGISTRY, low

FUNCTIONS = {"count": Count, "sum": Sum, "avg": Avg, "min": Min, "max": Max}
OPS = {"eq": "", "ne": "", "gt": "__gt", "gte": "__gte", "lt": "__lt", "lte": "__lte", "in": "__in", "contains": "__icontains", "blank": "", "this_month": "", "last_month": "", "last_days": "", "next_days": ""}
LIMIT = 50000


def reportable(r):
    return not getattr(r.model, "RESTRICTED", False) and r.key not in ("users", "connectors", "ai-keys", "settings", "case-notices")


def field_at(r, path, access):
    """Resolves “employee.site” to an ORM path, refusing anything this person may not see."""
    parts = path.split(".")
    if len(parts) > 3:
        raise Problem(f"{path} is too deep.")
    orm, label = [], []
    f = None
    for i, part in enumerate(parts):
        trunc = part in ("month", "year") and i and isinstance(f, models.DateField)
        if trunc:
            return "__".join(orm), f, " ".join(label) + f" {part}", part
        f = r.fields.get(part)
        if f is None or isinstance(f, EncryptedField) or f.many_to_many:
            raise Problem(f"There is no field “{path}” that can be used in a report.")
        cls = r.sensitive.get(part)
        if cls and not access.sees(cls):
            raise Problem(f"You do not have permission to report on {part.replace('_', ' ')}.", code=403)
        orm.append(part)
        label.append(r.field_meta(part)["label"])
        if i < len(parts) - 1 and parts[i + 1] not in ("month", "year"):
            r = BY_MODEL.get(f.related_model) if f.is_relation else None
            if r is None or not reportable(r):
                raise Problem(f"“{part}” cannot be opened in a report.")
    return "__".join(orm), f, " ".join(label), None


def condition(r, access, c):
    op = c.get("op", "eq")
    if op not in OPS:
        raise Problem(f"“{op}” is not a known comparison.")
    path, f, _, trunc = field_at(r, c.get("field", ""), access)
    v = c.get("value")
    today = datetime.date.today()
    if op == "blank":
        q = Q(**{f"{path}__isnull": True})
        return q | Q(**{path: ""}) if isinstance(f, (models.CharField, models.TextField)) else q
    if op in ("this_month", "last_month"):
        first = today.replace(day=1)
        if op == "last_month":
            first = (first - datetime.timedelta(days=1)).replace(day=1)
        nxt = (first + datetime.timedelta(days=32)).replace(day=1)
        return Q(**{f"{path}__gte": first, f"{path}__lt": nxt})
    if op in ("last_days", "next_days"):
        try:
            n = datetime.timedelta(days=int(v))
        except (TypeError, ValueError, OverflowError):
            raise Problem("Enter a number of days.")
        return Q(**{f"{path}__range": (today - n, today) if op == "last_days" else (today, today + n)})
    if f.is_relation and op in ("eq", "ne", "in", "contains") and not all(str(x).isdigit() for x in (v if isinstance(v, list) else [v])):
        target = f.related_model
        names = [n for n in ("code", "name", "title") if n in {x.name for x in target._meta.fields}] or ["pk"]
        q = Q(pk__in=[])
        for x in v if isinstance(v, list) else [v]:
            for n in names:
                q |= Q(**{f"{path}__{n}__icontains" if op == "contains" else f"{path}__{n}__iexact": x})
        return ~q if op == "ne" else q
    if op == "in":
        v = v if isinstance(v, list) else [x.strip() for x in str(v).split(",")]
    if isinstance(f, models.BooleanField):
        v = str(v).lower() in ("1", "true", "yes")
    try:
        for x in v if isinstance(v, list) else [v]:
            f.to_python(x) if not f.is_relation and not op == "contains" else None
    except Exception:
        raise Problem(f"“{v}” is not a valid value for {c['field']}.")
    q = Q(**{path + OPS[op]: v})
    return ~q if op == "ne" else q


def validate(d, user):
    """Checks a definition without running it. Used by the builder and for anything the assistant drafts."""
    access = Access.of(user)
    r = REGISTRY.get(d.get("resource", ""))
    if not r or not reportable(r):
        raise Problem("Choose what the report is about.", "resource")
    if not access.can(r) or not access.beyond_own(r, "view"):
        raise Problem(f"You do not have permission to report on {low(r.label_plural)}.", code=403)
    for c in [*d.get("columns", []), *d.get("group_by", [])]:
        field_at(r, c, access)
    for c in d.get("filters", []):
        condition(r, access, c)
    for a in d.get("aggregates", []):
        if a.get("fn") not in FUNCTIONS:
            raise Problem(f"“{a.get('fn')}” is not a known total.")
        if a["fn"] != "count":
            _, f, label, _ = field_at(r, a.get("field", ""), access)
            if not isinstance(f, (models.DecimalField, models.IntegerField, models.FloatField)) and a["fn"] in ("sum", "avg"):
                raise Problem(f"{label} is not a number, so it cannot be added up.")
    if not d.get("columns") and not d.get("group_by"):
        raise Problem("Choose at least one column.", "columns")
    return r, access


def clean(v):
    if isinstance(v, Decimal):
        return v.quantize(Decimal("0.01")) if v != v.to_integral_value() else v.quantize(Decimal(1))
    if isinstance(v, float):
        return round(v, 2)
    return v


def run(d, user, limit=LIMIT):
    r, access = validate(d, user)
    qs = access.filter(r)
    for c in d.get("filters", []):
        qs = qs.filter(condition(r, access, c))
    qs = r.model.objects.filter(pk__in=qs.order_by().values("pk"))
    if d.get("group_by"):
        names, heads, trunc = [], [], {}
        for i, g in enumerate(d["group_by"]):
            path, f, label, t = field_at(r, g, access)
            key = f"g{i}"
            trunc[key] = (TruncMonth if t == "month" else TruncYear)(path) if t else models.F(display_path(path, f))
            names.append((key, f, t))
            heads.append(label)
        aggs = {}
        for i, a in enumerate(d.get("aggregates") or [{"fn": "count"}]):
            if a["fn"] == "count":
                aggs[f"a{i}"] = Count("pk")
                heads.append("Count")
            else:
                path, _, label, _ = field_at(r, a["field"], access)
                aggs[f"a{i}"] = FUNCTIONS[a["fn"]](path)
                heads.append(f"{ {'sum': 'Total', 'avg': 'Average', 'min': 'Lowest', 'max': 'Highest'}[a['fn']]} {label.lower()}")
        rows = qs.annotate(**trunc).order_by().values(*trunc).annotate(**aggs).order_by(*trunc)[:limit]
        out = [[*[shown(x[k], f, t) for k, f, t in names], *[clean(x[k]) for k in aggs]] for x in rows]
        return heads, out
    paths, heads, kinds = [], [], []
    for c in d["columns"]:
        path, f, label, t = field_at(r, c, access)
        paths.append(display_path(path, f))
        heads.append(label)
        kinds.append((f, t))
    order = d.get("sort") or ""
    if order:
        qs = qs.order_by(("-" if order.startswith("-") else "") + field_at(r, order.lstrip("-"), access)[0])
    else:
        qs = qs.order_by(*(r.ordering or ("-pk",)))
    return heads, [[shown(v, f, t) for v, (f, t) in zip(row, kinds)] for row in qs.values_list(*paths)[:limit]]


def display_path(path, f):
    """A linked record shows its name rather than its number."""
    if not f.is_relation:
        return path
    names = {x.name for x in f.related_model._meta.fields}
    for n in ("search", "name", "title", "full_name", "code"):
        if n in names and not (n == "search" and f.related_model._meta.label != "people.Employee"):
            return f"{path}__{'code' if n == 'search' else n}"
    return path


def shown(v, f, t=None):
    if v is None:
        return ""
    if t:
        return f"{v:%b %Y}" if t == "month" else str(v.year)
    if getattr(f, "choices", None):
        return dict(f.choices).get(v, v)
    if isinstance(v, bool):
        return "Yes" if v else "No"
    return clean(v)


OP_WORDS = {"eq": "is", "ne": "is not", "gt": "is more than", "gte": "is at least", "lt": "is less than", "lte": "is at most", "in": "is one of", "contains": "contains", "blank": "is empty",
            "this_month": "is in this month", "last_month": "is in last month", "last_days": "is in the last days:", "next_days": "is in the next days:"}


def describe(d, user):
    """The filters in words, shown above every report so a reader can check what it covers."""
    access, r, out = Access.of(user), REGISTRY.get(d.get("resource", "")), []

    def word(f, v):
        if isinstance(f, models.BooleanField):
            return "yes" if str(v).lower() in ("1", "true", "yes") else "no"
        if f.is_relation and str(v).isdigit():
            target = BY_MODEL.get(f.related_model)
            found = access.filter(target).filter(pk=v).first() if target else None   # only names this person may see
            return str(found) if found else f"record {v}"
        return str(dict(f.flatchoices).get(v, v)) if getattr(f, "choices", None) else str(v)

    for c in d.get("filters", []):
        _, f, label, _ = field_at(r, c["field"], access)
        op, v = c.get("op", "eq"), c.get("value")
        if op == "in" and not isinstance(v, list):
            v = [x.strip() for x in str(v).split(",")]
        shown = "" if op in ("blank", "this_month", "last_month") or v is None else ", ".join(word(f, x) for x in v) if isinstance(v, list) else word(f, v)
        out.append(f"{label} {OP_WORDS.get(op, '')} {shown}".strip())
    return out


def definition(rep):
    return {"resource": rep.resource, "columns": rep.columns, "filters": rep.filters, "group_by": rep.group_by, "aggregates": rep.aggregates, "sort": rep.sort}


def catalogue(user):
    """What this person can build reports on, with the fields they may use."""
    access = Access.of(user)
    out = []
    for r in REGISTRY.values():
        if not reportable(r) or not access.can(r) or not access.beyond_own(r, "view"):
            continue
        blocked = {n for n, c in r.sensitive.items() if not access.sees(c)}
        fields = []
        for n in r.field_names:
            f = r.fields[n]
            if n in blocked or isinstance(f, (EncryptedField, models.JSONField)) or f.many_to_many:
                continue
            meta = r.field_meta(n)
            fields.append({"name": n, "label": meta["label"], "type": meta["type"], "options": meta.get("options")})
            t = BY_MODEL.get(f.related_model) if f.is_relation else None
            if n == "employee" and t:
                fields += [{"name": f"{n}.{x}", "label": f"Employee {t.field_meta(x)['label'].lower()}", "type": t.field_meta(x)["type"], "options": t.field_meta(x).get("options")} for x in ("company", "site", "department", "designation", "grade", "category", "status", "gender")]
        out.append({"key": r.key, "label": r.label_plural, "module": r.module, "fields": fields})
    return out


def send_due(today=None):
    """Runs daily. Each copy is made with the recipient's own permissions and stays inside the system."""
    from django.core.files.base import ContentFile
    from django.utils import timezone

    from . import exports
    from .dates import add_months
    from .models import Document, ReportSchedule
    from .notify import notify

    today = today or timezone.localdate()
    n = 0
    for s in ReportSchedule.objects.filter(active=True, next_run__lte=today).select_related("report", "recipient"):
        step = {"daily": lambda d: d + datetime.timedelta(days=1), "weekly": lambda d: d + datetime.timedelta(days=7), "monthly": lambda d: add_months(d, 1), "quarterly": lambda d: add_months(d, 3), "yearly": lambda d: add_months(d, 12)}[s.frequency]
        while s.next_run <= today:
            s.next_run = step(s.next_run)
        try:
            if not s.recipient.is_active:
                raise Problem("The recipient's account is off.")
            heads, rows = run(definition(s.report), s.recipient)
            data, kind, ext = exports.make(s.format, s.report.name, heads, rows, "; ".join(describe(definition(s.report), s.recipient)))
            doc = Document(name=f"{s.report.name} {today:%d %b %Y}.{ext}", content_type=kind.split(";")[0], size=len(data), sha256="", created_by=s.recipient)
            doc.file.save(f"report.{ext}", ContentFile(data))
            notify([s.recipient], f"Your report is ready: {s.report.name}", f"{len(rows)} rows.", f"/files/{doc.pk}", "report")
            n += 1
        except Problem as e:
            notify([s.created_by] if s.created_by else [], f"A scheduled report failed: {s.report.name}", e.message, f"/r/report-schedules/{s.pk}", "report")
        s.last_run = timezone.now()
        s.save()
    return n


