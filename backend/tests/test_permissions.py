"""Every role against every endpoint, including changed IDs. The expected scope is worked out here, separately from the app's own queries."""
import json
from collections import defaultdict

import pytest

from conftest import ROLES
from core.access import parse
from core.db import use_db
from core.fields import EncryptedField
from core.resources import REGISTRY

pytestmark = pytest.mark.django_db(databases=["default", "practice"])
KEYS = sorted(REGISTRY)
GROUPS = [KEYS[i::6] for i in range(6)]
STAFF = set(ROLES) - {"candidate"}
HR = {"hr_exec", "hr_head"}
PAY = {"payroll", "hr_head"}


def reports_of(boss):
    from people.models import Employee

    below = defaultdict(list)
    for pk, m in Employee.objects.values_list("pk", "manager_id"):
        below[m].append(pk)
    out, todo = set(), [boss]
    while todo:
        for pk in below[todo.pop()]:
            if pk not in out:
                out.add(pk)
                todo.append(pk)
    return out


def department_of(boss):
    """People in the departments somebody heads, with the departments below, but never the person or the managers above."""
    from org.models import Department
    from people.models import Employee

    parents = dict(Department.objects.values_list("pk", "parent_id"))
    mine = set(Department.objects.filter(head=boss).values_list("pk", flat=True))
    for _ in parents:
        mine |= {k for k, p in parents.items() if p in mine}
    managers, above, at = dict(Employee.objects.values_list("pk", "manager_id")), {boss}, boss
    while managers.get(at) and managers[at] not in above:
        at = managers[at]
        above.add(at)
    return mine, set(Employee.objects.filter(department__in=mine).values_list("pk", flat=True)) - above


def follow(obj, path):
    for part in path.split("__"):
        if part in ("pk", "id") or obj is None:
            break
        obj = getattr(obj, part)
    return obj


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("group", range(6))
def test_lists_and_changed_ids(as_role, role, group):
    from people.models import Employee

    c = as_role(role)
    with use_db("practice"):
        team = reports_of(c.person.employee_id) if c.person.employee_id else set()
        direct = set(Employee.objects.filter(manager=c.person.employee_id).values_list("pk", flat=True)) if c.person.employee_id else set()
        departments, headed = department_of(c.person.employee_id) if c.person.employee_id else (set(), set())
        sites = {s for ur in c.person.user_roles.all() for s in ur.sites.values_list("pk", flat=True)}
        held = [ur.role.key for ur in c.person.user_roles.select_related("role")]
    for key in GROUPS[group]:
        r = REGISTRY[key]
        scopes = {s for h in held for a, s in parse(r.grants.get(h, "")) if a == "view"}
        res = c.get(f"/api/r/{key}/?page_size=200")
        assert res.status_code == (200 if scopes else 403), f"{role} {key}: {res.status_code}"
        seen = {x["id"] for x in res.json()["results"]} if scopes else set()
        with use_db("practice"):
            rows = {o.pk: o for o in r.model.objects.filter(pk__in=seen)}
            if r.emp_path is not None and scopes and scopes <= {"own", "direct", "team", "department", "site"}:
                for o in rows.values():
                    e = follow(o, r.emp_path) if r.emp_path else o
                    mine = getattr(o, "assignee_id", None) == c.person.pk or (c.person.candidate_id and getattr(o, "candidate_id", None) == c.person.candidate_id)  # a task given to them, or their own letter
                    ok = mine or e is not None and ((e.pk == c.person.employee_id) or ("direct" in scopes and e.pk in direct) or ("team" in scopes and e.pk in team) or ("department" in scopes and e.pk in headed) or ("site" in scopes and e.site_id in sites))
                    if r.department_path and "department" in scopes:
                        ok = ok or getattr(o, f"{r.department_path}_id") in departments
                    assert ok, f"{role} can see {key} {o.pk} of {e}"
            every = list(r.model.objects.order_by("-pk").values_list("pk", flat=True)[:400])
        total = res.json()["count"] if scopes else 0
        if total > 200:
            continue
        hidden = [pk for pk in every if pk not in seen][:2]
        for pk in hidden:
            assert c.get(f"/api/r/{key}/{pk}/").status_code in (403, 404), f"{role} opened {key} {pk}"
            assert c.get(f"/api/r/{key}/{pk}/history/").status_code in (403, 404), f"{role} opened the history of {key} {pk}"
            assert c.patch(f"/api/r/{key}/{pk}/", {}, content_type="application/json").status_code in (403, 404, 405, 409), f"{role} changed {key} {pk}"
            assert c.delete(f"/api/r/{key}/{pk}/").status_code in (403, 404, 405, 409), f"{role} deleted {key} {pk}"
            for a in r.all_actions:
                if not a.collection and pk == hidden[0]:
                    got = c.post(f"/api/r/{key}/{pk}/do/{a.name}/", {}, content_type="application/json").status_code
                    assert got in (403, 404), f"{role} ran {a.name} on {key} {pk}: {got}"


@pytest.mark.parametrize("role", ["hr_head", "hr_exec", "hr_admin", "payroll", "recruiter", "sysadmin"])
def test_wide_roles_see_everything_in_their_scope(as_role, role):
    """Too little access is also a bug. These demo accounts cover all companies."""
    c = as_role(role)
    n = 0
    for key, r in REGISTRY.items():
        if any(a == "view" and s in ("all", "scope") for a, s in parse(r.grants.get(role, ""))) and not getattr(r.model, "RESTRICTED", False):
            with use_db("practice"):
                every = r.queryset().count()
            got = c.get(f"/api/r/{key}/").json()["count"]
            assert got == every or key in ("audit", "letters", "ai-usage") or (role == "payroll" and key in ("tickets", "ticket-messages")), f"{role} sees {got} of {every} {key}"
            n += every > 0
    assert n > 10


@pytest.mark.parametrize("role", ROLES)
def test_create_needs_permission(as_role, role):
    c = as_role(role)
    with use_db("practice"):
        held = [ur.role.key for ur in c.person.user_roles.select_related("role")]
    for key, r in REGISTRY.items():
        may = any(a == "create" for h in held for a, _ in parse(r.grants.get(h, ""))) and r.creatable
        got = c.post(f"/api/r/{key}/", {}, content_type="application/json").status_code
        assert (got != 403) if may else got in (403, 405), f"{role} {key}: {got}"
        for a in r.all_actions:
            if a.collection and not any(x == a.perm for h in held for x, _ in parse(r.grants.get(h, ""))):
                assert c.post(f"/api/r/{key}/do/{a.name}/", {}, content_type="application/json").status_code == 403, f"{role} {key} {a.name}"


@pytest.mark.parametrize("role", ROLES)
def test_exports_follow_the_list(as_role, role):
    c = as_role(role)
    for key in KEYS:
        got = c.get(f"/api/r/{key}/export/?format_=csv")
        with use_db("practice"):
            held = [ur.role.key for ur in c.person.user_roles.select_related("role")]
        may = any(a == "export" for h in held for a, _ in parse(REGISTRY[key].grants.get(h, "")))
        assert (got.status_code == 200) == may, f"{role} export {key}: {got.status_code}"


# Every other endpoint: who gets an answer.
VIEWS = {
    "me/": set(ROLES), "me/counts/": set(ROLES), "notifications/": set(ROLES), "approvals/": set(ROLES), "me/data/": STAFF, "search/?q=an": set(ROLES), "guide/?screen=home": set(ROLES), "help/?q=leave": set(ROLES), "setup-tasks/": set(ROLES), "health/": set(ROLES), "ai/ocr/": set(ROLES), "ai/chat/": set(ROLES),
    "directory/?q=a": STAFF, "org-chart/": STAFF, "my/punch/": STAFF, "attendance/month/": STAFF, "leave/summary/": STAFF, "my/pay/": STAFF, "job-board/": STAFF, "permissions/": {"sysadmin", "hr_head"}, "config/": {"sysadmin", "recruiter", *HR}, "imports/kinds/": {"hr_exec", "hr_admin", "hr_head", "payroll", "recruiter", "sysadmin"},
    "registers/": PAY, "pipeline/": {"recruiter", *HR}, "ai/settings/": {"sysadmin", "hr_head"}, "checks/": {"team_lead", "manager", "dept_head", "hr_admin", "site_supervisor", *HR, "payroll"}, "dashboards/payroll/": {"payroll", "hr_head", "management", "chief"}, "dashboards/executive/": {"management", "chief", "hr_head"}, "dashboards/recruitment/": {"recruiter", *HR, "management", "chief"},
    "dashboards/compliance/": {"payroll", *HR, "management", "chief"}, "kpis/": {"hr_head", "chief"},
}


@pytest.mark.parametrize("role", ROLES)
def test_other_endpoints(as_role, role):
    c = as_role(role)
    wrong = []
    with use_db("practice"):
        held = {ur.role.key for ur in c.person.user_roles.select_related("role")}
    for url, who in VIEWS.items():
        got = c.get(f"/api/{url}").status_code
        if (got == 200) != bool(held & who):
            wrong.append((url, got))
    for other in ROLES:
        got = c.get(f"/api/home/{other}/").status_code
        assert got == (200 if other in held else 404), f"{role} home {other}: {got}"
    assert not wrong, f"{role}: {wrong}"


@pytest.mark.parametrize("role", ROLES)
def test_private_values_never_leak(as_role, role):
    """Reads everything a role can open, and looks for other people's PAN, bank account and pay."""
    c = as_role(role)
    with use_db("practice"):
        from people.models import BankAccount, Employee

        me = c.person.employee_id
        secrets = {e.pan for e in Employee.objects.exclude(pk=me) if e.pan} | {e.uan for e in Employee.objects.exclude(pk=me) if e.uan} | {b.account_number for b in BankAccount.objects.exclude(employee=me)}
    sees_pay = role in ("payroll", "hr_head")
    urls = [f"r/{k}/?page_size=200" for k in KEYS] + [u for u in VIEWS] + [f"dashboards/{d}/" for d in ("workforce", "attendance", "leave", "cost", "exit", "attrition", "helpdesk")]
    with use_db("practice"):
        urls += [f"person/{pk}/" for pk in Employee.objects.values_list("pk", flat=True)[:25]] + [f"r/employees/{pk}/" for pk in Employee.objects.values_list("pk", flat=True)[:25]]
        encrypted = {f.name for r in REGISTRY.values() for f in r.model._meta.get_fields() if isinstance(f, EncryptedField)}
    assert encrypted
    for u in urls:
        res = c.get(f"/api/{u}")
        if res.headers["Content-Type"] != "application/json":
            continue
        body = res.content.decode()
        for s in secrets:
            assert s not in body, f"{role} sees {s} at {u}"
        if not sees_pay and body.startswith("{") and u.startswith(("r/", "person/")):
            data = json.loads(body)
            for row in data.get("results", [data]):
                for name in ("annual_ctc", "net", "gross"):
                    if row.get(name) not in (None, "", "•••") and u.startswith(("r/employees", "r/payslips", "r/salaries", "person/")):
                        assert me in (row.get("employee"), row.get("id")), f"{role} sees {name} at {u}"


def test_confidential_cases(as_role):
    with use_db("practice"):
        from relations.models import Case

        g, d = Case.objects.get(kind="grievance"), Case.objects.get(kind="disciplinary")
    may = {"employee": {g.pk}, "hr_exec": {g.pk}, "hr_head": {g.pk, d.pk}}
    for role in ROLES:
        c = as_role(role)
        for case in (g, d):
            assert (c.get(f"/api/r/cases/{case.pk}/").status_code == 200) == (case.pk in may.get(role, set())), f"{role} {case.kind}"
        if role not in may:
            for u in ("search/?q=shift", "notifications/", "approvals/", "r/audit/?page_size=200", "checks/", "dashboards/helpdesk/", "dashboards/executive/"):
                assert "Shift changed without notice" not in c.get(f"/api/{u}").content.decode(), f"{role} {u}"


def test_signed_out_gets_nothing(client, db):
    for key in KEYS:
        assert client.get(f"/api/r/{key}/").status_code in (401, 403)
    for u in VIEWS:
        if u != "health/":
            assert client.get(f"/api/{u}").status_code in (401, 403), u
