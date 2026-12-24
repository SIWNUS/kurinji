"""The resource registry.

A resource describes one kind of record once: its fields, who may do what, how records are scoped, its
workflow and its actions. The API, lists, forms, exports, imports, reports, search, permission matrix and
API reference are all built from that description, so they cannot disagree about access.
"""
import datetime
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from django.db import models
from django.db.models import Q

from .access import Access
from .errors import Problem
from .fields import EncryptedField, mask
from .resources_roles import registered

REGISTRY: dict[str, "Resource"] = {}
BY_MODEL: dict[type, "Resource"] = {}

MODULES = [
    ("planning", "Manpower planning"), ("recruitment", "Recruitment"), ("offers", "Offers and pre-onboarding"), ("onboarding", "Onboarding"),
    ("probation", "Probation"), ("contracts", "Contracts"), ("masters", "Organisation masters"), ("employees", "Employee records"),
    ("movements", "Employee movements"), ("attendance", "Attendance"), ("shifts", "Shifts and overtime"), ("leave", "Leave and holidays"),
    ("contractors", "Contract workforce"), ("compensation", "Salary structures"), ("payroll", "Payroll"), ("loans", "Loans and advances"),
    ("claims", "Claims"), ("statutory", "Statutory and tax"), ("benefits", "Benefits"), ("performance", "Performance"),
    ("learning", "Learning"), ("skills", "Skills"), ("careers", "Careers and succession"), ("rewards", "Rewards"),
    ("engagement", "Engagement"), ("relations", "Helpdesk and cases"), ("exit", "Exit"), ("settlement", "Final settlement"),
    ("documents", "Policies and documents"), ("selfservice", "Self-service"), ("platform", "Platform"), ("analytics", "Analytics"), ("ai", "AI"),
]


SHORT_FORMS = re.compile(r"\b(hr|pf|esi|pan|uan|tan|kpi|kra|ai|ctc|lop|sla|url|lwf|tds|id|ifsc|80c|80d|mfa|eps|edli|gst|ot)\b", re.I)


def words(name):
    """A field name as a label. Short forms such as PF and TDS are written in capitals."""
    return SHORT_FORMS.sub(lambda m: m[0].upper(), name.replace("_", " ").capitalize())


def low(label):
    """A label inside a sentence. HR and other short forms stay in capitals."""
    return label[:1].lower() + label[1:] if label[1:2].islower() else label


@dataclass
class F:
    """An input asked for by an action."""

    name: str
    type: str = "text"
    label: str = ""
    required: bool = False
    options: list = field(default_factory=list)
    target: str = ""
    help: str = ""

    def meta(self):
        return {"name": self.name, "type": self.type, "label": self.label or words(self.name), "required": self.required,
                "options": [o if isinstance(o, (list, tuple)) else [o, words(str(o))] for o in self.options], "target": self.target, "help": self.help}

    def clean(self, value):
        if value in (None, "", []):
            if self.required:
                raise Problem(f"{self.meta()['label']} is required.", self.name)
            return "" if self.type in ("text", "longtext", "choice", "secret") else None
        try:
            if self.type == "date":
                return datetime.date.fromisoformat(str(value)[:10])
            if self.type in ("number", "money"):
                n = Decimal(str(value))
                if not n.is_finite():
                    raise ValueError
                return n
            if self.type == "int":
                return int(value)
            if self.type == "bool":
                return str(value).lower() in ("1", "true", "yes", "on")
        except (ValueError, ArithmeticError):
            raise Problem(f"{self.meta()['label']} is not valid.", self.name)
        if self.type == "choice" and str(value) not in [str(o[0] if isinstance(o, (list, tuple)) else o) for o in self.options]:
            raise Problem(f"{self.meta()['label']} is not one of the choices.", self.name)
        return value


@dataclass
class Action:
    name: str
    label: str
    run: Any
    perm: str = "update"
    fields: list = field(default_factory=list)
    when: Any = None
    collection: bool = False
    danger: bool = False
    help: str = ""
    primary: bool = False
    who: Any = None  # hides the button from people the action would refuse, such as the preparer; the action itself still checks

    def meta(self):
        return {"name": self.name, "label": self.label, "fields": [f.meta() for f in self.fields], "danger": self.danger, "help": self.help, "primary": self.primary}


class Resource:
    key = ""
    module = "platform"
    model: Any = None
    label = ""
    label_plural = ""
    help = ""
    # scoping
    emp_path: str | None = None  # "" for Employee itself, "employee" for most
    company_path = ""
    site_path = ""
    department_path = ""  # for records about a department and not about one person
    shared_when_blank = False
    own_path = ""  # owner given as a user, for example "user"
    candidate_path = ""
    # fields
    list_fields: tuple = ()
    exclude: tuple = ()
    readonly: tuple = ()
    staff_fields: tuple = ()  # only writable for somebody else's record
    sensitive: dict = {}
    colleague_fields: tuple = ()  # links where anyone in the directory may be chosen
    computed: dict = {}  # name -> (label, type, function)
    search: tuple = ()
    filters: tuple = ()
    ordering: tuple = ()
    grants: dict = {}
    workflow = ""
    auto_submit = True
    actions: list = []
    natural_key: tuple = ()
    children: tuple = ()  # (resource key, foreign key name)
    lookup = False  # any signed-in member of staff may pick from it by name
    creatable = True
    editable = True
    deletable = True
    immutable_after_submit = True
    date_field = ""
    nav = True

    def __init__(self):
        m = self.model
        if m.__str__ is models.Model.__str__:
            m.__str__ = lambda obj: f"{words(str(obj._meta.verbose_name))} {obj.pk}"
        self.label = self.label or words(str(m._meta.verbose_name))
        self.label_plural = self.label_plural or re.sub(r"(?<=[^aeiou])ys$", "ies", f"{self.label}s" if self.label != words(str(m._meta.verbose_name)) else words(str(m._meta.verbose_name_plural)))
        names = [f.name for f in m._meta.get_fields() if (getattr(f, "concrete", False) or f.many_to_many) and not f.auto_created]
        self.field_names = ["id"] + [n for n in names if n not in ("id", "created_by", "updated_at", *self.exclude)]
        self.fields = {n: m._meta.get_field(n) for n in self.field_names}
        self.m2m = [n for n, f in self.fields.items() if f.many_to_many]
        self.fks = [n for n, f in self.fields.items() if f.many_to_one or f.one_to_one]
        if not self.list_fields:
            self.list_fields = tuple(n for n in self.field_names if n != "id" and not isinstance(self.fields[n], (models.JSONField, models.TextField, models.ManyToManyField)) and n != "created_at")[:7]
        self.is_scoped = self.emp_path is not None or bool(self.company_path or self.site_path)

    # ------------------------------------------------------------ querying
    def queryset(self):
        qs = self.model.objects.all()
        if self.fks:
            qs = qs.select_related(*self.fks)
            if self.emp_path and self.emp_path in self.fks:
                qs = qs.select_related(self.emp_path)
        if self.m2m:
            qs = qs.prefetch_related(*self.m2m)
        return self.prepare(qs)

    def prepare(self, qs):
        return qs

    def own_q(self, access: Access):
        q = Q(pk__in=[])
        if self.emp_path is not None and access.own_ids:
            q |= Q(**{f"{self.emp_path or 'pk'}__in": access.own_ids})
        if self.own_path and access.user.pk:
            q |= Q(**{self.own_path: access.user})
        if self.candidate_path and access.candidate_id:
            q |= Q(**{self.candidate_path: access.candidate_id})
        if self.emp_path is None and not self.own_path and not self.candidate_path and access.employee_id:
            q |= Q(pk__isnull=False)
        return q

    def restrict(self, qs, access: Access, action):
        return qs

    # ------------------------------------------------------------ hooks
    def clean(self, obj, user, created):
        pass

    def saved(self, obj, user, created):
        pass

    def defaults(self, user):
        return {}

    # ------------------------------------------------------------ output
    def employee_of(self, obj):
        if self.emp_path is None:
            return None
        if self.emp_path == "":
            return obj.pk
        parts = self.emp_path.split("__")
        for p in parts[:-1]:
            obj = getattr(obj, p, None)
            if obj is None:
                return None
        return getattr(obj, f"{parts[-1]}_id", None)

    def hidden_fields(self, access, obj=None):
        emp = self.employee_of(obj) if obj is not None else None
        return {n for n, cls in self.sensitive.items() if not access.sees(cls, emp)}

    def out(self, obj, access, names=None):
        hidden = self.hidden_fields(access, obj)
        d: dict[str, Any] = {"id": obj.pk, "_label": str(obj)}
        for n in names or [*self.field_names, *self.computed]:
            if n == "id" or n in hidden:
                continue
            if n in self.computed:
                d[n] = self.computed[n][2](obj)
                continue
            f = self.fields.get(n)
            if f is None:
                continue
            if f.many_to_many:
                rel = list(getattr(obj, n).all())
                d[n], d[f"{n}__label"] = [r.pk for r in rel], [str(r) for r in rel]
            elif f.many_to_one or f.one_to_one:
                d[n] = getattr(obj, f.attname)
                rel = getattr(obj, n) if d[n] else None
                d[f"{n}__label"] = str(rel) if rel is not None else ""
            elif isinstance(f, EncryptedField):
                d[n] = mask(getattr(obj, n))
            elif isinstance(f, models.FileField):
                d[n] = None
            else:
                d[n] = getattr(obj, n)
        if hidden:
            d["_hidden"] = sorted(hidden)
        return d

    def available_actions(self, obj, access):
        return [a for a in self.all_actions if not a.collection and access.can(self, a.perm) and (a.when is None or a.when(obj)) and (a.who is None or a.who(obj, access.user))]

    @property
    def all_actions(self):
        return [*self.actions, *(REQUEST_ACTIONS if self.workflow else [])]

    # ------------------------------------------------------------ metadata for forms and lists
    def field_meta(self, name):
        if name in self.computed:
            label, kind, _ = self.computed[name]
            return {"name": name, "label": label, "type": kind, "readonly": True, "computed": True}
        f = self.fields[name]
        kind = "text"
        extra: dict[str, Any] = {}
        if f.many_to_many or f.many_to_one or f.one_to_one:
            target = BY_MODEL.get(f.related_model)
            kind = "file" if f.related_model._meta.label == "core.Document" else "link"
            extra = {"target": target.key if target else "", "multiple": bool(f.many_to_many), **({"colleagues": True} if name in self.colleague_fields else {})}
        elif f.choices:
            kind = "choice"
            extra = {"options": [[k, str(v)] for k, v in f.choices if k != ""]}
        elif isinstance(f, EncryptedField):
            kind = "secret"
        elif isinstance(f, models.BooleanField):
            kind = "bool"
        elif isinstance(f, models.DateTimeField):
            kind = "datetime"
        elif isinstance(f, models.DateField):
            kind = "date"
        elif isinstance(f, models.TimeField):
            kind = "time"
        elif isinstance(f, models.DecimalField):
            from .fields import Money

            kind = "money" if isinstance(f, Money) else "number"
        elif isinstance(f, models.IntegerField):
            kind = "int"
        elif isinstance(f, models.JSONField):
            kind = "json"
            extra = {"shape": "list" if f.default is list else "object"}
        elif isinstance(f, models.TextField):
            kind = "longtext"
        default = f.get_default() if f.has_default() and (not callable(f.default) or kind == "date") else None  # a date that starts as today
        return {"name": name, "label": words(str(f.verbose_name)),
                "type": kind, "help": str(getattr(f, "help_text", "") or ""), "readonly": not f.editable or name in self.readonly or name in ("id", "created_at", "status") and bool(self.workflow) or name in ("id", "created_at"),
                "required": not (getattr(f, "blank", False) or f.has_default() or getattr(f, "null", False)), "default": default,
                "sensitive": self.sensitive.get(name), "staff": name in self.staff_fields, **extra}

    def meta(self, access):
        can = {a: access.can(self, a) for a in ("view", "create", "update", "delete", "export", "import", "process", "approve")}
        can["create"] = can["create"] and self.creatable
        can["update"] = can["update"] and self.editable
        can["delete"] = can["delete"] and self.deletable
        blocked = {n for n, c in self.sensitive.items() if not access.sees(c)}
        return {
            "key": self.key, "module": self.module, "label": self.label, "label_plural": self.label_plural, "help": self.help, "can": can,
            "fields": [self.field_meta(n) for n in [*self.field_names, *self.computed]],
            "list": [n for n in self.list_fields if n not in blocked or not access.beyond_own(self, "view")], "filters": [f for f in self.filters if f not in blocked], "search": bool(self.search),
            "ordering": list(self.ordering or self.model._meta.ordering), "workflow": self.workflow, "date_field": self.date_field,
            "own_only": not access.beyond_own(self, "create"), "emp_field": self.candidate_path if access.candidate_id and not access.employee_id and self.candidate_path in self.fields else self.emp_path if self.emp_path in self.fields else "",
            "actions": [a.meta() for a in self.all_actions if a.collection and access.can(self, a.perm)],
            "row_actions": [a.meta() for a in self.all_actions if not a.collection and access.can(self, a.perm)],
            "children": [{"key": k, "field": f, "label": REGISTRY[k].label_plural} for k, f in self.children if k in REGISTRY and access.can(k)],
            "natural_key": list(self.natural_key),
        }


def register(cls):
    r = cls()
    if r.key in REGISTRY:
        raise RuntimeError(f"Duplicate resource {r.key}")
    r.grants = registered(r.key, r.grants)
    REGISTRY[r.key] = r
    BY_MODEL.setdefault(r.model, r)
    return cls


def simple(key, model, module, grants, **attrs):
    """Register a plain resource without writing a class."""
    register(type(f"{model.__name__}Resource", (Resource,), {"key": key, "model": model, "module": module, "grants": grants, **attrs}))


def _submit(obj, user, data):
    from . import workflow
    from .resources import BY_MODEL

    r = BY_MODEL[type(obj)]
    r.clean(obj, user, False)
    workflow.submit(r.workflow, obj, user)
    return {"detail": "Sent for approval."}


def _withdraw(obj, user, data):
    from . import workflow

    workflow.withdraw(BY_MODEL[type(obj)].key, obj, user)
    return {"detail": "Withdrawn."}


REQUEST_ACTIONS = [
    Action("submit", "Send for approval", _submit, "create", when=lambda o: o.status in ("draft", "returned"), primary=True),
    Action("withdraw", "Withdraw request", _withdraw, "create", when=lambda o: o.status == "pending", danger=True),
]

# Standard sets of grants, so that each resource states only what is unusual about it.
MASTER = {"employee": "own:v", "hr_exec": "scope:vcu", "hr_head": "all:vcudxip", "payroll": "scope:v", "recruiter": "all:v", "sysadmin": "all:vcudxi", "site_supervisor": "site:v", "manager": "team:v"}
HR_RECORD = {"employee": "own:v", "hr_exec": "scope:vcudxip", "hr_head": "all:vcudxip"}
