"""Blueprint sections 4, 6 and 29 to 32: workflow, automation, KPIs, dashboards, reports, letters, policies, forms and data protection."""
import datetime
import decimal

import pytest
from django.utils import timezone

from core.dates import DAY, at
from core.models import AutomationRule, AutomationRun, Letter, LetterTemplate, Notification, WorkflowDefinition, WorkflowTask

from .test_growth import do, team  # noqa: F401

pytestmark = [pytest.mark.django_db(databases=["default", "practice"]), pytest.mark.usefixtures("fresh")]
D = datetime.date
D_ = decimal.Decimal


# ------------------------------------------------------------ automation: every rule of the blueprint, with its real effect


def fired(key, obj=None):
    runs = AutomationRun.objects.filter(rule__key=key)
    if obj is not None:
        runs = runs.filter(object_id=str(obj.pk))
    assert runs.exists(), f"{key} did not run"
    assert all(r.ok for r in runs), [r.detail for r in runs]
    return runs


def got(user, text):
    return Notification.objects.filter(user=user, title__icontains=text).exists()


def scan(day=None):
    from core.automation import scan as go

    return go(day or timezone.localdate())


@pytest.fixture
def cast(w):
    boss = w.employee()
    e = w.employee(manager=boss, joined=D(2020, 1, 1))
    return e, w.user(e, "employee"), w.user(boss, "manager", "employee"), w.user(None, "hr_exec", everywhere=True)


def test_rule_probation_ending(w, cast, today):
    e, me, boss, hr = cast
    type(e).objects.filter(pk=e.pk).update(probation_end=today + 20 * DAY, confirmed_on=None)
    scan()
    fired("probation-expiry", e)
    assert got(boss, "Probation of") and got(hr, "Probation of") and not got(w.approver, "Overdue: Probation")
    n = Notification.objects.filter(user=boss).count()
    scan()
    assert Notification.objects.filter(user=boss).count() == n  # the same day never repeats a reminder
    scan(today + 16 * DAY)  # 26 days after the first one it goes up to the HR head
    assert got(w.approver, "Overdue: Probation")


def test_rule_contract_and_document_ending(w, cast, today):
    from core.models import Document
    from org.models import DocumentType
    from people.models import Contract, EmployeeDocument

    e, me, boss, hr = cast
    c = Contract.objects.create(employee=e, kind="fixed_term", start=today - 300 * DAY, end=today + 25 * DAY, status="approved")
    f = Document.objects.create(name="p.png", file="p.png", size=1, content_type="image/png", sha256="0" * 64)
    d = EmployeeDocument.objects.create(employee=e, type=DocumentType.objects.get(code="PASSPORT"), file=f, expires_on=today + 25 * DAY)
    scan()
    fired("contract-expiry", c)
    fired("document-expiry", d)
    assert got(hr, "The contract of") and got(me, "A document of")


def test_rules_for_attendance(w, cast, today):
    from workforce.engine import calculate
    from workforce.models import Punch, Regularisation

    e, me, boss, hr = cast
    day = today - DAY
    while day.weekday() == 6:
        day -= DAY
    Punch.objects.create(employee=e, at=at(day, datetime.time(9), "Asia/Kolkata"), direction="in", source="web")
    calculate([e.pk], day, day)
    r = Regularisation.objects.create(employee=e, date=day, reason="Forgot", status="pending")
    Regularisation.objects.filter(pk=r.pk).update(created_at=timezone.now() - 7 * DAY)
    scan(today)
    fired("missing-punch")
    fired("regularisation-overdue", r)
    assert got(me, "A punch is missing") and got(boss, "is overdue") and got(hr, "Overdue: An attendance correction")


def test_rule_leave_credit_on_the_first_of_the_month(w, cast):
    from workforce.models import LeaveLedger

    scan(D(2026, 11, 1))
    fired("leave-accrual")
    assert LeaveLedger.objects.filter(employee=cast[0], kind="accrual").exists() or "credits" in fired("leave-accrual").first().detail


def test_rule_overtime_threshold(web, w, cast, today):
    from core.automation import emit
    from workforce.models import OvertimeRequest

    e, me, boss, hr = cast
    o = OvertimeRequest.objects.create(employee=e, date=today, hours=2, reason="Work", status="approved")
    emit("overtime.approved", o, month_hours=20)
    assert not AutomationRun.objects.filter(rule__key="overtime-threshold").exists()
    emit("overtime.approved", o, month_hours=41)
    fired("overtime-threshold", o)
    assert got(boss, "41 overtime hours") and got(hr, "41 overtime hours")


def test_rules_for_leave_payroll_and_payment(web, w, cast, today):
    from payroll.models import PayrollRun, SalaryPayment
    from workforce.models import LeaveLedger, LeaveRequest

    e, me, boss, hr = cast
    LeaveLedger.objects.create(employee=e, leave_type=w.leave, date=today - DAY, days=5, kind="opening")
    day = today + DAY
    while day.weekday() == 6:
        day += DAY
    x = web(me).send("post", "r/leave-requests/", {"employee": e.pk, "leave_type": w.leave.pk, "start": str(day), "end": str(day), "reason": "Home"})
    from payroll.models import PayCycle
    from payroll.resources import period_for

    cycle = e.pay_cycle
    assert PayCycle.objects.filter(pk=cycle.pk, active=True).exists()
    end = period_for(cycle, today)[1] + DAY * cycle.cutoff_days
    scan(end - 2 * DAY)
    fired("payroll-cutoff")
    assert got(boss, "Payroll closes on") and not got(boss, "{{")
    b = web(boss)
    b.send("post", f"approvals/{b.read('approvals/')['results'][0]['id']}/", {"decision": "approved"})
    fired("leave-approved", LeaveRequest.objects.get(pk=x["id"]))
    assert got(me, "Your leave from")
    for p in type(e).objects.all():
        w.attend(p, D(2026, 11, 1), D(2026, 11, 30))
    run = w.lock(w.run(D(2026, 11, 1), D(2026, 11, 30)))
    fired("payroll-lock", run)
    run.payslips.update(published_at=None) if hasattr(run.payslips.model, "published_at") else None
    pay = web(w.preparer)
    pay.post(f"/api/payroll/{run.pk}/bank-file/", {}, content_type="application/json")
    for s in SalaryPayment.objects.filter(payslip__run=run):
        pay.send("post", f"r/payments/{s.pk}/do/paid/", {"reference": "UTR", "paid_on": "2026-11-30"})
    from payroll.process import finish_payment

    finish_payment(PayrollRun.objects.get(pk=run.pk))
    fired("payslip-publish", run)
    assert web(me).read("my/pay/")


def test_rules_for_deadlines(web, w, cast, today):
    from contractors.models import Contractor, WorkOrder
    from payroll.models import BenefitScheme, ComplianceItem, Settlement
    from policies.models import Policy
    from relations.models import Case
    from separation.models import ExitCase
    from talent.models import Interview

    e, me, boss, hr = cast
    c = ComplianceItem.objects.create(name="PF return", law="pf", company=w.company, due=today + 5 * DAY, owner=w.preparer)
    x = ExitCase.objects.create(employee=boss.employee, kind="resignation", status="cancelled", notice_given_on=today - 60 * DAY, last_day=today - 20 * DAY)
    s = Settlement.objects.create(exit=x, employee=boss.employee, due=today - 5 * DAY)
    k = Contractor.objects.create(name="Site Workers", code="C1", licence_expiry=today + 10 * DAY)
    o = WorkOrder.objects.create(contractor=k, company=w.company, site=w.site, number="WO1", start=today - 100 * DAY, end=today + 10 * DAY, status="active")
    b = BenefitScheme.objects.create(name="Group medical", kind="medical_insurance", renews_on=today + 30 * DAY)
    p = Policy.objects.create(code="LV", title="Leave", body="# Leave", effective_from=today - 300 * DAY, review_on=today + 20 * DAY, published=True)
    g = Case.objects.create(kind="disciplinary", title="Secret title", description="x", about=e, due=today + DAY)
    Interview.objects.none()
    scan()
    scan(today + 5 * DAY)
    for key, obj in {"statutory-deadline": c, "settlement-overdue": s, "workorder-expiry": o, "contractor-licence": k, "insurance-renewal": b, "policy-review": p, "case-due": g}.items():
        fired(key, obj)
    assert got(w.preparer, "PF return is due") and got(w.preparer, "The final settlement of") and got(w.approver, "is due for review")
    assert not Notification.objects.filter(title__icontains="Secret title").exists()


def test_rules_for_wishes(w, cast, today):
    from engagement.models import Announcement

    e, *_ = cast
    type(e).objects.filter(pk=e.pk).update(birth_date=today.replace(year=1990, day=min(today.day, 28)), joined_on=today.replace(year=2020, day=min(today.day, 28)))
    scan(today.replace(day=min(today.day, 28)))
    fired("birthday", e)
    fired("anniversary", e)
    titles = list(Announcement.objects.filter(kind="celebration").values_list("title", flat=True))
    assert any("birthday" in t for t in titles) and any("anniversary" in t for t in titles)


def test_rules_for_training(w, cast, today):
    from performance.models import Course, Enrolment

    e, me, boss, hr = cast
    c = Course.objects.create(code="S1", name="Safety", mandatory=True, validity_months=12)
    old = Enrolment.objects.create(employee=e, course=c, status="approved", completed_on=today - 340 * DAY, expires_on=today + 20 * DAY)
    c2 = Course.objects.create(code="S2", name="Fire", mandatory=True)
    late = Enrolment.objects.create(employee=e, course=c2, status="approved", due=today - 3 * DAY)
    scan()
    fired("certificate-expiry", old)
    fired("training-overdue", late)
    assert Enrolment.objects.filter(employee=e, course=c, completed_on__isnull=True).count() == 1 and got(boss, "Mandatory training")


def test_rules_for_leaving(w, cast, today):
    from core.models import Checklist, User
    from people.models import Employee
    from separation.models import ExitCase

    e, me, boss, hr = cast
    x = ExitCase.objects.create(employee=e, kind="resignation", status="approved", notice_given_on=today - 40 * DAY, last_day=today - DAY)
    from core.automation import emit

    emit("exit.approved", x)
    fired("exit-checklist", x)
    assert Checklist.objects.filter(employee=e, kind__in=["exit_clearance", "handover"]).count() == 2
    scan()
    fired("last-day", x)
    assert not User.objects.get(pk=me.pk).is_active and Employee.objects.get(pk=e.pk).status == "separated"


def test_hr_edits_a_rule_without_code(web, w, head, cast, today):
    e, me, boss, hr = cast
    type(e).objects.filter(pk=e.pk).update(probation_end=today + 50 * DAY, confirmed_on=None)
    r = AutomationRule.objects.get(key="probation-expiry")
    scan()
    assert not AutomationRun.objects.filter(rule=r).exists()
    head.send("patch", f"r/automation-rules/{r.pk}/", {"offset_days": 60, "recipients": ["role:payroll"], "subject": "Look at {{ employee_name }}", "conditions": [{"field": "grade.code", "op": "eq", "value": "G1"}]})
    scan()
    fired("probation-expiry", e)
    assert got(w.preparer, f"Look at {e.name}") and not got(boss, "Look at")
    web(hr).send("patch", f"r/automation-rules/{r.pk}/", {"active": False}, want=404)
    head.send("patch", f"r/automation-rules/{r.pk}/", {"trigger": "nothing"}, want=400)


# ------------------------------------------------------------ approvals


def ask(web, w, cast, today, n=1):
    e, me, *_ = cast
    from workforce.models import LeaveLedger

    LeaveLedger.objects.get_or_create(employee=e, leave_type=w.leave, date=D(2026, 1, 1), kind="opening", defaults={"days": 20})
    day = today + n * DAY
    while day.weekday() == 6:
        day += DAY
    return web(me).send("post", "r/leave-requests/", {"employee": e.pk, "leave_type": w.leave.pk, "start": str(day), "end": str(day), "reason": "Home"})


def test_a_workflow_with_conditions_people_return_reject_withdraw(web, w, head, cast, today):
    from core.models import Role

    e, me, boss, hr = cast
    WorkflowDefinition.objects.filter(key="leave").update(active=False)
    d = head.send("post", "r/workflows/", {"key": "leave", "name": "Leave at this company", "company": w.company.pk, "conditions": [], "priority": 1, "active": True})
    for order, x in enumerate([{"name": "Manager", "approver_type": "manager"}, {"name": "HR", "approver_type": "role", "role": Role.objects.get(key="hr_exec").pk}, {"name": "Named person", "approver_type": "person", "person": w.preparer.pk},
                               {"name": "Long leave", "approver_type": "role", "role": Role.objects.get(key="hr_head").pk, "conditions": [{"field": "days", "op": "gt", "value": 5}]}], 1):
        head.send("post", "r/workflow-steps/", {"definition": d["id"], "order": order, "sla_hours": 24, **x})
    head.send("post", "r/workflow-steps/", {"definition": d["id"], "order": 9, "name": "Nobody", "approver_type": "role"}, want=400)
    x = ask(web, w, cast, today)
    b, h, p = web(boss), web(hr), web(w.preparer)
    first = b.read("approvals/")["results"][0]
    b.send("post", f"approvals/{first['id']}/", {"decision": "returned"}, want=400)  # needs a comment
    b.send("post", f"approvals/{first['id']}/", {"decision": "returned", "comment": "Which day?"})
    assert web(me).read(f"r/leave-requests/{x['id']}/")["status"] == "returned"
    web(me).send("post", f"r/leave-requests/{x['id']}/do/submit/")
    for c in (b, h, p):
        t = c.read("approvals/")["results"]
        assert len(t) == 1
        c.send("post", f"approvals/{t[0]['id']}/", {"decision": "approved", "comment": "Yes"})
    r = web(me).read(f"r/leave-requests/{x['id']}/")
    assert r["status"] == "approved" and [s["name"] for s in r["_workflow"][-1]["steps"]] in (["Manager", "HR", "Named person"], ["Manager", "HR", "Named person"][:3])
    y = ask(web, w, cast, today, 3)
    t = b.read("approvals/")["results"][0]
    h.send("post", f"approvals/{t['id']}/", {"decision": "approved"}, want=404)
    b.send("post", f"approvals/{t['id']}/", {"decision": "rejected", "comment": "Audit that day"})
    assert web(me).read(f"r/leave-requests/{y['id']}/")["status"] == "rejected"
    z = ask(web, w, cast, today, 5)
    web(me).send("post", f"r/leave-requests/{z['id']}/do/withdraw/")
    assert b.read("approvals/")["count"] == 0


def test_delegation_time_limits_and_bulk_decisions(web, w, cast, today):
    from core.workflow import escalate_overdue

    e, me, boss, hr = cast
    peer = w.user(w.employee(), "manager", "employee")
    ask(web, w, cast, today)
    ask(web, w, cast, today, 3)
    web(boss).send("post", "r/delegations/", {"delegate": peer.pk, "start": str(today), "end": str(today)})
    rows = web(peer).read("approvals/")["results"]
    assert len(rows) == 2
    web(peer).send("post", "approvals/bulk/", {"ids": [rows[0]["id"]]})
    assert WorkflowTask.objects.get(pk=rows[0]["id"]).on_behalf_of == boss
    WorkflowTask.objects.filter(pk=rows[1]["id"]).update(due_at=timezone.now() - DAY)
    assert escalate_overdue() == 1 and escalate_overdue() == 0
    assert WorkflowTask.objects.get(pk=rows[1]["id"]).status == "open"  # it never decides by itself


# ------------------------------------------------------------ letters and policies


def test_every_letter_template_makes_a_pdf(w, cast, today):
    from core.letters import issue, pdf

    e, *_ = cast
    keys = sorted(set(LetterTemplate.objects.filter(active=True).values_list("key", flat=True)))
    assert len(keys) >= 20
    for k in keys:
        n = issue(k, employee=e, user=w.approver, extra={"last_day": today, "respond_by": today, "details": "Details"})
        assert "{{" not in n.html and n.number, k
    assert pdf(n)[:4] == b"%PDF"


def test_letters_are_versioned_signed_and_revoked(web, w, head, cast):
    e, me, *_ = cast
    t = LetterTemplate.objects.filter(active=True, requires_signature=True).exclude(key__in=["offer", "appointment", "salary-revision", "settlement"]).first()
    a = head.send("post", "r/letters/do/issue/", {"employee": e.pk, "template": t.pk, "draft": False})
    n = Letter.objects.get(employee=e)
    assert a["open"] == f"/letter/{n.pk}"
    head.send("patch", f"r/letter-templates/{t.pk}/", {"subject": "Changed"}, want=409)  # used, so it is fixed
    v = head.send("post", f"r/letter-templates/{t.pk}/do/new-version/")
    v2 = LetterTemplate.objects.filter(key=t.key).order_by("-version").first()
    assert v["open"].endswith(str(v2.pk)) and v2.version == t.version + 1
    head.send("patch", f"r/letter-templates/{v2.pk}/", {"body": "<p>New {{ employee_name }}</p><script>alert(1)</script>"})
    head.send("post", f"r/letter-templates/{v2.pk}/do/activate/")
    v2.refresh_from_db()
    assert "<script" not in v2.body
    m = web(me)
    head.send("post", f"r/letters/{n.pk}/do/sign/", {"name": "The HR head"}, want=403)  # nobody signs for somebody else
    m.send("post", f"r/letters/{n.pk}/do/sign/", {"name": e.name})
    do(m, "letters", n.pk, "acknowledge")
    assert m.read(f"letters/{n.pk}/pdf/")[:4] == b"%PDF"
    do(head, "letters", n.pk, "revoke")
    n.refresh_from_db()
    assert n.status == "revoked"


def test_a_policy_from_draft_to_acknowledged_versions(web, w, hr, head, ok, cast, today):
    from ai.models import Chunk
    from policies.models import Policy

    e, me, *_ = cast
    m = web(me)
    p = hr.send("post", "r/policies/", {"code": "TRV", "title": "Travel policy", "body": "# Trains\nBook second class.", "effective_from": str(today), "needs_acknowledgement": True, "category": "Travel"})
    assert m.read("r/policies/")["count"] == 0
    hr.send("post", f"r/policies/{p['id']}/do/submit/")
    ok("policies", p["id"])
    assert m.read("r/policies/?q=second")["count"] == 1
    do(m, "policies", p["id"], "acknowledge")
    assert hr.read(f"r/policies/{p['id']}/")["acknowledged"] == 1
    n = do(hr, "policies", p["id"], "new-version", change_note="Flights allowed", effective_from=str(today))
    v2 = Policy.objects.get(code="TRV", version=2)
    assert n["open"] == f"/r/policies/{v2.pk}"
    hr.send("patch", f"r/policies/{v2.pk}/", {"body": "# Flights\nBook economy."})
    hr.send("post", f"r/policies/{v2.pk}/do/submit/")
    ok("policies", v2.pk)
    assert [x["version"] for x in m.read("r/policies/")["results"]] == [2]
    assert Chunk.objects.filter(text__contains="economy").exists() and not Chunk.objects.filter(text__contains="second class").exists()


# ------------------------------------------------------------ numbers


def test_kpis_with_figures_worked_out_by_hand(w, today):
    from analytics.kpis import KPIS, Scope, value
    from org.models import HeadcountPlan
    from people.models import Employee

    start, end = D(2026, 11, 1), D(2026, 11, 30)
    a, b, c, d = (w.employee(joined=D(2026, 1, 1)) for _ in range(4))
    # November 2026 has 25 working days without its five Sundays. One person is absent for 5 of them.
    for e in (a, b, c):
        w.attend(e, start, end)
    w.attend(d, start, end, absent=[D(2026, 11, x) for x in (2, 3, 4, 5, 6)])
    x = Scope(start, end)
    assert value("attendance_rate", x) == 95 and value("absenteeism_rate", x) == 5
    HeadcountPlan.objects.create(company=w.company, site=w.site, department=w.department, designation=w.designation, year="2026-27", approved=5, status="approved")
    assert value("manpower_utilization", x) == 80  # 4 of 5
    Employee.objects.filter(pk=a.pk).update(status="separated", left_on=D(2026, 11, 15))
    x = Scope(start, end)
    assert value("attrition_rate", x) == D_("28.6")  # one leaver; the average of 4 and 3 is 3.5
    assert value("retention_rate", x) == 75
    for k in KPIS:
        value(k, x)  # none of them fails without data
    assert len(KPIS) >= 26


DASHBOARDS = ["workforce", "manpower", "recruitment", "onboarding", "attendance", "leave", "payroll", "compliance", "performance", "training", "engagement", "helpdesk", "attrition", "exit", "cost", "executive"]


@pytest.mark.parametrize("key", DASHBOARDS)
def test_dashboards_show_live_numbers_with_filters(w, head, key):
    w.employee()
    r = head.read(f"dashboards/{key}/")
    assert r["cards"] and all(c["label"] for c in r["cards"])
    assert head.read(f"dashboards/{key}/?company={w.company.pk}")["cards"]


def test_monitoring_measures_and_escalates(w, head, today):
    from analytics.kpis import snapshot
    from core.models import MonitoringParameter

    e = w.employee()
    w.attend(e, today - 20 * DAY, today - DAY, absent=[today - n * DAY for n in range(1, 15)])
    p = MonitoringParameter.objects.filter(kpi="attendance_rate").first()
    head.send("patch", f"r/monitoring/{p.pk}/", {"escalate_to": w.preparer.pk, "target": 92})
    snapshot(today)
    p.refresh_from_db()
    assert p.status == "below_target" and p.actual < 92 and got(w.preparer, "is off target")
    assert MonitoringParameter.objects.count() >= 26


# ------------------------------------------------------------ reports, forms, search


def test_reports_from_builder_to_scheduled_copies(web, w, hr, today):
    from core import reports
    from core.models import ReportSchedule, User

    for _ in range(3):
        w.employee()
    d = {"resource": "employees", "columns": ["code", "first_name", "site"], "filters": [{"field": "status", "op": "eq", "value": "active"}]}
    r = hr.send("post", "reports/preview/", d)
    assert len(r["rows"]) == 3 and all("_" not in f for f in r["filters"])
    hr.send("post", "reports/preview/", {"resource": "employees", "columns": ["pan"]}, want=400)
    hr.send("post", "reports/preview/", {"resource": "cases", "columns": ["title"]}, want=400)
    g = hr.send("post", "reports/preview/", {"resource": "employees", "group_by": ["site"], "aggregates": [{"fn": "count"}]})
    assert g["rows"][0][1] == 3
    s = hr.send("post", "r/reports/", {"name": "People by site", "category": "People", **d, "shared": True})
    for fmt, start in (("xlsx", b"PK"), ("csv", b"\xef\xbb\xbf"), ("pdf", b"%PDF")):
        assert hr.get(f"/api/reports/{s['id']}/?format_={fmt}").content.startswith(start), fmt
    u = User.objects.get(pk=hr.read("me/")["id"])
    q = hr.send("post", "r/report-schedules/", {"report": s["id"], "recipient": u.pk, "frequency": "weekly", "format": "xlsx", "next_run": str(today)})
    reports.send_due(today)
    reports.send_due(today)
    assert ReportSchedule.objects.get(pk=q["id"]).next_run == today + 7 * DAY
    n = Notification.objects.get(user=u, category="report")  # one copy, kept inside the system
    assert b"".join(hr.get(f"/api{n.url}/"))[:2] == b"PK"


def test_custom_forms_with_approval(web, w, head, ok, cast):
    e, me, *_ = cast
    fields = [{"key": "size", "label": "Shoe size", "type": "number", "required": True}, {"key": "colour", "label": "Colour", "type": "choice", "options": ["Black", "Brown"]}]
    head.send("post", "r/forms/", {"name": "Bad", "fields": [{"key": "a", "type": "magic", "label": "x"}]}, want=400)
    f = head.send("post", "r/forms/", {"name": "Safety shoes", "fields": fields, "needs_approval": True})
    m = web(me)
    m.send("post", "r/form-submissions/", {"form": f["id"], "employee": e.pk, "answers": {"colour": "Black"}}, want=400)
    m.send("post", "r/form-submissions/", {"form": f["id"], "employee": e.pk, "answers": {"size": 9, "colour": "Red"}}, want=400)
    x = m.send("post", "r/form-submissions/", {"form": f["id"], "employee": e.pk, "answers": {"size": 9, "colour": "Black"}})
    ok("form-submissions", x["id"], cast[2])


def test_search_notifications_and_push(web, w, cast, head):
    from core.notify import notify

    e, me, *_ = cast
    assert e.code in str(head.read(f"search/?q={e.code}"))
    m = web(me)
    notify([me], "Hello", "There", "/leave", "request")
    n = m.read("notifications/")
    assert n["results"][0]["title"] == "Hello"
    m.send("post", "notifications/", {"ids": [n["results"][0]["id"]]})
    assert m.read("me/counts/")["notifications"] == 0
    m.send("post", "push/", {"endpoint": "http://127.0.0.1/x", "keys": {"p256dh": "a", "auth": "b"}}, want=400)


def test_audit_log_is_append_only_and_masked(w, head, hr, cast):
    from django.db import DatabaseError, connection, transaction

    from core.models import AuditLog

    e, *_ = cast
    hr.send("patch", f"r/employees/{e.pk}/", {"pan": "ABCDE9876K"})
    x = AuditLog.objects.filter(object_id=str(e.pk), model="people.Employee").order_by("-id").first()
    assert "pan" in x.changes and "ABCDE9876K" not in str(x.changes) and x.user and x.at
    for sql in ("UPDATE core_auditlog SET label='x' WHERE id=%s", "DELETE FROM core_auditlog WHERE id=%s"):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as c:
            c.execute(sql, [x.pk])


# ------------------------------------------------------------ data protection


def test_data_requests_export_correction_and_erasure(web, w, head, cast, today):
    from core.models import DataRequest

    e, me, *_ = cast
    m = web(me)
    assert m.get("/api/me/data/").status_code == 200
    r = m.send("post", "r/data-requests/", {"employee": e.pk, "kind": "correction", "detail": "My name is misspelt"})
    assert DataRequest.objects.get(pk=r["id"]).due > today and got(w.approver, "Data request from")
    do(head, "data-requests", r["id"], "complete", want=400)
    do(head, "data-requests", r["id"], "complete", outcome="Corrected")
    c = m.send("post", "r/data-requests/", {"employee": e.pk, "kind": "withdraw_consent"})
    do(head, "data-requests", c["id"], "complete", outcome="Face data")
    x = m.send("post", "r/data-requests/", {"employee": e.pk, "kind": "export"})
    assert head.get(f"/api/data-requests/{x['id']}/copy/").status_code == 200
    do(head, "data-requests", x["id"], "decline", reason="Sent already")


def test_retention_removes_only_what_a_rule_covers(w, head, today):
    from core import privacy
    from core.models import RetentionRule

    u = w.preparer
    Notification.objects.create(user=u, title="Old")
    Notification.objects.filter(title="Old").update(created_at=timezone.now() - 500 * DAY)
    Notification.objects.create(user=u, title="Recent")
    r = RetentionRule.objects.get(target="notifications")
    privacy.run_all(today)
    assert Notification.objects.filter(title="Old").exists()  # rules start switched off
    assert "1 records" in do(head, "retention-rules", r.pk, "preview")["detail"]
    head.send("patch", f"r/retention-rules/{r.pk}/", {"active": True})
    privacy.run_all(today)
    assert not Notification.objects.filter(title="Old").exists() and Notification.objects.filter(title="Recent").exists()


# ------------------------------------------------------------ administration and help


def test_users_roles_and_sessions(web, w, today):
    from core.models import Role

    a = web(w.user(None, "sysadmin"))
    e = w.employee()
    u = a.send("post", "r/users/", {"username": "Test.Person", "full_name": "Test Person", "employee": e.pk, "is_active": True})
    a.send("post", "r/user-roles/", {"user": u["id"], "role": Role.objects.get(key="manager").pk, "companies": [w.company.pk]})
    p = do(a, "users", u["id"], "reset-password")["detail"].split(": ")[1].split(".")[0]
    c = web()
    c.send("post", "auth/login/", {"username": "test.person", "password": p})
    assert c.read("auth/state/")
    assert "1 sessions" in do(a, "users", u["id"], "end-sessions")["detail"]
    assert c.get("/api/me/").status_code in (401, 403)
    assert "accounts were created" in a.send("post", "r/users/do/create-accounts/", {"company": w.company.pk})["detail"]
    a.read("r/salaries/", want=403)


def test_the_permission_matrix_can_be_edited_and_takes_effect(web, w, cast):
    a, me = web(w.approver), cast[1]
    m = web(me)
    m.read("r/suggestions/")
    grid = a.read("permissions/")
    assert grid["roles"] and grid["resources"]
    a.send("put", "permissions/", {"role": "employee", "resource": "suggestions", "action": "view", "scope": ""})
    assert m.get("/api/r/suggestions/").status_code == 403


def test_help_guides_can_be_edited(web, w, head, cast):
    from core.models import Guide

    m = web(cast[1])
    g = m.read("guide/?screen=home/employee&role=employee")
    assert g["purpose"] and g["steps"]
    x = Guide.objects.get(screen="home/employee")
    head.send("patch", f"r/guides/{x.pk}/", {"purpose": "A new purpose"})
    assert m.read("guide/?screen=home/employee&role=employee")["purpose"] == "A new purpose"
    assert any("purpose" in str(r) for r in m.read("help/?q=new purpose"))
    assert m.read("setup-tasks/")


def test_no_mail_leaves_while_invented_data_is_created(w, mailoutbox):
    from core.models import User
    from core.notify import inside_only, notify

    u = w.user(None, "hr_exec", everywhere=True)
    User.objects.filter(pk=u.pk).update(email="someone@example.com")
    t = inside_only.set(True)
    notify([u], "Hidden")
    inside_only.reset(t)
    assert not mailoutbox and Notification.objects.filter(user=u, title="Hidden").exists()
    notify([u], "Open")
    assert [m.subject for m in mailoutbox] == ["Open"]


def test_mail_works_again_after_invented_data_was_made(monkeypatch, db, mailoutbox):
    """The background worker makes practice data and then goes on with its normal work."""
    from django.core.mail import send_mail
    from django.core.management import call_command

    from core.notify import inside_only
    from seed import demo, system

    seen = []

    def fill(self):
        send_mail("To an invented person", "", None, ["a@example.com"])
        seen.append(inside_only.get())
        raise RuntimeError("stop here")

    monkeypatch.setattr(system, "run", lambda: None)
    monkeypatch.setattr(demo.Demo, "run", fill)
    with pytest.raises(RuntimeError, match="stop here"):
        call_command("seed_demo", size=60, verbosity=0)
    assert seen == [True] and not mailoutbox and inside_only.get() is False
    send_mail("To a real person", "", None, ["b@example.com"])
    assert [m.subject for m in mailoutbox] == ["To a real person"]

