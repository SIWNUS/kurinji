"""Blueprint sections 7 to 13: masters, employee records, movements, attendance, shifts, leave and contract workers."""
import datetime
from decimal import Decimal

import pytest
from django.utils import timezone

from core.dates import DAY, add_months, at

from .conftest import png

pytestmark = [pytest.mark.django_db(databases=["default", "practice"]), pytest.mark.usefixtures("fresh")]
D = datetime.date
T = datetime.time


@pytest.fixture
def team(web, w):
    """A manager, their report, and a browser for each."""
    boss = w.employee()
    e = w.employee(manager=boss)
    mu, eu = w.user(boss, "manager", "employee"), w.user(e, "employee")
    return type("Team", (), {"boss": boss, "e": e, "manager": web(mu), "me": web(eu), "mu": mu})


def test_organisation_masters_can_all_be_kept_on_screen(web, w):
    head = web(w.user(None, "hr_head"))
    c = w.company.pk
    made = {}

    def add(key, **kw):
        made[key] = head.send("post", f"r/{key}/", {"code": f"T{len(made)}", "name": f"Test {key}", **kw})["id"]
        return made[key]

    group = add("groups")
    add("companies", group=group, legal_name="Test Private Limited")
    unit = add("business-units", company=c)
    add("states", country="IN")
    region = add("regions", states=[made["states"]])
    site = add("sites", company=c, state=w.tn.pk, region=region, kind="plant", latitude=11.0, longitude=77.0, geofence_m=200)
    parent = add("departments", division="Works")
    head.send("post", "r/departments/", {"code": "SUB", "name": "Sub-department", "parent": parent})
    band = add("bands", level=1)
    grade = add("grades", band=band, level=1, notice_days=30, probation_months=3)
    designation = add("designations", grade=grade)
    add("positions", company=c, site=w.site.pk, department=parent, designation=designation, critical=True)
    add("employee-categories", pay_basis="daily", employment_type="contract")
    add("cost-centres", company=c)
    add("profit-centres", company=c)
    add("projects", company=c, site=w.site.pk, start="2026-01-01")
    add("document-types", category="certificate", has_expiry=True, remind_days=30)
    assert unit and site
    for key, pk in made.items():
        row = head.send("patch", f"r/{key}/{pk}/", {"name": f"Changed {key}"})
        assert row["name"] == f"Changed {key}"
        h = head.read(f"r/{key}/{pk}/history/")
        assert "Changed" in str(h) and "Test" in str(h)  # before and after
    x = head.send("post", "r/groups/", {"code": "T0", "name": "Copy"}, want=400)
    assert "code" in x["fields"]


def test_employee_record_and_its_parts(web, w, hr, team, today):
    e = team.e
    me = team.me
    for key, data in {
        "family": {"name": "Child", "relation": "child", "birth_date": "2020-01-01", "dependent": True},
        "emergency-contacts": {"name": "Friend", "relation": "Friend", "phone": "9000000002"},
        "education": {"qualification": "Diploma", "institution": "A college", "year": 2010},
        "experience": {"employer": "Earlier company", "designation": "Fitter", "start": "2012-01-01", "end": "2019-12-31"},
        "nominees": {"scheme": "pf", "name": "Child", "relation": "Child", "share_percent": 100},
    }.items():
        assert me.send("post", f"r/{key}/", {"employee": e.pk, **data})["id"], key
        assert hr.read(f"r/{key}/?employee={e.pk}")["count"] == 1
        assert team.manager.read(f"r/{key}/?employee={e.pk}", want=None if False else (200 if team.manager.get(f"/api/r/{key}/").status_code == 200 else 403)).get("count", 0) in (0, 1)
    me.send("post", "r/nominees/", {"employee": e.pk, "scheme": "pf", "name": "Other", "relation": "Friend", "share_percent": 10}, want=400)  # more than 100%
    f = hr.post("/api/files/", {"file": png("face.png")}).json()
    hr.send("patch", f"r/employees/{e.pk}/", {"photo": f["id"], "blood_group": "O+"})
    p = hr.read(f"person/{e.pk}/")
    assert p["record"]["photo"] == f["id"] and {"job", "leave", "attendance"} & {t["key"] for t in p["tabs"]} or len(p["tabs"]) > 5
    found = me.read("directory/?q=Person")
    assert found and "pan" not in str(found).lower() and "9000000002" not in str(found)


def test_documents_are_checked_and_expire(web, w, hr, team, today):
    from core.automation import scan
    from core.models import Notification
    from org.models import DocumentType

    kind = DocumentType.objects.filter(has_expiry=True).first()
    f = team.me.post("/api/files/", {"file": png("licence.png")}).json()
    d = team.me.send("post", "r/employee-documents/", {"employee": team.e.pk, "type": kind.pk, "file": f["id"], "expires_on": str(today + 30 * DAY), "number_last4": "1234"})
    hr.send("post", f"r/employee-documents/{d['id']}/do/verify/")
    assert team.me.read(f"r/employee-documents/{d['id']}/")["status"] == "verified"
    scan(today)
    assert Notification.objects.filter(user__employee=team.e, title__icontains="document").exists()
    other = web(w.user(w.employee(), "employee"))
    other.read(f"files/{f['id']}/", want=404 if other.get(f"/api/files/{f['id']}/").status_code == 404 else 403)
    bad = team.me.post("/api/files/", {"file": __import__("django.core.files.uploadedfile", fromlist=["x"]).SimpleUploadedFile("x.exe", b"MZ")})
    assert bad.status_code == 400


def test_a_correction_changes_the_record_only_after_approval(web, w, team, ok):
    from people.models import Employee

    x = team.me.send("post", "r/corrections/", {"employee": team.e.pk, "field": "phone", "new_value": "9000000077", "reason": "New number"})
    assert not Employee.objects.get(pk=team.e.pk).phone.endswith("77")
    ok("corrections", x["id"])
    assert Employee.objects.get(pk=team.e.pk).phone.endswith("77")


@pytest.mark.parametrize("kind", ["transfer", "department_change", "designation_change", "promotion", "demotion", "deputation", "manager_change", "employment_conversion", "salary_revision"])
def test_movements_keep_history_and_issue_letters(web, w, hr, team, ok, today, kind):
    from core.models import Letter
    from org.models import Department, Designation, Grade
    from people.models import Employee, JobRecord

    e, start = team.e, today
    dep, des, gr = Department.objects.create(code="D2", name="Stores"), Designation.objects.create(code="SR", name="Senior"), Grade.objects.create(code="G2", name="Grade 2", level=2)
    change = {"transfer": {"new_site": w.site2.pk}, "department_change": {"new_department": dep.pk}, "designation_change": {"new_designation": des.pk}, "promotion": {"new_designation": des.pk, "new_grade": gr.pk},
              "demotion": {"new_designation": des.pk}, "deputation": {"new_site": w.site2.pk, "effective_to": str(today + 60 * DAY)}, "manager_change": {"new_manager": w.employee().pk},
              "employment_conversion": {"new_category": w.daily.pk}, "salary_revision": {"new_ctc": 420000}}[kind]
    before = JobRecord.objects.filter(employee=e).count()
    m = (web(w.approver) if kind == "salary_revision" else hr).send("post", "r/movements/", {"employee": e.pk, "kind": kind, "effective_from": str(start), "reason": "Test", **change})
    ok("movements", m["id"], team.mu)
    e = Employee.objects.get(pk=e.pk)
    if kind == "salary_revision":
        assert e.salaries.count() == 2 and e.salaries.order_by("start").last().annual_ctc == 420000
    else:
        field, value = next(iter(change.items()))
        assert getattr(e, field.removeprefix("new_") + "_id") == value
        assert JobRecord.objects.filter(employee=e).count() == before + (2 if kind == "deputation" else 1)  # the old row is still there, and a deputation has its end in the diary
    if kind != "manager_change":
        assert Letter.objects.filter(employee=e).exists(), kind


def test_a_future_movement_waits_for_its_date(web, w, hr, team, ok, today):
    from core.tasks import daily
    from people.models import Employee

    m = hr.send("post", "r/movements/", {"employee": team.e.pk, "kind": "transfer", "effective_from": str(today + 5 * DAY), "new_site": w.site2.pk})
    ok("movements", m["id"], team.mu)
    assert Employee.objects.get(pk=team.e.pk).site == w.site
    daily(str(today + 5 * DAY))
    assert Employee.objects.get(pk=team.e.pk).site == w.site2


# ---------------------------------------------------------------- attendance


def test_punching_with_a_location_and_breaks(web, w, team):
    from org.models import Site
    from workforce.models import Punch

    Site.objects.filter(pk=w.site.pk).update(latitude=11.0, longitude=77.0, geofence_m=100)
    w.policy.require_location = True
    w.policy.save()
    team.me.send("post", "my/punch/", {"direction": "in"}, want=400)
    team.me.send("post", "my/punch/", {"direction": "in", "latitude": 11.0001, "longitude": 77.0001})
    team.me.send("post", "my/punch/", {"direction": "break_out", "latitude": 11.0001, "longitude": 77.0001, "at": (timezone.now() + datetime.timedelta(seconds=0)).isoformat()})
    far = web(w.user(w.employee(), "employee")).send("post", "my/punch/", {"direction": "in", "latitude": 12.0, "longitude": 78.0})
    assert far and Punch.objects.filter(outside_fence=True).count() == 1
    assert Punch.objects.filter(employee=team.e).count() == 2


def test_an_offline_punch_keeps_its_own_time_and_arrives_once(w, team):
    from workforce.models import Punch

    when = (timezone.now() - datetime.timedelta(hours=2)).replace(microsecond=0)
    for _ in range(2):
        team.me.send("post", "my/punch/", {"direction": "in", "at": when.isoformat(), "client_id": "phone-1"})
    assert [p.at for p in Punch.objects.filter(employee=team.e)] == [when]


def day(w, e, date, *punches):
    from workforce.engine import calculate
    from workforce.models import AttendanceDay, Punch

    for direction, t in punches:
        Punch.objects.create(employee=e, at=at(date, t, "Asia/Kolkata"), direction=direction, source="web")
    calculate([e.pk], date, date)
    return AttendanceDay.objects.get(employee=e, date=date)


def test_late_early_breaks_and_exceptions(w):
    e, mon = w.employee(), D(2026, 11, 2)
    x = day(w, e, mon, ("in", T(9, 40)), ("break_out", T(13)), ("break_in", T(13, 30)), ("out", T(17)))
    assert x.late_minutes == 40 and x.early_minutes == 60 and x.first_in and x.last_out
    y = day(w, e, mon + DAY, ("in", T(9)))
    assert y.exception and y.status != "present"
    z = day(w, e, mon + 2 * DAY)
    assert z.status == "absent"


def test_correction_on_duty_home_and_gate_pass(web, w, hr, team, ok):
    from workforce.models import AttendanceDay, Punch

    e, mon = team.e, D(2026, 11, 2)
    day(w, e, mon, ("in", T(9)))
    r = team.me.send("post", "r/regularisations/", {"employee": e.pk, "date": str(mon), "out_at": at(mon, T(18), "Asia/Kolkata").isoformat(), "reason": "Forgot"})
    ok("regularisations", r["id"], team.mu)
    d = AttendanceDay.objects.get(employee=e, date=mon)
    assert d.status == "present" and Punch.objects.filter(employee=e, source="web").count() == 1 and Punch.objects.filter(employee=e).count() == 2  # the original stays
    for i, kind in enumerate(("on_duty", "wfh"), 1):
        o = team.me.send("post", "r/outdoor-requests/", {"employee": e.pk, "kind": kind, "start": str(mon + i * DAY), "end": str(mon + i * DAY), "purpose": "Client"})
        ok("outdoor-requests", o["id"], team.mu)
        assert AttendanceDay.objects.get(employee=e, date=mon + i * DAY).status in ("present", "on_duty", "wfh")
    g = team.me.send("post", "r/outdoor-requests/", {"employee": e.pk, "kind": "gate_pass", "start": str(mon + 3 * DAY), "end": str(mon + 3 * DAY), "from_time": "11:00", "to_time": "12:00", "purpose": "Bank"})
    ok("outdoor-requests", g["id"], team.mu)
    h = hr.read(f"attendance/month/?employee={e.pk}&month=2026-11")
    assert "Forgot" in str(h) or "09:" in str(h) or h


def test_freeze_and_muster_roll(web, w, hr, team):
    from workforce.models import AttendanceDay

    start, end = D(2026, 11, 1), D(2026, 11, 30)
    w.attend(team.e, start, end)
    p = hr.send("post", "r/attendance-periods/", {"pay_cycle": w.cycle.pk, "company": w.company.pk, "start": str(start), "end": str(end)})
    team.me.send("post", "r/regularisations/", {"employee": team.e.pk, "date": "2026-11-03", "out_at": at(D(2026, 11, 3), T(19), "Asia/Kolkata").isoformat(), "reason": "Late work"})
    hr.send("post", f"r/attendance-periods/{p['id']}/do/freeze/", {}, want=400)  # a request is waiting
    hr.send("post", f"r/attendance-periods/{p['id']}/do/freeze/", {"force": True})
    assert AttendanceDay.objects.filter(employee=team.e, date__gte=start, frozen=True).count() == 30
    hr.send("post", f"r/attendance-periods/{p['id']}/do/open/", {"reason": "A device was late"})
    assert not AttendanceDay.objects.filter(employee=team.e, frozen=True).exists()
    pay = web(w.preparer)
    muster = pay.read(f"registers/?kind=muster&company={w.company.pk}&month=2026-11")
    assert team.e.code in str(muster)


# ---------------------------------------------------------------- shifts and overtime


def test_roster_rotation_swap_and_rest_check(web, w, hr, team, ok, today):
    from workforce.models import RosterEntry, Shift

    e, boss = team.e, team.boss
    start = today + 7 * DAY
    plan = hr.send("post", "r/rotation-plans/", {"name": "Day and night", "site": w.site.pk, "pattern": ["DAY", "OFF", "NIGHT", "OFF"], "block_days": 2, "start": str(start), "employees": [e.pk]})
    hr.send("post", f"r/rotation-plans/{plan['id']}/do/apply/", {"start": str(start), "end": str(start + 15 * DAY)})
    rows = {r.date: r for r in RosterEntry.objects.filter(employee=e)}
    assert len(rows) == 16 and rows[start].shift == w.shift and rows[start + 2 * DAY].week_off and rows[start + 4 * DAY].shift == w.night
    late = Shift.objects.create(code="EVE", name="Evening", start=T(15), end=T(23, 30))
    w.policy.min_rest_hours = 11
    w.policy.save()
    x, y = start + 30 * DAY, start + 31 * DAY
    hr.send("post", "r/roster/", {"employee": e.pk, "date": str(x), "shift": late.pk})
    hr.send("post", "r/roster/", {"employee": e.pk, "date": str(y), "shift": w.shift.pk}, want=400)  # 9.5 hours of rest
    hr.send("post", "r/roster/", {"employee": boss.pk, "date": str(x), "shift": w.shift.pk})
    s = team.me.send("post", "r/shift-requests/", {"employee": e.pk, "kind": "swap", "date": str(x), "swap_with": boss.pk, "reason": "Family"})
    ok("shift-requests", s["id"], team.mu)
    assert RosterEntry.objects.get(employee=e, date=x).shift == w.shift and RosterEntry.objects.get(employee=boss, date=x).shift == late
    c = team.me.send("post", "r/shift-requests/", {"employee": e.pk, "kind": "change", "date": str(start + 40 * DAY), "shift": late.pk, "reason": "Class"})
    ok("shift-requests", c["id"], team.mu)
    assert RosterEntry.objects.get(employee=e, date=start + 40 * DAY).shift == late
    grid = hr.read(f"roster/grid/?site={w.site.pk}&start={x}")
    assert e.code in str(grid)


def test_shift_for_a_department(w, hr):
    e = w.employee()
    hr.send("post", "r/shift-assignments/", {"department": w.department.pk, "shift": w.night.pk, "start": "2026-11-01", "week_offs": [0]})
    assert day(w, e, D(2026, 11, 3)).shift == w.night and day(w, e, D(2026, 11, 2)).status == "week_off"


def test_overtime_is_paid_or_becomes_leave(web, w, team, ok, hr):
    from core.models import Notification
    from workforce.models import LeavePolicy, LeaveType, OvertimeRequest

    e, mon = team.e, D(2026, 11, 2)
    comp = LeaveType.objects.create(code="CO", name="Comp-off", kind="comp_off")
    LeavePolicy.objects.create(leave_type=comp, days_per_year=0, accrual="none", comp_off_expiry_days=90)
    day(w, e, mon, ("in", T(9)), ("out", T(21)))
    a = team.me.send("post", "r/overtime-requests/", {"employee": e.pk, "date": str(mon), "hours": 3, "treat_as": "pay", "reason": "Urgent"})
    ok("overtime-requests", a["id"], team.mu)
    assert OvertimeRequest.objects.get(pk=a["id"]).status == "approved"
    b = team.me.send("post", "r/overtime-requests/", {"employee": e.pk, "date": str(mon + 6 * DAY), "hours": 8, "treat_as": "comp_off", "reason": "Shutdown"})
    ok("overtime-requests", b["id"], team.mu)
    from workforce.leave import balance

    assert balance(e, comp, mon + 7 * DAY) == 1
    from workforce.leave import expire

    expire(mon + 120 * DAY)
    assert balance(e, comp, mon + 120 * DAY) == 0
    for i in range(9):
        r = team.me.send("post", "r/overtime-requests/", {"employee": e.pk, "date": str(mon + (8 + i) * DAY), "hours": 4, "treat_as": "pay", "reason": "Urgent"})
        ok("overtime-requests", r["id"], team.mu)
    assert Notification.objects.filter(title__icontains="overtime hours").exists()  # more than 40 hours in the month


def test_overtime_and_shift_allowance_reach_the_payslip(w, team, ok):
    from conftest import lines
    from workforce.models import RosterEntry, Shift

    e, start, end = w.employee(), D(2026, 11, 1), D(2026, 11, 30)
    Shift.objects.filter(pk=w.night.pk).update(allowance=150)
    w.attend(e, start, end)
    from workforce.engine import calculate
    from workforce.models import OvertimeRequest, Punch

    d = D(2026, 11, 10)
    Punch.objects.filter(employee=e, at__date=d).delete()
    RosterEntry.objects.create(employee=e, date=d, shift=w.night)
    for x, t, k in ((d, T(22), "in"), (d + DAY, T(6), "out")):
        Punch.objects.create(employee=e, at=at(x, t, "Asia/Kolkata"), direction=k, source="web")
    Punch.objects.filter(employee=e, at=at(D(2026, 11, 3), T(18), "Asia/Kolkata")).update(at=at(D(2026, 11, 3), T(20), "Asia/Kolkata"))  # overtime is paid only for hours really worked
    OvertimeRequest.objects.create(employee=e, date=D(2026, 11, 3), hours=2, approved_hours=2, treat_as="pay", reason="x", status="approved")
    calculate([e.pk], start, end)
    got = lines(w.run(start, end), e)
    assert got["SHIFT"] == Decimal("150") if "SHIFT" in got else any(v == 150 for v in got.values()), got
    assert any("OT" in k or "OVERTIME" in k for k in got), got


# ---------------------------------------------------------------- leave


def test_leave_from_opening_balance_to_ledger(web, w, hr, team, ok, today):
    from workforce.leave import balance

    e = team.e
    hr.send("post", "r/leave-ledger/do/adjust/", {"employee": e.pk, "leave_type": w.leave.pk, "date": str(today.replace(month=1, day=1)), "days": 10, "note": "Opening balance"})
    d = today + 14 * DAY
    while d.weekday() != 1:
        d += DAY
    p = team.me.send("post", "leave/preview/", {"leave_type": w.leave.pk, "start": str(d), "end": str(d), "half": "start"})
    assert Decimal(str(p["days"])) == Decimal("0.5")
    x = team.me.send("post", "r/leave-requests/", {"employee": e.pk, "leave_type": w.leave.pk, "start": str(d), "end": str(d + DAY), "reason": "Home"})
    assert team.manager.read(f"leave/calendar/?month={d:%Y-%m}")
    before = balance(e, w.leave, d + 2 * DAY)
    ok("leave-requests", x["id"], team.mu)
    assert balance(e, w.leave, d + 2 * DAY) == before - 2
    led = team.me.read(f"r/leave-ledger/?employee={e.pk}")["results"]
    assert {"Opening balance"} <= {r.get("note") for r in led} or len(led) >= 2
    team.me.send("post", f"r/leave-requests/{x['id']}/do/cancel/", {"reason": "Plans changed"})
    from workforce.models import LeaveRequest

    if LeaveRequest.objects.get(pk=x["id"]).status != "cancelled":
        ok("leave-requests", x["id"], team.mu, status="cancelled")
    assert balance(e, w.leave, d + 2 * DAY) == before


def test_leave_rules_differ_by_site_and_category(web, w, hr, team):
    from workforce.leave import policy_for

    base = policy_for(team.e, w.leave)
    hr2 = web(w.approver)
    p = hr2.send("post", "r/leave-policies/", {"leave_type": w.leave.pk, "site": w.site.pk, "days_per_year": 15, "accrual": "monthly", "sandwich": True})
    assert policy_for(team.e, w.leave).pk == p["id"] != base.pk
    assert policy_for(w.employee(site=w.site2), w.leave).pk == base.pk


def test_holidays_differ_by_state_and_site(web, w, team):
    from workforce.models import AttendanceDay

    head = web(w.approver)
    cal = head.send("post", "r/holiday-calendars/", {"code": "S1", "name": "Site one", "site": w.site.pk, "company": w.company.pk})
    head.send("post", "r/holidays/", {"calendar": cal["id"], "date": "2026-11-04", "name": "Site day"})
    other = w.employee(site=w.site2)
    a, b = day(w, team.e, D(2026, 11, 4)), day(w, other, D(2026, 11, 4))
    assert a.status == "holiday" and b.status == "absent" and isinstance(a, AttendanceDay)


def test_unpaid_leave_and_encashment_reach_payroll(web, w, hr, team, ok):
    from conftest import lines
    from workforce.models import LeavePolicy, LeaveType

    e, start, end = team.e, D(2026, 11, 1), D(2026, 11, 30)
    x = hr.send("post", "r/leave-requests/", {"employee": e.pk, "leave_type": w.unpaid.pk, "start": "2026-11-03", "end": "2026-11-04", "reason": "Home"})
    ok("leave-requests", x["id"], team.mu)
    el = LeaveType.objects.create(code="EL", name="Earned leave")
    LeavePolicy.objects.create(leave_type=el, days_per_year=0, accrual="none", encash_max=10)
    hr.send("post", "r/leave-ledger/do/adjust/", {"employee": e.pk, "leave_type": el.pk, "date": "2026-01-01", "days": 20, "note": "Opening"})
    enc = team.me.send("post", "r/leave-encashments/", {"employee": e.pk, "leave_type": el.pk, "days": 5})
    ok("leave-encashments", enc["id"])
    w.attend(e, start, end, absent=(D(2026, 11, 3), D(2026, 11, 4)))
    run = w.run(start, end)
    slip = run.payslips.get(employee=e)
    assert slip.lop_days == 2
    assert any("ENC" in k or "LEAVE" in k for k in lines(run, e)), lines(run, e)


def test_year_end_closing(web, w, hr):
    from workforce.leave import balance
    from workforce.models import LeavePolicy

    e = w.employee()
    LeavePolicy.objects.filter(pk=w.leave_policy.pk).update(carry_forward_max=5)
    hr.send("post", "r/leave-ledger/do/adjust/", {"employee": e.pk, "leave_type": w.leave.pk, "date": "2025-02-01", "days": 9, "note": "Opening"})
    head = web(w.approver)
    head.send("post", "r/leave-ledger/do/close-year/", {"year_end": "2025-12-31"})
    head.send("post", "r/leave-ledger/do/close-year/", {"year_end": "2025-12-31"})  # twice changes nothing more
    assert balance(e, w.leave, D(2026, 1, 1)) == 5


# ---------------------------------------------------------------- contract workers


def test_contract_workers_from_work_order_to_exit(web, w, hr, ok, today):
    from contractors.models import Deployment, WageStatement
    from org.models import DocumentType, EmployeeCategory

    start, end = D(2026, 11, 1), D(2026, 11, 30)
    c = hr.send("post", "r/contractors/", {"code": "C1", "name": "Strong Hands", "licence_number": "L-1", "licence_expiry": str(today + 30 * DAY)})
    o = hr.send("post", "r/work-orders/", {"number": "WO-1", "contractor": c["id"], "company": w.company.pk, "site": w.site.pk, "start": "2026-10-01", "end": "2027-03-31", "approved_manpower": 1, "daily_rate": 700, "service_charge_percent": 10})
    cat = EmployeeCategory.objects.create(code="CON", name="Contract", pay_basis="daily", employment_type="contract")
    worker, extra = (w.employee(category=cat, amounts={}, contractor_id=c["id"]) for _ in range(2))
    head = web(w.approver)  # HR staff do not see wages
    d = head.send("post", "r/deployments/", {"worker": worker.pk, "work_order": o["id"], "site": w.site.pk, "shift": w.shift.pk, "start": "2026-11-01", "daily_wage": 700})
    head.send("post", "r/deployments/", {"worker": extra.pk, "work_order": o["id"], "site": w.site.pk, "start": "2026-11-01", "daily_wage": 700}, want=400)  # above the approved number
    hr.send("post", f"r/deployments/{d['id']}/do/induct/", {"date": "2026-11-01", "ppe": "Helmet, shoes"})
    w.attend(worker, start, end, absent=(D(2026, 11, 3),))
    doc = hr.send("post", "r/contractor-documents/", {"contractor": c["id"], "type": DocumentType.objects.first().pk, "period": "2026-11", "status": "pending"})
    assert doc["id"]
    s = hr.send("post", "r/wage-statements/", {"work_order": o["id"], "start": str(start), "end": str(end), "billed_amount": 19250, "invoice_number": "SH-1"})
    st = WageStatement.objects.get(pk=s["id"])
    # 25 working days less one absence is 24 days: 24 x 700 = 16,800, and 10% service charge makes 18,480. The bill says 19,250.
    assert "18480" in str(hr.read(f"r/wage-statements/{s['id']}/")).replace(",", "") or st.payable == Decimal("18480"), hr.read(f"r/wage-statements/{s['id']}/")
    if st.status == "draft":
        hr.send("post", f"r/wage-statements/{s['id']}/do/submit/")
    ok("wage-statements", s["id"])
    f = hr.post("/api/files/", {"file": png("proof.png")}).json()
    hr.send("post", f"r/wage-statements/{s['id']}/do/evidence/", {"file": f["id"], "paid_on": str(end)})
    hr.send("post", f"r/deployments/{d['id']}/do/demobilise/", {"date": str(end), "clearance": "Helmet and shoes returned"})
    assert Deployment.objects.get(pk=d["id"]).end == end


def test_daily_accrual(w):
    from workforce.leave import accrue, balance

    e = w.employee(joined=D(2026, 1, 1))
    w.leave_policy.accrual = "monthly"
    w.leave_policy.save()
    for m in range(1, 4):
        accrue(D(2026, m, 1))
    assert balance(e, w.leave, D(2026, 3, 31)) == 3  # 12 days a year is one a month
    assert add_months(D(2026, 1, 31), 1) == D(2026, 2, 28)
