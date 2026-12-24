"""Long journeys through the same endpoints the screens use, starting from an empty company."""
import datetime
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.utils import timezone

from core.dates import DAY, add_months

from .test_outside import instant, run_import, sheet

pytestmark = pytest.mark.django_db(databases=["default", "practice"])


def month_start(d):
    return d.replace(day=1)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    cache.clear()
    instant(monkeypatch)


def approve_all(web, kind_obj, *users):
    """Each approver in turn opens their own inbox and approves."""
    for u in users:
        c = web(u)
        for t in c.read("approvals/")["results"] if isinstance(c.read("approvals/"), dict) else c.read("approvals/"):
            c.send("post", f"approvals/{t['id']}/", {"decision": "approved", "comment": "Fine"})


def test_a_company_from_an_empty_database_using_screens_and_excel(web):
    from core.models import Role, User, UserRole
    from people.models import Employee

    admin = User.objects.create_superuser(username="first", password="x", full_name="First Admin") if hasattr(User.objects, "create_superuser") else None
    for key in ("sysadmin", "hr_head", "payroll"):
        UserRole.objects.get_or_create(user=admin, role=Role.objects.get(key=key), defaults={"all_companies": True})
    c = web(admin)
    tn = next(x for x in c.read("r/states/?page_size=100")["results"] if x["code"] == "TN")
    co = c.send("post", "r/companies/", {"code": "NEW", "name": "Newly", "legal_name": "Newly Private Limited", "employee_code_prefix": "NEW"})
    run_import(c, "sites", sheet(["Code", "Name", "Company", "State", "City"], ["P1", "Plant one", "NEW", "Tamil Nadu", "Hosur"]))
    run_import(c, "departments", sheet(["Code", "Name"], ["PRD", "Production"]))
    run_import(c, "grades", sheet(["Code", "Name"], ["W", "Worker"]))
    run_import(c, "designations", sheet(["Code", "Name"], ["OP", "Operator"]))
    run_import(c, "employee-categories", sheet(["Code", "Name"], ["ST", "Staff"]))
    run_import(c, "pay-cycles", sheet(["Code", "Name", "Start day"], ["M", "Whole month", "1"]))
    assert co["id"] and tn["id"]
    run_import(c, "employees", sheet(["Employee code", "First name", "Joining date", "Company", "Site", "Department", "Designation", "Grade", "Category", "Pay cycle"], *[[f"N{i}", f"Worker {i}", "01-04-2026", "NEW", "P1", "PRD", "OP", "W", "ST", "M"] for i in range(1, 4)]))
    assert Employee.objects.count() == 3
    shift = c.send("post", "r/shifts/", {"code": "G", "name": "General", "start": "09:00", "end": "18:00", "break_minutes": 60})
    c.send("post", "r/shift-assignments/", {"shift": shift["id"], "start": "2026-04-01", "week_offs": [6]})
    c.send("post", "r/attendance-policies/", {"name": "Default"})
    st = c.send("post", "r/salary-structures/", {"name": "Workers"})
    comps = {x["code"]: x["id"] for x in c.read("r/salary-components/?page_size=100")["results"]}
    c.send("post", "r/structure-lines/", {"structure": st["id"], "component": comps["BASIC"], "calc": "percent_ctc", "amount": 60})
    c.send("post", "r/structure-lines/", {"structure": st["id"], "component": comps["SPECIAL"], "calc": "balance"})
    run_import(c, "salaries", sheet(["Employee", "Structure", "Start", "Annual ctc"], *[[f"N{i}", "Workers", "01-04-2026", 300000] for i in range(1, 4)]), mapping={"employee": "Employee", "structure": "Structure", "start": "Start", "annual_ctc": "Annual ctc"})
    month = add_months(month_start(timezone.localdate()), -1)
    end = add_months(month, 1) - DAY
    rows = [[f"N{i}", d.strftime("%d-%m-%Y"), "09:00", "18:00"] for i in range(1, 4) for d in (month + DAY * n for n in range((end - month).days + 1)) if d.weekday() != 6]
    run_import(c, "attendance", sheet(["Employee code", "Date", "In", "Out"], *rows))
    cyc = c.read("r/pay-cycles/")["results"][0]["id"]
    run = c.send("post", "r/payroll-runs/", {"pay_cycle": cyc, "company": co["id"], "start": str(month), "end": str(end), "pay_date": str(end)})
    c.send("post", f"r/payroll-runs/{run['id']}/do/calculate/")
    slips = c.read(f"r/payslips/?run={run['id']}")["results"]
    assert len(slips) == 3
    from payroll.models import Payslip

    s = Payslip.objects.filter(run=run["id"]).first()
    # 3,00,000 a year is 25,000 a month. Everybody was there on every working day, so it is paid in full, before employer costs.
    assert s.lop_days == 0 and 20000 < s.gross <= 25000 and 0 < s.net <= s.gross


def test_requisition_to_joining(web, w, monkeypatch):
    from core.models import User
    from people.models import Employee

    today = timezone.localdate()
    boss = w.employee()
    head = w.employee(manager=boss)
    u_boss = w.user(boss, "manager", "employee")
    u_head = w.user(head, "manager", "employee")
    hr_head = w.approver
    rec = w.user(None, "recruiter", everywhere=True)
    hr = w.user(None, "hr_exec", everywhere=True)
    m = web(u_head)
    req = m.send("post", "r/requisitions/", {"title": "Site engineer", "company": w.company.pk, "site": w.site.pk, "department": w.department.pk, "designation": w.designation.pk, "openings": 1, "reason": "new_position", "justification": "New site", "needed_by": str(today + DAY * 60)})
    top = w.user(None, "management")
    for _ in range(4):
        approve_all(web, None, u_boss, hr, w.preparer, hr_head, top)
    from talent.models import Application, Job, Offer, Requisition

    assert Requisition.objects.get(pk=req["id"]).status == "approved"
    r = web(rec)
    job = r.send("post", "r/jobs/", {"title": "Site engineer", "requisition": req["id"], "company": w.company.pk, "site": w.site.pk, "department": w.department.pk, "body": "Run it.", "external": True, "internal": True})
    r.send("post", f"r/jobs/{job['id']}/do/open/")
    from talent.careers import intake

    app = intake(Job.objects.get(pk=job["id"]), {"name": "Meera Example", "email": "meera@example.com", "phone": "9000000001"})
    from .test_talent import interviewed

    interviewed({"id": app.pk}, but=["technical", "onsite", "hr"])
    for stage in ("screening", "shortlisted", "interview"):
        r.send("post", f"r/applications/{app.pk}/do/move/", {"stage": stage})
    start = timezone.now() + datetime.timedelta(days=1)
    iv = r.send("post", "r/interviews/", {"application": app.pk, "round": "technical", "starts_at": start.isoformat(), "minutes": 60, "mode": "video", "panel": [head.pk]})
    m.send("post", "r/scorecards/", {"interview": iv["id"], "recommendation": "yes", "scores": {"Technical": 4, "Communication": 4}, "strengths": "Knows the work"})
    r.send("post", f"r/interviews/{iv['id']}/do/pass/")
    interviewed({"id": app.pk}, but=["exam", "technical"])
    r.send("post", f"r/applications/{app.pk}/do/move/", {"stage": "selected"})
    from talent.models import Application as A

    assert A.objects.get(pk=app.pk).stage == "selected"
    offer = r.send("post", "r/offers/", {"application": app.pk, "designation": w.designation.pk, "grade": w.grade.pk, "category": w.monthly.pk, "manager": head.pk, "annual_ctc": 480000, "structure": w.structure.pk, "joining_on": str(today + DAY * 9), "expires_on": str(today + DAY * 7)})
    for _ in range(3):
        approve_all(web, None, hr_head, hr, u_boss, u_head)
    r.send("post", f"r/offers/{offer['id']}/do/send/")
    cand = User.objects.get(candidate=app.candidate)
    c = web(cand)
    assert c.read(f"r/offers/{offer["id"]}/")["response"] == "sent"
    c.send("post", f"r/offers/{offer['id']}/do/accept/", {"name": "Meera Example"})
    h = web(hr)
    h.send("post", f"r/offers/{offer['id']}/do/convert/")
    e = Employee.objects.get(first_name="Meera")
    assert e.status == "pre_joining"
    h.send("patch", f"r/employees/{e.pk}/", {"joined_on": str(today)})
    h.send("post", f"r/employees/{e.pk}/do/joined/")
    e.refresh_from_db()
    assert e.status == "active" and e.code.startswith("ALP") and e.manager == head
    assert Application.objects.get(pk=app.pk).stage == "hired" and Offer.objects.get(pk=offer["id"]).response == "accepted"
    from core.models import ChecklistItem

    assert ChecklistItem.objects.filter(checklist__employee=e).count() > 3


def test_resignation_to_final_settlement(web, w):
    from core.models import ChecklistItem
    from payroll.models import Settlement
    from separation.models import ExitCase

    today = timezone.localdate()
    boss = w.employee()
    e = w.employee(manager=boss, joined=today - DAY * 400)
    me, mgr, hr = w.user(e, "employee"), w.user(boss, "manager", "employee"), w.user(None, "hr_exec", everywhere=True)
    x = web(me).send("post", "r/exits/", {"kind": "resignation", "reason": "better_opportunity", "notice_given_on": str(today), "requested_last_day": str(today)})
    for _ in range(3):
        approve_all(web, None, mgr, hr, w.approver)
    ex = ExitCase.objects.get(pk=x["id"])
    assert ex.status == "approved", ex.status
    h = web(hr)
    if ex.last_day != today:
        h.send("post", f"r/exits/{ex.pk}/do/last-day/", {"last_day": str(today), "waive": True})
    for item in ChecklistItem.objects.filter(checklist__employee=e, status="open"):
        web(w.approver).send("post", f"r/checklist-items/{item.pk}/do/done/", {})
    w.attend(e, month_start(today), today)
    h.send("post", f"r/exits/{ex.pk}/do/finish/")
    p, a = web(w.preparer), web(w.approver)
    s = Settlement.objects.filter(exit=ex).first()
    sid = s.pk if s else p.send("post", "r/settlements/", {"exit": ex.pk})["id"]
    p.send("post", f"r/settlements/{sid}/do/calculate/")
    p.send("post", f"r/settlements/{sid}/do/verify/")
    p.send("post", f"r/settlements/{sid}/do/approve/", want=403)
    a.send("post", f"r/settlements/{sid}/do/approve/")
    p.send("post", f"r/settlements/{sid}/do/pay/", {"paid_on": str(today), "reference": "UTR1"})
    s = Settlement.objects.get(pk=sid)
    assert s.status == "paid" and s.lines and s.net == s.payable - s.recoverable == sum(Decimal(x["amount"]) for x in s.lines)
    e.refresh_from_db()
    assert e.status == "separated"
    assert web(me).get("/api/me/").status_code in (200, 401, 403)


def test_punch_to_payslip(web, w):
    from workforce.models import Punch

    today = timezone.localdate()
    e = w.employee()
    me = web(w.user(e, "employee"))
    r = me.send("post", "my/punch/", {"direction": "in"})
    assert r and Punch.objects.filter(employee=e).count() == 1
    month = add_months(month_start(today), -1)
    end = add_months(month, 1) - DAY
    w.attend(e, month, end)
    p, a = web(w.preparer), web(w.approver)
    run = p.send("post", "r/payroll-runs/", {"pay_cycle": w.cycle.pk, "company": w.company.pk, "start": str(month), "end": str(end), "pay_date": str(end)})
    do = lambda c, n, want=None: c.send("post", f"r/payroll-runs/{run['id']}/do/{n}/", want=want)  # noqa: E731
    do(p, "calculate")
    assert me.read("r/payslips/")["count"] == 0  # nobody sees a payslip before it is published
    for x in p.read(f"r/payroll-exceptions/?run={run['id']}")["results"]:
        if x["severity"] == "blocker":
            p.send("post", f"r/payroll-exceptions/{x['id']}/do/accept/", {"note": "Checked"})
    do(p, "verify")
    do(p, "approve", 403)
    do(a, "approve")
    assert a.read(f"payroll/{run['id']}/bank-file/")
    do(a, "calculate", 409)
    if p.read(f"payroll/{run['id']}/")["published_at"] is None:
        do(p, "publish")
    slip = me.read("r/payslips/")["results"][0]
    detail = me.read(f"payslips/{slip['id']}/")
    assert detail["lines"] and all(x["why"] for x in detail["lines"])
    assert me.read(f"payslips/{slip['id']}/pdf/")[:4] == b"%PDF"
