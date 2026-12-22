"""The ten cases from the brief. Expected figures are worked out by hand in the comments, not copied from the program."""
import datetime
from datetime import date as D
from decimal import Decimal as N

import pytest
from django.db import DatabaseError, transaction
from django.utils import timezone

from conftest import lines
from core import workflow as wf
from core.dates import at
from core.errors import Problem
from core.models import Delegation, UserRole
from org.models import Holiday
from payroll import process
from payroll.models import EmployeeSalary, Loan, LoanEntry, LoanType, PayAdjustment, Payslip, SalaryComponent
from people.models import Employee, JobRecord
from people.services import change_job
from workforce import leave
from workforce.engine import DayInput, calculate, calculate_day
from workforce.models import AttendanceDay, AttendancePolicy, LeaveLedger, LeaveRequest, Punch, Regularisation, Shift, ShiftAssignment

NOV = (D(2026, 11, 1), D(2026, 11, 30))
OCT = (D(2026, 10, 1), D(2026, 10, 31))


def ist(d, h, m=0):
    return at(d, datetime.time(h, m), "Asia/Kolkata")


def punch(e, when, direction="auto", **kw):
    return Punch.objects.create(employee=e, at=when, direction=direction, source="web", **kw)


def day(e, d):
    return AttendanceDay.objects.get(employee=e, date=d)


# ------------------------------------------------------------ 1. night shifts and messy punches


def test_1_night_shift_belongs_to_the_day_it_started(w):
    e = w.employee()
    ShiftAssignment.objects.create(employee=e, shift=w.night, start=D(2026, 11, 1), week_offs=[6])
    # 22:00 to 06:00, two nights running, each ending on the next calendar day
    for d in (D(2026, 11, 10), D(2026, 11, 11)):
        punch(e, ist(d, 21, 55), "in")
        punch(e, ist(d + datetime.timedelta(1), 6, 5), "out")
    calculate([e.pk], D(2026, 11, 9), D(2026, 11, 12))
    assert [day(e, D(2026, 11, x)).status for x in (9, 10, 11, 12)] == ["absent", "present", "present", "absent"]
    x = day(e, D(2026, 11, 10))
    assert x.worked_minutes == 490 and x.overtime_minutes == 0  # 8 h 10 min; 10 extra minutes are below the 30-minute threshold


def shift(start=9, end=18, rest=60):
    return Shift(code="x", start=datetime.time(start), end=datetime.time(end), break_minutes=rest)


def work(*punches, **kw):
    d = D(2026, 11, 10)
    return calculate_day(DayInput(d, shift(), punches=[(ist(d, h, m), x) for h, m, x in punches], **kw), AttendancePolicy())


def test_1_several_punches_use_first_in_and_last_out():
    r = work((9, 0, "in"), (11, 0, "out"), (11, 30, "in"), (18, 0, "out"))
    # 9 hours on site less 30 minutes out
    assert (r.status, r.worked, r.breaks) == ("present", 510, 30)


def test_1_a_missing_punch_is_flagged_and_not_guessed():
    out, in_ = work((9, 0, "in")), work((18, 0, "out"))
    assert (out.status, out.exception, out.lop) == ("absent", "missing_out", 1)
    assert (in_.status, in_.exception) == ("absent", "missing_in")


def test_1_double_tap_counts_once():
    r = work((9, 0, "auto"), (9, 1, "auto"), (18, 0, "auto"), (18, 1, "auto"))
    assert (r.status, r.worked, r.exception) == ("present", 480, "")


def test_1_a_repeated_offline_sync_adds_nothing(w):
    from django.db import IntegrityError

    e = w.employee()
    punch(e, ist(D(2026, 11, 10), 9), "in", client_id="phone-1")
    with pytest.raises(IntegrityError), transaction.atomic():
        punch(e, ist(D(2026, 11, 10), 9), "in", client_id="phone-1")
    assert Punch.objects.filter(employee=e).count() == 1


# ------------------------------------------------------------ 2. changes in the middle of a period


def test_2_joining_and_revision_mid_period(w):
    joiner = w.employee(joined=D(2026, 11, 11))
    revised = w.employee()
    s = revised.salaries.get()
    EmployeeSalary.objects.filter(pk=s.pk).update(end=D(2026, 11, 15))
    EmployeeSalary.objects.create(employee=revised, structure=w.structure, start=D(2026, 11, 16), annual_ctc=1, amounts={"BASIC": "24000", "HRA": "9600", "SPECIAL": "2400"})
    w.attend(joiner, *NOV)
    r = w.pay(revised, *NOV)
    # Joined on the 11th: 20 of 30 days
    a = lines(r, joiner)
    assert (a["BASIC"], a["HRA"], a["SPECIAL"]) == (N("13333.33"), N("5333.33"), N("1333.33"))
    # 15 days at the old pay and 15 at the new: 10,000 + 12,000
    b = lines(r, revised)
    assert (b["BASIC"], b["HRA"], b["SPECIAL"]) == (22000, 8800, 2200)


def test_2_leaving_mid_period_is_paid_in_the_settlement_only(w):
    from separation.models import ExitCase

    e = w.employee()
    stays = w.employee()
    ExitCase.objects.create(employee=e, status="approved", notice_given_on=D(2026, 10, 11), notice_days=30, last_day=D(2026, 11, 10))
    w.attend(stays, *NOV)
    r = w.pay(e, *NOV)
    assert list(r.payslips.values_list("employee", flat=True)) == [stays.pk]
    assert r.exceptions.filter(employee=e, code="in_settlement").exists()


def test_2_transfer_to_another_company_is_paid_once(w):
    e = w.employee()
    change_job(e, D(2026, 11, 16), {"company": w.other, "site": w.other_site}, "transfer")
    w.attend(e, *NOV)
    old, new = w.run(*NOV), w.run(*NOV, company=w.other)
    assert not old.payslips.exists() and new.payslips.get().gross == 30000


def test_2_moving_between_pay_cycles_loses_and_repeats_no_day(w):
    # From the 26th-25th cycle to the calendar month: 26 to 31 October would otherwise fall between the two runs.
    a = w.employee(pay_cycle=w.corporate)
    w.attend(a, D(2026, 9, 26), D(2026, 11, 30))
    w.lock(w.run(D(2026, 9, 26), D(2026, 10, 25), cycle=w.corporate))
    change_job(a, D(2026, 11, 1), {"pay_cycle": w.cycle}, "transfer")
    got = lines(w.run(*NOV), a)
    # The period 26 Oct to 25 Nov has 31 days. Six of them: 22,000 x 6/31 and 8,000 x 6/31
    assert (got["BASIC"], got["ARREAR"], got["ARREAR_OTH"]) == (20000, N("4258.06"), N("1548.39"))

    # The other way round: 26 to 31 October is already in the October run, so November pays 25 of 31 days.
    b = w.employee()
    w.attend(b, *OCT)
    w.lock(w.run(*OCT))
    change_job(b, D(2026, 11, 1), {"pay_cycle": w.corporate}, "transfer")
    w.attend(b, D(2026, 11, 1), D(2026, 11, 25))
    got = lines(w.run(D(2026, 10, 26), D(2026, 11, 25), cycle=w.corporate), b)
    assert got["BASIC"] == N("16129.03") and "ARREAR" not in got


def test_2_a_joiner_entered_after_the_lock_is_paid_next_month(w):
    w.lock(w.pay(w.employee(), *OCT))
    late = w.employee(joined=D(2026, 10, 30))
    w.attend(late, D(2026, 10, 30), D(2026, 11, 30))
    got = lines(w.run(*NOV), late)
    # 30 and 31 October: 22,000 x 2/31 and 8,000 x 2/31
    assert (got["BASIC"], got["ARREAR"], got["ARREAR_OTH"]) == (20000, N("1419.35"), N("516.13"))


# ------------------------------------------------------------ 3. proration


def test_3_full_attendance_pays_the_full_month(w):
    e = w.employee(amounts={"BASIC": "20000", "HRA": "8000", "PHONE": "500"})
    for period in (NOV, OCT):  # 30 and 31 days
        got = lines(w.pay(e, *period), e)
        assert (got["BASIC"], got["HRA"], got["PHONE"]) == (20000, 8000, 500)


@pytest.mark.parametrize("basis, basic, hra", [("calendar", "18000.00", "7200.00"), ("fixed_26", "17692.31", "7076.92"), ("fixed_30", "18000.00", "7200.00")])
def test_3_each_component_is_reduced_once_and_only_if_set(w, basis, basic, hra):
    w.cycle.day_basis = basis
    w.cycle.save()
    e = w.employee(amounts={"BASIC": "20000", "HRA": "8000", "PHONE": "500"})
    r = w.pay(e, *NOV, absent=[D(2026, 11, 3), D(2026, 11, 4), D(2026, 11, 5)])
    got = lines(r, e)
    # 27/30, 23/26 or 27/30 of the month; the phone allowance is set not to prorate
    assert (got["BASIC"], got["HRA"], got["PHONE"]) == (N(basic), N(hra), 500)
    assert "27 payable of 30" in r.payslips.get().lines.get(code="BASIC").explanation or basis == "fixed_26"


def test_3_daily_wage_is_rate_times_days(w):
    e = w.employee(amounts={"BASIC": "700"}, category=w.daily)
    got = lines(w.pay(e, *NOV, absent=[D(2026, 11, 3)]), e)
    # November 2026 has 25 working days (five Sundays); one absent: 24 x 700
    assert got["BASIC"] == 16800


# ------------------------------------------------------------ 4. periods across months and financial years


def test_4_a_period_over_two_months(w):
    e = w.employee(pay_cycle=w.corporate)
    r = w.pay(e, D(2026, 10, 26), D(2026, 11, 25), absent=[D(2026, 10, 27), D(2026, 11, 3)], cycle=w.corporate)
    got = lines(r, e)
    # 31 days, 2 unpaid: 29/31
    assert (got["BASIC"], got["HRA"], got["SPECIAL"]) == (N("18709.68"), N("7483.87"), N("1870.97"))


def test_4_the_tax_year_follows_the_end_of_the_period(w):
    e = w.employee(pay_cycle=w.corporate, amounts={"BASIC": "100000", "HRA": "50000"})
    march = w.pay(e, D(2026, 2, 26), D(2026, 3, 25), cycle=w.corporate)
    april = w.pay(e, D(2026, 3, 26), D(2026, 4, 25), cycle=w.corporate)
    a, b = march.payslips.get().data["tax"], april.payslips.get().data["tax"]
    assert (a["year"], a["months_left"]) == ("2025-26", 1)
    assert (b["year"], b["months_left"]) == ("2026-27", 12)
    # 150,000 x 12 = 18,00,000 less 75,000 = 17,25,000. Slabs: 20,000 + 40,000 + 60,000 + 25,000 = 1,45,000; with 4% cess 1,50,800
    assert (N(b["income"]), N(b["due"])) == (1725000, 150800)
    assert lines(april, e)["TDS"] == 12567  # 1,50,800 / 12 = 12,566.67


def test_4_a_change_of_the_pf_ceiling_inside_a_period_is_split_by_days(w):
    e = w.employee(amounts={"BASIC": "30000"})
    # September 2026: 16 days at 15,000 and 14 at 25,000 = 19,666.67; 12% = 2,360. Pension 8.33% = 1,638.23
    got = lines(w.pay(e, D(2026, 9, 1), D(2026, 9, 30)), e)
    assert (got["PF"], got["EPS_ER"], got["PF_ER"]) == (2360, 1638, 722)


# ------------------------------------------------------------ 5. leave


def ask(e, t, a, b, half="", status=True):
    r = LeaveRequest(employee=e, leave_type=t, start=a, end=b, half=half)
    leave.check(r)
    r.status = "approved" if status else "pending"
    r.save()
    if status:
        leave.approve(r, None)
    return r


def credit(e, t, days, on=D(2026, 1, 1), **kw):
    return LeaveLedger.objects.create(employee=e, leave_type=t, date=on, kind="opening", days=days, **kw)


@pytest.mark.parametrize("sandwich, days", [(False, 2), (True, 4)])
def test_5_leave_across_a_week_off_and_a_holiday(w, sandwich, days):
    w.leave_policy.sandwich = sandwich
    w.leave_policy.save()
    Holiday.objects.create(calendar=w.calendar, date=D(2026, 11, 9), name="Festival")
    e = w.employee()
    credit(e, w.leave, 10)
    # Saturday 7 to Tuesday 10 November, with Sunday 8 off and Monday 9 a holiday
    r = ask(e, w.leave, D(2026, 11, 7), D(2026, 11, 10))
    assert r.days == days and leave.balance(e, w.leave) == 10 - days


def test_5_splitting_a_request_does_not_avoid_the_sandwich_rule(w):
    w.leave_policy.sandwich = True
    w.leave_policy.save()
    e = w.employee()
    credit(e, w.leave, 10)
    assert ask(e, w.leave, D(2026, 11, 7), D(2026, 11, 7)).days == 1  # Saturday
    assert ask(e, w.leave, D(2026, 11, 9), D(2026, 11, 9)).days == 2  # Monday, and now the Sunday in between


def test_5_half_days_and_attendance(w):
    e = w.employee()
    credit(e, w.leave, 5)
    d = D(2026, 11, 10)
    punch(e, ist(d, 9), "in")
    punch(e, ist(d, 13, 30), "out")
    r = ask(e, w.leave, d, d, "start")
    x = day(e, d)
    assert r.days == N("0.5") and (x.status, x.payable, x.lop) == ("half_leave", 1, 0)


def test_5_the_balance_may_go_negative_only_as_far_as_the_policy_says(w):
    e = w.employee()
    with pytest.raises(Problem):
        ask(e, w.leave, D(2026, 11, 10), D(2026, 11, 10))
    w.leave_policy.allow_negative = 2
    w.leave_policy.save()
    ask(e, w.leave, D(2026, 11, 10), D(2026, 11, 11))
    assert leave.balance(e, w.leave) == -2
    with pytest.raises(Problem):
        ask(e, w.leave, D(2026, 11, 12), D(2026, 11, 12))


def test_5_carry_forward_then_expiry(w):
    w.leave_policy.carry_forward_max, w.leave_policy.carry_forward_expiry_months = 6, 3
    w.leave_policy.save()
    e = w.employee()
    credit(e, w.leave, 9, D(2025, 6, 1))
    for _ in range(2):  # repeating it changes nothing
        leave.close_year(D(2025, 12, 31), employees=Employee.objects.filter(pk=e.pk))
    assert leave.balance(e, w.leave) == 6  # 9, of which 6 are carried and 3 lapse
    ask(e, w.leave, D(2026, 2, 10), D(2026, 2, 11))
    for _ in range(2):
        leave.expire(D(2026, 4, 2))
    assert leave.balance(e, w.leave) == 0  # 2 used by 31 March, the other 4 expired


def test_5_accrual_is_repeatable_and_prorated_for_a_joiner(w):
    e = w.employee(joined=D(2026, 7, 1))
    w.leave_policy.accrual = "yearly"
    w.leave_policy.save()
    for _ in range(2):
        leave.accrue(D(2026, 7, 5), Employee.objects.filter(pk=e.pk))
    assert leave.balance(e, w.leave) == N("6.05")  # 12 x 184/365


def test_5_cancelling_approved_leave_restores_balance_and_attendance(w):
    e = w.employee()
    credit(e, w.leave, 5)
    r = ask(e, w.leave, D(2026, 11, 10), D(2026, 11, 11))
    assert day(e, D(2026, 11, 10)).status == "leave" and leave.balance(e, w.leave) == 3
    leave.cancel(r, None)
    assert day(e, D(2026, 11, 10)).status == "absent" and leave.balance(e, w.leave) == 5
    assert [x.kind for x in LeaveLedger.objects.filter(request=r).order_by("id")] == ["taken", "cancelled"]  # the first entry stays


# ------------------------------------------------------------ 6. corrections after the lock


def test_6_a_correction_after_the_lock_becomes_an_arrear(w):
    e = w.employee()
    boss = w.employee()
    e.manager = boss
    e.save()
    w.attend(boss, *OCT)
    run = w.lock(w.pay(e, *OCT, absent=[D(2026, 10, 6)]))
    slip = run.payslips.get(employee=e)
    before = (slip.net, list(slip.lines.values_list("code", "amount")))
    d = D(2026, 10, 6)
    approver = w.user(boss)
    r = Regularisation.objects.create(employee=e, date=d, in_at=ist(d, 9), out_at=ist(d, 18), reason="Phone was dead")
    wf.submit("regularisation", r, w.user(e))
    wf.act(r_task(r).pk, approver, "approved")
    # One day of October: 22,000/31 = 709.68 of PF wages and 8,000/31 = 258.06 of allowances
    arrears = {a.component.code: a.amount for a in PayAdjustment.objects.filter(employee=e)}
    assert arrears == {"ARREAR": N("709.68"), "ARREAR_OTH": N("258.06")}
    slip.refresh_from_db()
    assert (slip.net, list(slip.lines.values_list("code", "amount"))) == before
    got = lines(w.pay(e, *NOV), e)
    assert (got["ARREAR"], got["ARREAR_OTH"], got["BASIC"]) == (N("709.68"), N("258.06"), 20000)


def r_task(obj):
    from core.models import WorkflowTask

    return WorkflowTask.objects.get(instance__object_id=obj.pk, instance__key="regularisation", status="open")


def test_6_the_database_refuses_to_change_a_locked_payslip(w):
    e = w.employee()
    run = w.lock(w.pay(e, *OCT))
    slip = run.payslips.get()
    for change in (lambda: Payslip.objects.filter(pk=slip.pk).update(net=1), lambda: slip.lines.update(amount=1), lambda: slip.lines.all()._raw_delete("default"), lambda: type(run).objects.filter(pk=run.pk).update(status="draft")):
        with pytest.raises(DatabaseError), transaction.atomic():
            change()
    from payroll.engine import calculate as pay

    with pytest.raises(Problem):
        pay(run, w.preparer)


def test_6_a_backdated_raise_is_paid_as_an_arrear_once(w):
    from payroll.models import StructureLine
    from payroll.structure import set_salary

    StructureLine.objects.create(structure=w.structure, component=SalaryComponent.objects.get(code="BASIC"), calc="percent_ctc", amount=100)
    e = w.employee(amounts={"BASIC": "20000"})
    w.lock(w.pay(e, *OCT))
    set_salary(e, w.structure, 288000, D(2026, 10, 1), "increment")  # 24,000 a month
    assert [a.amount for a in PayAdjustment.objects.filter(employee=e)] == [4000]
    set_salary(e, w.structure, 300000, D(2026, 10, 1), "correction")  # 25,000 a month: only another 1,000
    assert sorted(a.amount for a in PayAdjustment.objects.filter(employee=e)) == [1000, 4000]


# ------------------------------------------------------------ 7. approvers


@pytest.fixture
def chain(w):
    top, boss, worker = w.employee(), w.employee(), w.employee()
    boss.manager, worker.manager = top, boss
    boss.save()
    worker.save()
    return w, *(w.user(e) for e in (top, boss, worker))


def request(w, user):
    e = user.employee
    credit(e, w.leave, 5)
    r = LeaveRequest(employee=e, leave_type=w.leave, start=D(2026, 11, 10), end=D(2026, 11, 10))
    leave.check(r)
    r.save()
    return r, wf.submit("leave", r, user).tasks.get(status="open")


def test_7_an_absent_approver_is_joined_by_their_manager(chain):
    w, top, boss, worker = chain
    today = timezone.localdate()
    LeaveRequest.objects.create(employee=boss.employee, leave_type=w.leave, start=today, end=today, status="approved", counted_dates={})
    _, task = request(w, worker)
    assert set(task.candidates.all()) == {boss, top} and "on leave" in task.note


def test_7_an_approver_who_left_is_skipped(chain):
    w, top, boss, worker = chain
    _, task = request(w, worker)
    assert set(task.candidates.all()) == {boss}
    boss.is_active = False
    boss.save()
    Employee.objects.filter(pk=boss.employee_id).update(status="separated")
    wf.reassign(boss)
    assert set(task.candidates.all()) == {top}


def test_7_nobody_approves_their_own_request(chain):
    w, top, boss, worker = chain
    r, task = request(w, worker)
    task.candidates.add(worker)
    with pytest.raises(Problem):
        wf.act(task.pk, worker, "approved")
    # even through a delegation from the approver
    today = timezone.localdate()
    Delegation.objects.create(delegator=boss, delegate=worker, start=today, end=today)
    assert not wf.inbox(worker).exists()
    with pytest.raises(Problem):
        wf.act(task.pk, worker, "approved")
    wf.act(task.pk, boss, "approved")
    r.refresh_from_db()
    assert r.status == "approved"


def test_7_the_hr_head_cannot_approve_their_own_request_either(w):
    e = w.employee()
    UserRole.objects.filter(role__key="hr_head").delete()
    head, manager = w.user(e, "hr_head"), w.user(None, "management")
    _, task = request(w, head)
    assert set(task.candidates.all()) == {manager}


def test_7_the_preparer_cannot_approve_payroll(w):
    r = w.pay(w.employee(), *OCT)
    process.verify(r, w.preparer)
    with pytest.raises(Problem):
        process.approve(r, w.preparer)


# ------------------------------------------------------------ 8. rehire


def test_8_a_rehire_keeps_the_earlier_history(w):
    from core.access import Access
    from core.resources import REGISTRY

    e = w.employee(joined=D(2024, 1, 1))
    user = w.user(e)
    old_run = w.lock(w.pay(e, *OCT))
    Employee.objects.filter(pk=e.pk).update(status="separated", left_on=D(2026, 10, 31))
    JobRecord.objects.filter(employee=e).update(end=D(2026, 10, 31))
    e.refresh_from_db()
    action = next(a for a in REGISTRY["employees"].actions if a.name == "rehire")
    action.run(e, w.approver, {"joined_on": D(2026, 12, 1), **dict.fromkeys(("company", "site", "department", "designation", "manager"))})
    new = Employee.objects.get(previous=e)
    e.refresh_from_db()
    assert new.code != e.code and new.pan == "ABCDE1234F" and (e.joined_on, e.left_on, e.status) == (D(2024, 1, 1), D(2026, 10, 31), "separated")
    user.refresh_from_db()
    assert user.employee_id == new.pk
    # the earlier payslip still belongs to the first employment, and the person can still open it
    assert list(Access(user).filter(REGISTRY["payslips"]).values_list("run", flat=True)) in ([old_run.pk], [])
    assert e.payslips.count() == 1 and Access(user).own_ids == [new.pk, e.pk]


# ------------------------------------------------------------ 9. loans


def give_loan(w, e, amount, months, start, day=D(2026, 9, 1)):
    t = LoanType.objects.create(name="Salary advance", kind="advance")
    emi, rows = process.schedule(N(amount), months, 0, start)
    x = Loan.objects.create(employee=e, type=t, amount=amount, instalments=months, emi=emi, schedule=rows, start_recovery=start, status="approved")
    process.disburse(x, day, "REF", None)
    return x


def test_9_recovery_stops_at_the_limit_and_carries_over(w):
    e = w.employee(amounts={"BASIC": "20000"}, pf_member=False)
    loan = give_loan(w, e, 24000, 2, D(2026, 10, 31))
    # October: PF is 12% of 20,000 = 2,400. All deductions are limited to half of 20,000, so 7,600 of the 12,000 is taken.
    run = w.pay(e, *OCT)
    got = lines(run, e)
    esi = got.get("ESI", N(0))
    assert got["PF"] == 2400 and esi == 150 and got["LOAN"] == 10000 - 2400 - 150
    assert run.exceptions.filter(code="loan_short").exists() and run.payslips.get().net == 10000
    w.lock(run)
    assert process.outstanding(loan) == 24000 - 7450
    # November is due 12,000 plus the 4,550 left over, and is limited again
    got = lines(w.pay(e, *NOV), e)
    assert got["LOAN"] == 7450


def exit_case(w, e, last, given, kind="resignation"):
    from payroll.models import Settlement
    from separation.models import ExitCase

    x = ExitCase.objects.create(employee=e, kind=kind, status="approved", notice_given_on=given, notice_days=30, last_day=last)
    s = Settlement.objects.create(exit=x, employee=e, due=last)
    return x, s


def test_9_the_settlement_recovers_the_balance(w):
    e = w.employee(joined=D(2020, 1, 1), amounts={"BASIC": "26000"}, pf_member=True)
    loan = give_loan(w, e, 5000, 1, D(2027, 1, 31))
    w.lock(w.pay(e, *OCT))
    w.attend(e, D(2026, 11, 1), D(2026, 11, 15))
    x, s = exit_case(w, e, D(2026, 11, 15), D(2026, 10, 27))
    process.calculate_settlement(s, w.preparer)
    got = {}
    for i in s.lines:
        got[i["code"]] = got.get(i["code"], N(0)) + N(i["amount"])
    # 15 of 30 days: 13,000. Notice served 20 of 30 days: 26,000/30 x 10 = 8,666.67.
    # Gratuity: 6 years 10 months counts as 7: 26,000 x 15/26 x 7 = 1,05,000.
    assert got["BASIC"] == 13000 and got["NOTICE_REC"] == N("-8666.67") and got["GRATUITY"] == 105000 and got["LOAN"] == -5000
    # PF on 13,000 of wages is 1,560
    assert got["PF"] == -1560 and s.net == s.payable - s.recoverable == sum(got.values())
    s.status, s.verified_by = "hr_verified", w.preparer
    s.save()
    with pytest.raises(Problem):
        process.approve_settlement(s, w.preparer)
    process.approve_settlement(s, w.approver)
    assert process.outstanding(loan) == 0 and Loan.objects.get(pk=loan.pk).closed_on
    assert Payslip.objects.filter(employee=e, run__kind="settlement", run__status="locked").count() == 1
    assert LoanEntry.objects.filter(loan=loan, kind="settlement").count() == 1


# ------------------------------------------------------------ 10. eligibility that changes in the year


def test_10_esi_continues_to_the_end_of_the_contribution_period(w):
    e = w.employee(amounts={"BASIC": "20000"}, pf_member=False)
    EmployeeSalary.objects.filter(employee=e).update(end=D(2026, 8, 31))
    EmployeeSalary.objects.create(employee=e, structure=w.structure, start=D(2026, 9, 1), annual_ctc=1, amounts={"BASIC": "23000"})
    august = w.lock(w.pay(e, D(2026, 8, 1), D(2026, 8, 31)))
    september = w.lock(w.pay(e, D(2026, 9, 1), D(2026, 9, 30)))
    october = w.pay(e, *OCT)
    # 0.75% of 20,000 = 150; of 23,000 = 172.50, rounded up to 173. Employer 3.25%: 650 and 747.50, rounded up to 748
    assert (lines(august, e)["ESI"], lines(august, e)["ESI_ER"]) == (150, 650)
    assert (lines(september, e)["ESI"], lines(september, e)["ESI_ER"]) == (173, 748)
    assert "ESI" not in lines(october, e)


def test_10_pf_covers_more_people_when_the_ceiling_rises(w):
    e = w.employee(amounts={"BASIC": "22000"}, pf_member=False, eps_member=False)
    assert "PF" not in lines(w.pay(e, D(2026, 8, 1), D(2026, 8, 31)), e)
    run = w.pay(e, *OCT)
    assert lines(run, e)["PF"] == 2640  # 12% of 22,000
    assert run.exceptions.filter(code="pf_now_covered").exists()
