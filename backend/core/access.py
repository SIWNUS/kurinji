"""Server-side access control.

Every read and write asks an Access object three questions: may this person do this action on this kind
of record (`can`), on which records (`filter`), and which sensitive fields may they see (`sees`).
Lists, exports, reports, search, files, notifications and AI tools all go through it.
"""
from collections import defaultdict
from functools import cached_property

from django.db import connections
from django.db.models import Q

from .db import current_db

ACTIONS = {"v": "view", "c": "create", "u": "update", "d": "delete", "a": "approve", "x": "export", "i": "import", "p": "process"}
FIELD_CLASSES = {
    "salary": "Salary and payments", "bank": "Bank details", "identity": "PAN, UAN and statutory numbers",
    "private": "Home address, personal phone and email, family", "medical": "Health and disability",
    "candidate_pay": "Candidate's present and expected pay",
}

ROLES = [
    ("employee", "Employee", "Their own records and the directory"),
    ("manager", "Manager", "Direct and indirect reports, without salary, bank or ID data"),
    ("recruiter", "Recruiter", "Jobs, candidates, interviews and offers"),
    ("hr_exec", "HR executive", "Employees in their assigned companies and sites"),
    ("payroll", "Payroll and finance", "Pay, statutory, claims, loans and settlements"),
    ("hr_head", "HR head", "Everything in HR, including restricted cases"),
    ("management", "Management", "Totals and trends, without personal details"),
    ("site_supervisor", "Site supervisor", "Workers at their own site"),
    ("sysadmin", "System admin", "Users, settings and integrations only"),
    ("candidate", "Candidate", "Only their own application"),
]
# Permissions that belong to a function or a class of field instead of a table.
PSEUDO: dict[str, dict] = {}


def pseudo(key, label, module, **grants):
    PSEUDO[key] = {"key": key, "label": label, "module": module, "grants": grants}


pseudo("field.salary", FIELD_CLASSES["salary"], "Sensitive fields", payroll="scope:v", hr_head="all:v")
pseudo("field.bank", FIELD_CLASSES["bank"], "Sensitive fields", payroll="scope:v", hr_exec="scope:v", hr_head="all:v")
pseudo("field.identity", FIELD_CLASSES["identity"], "Sensitive fields", payroll="scope:v", hr_exec="scope:v", hr_head="all:v")
pseudo("field.private", FIELD_CLASSES["private"], "Sensitive fields", hr_exec="scope:v", hr_head="all:v", recruiter="all:v")
pseudo("field.medical", FIELD_CLASSES["medical"], "Sensitive fields", hr_exec="scope:v", hr_head="all:v", payroll="scope:v")
pseudo("field.candidate_pay", FIELD_CLASSES["candidate_pay"], "Sensitive fields", recruiter="all:v", hr_exec="scope:v", hr_head="all:v")

pseudo("permissions", "Permission matrix", "platform", sysadmin="all:vu", hr_head="all:vu")


def parse(grant):
    """'scope:vcu' -> [('view', 'scope'), ('create', 'scope'), ...]"""
    for part in grant.split():
        scope, letters = part.split(":")
        for letter in letters:
            yield ACTIONS[letter], scope


def subordinate_ids(employee_id):
    if not employee_id:
        return []
    with connections[current_db()].cursor() as c:
        c.execute(
            """WITH RECURSIVE t(id, depth) AS (
                 SELECT id, 1 FROM people_employee WHERE manager_id = %s
                 UNION SELECT e.id, t.depth + 1 FROM people_employee e JOIN t ON e.manager_id = t.id WHERE t.depth < 15)
               SELECT DISTINCT id FROM t WHERE id <> %s""", [employee_id, employee_id])
        return [r[0] for r in c.fetchall()]


EVERY = Q(pk__isnull=False)  # Q() must not be used here: `something | Q()` is just `something`


class Access:
    def __init__(self, user):
        self.user = user
        self.employee_id = getattr(user, "employee_id", None)
        self.candidate_id = getattr(user, "candidate_id", None)

    @classmethod
    def of(cls, user):
        cached = getattr(user, "_access", None)
        if cached is None:
            cached = cls(user)
            user._access = cached
        return cached

    @cached_property
    def assignments(self):
        if not self.user or not self.user.is_active:
            return []
        rows = self.user.user_roles.select_related("role").prefetch_related("companies", "sites")
        return [{"id": r.role_id, "key": r.role.key, "all": r.all_companies, "companies": [c.pk for c in r.companies.all()],
                 "sites": [s.pk for s in r.sites.all()]} for r in rows]

    @cached_property
    def roles(self):
        return [a["key"] for a in self.assignments]

    @cached_property
    def grants(self):
        from .models import RolePermission

        by_role = {a["id"]: a for a in self.assignments}
        out = defaultdict(list)
        for role, res, action, scope in RolePermission.objects.filter(role__in=by_role).values_list("role", "resource", "action", "scope"):
            out[(res, action)].append((scope, by_role[role]))
        return out

    @cached_property
    def own_ids(self):
        """This person's employee record and any earlier employment before a rehire."""
        from people.models import Employee

        ids, current = [], self.employee_id
        while current and current not in ids:
            ids.append(current)
            current = Employee.objects.filter(pk=current).values_list("previous_id", flat=True).first()
        return ids

    @cached_property
    def team_ids(self):
        return subordinate_ids(self.employee_id)

    def can(self, resource, action="view"):
        return bool(self.grants.get((getattr(resource, "key", resource), action)))

    def beyond_own(self, resource, action):
        return any(s != "own" for s, _ in self.grants.get((getattr(resource, "key", resource), action), []))

    def has_role(self, *keys):
        return any(k in self.roles for k in keys)

    def place_q(self, a, company_path, site_path):
        """Records in the companies and sites given to one role assignment."""
        if a["all"]:
            return EVERY
        q = Q(pk__in=[])
        if a["sites"] and site_path:
            q |= Q(**{f"{site_path}__in": a["sites"]})
        elif a["companies"] and company_path:
            q |= Q(**{f"{company_path}__in": a["companies"]})
        return q

    def q(self, resource, action):
        q = Q(pk__in=[])
        for scope, a in self.grants.get((resource.key, action), []):
            q |= self._scope_q(resource, scope, a)
        return q

    def _scope_q(self, r, scope, a):
        none = Q(pk__in=[])
        if scope == "all":
            return EVERY
        if scope == "own":
            return r.own_q(self)
        emp = r.emp_path
        prefix = "" if emp in (None, "") else f"{emp}__"
        if scope == "team":
            return Q(**{f"{emp or 'pk'}__in": self.team_ids}) if emp is not None else (EVERY if not r.is_scoped else none)
        company = r.company_path or (f"{prefix}company" if emp is not None else None)
        site = r.site_path or (f"{prefix}site" if emp is not None else None)
        if not company and not site:
            return EVERY  # shared masters have no company or site to test
        if scope == "site":
            return Q(**{f"{site}__in": a["sites"]}) if site else (Q(**{f"{company}__in": self._companies_of_sites(a["sites"])}))
        q = self.place_q(a, company, site)
        if r.shared_when_blank and company:
            q |= Q(**{f"{company}__isnull": True})
        return q

    def _companies_of_sites(self, sites):
        from org.models import Site

        return list(Site.objects.filter(pk__in=sites).values_list("company", flat=True))

    def filter(self, resource, action="view", qs=None):
        qs = resource.queryset() if qs is None else qs
        if not self.can(resource, action):
            return qs.none()
        return resource.restrict(qs.filter(self.q(resource, action)), self, action)

    def employees(self, resource="employees", action="view"):
        """Employees this person may act for, using the scopes of another resource."""
        from .resources import REGISTRY

        emp = REGISTRY["employees"]
        q = Q(pk__in=[])
        for scope, a in self.grants.get((getattr(resource, "key", resource), action), []):
            q |= self._scope_q(emp, scope, a)
        return emp.queryset().filter(q)

    def place_filter(self, resource, action="view", company="company", site="site"):
        """A Q on any table with company and site columns, for functions such as dashboards."""
        q = Q(pk__in=[])
        for scope, a in self.grants.get((resource, action), []):
            if scope == "all":
                return EVERY
            q |= Q(**{f"{site}__in": a["sites"]}) if scope == "site" else self.place_q(a, company, site)
        return q

    def sees(self, field_class, employee_id=None):
        """May this person see this class of field? Always yes for their own record (still masked)."""
        if field_class is None or (employee_id and employee_id in self.own_ids):
            return True
        return self.can(f"field.{field_class}")


def reset(user):
    if hasattr(user, "_access"):
        del user._access


def users_with_role(role_key, company_id=None, site_id=None):
    from .models import User

    q = Q(user_roles__role__key=role_key)
    if company_id:
        q &= (Q(user_roles__all_companies=True) | Q(user_roles__companies=company_id, user_roles__sites__isnull=True)
              | (Q(user_roles__sites=site_id) if site_id else Q(pk__in=[])))
    return User.objects.filter(q, is_active=True).distinct()
