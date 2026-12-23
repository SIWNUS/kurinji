"""Attendance calculation.

`calculate_day` is a pure function so that it can be tested by hand. `calculate` loads a batch of people and
a range of days, calls it, and stores the results. Frozen days are never touched here; see `correct_frozen`.
"""
import datetime
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from operator import itemgetter

from django.db.models import Q
from django.utils import timezone

from core.dates import DAY, at, days
from core.db import atomic
from people.models import Employee, JobRecord

from .models import AttendanceDay, AttendancePolicy, LeaveRequest, OutdoorRequest, Punch, RosterEntry, Shift, ShiftAssignment

HALF, ONE, ZERO = Decimal("0.5"), Decimal("1"), Decimal("0")


@dataclass
class DayInput:
    date: datetime.date
    shift: Shift | None
    week_off: bool = False
    holiday: bool = False
    punches: list = field(default_factory=list)  # [(datetime, direction)] in order
    leave: Decimal = ZERO  # 0, 0.5 or 1 day of approved leave
    leave_paid: bool = True
    outdoor: str = ""  # on_duty or wfh
    passes: int = 0  # approved gate pass minutes
    employed: bool = True
    daily: bool = False
    tz: str = "Asia/Kolkata"


@dataclass
class DayResult:
    status: str
    payable: Decimal = ZERO
    lop: Decimal = ZERO
    first_in: datetime.datetime | None = None
    last_out: datetime.datetime | None = None
    worked: int = 0
    breaks: int = 0
    late: int = 0
    early: int = 0
    overtime: int = 0
    exception: str = ""


def minutes(a, b):
    return max(int((b - a).total_seconds() // 60), 0)


def shift_times(shift, day, tz):
    start = at(day, shift.start, tz)
    return start, at(day + DAY if shift.crosses_midnight else day, shift.end, tz)


def drop_duplicates(punches, window):
    out = []
    for p in punches:
        if out and minutes(out[-1][0], p[0]) < window and (p[1] == out[-1][1] or "auto" in (p[1], out[-1][1])):
            continue
        out.append(p)
    return out


def settle_seen(punches):
    """A camera only saw somebody pass. That can open or close the day, but it is never a break and never overrides a real punch."""
    if not any(d == "seen" for _, d in punches):
        return punches
    out, end = [], len(punches) - 1
    for i, (t, d) in enumerate(punches):
        if d != "seen":
            out.append((t, d))
        elif i == 0:
            if end == 0 or punches[1][1] != "in":
                out.append((t, "in"))
        elif i == end and not (out and out[-1][1] == "out"):
            out.append((t, "out"))
    if any(d == "auto" for _, d in out):
        out = [(t, "auto") for t, _ in out]
    return out


def work_span(punches):
    """First in, last out, and time spent out in between."""
    punches = settle_seen(punches)
    if not punches:
        return None, None, 0, ""
    directed = [p for p in punches if p[1] != "auto"]
    if len(directed) == len(punches):
        first = next((t for t, d in punches if d == "in"), None)
        last = next((t for t, d in reversed(punches) if d == "out"), None)
        if first is None or last is None or last < first:
            return first, last if first is None or (last and last >= first) else None, 0, "missing_in" if first is None else "missing_out"
        away, left = 0, None
        for t, d in punches:
            if t < first or t > last:
                continue
            if d in ("out", "break_out") and left is None:
                left = t
            elif d in ("in", "break_in") and left is not None:
                away += minutes(left, t)
                left = None
        return first, last, away, ""
    times = [t for t, _ in punches]
    if len(times) == 1:
        return (None, times[0], 0, "missing_in") if punches[0][1] == "out" else (times[0], None, 0, "missing_out")
    away = sum(minutes(times[i], times[i + 1]) for i in range(1, len(times) - 1, 2)) if len(times) % 2 == 0 else 0
    return times[0], times[-1], away, ""


def calculate_day(d: DayInput, p) -> DayResult:
    if not d.employed:
        return DayResult("not_employed")
    first, last, away, exception = work_span(drop_duplicates(d.punches, p.duplicate_window_minutes))
    r = DayResult("absent", first_in=first, last_out=last, exception=exception)
    planned = 0
    if d.shift:
        s, e = shift_times(d.shift, d.date, d.tz)
        planned = minutes(s, e) - d.shift.break_minutes
    if first and last:
        away = max(away - d.passes, 0)
        gross = minutes(first, last)
        r.breaks = away
        if not away and p.unpaid_break and d.shift and d.leave != HALF and gross > p.half_day_minutes:
            r.breaks = d.shift.break_minutes
        r.worked = max(gross - r.breaks, 0)
    if d.punches and not d.shift:
        r.exception = r.exception or "no_shift"

    if d.week_off or d.holiday:
        r.status = "holiday" if d.holiday else "week_off"
        r.overtime = r.worked if r.worked >= p.overtime_after_minutes else 0
        # Daily-wage workers are paid for holidays but not for their weekly day off.
        r.payable = ZERO if d.daily and not d.holiday else ONE
        if d.leave and not d.leave_paid:
            r.status, r.payable, r.lop, r.overtime = "leave", ZERO, ONE, 0
        elif d.leave:
            r.status, r.payable = "leave", ONE
        return r

    if d.shift and first and last:
        s, e = shift_times(d.shift, d.date, d.tz)
        late, early = minutes(s, first) if first > s else 0, minutes(last, e) if last < e else 0
        r.late = late if late > p.late_grace_minutes else 0
        r.early = early if early > p.early_grace_minutes else 0
        extra = r.worked - planned
        r.overtime = extra if extra >= max(p.overtime_after_minutes, 1) else 0

    full = min(p.full_day_minutes, planned) if planned else p.full_day_minutes
    allowance = p.late_grace_minutes + p.early_grace_minutes
    present = ONE if r.worked >= full - allowance else HALF if r.worked >= p.half_day_minutes else ZERO
    if d.outdoor:
        r.status, r.payable, r.exception, r.late, r.early = d.outdoor, ONE, "", 0, 0
        return r
    if d.leave == ONE:
        r.status, r.exception, r.late, r.early, r.overtime = "leave", "", 0, 0, 0
        r.payable, r.lop = (ONE, ZERO) if d.leave_paid else (ZERO, ONE)
        return r
    if d.leave == HALF:
        r.status, r.late, r.early = "half_leave", 0, 0
        worked = HALF if present > ZERO or r.worked >= p.half_day_minutes - allowance else ZERO
        r.payable = worked + (HALF if d.leave_paid else ZERO)
        r.lop = ONE - r.payable
        return r
    r.status = {ONE: "present", HALF: "half_day", ZERO: "absent"}[present]
    r.payable, r.lop = present, ONE - present
    return r


# ---------------------------------------------------------------- loading


first = itemgetter(0)


class Loader:
    """Everything needed to work out days for a batch of employees, in a fixed number of queries."""

    def __init__(self, ids, start, end):
        lo, hi = start - DAY, end + DAY * 2
        self.employees = {e.pk: e for e in Employee.objects.filter(pk__in=ids).select_related("site", "category", "site__state")}
        self.jobs = defaultdict(list)
        for j in JobRecord.objects.filter(employee__in=ids).select_related("site", "category").order_by("start", "id"):
            if j.end is None or j.end >= j.start:
                self.jobs[j.employee_id].append(j)
        self.roster = {(r.employee_id, r.date): r for r in RosterEntry.objects.filter(employee__in=ids, date__range=(lo, hi), published=True).select_related("shift")}
        self.assign = defaultdict(list)
        self.group_assign = []
        for a in ShiftAssignment.objects.filter(Q(employee__in=ids) | Q(employee__isnull=True)).filter(Q(end__isnull=True) | Q(end__gte=lo), start__lte=hi).select_related("shift").order_by("-start", "-id"):
            (self.assign[a.employee_id] if a.employee_id else self.group_assign).append(a)
        self.group_assign.sort(key=lambda a: -(2 * bool(a.site_id) + bool(a.department_id)))  # the most specific rule wins
        self.punches = defaultdict(list)
        for p in Punch.objects.filter(employee__in=ids, ignored=False, at__gte=at(lo, datetime.time(0), "UTC"), at__lte=at(hi, datetime.time(23, 59), "UTC")).order_by("at", "id").values_list("employee", "at", "direction", "outside_fence"):
            self.punches[p[0]].append(p[1:])
        self.leaves = defaultdict(dict)
        for q in LeaveRequest.objects.filter(employee__in=ids, status="approved", start__lte=hi, end__gte=lo).select_related("leave_type"):
            for day, n in q.counted_dates.items():
                old = self.leaves[q.employee_id].get(day)
                total = Decimal(str(n)) + (old[0] if old else ZERO)
                self.leaves[q.employee_id][day] = (min(total, ONE), q.leave_type.paid)
        self.outdoor = defaultdict(list)
        for o in OutdoorRequest.objects.filter(employee__in=ids, status="approved", start__lte=hi, end__gte=lo):
            self.outdoor[o.employee_id].append(o)
        self.policies = list(AttendancePolicy.objects.all())
        self.holidays = holiday_map(lo, hi)
        self.calendars = calendars()

    def job(self, emp, day):
        found = None
        for j in self.jobs[emp.pk]:
            if j.start <= day and (j.end is None or j.end >= day):
                found = j
        return found or emp

    def shift(self, emp, day, job):
        r = self.roster.get((emp.pk, day))
        a = next((x for x in self.assign[emp.pk] if x.start <= day and (x.end is None or x.end >= day)), None)
        if a is None:
            a = next((x for x in self.group_assign if x.start <= day and (x.end is None or x.end >= day) and x.site_id in (None, job.site_id) and x.department_id in (None, job.department_id)), None)
        if r:
            return r.shift or (a.shift if a else None), r.week_off
        return (a.shift, day.weekday() in a.week_offs) if a else (None, day.weekday() == 6)

    def policy(self, job):
        best, score = None, -1
        for p in self.policies:
            if p.site_id not in (None, job.site_id) or p.company_id not in (None, job.company_id) or p.category_id not in (None, job.category_id):
                continue
            s = 4 * bool(p.site_id) + 2 * bool(p.category_id) + bool(p.company_id)
            if s > score:
                best, score = p, s
        return best or AttendancePolicy()

    def holiday(self, job, day):
        return day in self.holidays.get(calendar_for(job, self.calendars), {})

    def boundary(self, emp, day):
        """The moment that separates the punches of one working day from the next."""
        job = self.job(emp, day)
        tz = job.site.timezone
        prev, _ = self.shift(emp, day - DAY, self.job(emp, day - DAY))
        cur, _ = self.shift(emp, day, job)
        if not cur and not prev:
            return at(day, datetime.time(4), tz)
        cur = cur or prev
        start = at(day, cur.start, tz)
        if prev:
            gap = start - shift_times(prev, day - DAY, tz)[1]
            if gap > datetime.timedelta(0):
                return start - min(gap / 2, datetime.timedelta(hours=4))
        return start - datetime.timedelta(hours=4)

    def day_input(self, emp, day):
        job = self.job(emp, day)
        shift, off = self.shift(emp, day, job)
        lo, hi = self.boundary(emp, day), self.boundary(emp, day + DAY)
        leave, paid = self.leaves[emp.pk].get(day.isoformat(), (ZERO, True))
        outdoor, passes = "", 0
        for o in self.outdoor[emp.pk]:
            if o.start <= day <= o.end:
                if o.kind == "gate_pass":
                    if o.from_time and o.to_time:
                        passes += minutes(at(day, o.from_time, "UTC"), at(day, o.to_time, "UTC"))
                else:
                    outdoor = o.kind
        every = self.punches[emp.pk]  # sorted by time
        mine = every[bisect_left(every, lo, key=first):bisect_left(every, hi, key=first)]
        d = DayInput(day, shift, off, self.holiday(job, day), [(p[0], p[1]) for p in mine], leave, paid, outdoor, passes,
                     emp.joined_on <= day and (emp.left_on is None or day <= emp.left_on), job.category.pay_basis == "daily", job.site.timezone)
        return d, self.policy(job), any(p[2] for p in mine)


def calendars():
    from org.models import HolidayCalendar

    return list(HolidayCalendar.objects.filter(active=True))


def holiday_map(lo, hi):
    from org.models import Holiday

    out = defaultdict(dict)
    for h in Holiday.objects.filter(date__range=(lo, hi), optional=False):
        out[h.calendar_id][h.date] = h.name
    return out


def calendar_for(job, cals):
    if job.holiday_calendar_id:
        return job.holiday_calendar_id
    best, score = None, -1
    for c in cals:
        state = job.site.state_id
        if c.site_id not in (None, job.site_id) or c.state_id not in (None, state) or c.company_id not in (None, job.company_id):
            continue
        s = 4 * bool(c.site_id) + 2 * bool(c.state_id) + bool(c.company_id)
        if s > score:
            best, score = c.pk, s
    return best


def to_row(emp, day, d, r, outside):
    return AttendanceDay(
        employee_id=emp.pk, date=day, shift=d.shift, status=r.status, first_in=r.first_in, last_out=r.last_out, worked_minutes=r.worked,
        break_minutes=r.breaks, late_minutes=r.late, early_minutes=r.early, overtime_minutes=r.overtime, payable=r.payable, lop=r.lop,
        exception=r.exception or ("outside_fence" if outside else ""), calculated_at=timezone.now())


FIELDS = ["shift", "status", "first_in", "last_out", "worked_minutes", "break_minutes", "late_minutes", "early_minutes", "overtime_minutes", "payable", "lop", "exception", "calculated_at"]


def calculate(ids, start, end, batch=250):
    """Recalculate every day that is not frozen. Days in the future are left alone."""
    end = min(end, timezone.localdate(timezone=timezone.get_fixed_timezone(330)))
    ids = list(ids)
    if start > end:
        return 0
    n = 0
    for i in range(0, len(ids), batch):
        part = ids[i:i + batch]
        load = Loader(part, start, end)
        frozen = set(AttendanceDay.objects.filter(employee__in=part, date__range=(start, end), frozen=True).values_list("employee", "date"))
        rows = []
        for pk in part:
            emp = load.employees.get(pk)
            if not emp:
                continue
            late_run, previous_out = 0, None
            for day in days(start, end):
                if (pk, day) in frozen:
                    continue
                d, p, outside = load.day_input(emp, day)
                r = calculate_day(d, p)
                if r.status == "not_employed":
                    continue
                if r.late and p.late_count_half_day:
                    late_run += 1
                    if late_run % p.late_count_half_day == 0 and r.payable == ONE and r.status == "present":
                        r.payable, r.lop = HALF, HALF
                if previous_out and r.first_in and not r.exception and minutes(previous_out, r.first_in) < float(p.min_rest_hours) * 60:
                    r.exception = "short_rest"
                previous_out = r.last_out or previous_out
                rows.append(to_row(emp, day, d, r, outside))
        with atomic():
            AttendanceDay.objects.bulk_create(rows, batch_size=2000, update_conflicts=True, unique_fields=["employee", "date"], update_fields=FIELDS)
            AttendanceDay.objects.filter(employee__in=part, date__range=(start, end), frozen=False).filter(Q(employee__left_on__lt=start) | Q(employee__joined_on__gt=end)).delete()
        n += len(rows)
    return n


def recalculate(employee, start, end, by=None):
    """After a correction, leave or roster change: update open days, and turn changes to locked days into arrears."""
    calculate([employee.pk], start, end)
    locked = list(AttendanceDay.objects.filter(employee=employee, date__range=(start, end), frozen=True))
    if locked:
        correct_frozen(employee, locked, by)


def correct_frozen(employee, rows, by=None):
    from payroll.arrears import attendance_arrear

    load = Loader([employee.pk], min(r.date for r in rows), max(r.date for r in rows))
    emp = load.employees[employee.pk]
    for old in rows:
        d, p, outside = load.day_input(emp, old.date)
        new = calculate_day(d, p)
        diff = old.lop - new.lop
        if diff or new.status != old.status:
            for k, v in {"status": new.status, "first_in": new.first_in, "last_out": new.last_out, "worked_minutes": new.worked, "late_minutes": new.late,
                         "early_minutes": new.early, "payable": new.payable, "lop": new.lop, "exception": new.exception}.items():
                setattr(old, k, v)
            old.note = "Corrected after payroll was locked. The difference is paid as an arrear."
            old.save()
        if diff:
            attendance_arrear(employee, old.date, diff, by)
