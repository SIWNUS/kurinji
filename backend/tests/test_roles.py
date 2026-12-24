"""Menus in main groups, a home screen for each role, and what each role may and may not see."""
import datetime
import importlib
from decimal import Decimal
from pathlib import Path

import pytest
from django.apps import apps

from conftest import ROLES
from core import menus
from core.dates import tax_year
from core.resources import REGISTRY

D = datetime.date
practice = pytest.mark.django_db(databases=["default", "practice"])


def screens(menu):
    return [(s["section"], g["name"], i["label"], i["url"]) for s in menu for g in s["groups"] for i in g["items"]]


# ------------------------------------------------------------ menus

def test_main_groups_hold_what_belongs_together():
    at = {}
    for section, group, _, url in screens(menus.tree("hr_head", menus.by_default("hr_head"))):
        assert group, url
        at[url] = section  # a filtered list may also stand in another group
    for url in ("/r/headcount-plans", "/r/requisitions", "/pipeline", "/r/interviews", "/r/offers", "/r/verifications", "/r/probation-reviews"):
        assert at[url] == "Talent acquisition", url
    for url in ("/r/employees", "/r/movements", "/r/exits", "/r/employee-documents"):
        assert at[url] == "People", url
    for url in ("/roster", "/r/shifts", "/r/attendance-days", "/r/holidays", "/r/leave-policies"):
        assert at[url] == "Time and attendance", url


def test_joining_and_appointment_letters_are_part_of_hiring():
    labels = {label for section, _, label, _ in screens(menus.tree("hr_head", menus.by_default("hr_head"))) if section == "Talent acquisition"}
    assert {"Manpower plan", "Offers", "Onboarding", "Probation and appointment letters"} <= labels, labels


@pytest.mark.parametrize("role", ROLES)
def test_no_group_is_empty_and_no_screen_is_there_twice(role):
    menu = menus.tree(role, menus.by_default(role))
    assert menu and all(s["groups"] and all(g["items"] for g in s["groups"]) for s in menu)
    urls = [u for *_, u in screens(menu)]
    assert len(urls) == len(set(urls))
    assert all(len(s["groups"]) <= 10 for s in menu)


@practice
@pytest.mark.parametrize("role", ROLES)
def test_every_menu_entry_opens(as_role, role):
    """A menu entry that leads to a refusal is a dead end."""
    c = as_role(role)
    me = c.get("/api/me/").json()
    mine = next(r for r in me["roles"] if r["key"] == role)
    assert 1 <= len(mine["quick"]) <= 3
    for *_, label, url in screens(mine["menu"]):
        if url.startswith("/r/"):
            path, _, query = url.partition("?")
            query = "" if query.startswith("new=") else query
            got = c.get(f"/api{path}/?{query}")
            assert got.status_code == 200, f"{role}: {label} {url} {got.content[:200]}"


@practice
def test_working_roles_keep_their_own_screens(as_role):
    for role in ("team_lead", "dept_head", "hr_admin", "payroll"):
        me = as_role(role).get("/api/me/").json()
        mine = next(r for r in me["roles"] if r["key"] == role)
        own = [u for s, _, _, u in screens(mine["menu"]) if s == "My own"]
        assert "/leave" in own and "/my-attendance" in own, role


# ------------------------------------------------------------ what each role sees

@pytest.fixture
def crews(w):
    """A department head with two managers in two companies, one lead and a neighbour department."""
    from org.models import Department

    boss = w.employee()
    head = w.employee(manager=boss)
    w.department.head = head
    w.department.save()
    below, beside = Department.objects.create(code="SUB", name="Sub team", parent=w.department), Department.objects.create(code="FIN", name="Finance")
    lead = w.employee(manager=head)
    return {"boss": boss, "head": head, "lead": lead, "one": w.employee(manager=lead), "two": w.employee(manager=lead, department=below), "far": w.employee(manager=head, site=w.other_site, company=w.other), "finance": w.employee(manager=boss, department=beside)}


def ids(api, resource="employees"):
    return {r["id"] for r in api.read(f"r/{resource}/?page_size=200")["results"]}


def test_team_lead_sees_only_straight_reports(crews, w, web):
    deeper = w.employee(manager=crews["one"])
    lead = web(w.user(crews["lead"], "employee", "team_lead"))
    assert ids(lead) == {crews["lead"].pk, crews["one"].pk, crews["two"].pk}
    assert lead.read(f"r/employees/{deeper.pk}/", want=404)
    manager = web(w.user(crews["head"], "employee", "manager"))
    assert deeper.pk in ids(manager)


def test_department_head_sees_the_department_everywhere_but_nobody_above(crews, w, web):
    head = web(w.user(crews["head"], "employee", "dept_head"))
    assert ids(head) == {crews[k].pk for k in ("head", "lead", "one", "two", "far")}
    for k in ("boss", "finance"):
        head.read(f"r/employees/{crews[k].pk}/", want=404)
    home = head.read("home/dept_head/")
    assert home["departments"] and home["numbers"]["people"] == 4
    assert {s["name"]: s["people"] for s in home["sites"]} == {"Site one": 3, "Site three": 1}


def test_department_head_without_a_department_sees_nobody(w, web):
    e = w.employee()
    w.employee(manager=e)
    c = web(w.user(e, "employee", "dept_head"))
    assert ids(c) == {e.pk}
    assert c.read("home/dept_head/") == {"role": "dept_head", "no_department": True}


def test_department_head_sees_positions_of_the_department_only(crews, w, web, today):
    from org.models import Department, HeadcountPlan

    kw = dict(year=tax_year(today), company=w.company, site=w.site, designation=w.designation, status="approved")
    mine = HeadcountPlan.objects.create(department=w.department, approved=9, **kw)
    HeadcountPlan.objects.create(department=Department.objects.get(code="FIN"), approved=5, **kw)
    c = web(w.user(crews["head"], "employee", "dept_head"))
    assert ids(c, "headcount-plans") == {mine.pk}
    n = c.read("home/dept_head/")["numbers"]
    assert (n["approved"], n["vacancies"]) == (9, 5)


def test_management_gets_its_own_company_and_no_names(crews, w, web):
    m = web(w.user(None, "management", companies=[w.company]))
    home = m.read("home/management/")
    assert home["companies"] == ["Alpha"] and {s["company"] for s in home["sites"]} == {"Alpha"}
    m.read("home/chief/", want=404)
    m.read("r/employees/", want=403)
    assert crews["one"].name not in str(home)


def test_chief_compares_the_companies_and_opens_no_record(crews, w, web):
    c = web(w.user(None, "chief"))
    home = c.read("home/chief/")
    assert {r["name"]: r["people"] for r in home["companies"]} == {"Alpha": 6, "Beta": 1}
    assert home["numbers"]["people"] == 7
    assert all(r["cost"] is None for r in home["companies"])  # too few people: the total would tell somebody's pay
    assert not any(e.name in str(home) for e in crews.values())
    for r in ("employees", "payslips", "leave-requests", "cases"):
        c.read(f"r/{r}/", want=403)


def test_hr_admin_keeps_records_but_not_pay_or_cases(crews, w, web, today):
    from payroll.models import BenefitScheme

    c = web(w.user(None, "hr_admin", companies=[w.company]))
    assert crews["far"].pk not in ids(c) and crews["one"].pk in ids(c)
    for r in ("payslips", "salaries", "bank-accounts", "cases", "appraisals", "offers", "applications"):
        if r in REGISTRY:
            c.read(f"r/{r}/", want=403)
    BenefitScheme.objects.create(name="Medical", kind="medical_insurance", company=w.company, renews_on=today + datetime.timedelta(days=9))
    BenefitScheme.objects.create(name="Other medical", kind="medical_insurance", company=w.other, renews_on=today + datetime.timedelta(days=9))
    home = c.read("home/hr_admin/")
    assert [r["name"] for r in home["renewals"]] == ["Medical"] and home["people"] == 6
    assert {g["label"]: g["count"] for g in home["gaps"]}["No emergency contact"] == 6


def test_team_lead_home_shows_the_coming_week(crews, w, web, today):
    from workforce.models import LeaveRequest

    d = today + datetime.timedelta(days=2)
    LeaveRequest.objects.create(employee=crews["one"], leave_type=w.leave, start=d, end=d, days=1, reason="x", status="approved")
    home = web(w.user(crews["lead"], "employee", "team_lead")).read("home/team_lead/")
    assert {p["id"] for p in home["team"]} == {crews["one"].pk, crews["two"].pk}
    day = next(x for x in home["week"] if x["date"] == d.isoformat())
    assert day["holiday"] == ""
    assert day["away"] == [crews["one"].name] and day["here"] + day["off"] == 1


# ------------------------------------------------------------ insurance on the first screen

def test_insurance_is_on_the_first_screen(w, web, today):
    from payroll.models import BenefitEnrolment, BenefitScheme, MedicalClaim
    from people.models import FamilyMember

    e, other = w.employee(), w.employee()
    s = BenefitScheme.objects.create(name="Group medical", kind="medical_insurance", provider="An insurer", policy_number="P-1", cover_amount=300000, covers_dependants=True, renews_on=today + datetime.timedelta(days=90), helpline="1800", claim_help="Show the card.\nKeep the bills.")
    on, off = FamilyMember.objects.create(employee=e, name="Asha", relation="spouse", dependent=True), FamilyMember.objects.create(employee=e, name="Ravi", relation="child", dependent=True)
    b = BenefitEnrolment.objects.create(employee=e, scheme=s, start=today - datetime.timedelta(days=30), member_number="M-77")
    b.dependants.add(on)
    MedicalClaim.objects.create(employee=e, enrolment=b, patient="Asha", treated_on=today, amount=Decimal(5000), status="with_insurer")
    BenefitEnrolment.objects.create(employee=other, scheme=s, start=today - datetime.timedelta(days=30), member_number="M-88")
    home = web(w.user(e)).read("home/employee/")
    p, = home["insurance"]["policies"]
    assert (p["member_number"], p["policy_number"], p["insurer"], p["helpline"], p["ended"]) == ("M-77", "P-1", "An insurer", "1800", False)
    assert [x["name"] for x in p["covered"]] == ["Asha"] and p["not_covered"] == [off.name]
    assert [c["patient"] for c in home["insurance"]["claims"]] == ["Asha"]
    assert "M-88" not in str(home)


def test_ended_and_missing_insurance(w, web, today):
    from payroll.models import BenefitEnrolment, BenefitScheme

    e = w.employee()
    c = web(w.user(e))
    assert c.read("home/employee/")["insurance"]["policies"] == []
    day = datetime.timedelta(days=1)
    old = BenefitScheme.objects.create(name="Lapsed", kind="accident_insurance", renews_on=today - day)
    left = BenefitScheme.objects.create(name="Left", kind="life_insurance")
    BenefitEnrolment.objects.create(employee=e, scheme=old, start=today - day * 300)
    BenefitEnrolment.objects.create(employee=e, scheme=left, start=today - day * 300, end=today - day)
    got = c.read("home/employee/")["insurance"]["policies"]
    assert [(p["name"], p["ended"]) for p in got] == [("Lapsed", True)]


def test_insurance_card_opens_for_its_owner_only(w, web, today):
    from core.models import Document
    from payroll.models import BenefitEnrolment, BenefitScheme

    e, hr = w.employee(), w.user(None, "hr_admin", everywhere=True)
    b = BenefitEnrolment.objects.create(employee=e, scheme=BenefitScheme.objects.create(name="Medical", kind="medical_insurance"), start=today)
    doc = Document.objects.create(name="card.png", file="card.png", size=1, created_by=hr)
    web(hr).send("patch", f"r/benefit-enrolments/{b.pk}/", {"card": doc.pk})
    mine, theirs = w.user(e), w.user(w.employee())
    from core.services import can_open

    doc.refresh_from_db()
    assert can_open(doc, mine) and not can_open(doc, theirs)
    assert web(mine).read("home/employee/")["insurance"]["policies"][0]["card"] == doc.pk


# ------------------------------------------------------------ systems that already run

def test_migration_keeps_what_management_saw(w):
    from core.models import Role, RolePermission, UserRole

    m = importlib.import_module("core.migrations.0006_more_scopes")
    role = Role.objects.get(key="management")
    RolePermission.objects.update_or_create(role=role, resource="dashboard.workforce", action="view", defaults={"scope": "all"})
    free, limited = w.user(None, "management"), w.user(None, "management", companies=[w.company])
    UserRole.objects.filter(user__in=[free, limited]).update(all_companies=False)

    class Editor:
        class connection:
            alias = "default"

    m.management_by_company(apps, Editor)
    assert RolePermission.objects.get(role=role, resource="dashboard.workforce", action="view").scope == "scope"
    assert UserRole.objects.get(user=free).all_companies and not UserRole.objects.get(user=limited).all_companies


def test_new_roles_arrive_on_a_running_system_and_changed_ones_stay(db):
    from core.models import Role, RolePermission
    from seed import system

    Role.objects.get(key="team_lead").delete()
    RolePermission.objects.filter(role__key="manager", resource="goals").delete()
    system.run()
    assert RolePermission.objects.filter(role__key="team_lead", resource="employees", scope="direct").exists()
    assert not RolePermission.objects.filter(role__key="manager", resource="goals").exists()


def test_menu_document_matches_the_menus():
    text = (Path(__file__).resolve().parents[2] / "docs" / "MENUS.md").read_text()
    for section in ("Talent acquisition", "People", "Time and attendance"):
        assert f"## {section}" in text


@practice
def test_demo_accounts_show_different_first_screens(as_role):
    keys = {role: frozenset(as_role(role).get(f"/api/home/{role}/").json()) for role in ROLES}
    assert len(set(keys.values())) == len(ROLES)
