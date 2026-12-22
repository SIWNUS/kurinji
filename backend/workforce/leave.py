"""Leave: counting days, balances, accrual, carry-forward and expiry. The ledger is the only source of a balance."""
import datetime
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from core.conditions import subject_of  # noqa: F401
from core.dates import DAY, add_months, days
from core.db import atomic
from core.errors import Problem

from .engine import Loader
from .models import AttendanceDay, LeaveLedger, LeavePolicy, LeaveRequest

ZERO, HALF, ONE = Decimal("0"), Decimal("0.5"), Decimal("1")


def year_start_month():
    from core.models import Setting

    s = Setting.objects.filter(key="leave-year").first()
    return int((s.value if s else {}).get("start_month", 1))


def leave_year(day):
    m = year_start_month()
    start = datetime.date(day.year if day.month >= m else day.year - 1, m, 1)
    return start, add_months(start, 12) - DAY


def policy_for(employee, leave_type, policies=None):
    best, score = None, -1
    for p in policies if policies is not None else LeavePolicy.objects.filter(leave_type=leave_type):
        if p.leave_type_id != leave_type.pk or p.gender and p.gender != employee.gender:
            continue
        if p.site_id not in (None, employee.site_id) or p.state_id not in (None, employee.site.state_id) or p.company_id not in (None, employee.company_id) or p.category_id not in (None, employee.category_id):
            continue
        s = 8 * bool(p.site_id) + 4 * bool(p.state_id) + 2 * bool(p.category_id) + bool(p.company_id)
        if s > score:
            best, score = p, s
    return best


def balance(employee, leave_type, on=None):
    qs = LeaveLedger.objects.filter(employee=employee, leave_type=leave_type)
    if on:
        qs = qs.filter(date__lte=on)
    return qs.aggregate(t=Sum("days"))["t"] or ZERO


def pending_days(employee, leave_type, exclude=None):
    return LeaveRequest.objects.filter(employee=employee, leave_type=leave_type, status="pending").exclude(pk=exclude).aggregate(t=Sum("days"))["t"] or ZERO


def count_days(employee, start, end, half, sandwich, exclude=None):
    """Days that leave will use, by date.

    Holidays and week-offs are free, unless the sandwich rule is on and they fall between two leave days. That
    includes a gap between this request and another one, so that splitting a request does not avoid the rule.
    """
    load = Loader([employee.pk], start - DAY * 10, end + DAY * 10)
    emp = load.employees[employee.pk]

    def off(day):
        job = load.job(emp, day)
        return load.shift(emp, day, job)[1] or load.holiday(job, day)

    span = list(days(start, end))
    counted = {}
    working = [d for d in span if not off(d)]
    for d in span:
        if d in working:
            counted[d] = HALF if (half == "start" and d == working[0]) or (half == "end" and d == working[-1]) else ONE
        elif sandwich and working and working[0] < d < working[-1]:
            counted[d] = ONE
    if sandwich and working:
        taken = set()
        for q in LeaveRequest.objects.filter(employee=employee, status__in=["pending", "approved"], start__lte=end + DAY * 10, end__gte=start - DAY * 10).exclude(pk=exclude):
            taken |= {datetime.date.fromisoformat(k) for k in q.counted_dates}
        for edge, step, blocked in ((working[0], -DAY, half == "start"), (working[-1], DAY, half == "end")):
            if blocked:
                continue
            gap, d = [], edge + step
            while off(d) and len(gap) < 8:
                gap.append(d)
                d += step
            if gap and d in taken:
                counted.update({g: ONE for g in gap if g not in taken})
    return {d.isoformat(): float(n) for d, n in sorted(counted.items())}


def check(req, created=True):
    """Policy checks. Fills in the days used."""
    e, t = req.employee, req.leave_type
    if req.end < req.start:
        raise Problem("The last day is before the first day.", "end")
    if (req.end - req.start).days > 366:
        raise Problem("Leave cannot be longer than a year.", "end")
    if req.start < e.joined_on or (e.left_on and req.end > e.left_on):
        raise Problem("Leave must fall within employment.", "start")
    p = policy_for(e, t)
    if not p:
        raise Problem(f"{t.name} is not available for you. Ask HR if you think it should be.", "leave_type")
    if req.half and not p.allow_half_day:
        raise Problem(f"{t.name} cannot be taken as a half day.", "half")
    req.counted_dates = count_days(e, req.start, req.end, req.half, p.sandwich, req.pk)
    req.days = Decimal(str(sum(req.counted_dates.values())))
    if not req.days:
        raise Problem("These dates are already holidays or week-offs, so no leave is needed.", "start")
    for other in LeaveRequest.objects.filter(employee=e, status__in=["pending", "approved"], start__lte=req.end, end__gte=req.start).exclude(pk=req.pk):
        both = [d for d in req.counted_dates if req.counted_dates[d] + other.counted_dates.get(d, 0) > 1]
        if both or (req.start == other.start and req.half == other.half):
            raise Problem(f"You already have leave from {other.start:%d %b} to {other.end:%d %b}. Cancel it first or choose other dates.", "start")
    if (req.start - e.joined_on).days < p.min_service_days:
        raise Problem(f"{t.name} is available after {p.min_service_days} days of service.", "leave_type")
    if p.max_consecutive and req.days > p.max_consecutive:
        raise Problem(f"{t.name} is limited to {p.max_consecutive} days at a time.", "end")
    today = timezone.localdate()
    if created and p.notice_days and req.start >= today and (req.start - today).days < p.notice_days:
        raise Problem(f"Apply for {t.name} at least {p.notice_days} days ahead.", "start")
    if p.document_after_days and req.days > p.document_after_days and not req.document_id:
        raise Problem(f"Attach a document for {t.name} longer than {p.document_after_days} days.", "document")
    if t.kind != "unpaid":
        left = balance(e, t) - pending_days(e, t, req.pk) - req.days
        if left < -p.allow_negative:
            raise Problem(f"Your {t.name} balance is {balance(e, t).normalize():f} days, which is not enough for {req.days.normalize():f}. Choose fewer days or another leave type.", "end")


def approve(req, user):
    if req.leave_type.kind != "unpaid":
        LeaveLedger.objects.create(employee=req.employee, leave_type=req.leave_type, date=req.start, kind="taken", days=-req.days, request=req, created_by=user, reference=f"leave:{req.pk}")
    _apply(req, user)


def cancel(req, user):
    """Works before or after the leave was taken. The ledger gets a reversing entry; the first entry stays."""
    was = req.status
    with atomic():
        req.status = "cancelled"
        req.save()
        if was == "approved":
            taken = LeaveLedger.objects.filter(request=req).aggregate(t=Sum("days"))["t"] or ZERO
            if taken:
                LeaveLedger.objects.create(employee=req.employee, leave_type=req.leave_type, date=timezone.localdate(), kind="cancelled", days=-taken, request=req, created_by=user, reference=f"leave:{req.pk}:cancel")
            _apply(req, user)


def _apply(req, user):
    from .engine import recalculate

    if not req.counted_dates:
        return
    first, last = (datetime.date.fromisoformat(f(req.counted_dates)) for f in (min, max))
    if AttendanceDay.objects.filter(employee=req.employee, date__range=(first, last), frozen=True).exists():
        LeaveRequest.objects.filter(pk=req.pk).update(late=True)
    recalculate(req.employee, first, last, user)


def rounded(n):
    return Decimal(n).quantize(Decimal("0.01"), ROUND_HALF_UP)


def accrue(today=None, employees=None):
    """Credits leave due up to a date. Each credit has a unique reference, so running it twice adds nothing."""
    from people.models import Employee

    today = today or timezone.localdate()
    policies = list(LeavePolicy.objects.filter(leave_type__active=True).exclude(accrual="none").select_related("leave_type"))
    types = {p.leave_type_id: p.leave_type for p in policies}
    start, end = leave_year(today)
    month = today.replace(day=1)
    rows = []
    for e in (employees if employees is not None else Employee.objects.filter(status__in=["active", "on_notice"])).select_related("site", "category"):
        for t in types.values():
            p = policy_for(e, t, policies)
            if not p or not p.days_per_year or p.accrual == "none" or e.joined_on > today:
                continue
            if (today - e.joined_on).days < p.min_service_days and p.accrual == "yearly":
                continue
            if p.accrual == "monthly":
                last = add_months(month, 1) - DAY
                served = (last - max(e.joined_on, month)).days + 1
                amount, ref, date = rounded(p.days_per_year / 12 * served / last.day), f"accrual:{t.code}:{month:%Y-%m}", month
            else:
                served = (end - max(e.joined_on, start)).days + 1
                amount, ref, date = rounded(p.days_per_year * served / ((end - start).days + 1)), f"accrual:{t.code}:{start:%Y}", max(start, e.joined_on)
            rows.append((e, t, p, amount, ref, date))
    existing = set(LeaveLedger.objects.filter(reference__in={r[4] for r in rows}, employee__in={r[0].pk for r in rows}).values_list("employee", "reference"))
    out = []
    for e, t, p, amount, ref, date in rows:
        if (e.pk, ref) in existing:
            continue
        if p.max_balance is not None:
            amount = max(min(amount, p.max_balance - balance(e, t)), ZERO)
        if amount:
            out.append(LeaveLedger(employee=e, leave_type=t, date=date, kind="accrual", days=amount, reference=ref))
    LeaveLedger.objects.bulk_create(out, batch_size=1000)
    return len(out)


def expire(today=None):
    """Lapses comp-off and carried days that were not used by their expiry date. Oldest credits are used first."""
    today = today or timezone.localdate()
    n = 0
    for c in LeaveLedger.objects.filter(expires_on__lt=today, days__gt=0).select_related("employee", "leave_type"):
        ref = f"expire:{c.pk}"
        if LeaveLedger.objects.filter(reference=ref).exists():
            continue
        used = -(LeaveLedger.objects.filter(employee=c.employee, leave_type=c.leave_type, kind__in=["taken", "cancelled", "encashed"], date__gte=c.date, date__lte=c.expires_on).aggregate(t=Sum("days"))["t"] or ZERO)
        older = LeaveLedger.objects.filter(employee=c.employee, leave_type=c.leave_type, expires_on__lt=c.expires_on, expires_on__gte=c.date, days__gt=0).aggregate(t=Sum("days"))["t"] or ZERO
        left = min(max(c.days - max(used - older, ZERO), ZERO), max(balance(c.employee, c.leave_type), ZERO))
        LeaveLedger.objects.create(employee=c.employee, leave_type=c.leave_type, date=c.expires_on + DAY, kind="expired", days=-left, reference=ref, note=f"Not used by {c.expires_on:%d %b %Y}")
        n += 1
    return n


def close_year(year_end, user=None, employees=None):
    """Carries forward up to the policy limit, and lapses or encashes the rest. Safe to run again."""
    from people.models import Employee

    policies = list(LeavePolicy.objects.select_related("leave_type"))
    totals = {"employees": 0, "carried": ZERO, "lapsed": ZERO}
    for e in (employees if employees is not None else Employee.objects.filter(status__in=["active", "on_notice"])).select_related("site", "category"):
        seen = False
        for t in {p.leave_type for p in policies if p.leave_type.kind in ("regular",) and p.leave_type.paid}:
            p = policy_for(e, t, policies)
            ref = f"close:{t.code}:{year_end}"
            if not p or LeaveLedger.objects.filter(employee=e, reference=ref).exists():
                continue
            left = balance(e, t, year_end)
            if left <= 0:
                continue
            carry = min(left, p.carry_forward_max)
            with atomic():
                LeaveLedger.objects.create(employee=e, leave_type=t, date=year_end, kind="lapsed", days=-left, reference=ref, created_by=user, note=f"Year closed. {carry} carried forward, {left - carry} lapsed.")
                if carry:
                    exp = add_months(year_end + DAY, p.carry_forward_expiry_months) - DAY if p.carry_forward_expiry_months else None
                    LeaveLedger.objects.create(employee=e, leave_type=t, date=year_end + DAY, kind="carry_forward", days=carry, expires_on=exp, reference=ref, created_by=user)
            totals["carried"] += carry
            totals["lapsed"] += left - carry
            seen = True
        totals["employees"] += seen
    return {k: str(v) for k, v in totals.items()}


def balances(employee):
    from .models import LeaveType

    out = []
    policies = list(LeavePolicy.objects.select_related("leave_type"))
    sums = dict(LeaveLedger.objects.filter(employee=employee).values_list("leave_type").annotate(t=Sum("days")))
    start, _ = leave_year(timezone.localdate())
    taken = dict(LeaveLedger.objects.filter(employee=employee, date__gte=start, kind__in=["taken", "cancelled"]).values_list("leave_type").annotate(t=Sum("days")))
    wait = dict(LeaveRequest.objects.filter(employee=employee, status="pending").values_list("leave_type").annotate(t=Sum("days")))
    for t in LeaveType.objects.filter(active=True).filter(Q(pk__in=sums) | Q(policies__isnull=False)).distinct():
        p = policy_for(employee, t, policies)
        if p:
            out.append({"id": t.pk, "code": t.code, "name": t.name, "colour": t.colour, "balance": sums.get(t.pk, ZERO), "taken": -(taken.get(t.pk, ZERO)), "pending": wait.get(t.pk, ZERO),
                        "unlimited": t.kind == "unpaid", "half_day": p.allow_half_day, "yearly": p.days_per_year})
    return out
