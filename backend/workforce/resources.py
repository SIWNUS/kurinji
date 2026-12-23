import datetime
from decimal import Decimal
from urllib.parse import urlsplit

from django.db.models import Q, Sum
from django.utils import timezone

from core import workflow as wf
from core.access import Access
from core.automation import action, dates, event
from core.dates import DAY, days
from core.errors import Problem
from core.resources import HR_RECORD, MASTER, REGISTRY, Action, F, Resource, register, simple
from people.models import Employee

from . import engine, leave
from . import models as m

REQ = {"employee": "own:vc", "manager": "team:vc", "hr_exec": "scope:vcx", "hr_head": "all:vcx", "site_supervisor": "site:vc", "payroll": "scope:v"}


def scoped_people(user, key, action, **filters):
    return Access.of(user).employees(key, action).filter(status__in=["active", "on_notice"], **{k: v for k, v in filters.items() if v})


# ---------------------------------------------------------------- attendance

simple("attendance-policies", m.AttendancePolicy, "attendance", MASTER, search=("name",), natural_key=("name",), company_path="company", shared_when_blank=True, label_plural="Attendance policies", list_fields=("name", "company", "site", "category", "late_grace_minutes", "full_day_minutes", "overtime_rate"))
simple("punches", m.Punch, "attendance", {"employee": "own:v", "manager": "team:v", "hr_exec": "scope:vxi", "hr_head": "all:vxi", "site_supervisor": "site:v"}, emp_path="employee", label_plural="Punches", creatable=False, editable=False, deletable=False,
       filters=("employee", "source", "ignored", "outside_fence", "at"), search=("employee__search",), ordering=("-at",), date_field="at", list_fields=("employee", "at", "direction", "source", "site", "outside_fence", "ignored"), help="The original record of every entry and exit. Nothing here can be edited.")


def recalc(obj, user, data):
    people = scoped_people(user, "attendance-days", "process", site=data["site"], company=data["company"])
    if (data["end"] - data["start"]).days > 62 or data["end"] < data["start"]:
        raise Problem("Choose up to two months.", "end")
    n = engine.calculate(people.values_list("pk", flat=True), data["start"], data["end"])
    return f"{n} days were calculated."


@register
class AttendanceDays(Resource):
    key, module, model, emp_path = "attendance-days", "attendance", m.AttendanceDay, "employee"
    label, label_plural = "Attendance day", "Attendance"
    help = "The result for each person and day. It is worked out from punches, shifts, leave and holidays, and is final once payroll is locked."
    creatable = editable = deletable = False
    list_fields = ("employee", "date", "status", "shift", "first_in", "last_out", "worked_minutes", "late_minutes", "overtime_minutes", "exception")
    filters, search, date_field = ("employee", "date", "status", "exception", "employee__site", "employee__department", "frozen"), ("employee__search",), "date"
    grants = {"employee": "own:v", "manager": "team:vx", "hr_exec": "scope:vxpi", "hr_head": "all:vxpi", "payroll": "scope:vx", "site_supervisor": "site:vx"}
    actions = [Action("recalculate", "Recalculate", recalc, "process", [F("start", "date", required=True), F("end", "date", required=True), F("company", "link", target="companies"), F("site", "link", target="sites")], collection=True)]


@register
class Regularisations(Resource):
    key, module, model, emp_path, workflow = "regularisations", "attendance", m.Regularisation, "employee", "regularisation"
    label, label_plural = "Attendance correction", "Attendance corrections"
    help = "Fix a missed punch. The original punches are kept. If payroll for that day is locked, the difference is paid as an arrear."
    list_fields = ("employee", "date", "in_at", "out_at", "reason", "status")
    filters, search, date_field = ("employee", "status", "date"), ("employee__search",), "date"
    grants = REQ

    def clean(self, obj, user, created):
        if obj.date > timezone.localdate():
            raise Problem("Choose a day that has already happened.", "date")
        if not obj.in_at and not obj.out_at:
            raise Problem("Enter the missing time in, time out, or both.", "in_at")
        for f in ("in_at", "out_at"):
            v = getattr(obj, f)
            if v and not -1 <= (timezone.localtime(v, timezone.get_fixed_timezone(330)).date() - obj.date).days <= 1:
                raise Problem("The time must be on this day, or the next morning for a night shift.", f)
        if obj.in_at and obj.out_at and obj.out_at <= obj.in_at:
            raise Problem("The time out must be after the time in.", "out_at")
        row = m.AttendanceDay.objects.filter(employee=obj.employee, date=obj.date).first()
        obj.original = {"status": row.status, "first_in": str(row.first_in or ""), "last_out": str(row.last_out or ""), "lop": str(row.lop)} if row else {}
        obj.late = bool(row and row.frozen)


def apply_regularisation(obj, user):
    for at, direction in ((obj.in_at, "in"), (obj.out_at, "out")):
        if at:
            m.Punch.objects.get_or_create(client_id=f"reg:{obj.pk}:{direction}", defaults=dict(employee=obj.employee, at=at, direction="auto", source="regularisation", site=obj.employee.site, verified_by=user))
    engine.recalculate(obj.employee, obj.date, obj.date, user)


wf.workflow("regularisation", "Attendance correction", "regularisations", lambda o: {"Date": o.date.isoformat(), "In": _t(o.in_at), "Out": _t(o.out_at), "Before": o.original.get("status", "No record"), "Reason": o.reason, **({"Note": "Payroll is locked for this day, so any change is paid as an arrear."} if o.late else {})}, approved=apply_regularisation)


def _t(v):
    return f"{timezone.localtime(v, timezone.get_fixed_timezone(330)):%d %b %H:%M}" if v else ""


@register
class Outdoor(Resource):
    key, module, model, emp_path, workflow = "outdoor-requests", "attendance", m.OutdoorRequest, "employee", "outdoor"
    label, label_plural = "On duty, home or gate pass", "On duty, work from home and gate pass"
    list_fields = ("employee", "kind", "start", "end", "place", "status")
    filters, search, date_field = ("employee", "kind", "status", "start"), ("employee__search",), "start"
    grants = REQ

    def clean(self, obj, user, created):
        if obj.end < obj.start:
            raise Problem("The last day is before the first day.", "end")
        if (obj.end - obj.start).days > 92:
            raise Problem("Ask for up to three months at a time.", "end")
        if obj.kind == "gate_pass" and (not obj.from_time or not obj.to_time or obj.start != obj.end):
            raise Problem("A gate pass is for one day and needs a time out and a time back.", "from_time")


wf.workflow("outdoor", "On duty, home or gate pass", "outdoor-requests", lambda o: {"Kind": o.get_kind_display(), "From": o.start.isoformat(), "To": o.end.isoformat(), "Time": f"{o.from_time}–{o.to_time}" if o.from_time else "", "Place": o.place, "Purpose": o.purpose},
            approved=lambda o, u: engine.recalculate(o.employee, o.start, min(o.end, timezone.localdate()), u) if o.start <= timezone.localdate() else None)


def freeze(obj, user, data):
    pending = m.Regularisation.objects.filter(status="pending", employee__company=obj.company, employee__pay_cycle=obj.pay_cycle, date__range=(obj.start, obj.end)).count()
    pending += m.LeaveRequest.objects.filter(status="pending", employee__company=obj.company, employee__pay_cycle=obj.pay_cycle, start__lte=obj.end, end__gte=obj.start).count()
    if pending and not data["force"]:
        raise Problem(f"{pending} requests for this period are still waiting for approval. Finish them first, or tick “Freeze anyway”.", "force")
    m.AttendanceDay.objects.filter(employee__company=obj.company, employee__pay_cycle=obj.pay_cycle, date__range=(obj.start, obj.end)).update(frozen=True)
    obj.frozen, obj.frozen_at = True, timezone.now()
    obj.save()
    return "Attendance is frozen. Later corrections become arrears."


def unfreeze(obj, user, data):
    from payroll.models import PayrollRun

    if PayrollRun.objects.filter(company=obj.company, pay_cycle=obj.pay_cycle, start=obj.start, status__in=["locked", "paid"]).exists():
        raise Problem("Payroll for this period is locked, so attendance cannot be opened again.", code=409)
    m.AttendanceDay.objects.filter(employee__company=obj.company, employee__pay_cycle=obj.pay_cycle, date__range=(obj.start, obj.end)).update(frozen=False)
    obj.frozen = False
    obj.save()
    return "Attendance is open again."


simple("attendance-periods", m.AttendancePeriod, "attendance", {"hr_exec": "scope:vcp", "hr_head": "all:vcp", "payroll": "scope:vcp"}, company_path="company", filters=("company", "pay_cycle", "frozen"), readonly=("frozen",), label="Attendance period", list_fields=("company", "pay_cycle", "start", "end", "frozen"), deletable=False, editable=False,
       actions=[Action("freeze", "Freeze attendance", freeze, "process", [F("force", "bool", "Freeze anyway")], when=lambda p: not p.frozen, primary=True), Action("open", "Open again", unfreeze, "process", [F("reason", "longtext", required=True)], when=lambda p: p.frozen, danger=True)])

# ---------------------------------------------------------------- shifts

simple("shifts", m.Shift, "shifts", MASTER, search=("code", "name"), natural_key=("code",), lookup=True, company_path="company", shared_when_blank=True, computed={"night": ("Ends next day", "bool", lambda s: s.crosses_midnight)}, list_fields=("code", "name", "start", "end", "break_minutes", "allowance", "night"))
SHIFT = {"employee": "own:v", "manager": "team:v", "hr_exec": "scope:vcudxip", "hr_head": "all:vcudxip", "site_supervisor": "site:vcup"}
simple("shift-assignments", m.ShiftAssignment, "shifts", {**SHIFT, "site_supervisor": "site:vcu"}, emp_path="employee", site_path="employee__site", filters=("employee", "site", "department", "shift"), search=("employee__search",), natural_key=("employee", "start"), list_fields=("employee", "site", "department", "shift", "start", "end", "week_offs"),
       own_q=lambda self, a: Q(employee__in=a.own_ids), clean=lambda self, o, u, c: _check_assignment(o))


def _check_assignment(o):
    if any(d not in range(7) for d in o.week_offs):
        raise Problem("Week-offs are numbers from 0 (Monday) to 6 (Sunday).", "week_offs")


def rotate(obj, user, data):
    """Writes the roster from a repeating pattern such as A, B, C, OFF."""
    shifts = {s.code: s for s in m.Shift.objects.all()}
    if not obj.pattern or any(c != "OFF" and c not in shifts for c in obj.pattern):
        raise Problem("The pattern may contain only shift codes and OFF.", "pattern")
    if (data["end"] - data["start"]).days > 120 or data["end"] < data["start"]:
        raise Problem("Choose up to 120 days.", "end")
    rows = []
    people = list(obj.employees.all())
    for i, e in enumerate(people):
        for d in days(max(data["start"], obj.start), data["end"]):
            code = obj.pattern[((d - obj.start).days // obj.block_days + (i % len(obj.pattern) if data["spread"] else 0)) % len(obj.pattern)]
            off = code == "OFF" or (obj.block_days >= 7 and d.weekday() == 6)
            rows.append(m.RosterEntry(employee=e, date=d, shift=None if code == "OFF" else shifts[code], week_off=off, created_by=user))
    m.RosterEntry.objects.bulk_create(rows, update_conflicts=True, unique_fields=["employee", "date"], update_fields=["shift", "week_off"], batch_size=2000)
    for e in people:
        if data["start"] <= timezone.localdate():
            engine.recalculate(e, data["start"], min(data["end"], timezone.localdate()), user)
    return f"{len(rows)} roster days were written."


simple("rotation-plans", m.RotationPlan, "shifts", SHIFT, site_path="site", company_path="site__company", filters=("site", "active"), search=("name",), list_fields=("name", "site", "pattern", "block_days", "start", "active"),
       actions=[Action("apply", "Write the roster", rotate, "process", [F("start", "date", required=True), F("end", "date", required=True), F("spread", "bool", "Start each person at a different point")], primary=True)], own_q=lambda self, a: Q(pk__in=[]))


def roster_check(entry):
    p = m.AttendancePolicy.objects.filter(Q(site=entry.employee.site_id) | Q(site__isnull=True)).order_by("site").first() or m.AttendancePolicy()
    if not entry.shift or entry.week_off:
        return
    s, e = engine.shift_times(entry.shift, entry.date, entry.employee.site.timezone)
    near = {r.date: r for r in m.RosterEntry.objects.filter(employee=entry.employee, date__range=(entry.date - DAY * 6, entry.date + DAY * 6), week_off=False, shift__isnull=False).exclude(pk=entry.pk).select_related("shift")}
    rest = datetime.timedelta(hours=float(p.min_rest_hours))
    if (b := near.get(entry.date - DAY)) and s - engine.shift_times(b.shift, b.date, entry.employee.site.timezone)[1] < rest:
        raise Problem(f"This leaves less than {p.min_rest_hours.normalize():f} hours of rest after the previous shift.", "shift")
    if (a := near.get(entry.date + DAY)) and engine.shift_times(a.shift, a.date, entry.employee.site.timezone)[0] - e < rest:
        raise Problem(f"This leaves less than {p.min_rest_hours.normalize():f} hours of rest before the next shift.", "shift")
    monday = entry.date - DAY * entry.date.weekday()
    week = [r for d, r in near.items() if monday <= d <= monday + DAY * 6] + [entry]
    hours = sum((engine.minutes(*engine.shift_times(r.shift, r.date, "UTC")) - r.shift.break_minutes) / 60 for r in week)
    if hours > float(p.max_week_hours):
        raise Problem(f"This makes {hours:.0f} hours in the week, above the limit of {p.max_week_hours.normalize():f}.", "shift")


@register
class Roster(Resource):
    key, module, model, emp_path = "roster", "shifts", m.RosterEntry, "employee"
    label, label_plural = "Roster day", "Roster"
    list_fields = ("employee", "date", "shift", "week_off", "published")
    filters, search, date_field = ("employee", "date", "shift", "week_off", "employee__site", "employee__department"), ("employee__search",), "date"
    natural_key = ("employee", "date")
    grants = {**SHIFT, "site_supervisor": "site:vcud"}

    def clean(self, obj, user, created):
        roster_check(obj)

    def saved(self, obj, user, created):
        if obj.date <= timezone.localdate():
            engine.recalculate(obj.employee, obj.date, obj.date, user)


@register
class ShiftRequests(Resource):
    key, module, model, emp_path, workflow = "shift-requests", "shifts", m.ShiftRequest, "employee", "shift-request"
    label, label_plural = "Shift change or swap", "Shift changes and swaps"
    list_fields = ("employee", "kind", "date", "shift", "swap_with", "status")
    filters, search, date_field = ("employee", "status", "date"), ("employee__search",), "date"
    grants = REQ

    def clean(self, obj, user, created):
        if obj.kind == "change" and not obj.shift_id:
            raise Problem("Choose the shift you want.", "shift")
        if obj.kind == "swap":
            if not obj.swap_with_id or obj.swap_with_id == obj.employee_id:
                raise Problem("Choose a colleague to swap with.", "swap_with")
            if obj.swap_with.site_id != obj.employee.site_id:
                raise Problem("You can swap only with someone at your own site.", "swap_with")
        if obj.date < timezone.localdate():
            raise Problem("Choose today or a later date.", "date")


def apply_shift(obj, user):
    def put(e, shift, off):
        entry = m.RosterEntry.objects.filter(employee=e, date=obj.date).first() or m.RosterEntry(employee=e, date=obj.date, created_by=user)
        entry.shift, entry.week_off = shift, off
        roster_check(entry)
        entry.save()

    if obj.kind == "change":
        put(obj.employee, obj.shift, False)
    else:
        load = engine.Loader([obj.employee_id, obj.swap_with_id], obj.date, obj.date)
        a, b = (load.shift(load.employees[pk], obj.date, load.job(load.employees[pk], obj.date)) for pk in (obj.employee_id, obj.swap_with_id))
        put(obj.employee, *b)
        put(obj.swap_with, *a)


wf.workflow("shift-request", "Shift change or swap", "shift-requests", lambda o: {"Kind": o.get_kind_display(), "Date": o.date.isoformat(), "Shift": str(o.shift or ""), "Swap with": str(o.swap_with or ""), "Reason": o.reason}, approved=apply_shift)


@register
class Overtime(Resource):
    key, module, model, emp_path, workflow = "overtime-requests", "shifts", m.OvertimeRequest, "employee", "overtime"
    label, label_plural = "Overtime request", "Overtime"
    help = "Overtime is paid for the approved hours, or the hours actually worked if fewer."
    list_fields = ("employee", "date", "hours", "worked_hours", "approved_hours", "treat_as", "status")
    filters, search, date_field = ("employee", "status", "date", "treat_as", "employee__site"), ("employee__search",), "date"
    staff_fields = ("approved_hours",)
    grants = REQ

    def clean(self, obj, user, created):
        if not 0 < obj.hours <= 16:
            raise Problem("Enter between 0 and 16 hours.", "hours")
        if m.OvertimeRequest.objects.filter(employee=obj.employee, date=obj.date, status__in=["pending", "approved"]).exclude(pk=obj.pk).exists():
            raise Problem("There is already a request for this day.", "date")
        row = m.AttendanceDay.objects.filter(employee=obj.employee, date=obj.date).first()
        obj.worked_hours = Decimal(row.overtime_minutes) / 60 if row else None
        p = m.AttendancePolicy.objects.filter(Q(site=obj.employee.site_id) | Q(site__isnull=True)).first()
        q = (obj.date.month - 1) // 3 * 3 + 1
        used = m.OvertimeRequest.objects.filter(employee=obj.employee, status="approved", date__gte=obj.date.replace(month=q, day=1), date__lte=obj.date).aggregate(t=Sum("hours"))["t"] or 0
        if p and used + obj.hours > p.max_quarter_overtime:
            raise Problem(f"This would pass the limit of {p.max_quarter_overtime.normalize():f} overtime hours in a quarter. {used} are already approved.", "hours")


def approve_overtime(obj, user):
    if obj.approved_hours is None:
        obj.approved_hours = obj.hours
        obj.save()
    if obj.treat_as == "comp_off":
        t = m.LeaveType.objects.filter(kind="comp_off", active=True).first()
        if not t:
            raise Problem("There is no compensatory leave type. Add one under Leave types.")
        p = leave.policy_for(obj.employee, t)
        row = m.AttendanceDay.objects.filter(employee=obj.employee, date=obj.date).first()
        hours = min(obj.approved_hours, Decimal(row.overtime_minutes) / 60) if row else obj.approved_hours
        n = Decimal("1") if hours >= 7 else Decimal("0.5") if hours >= Decimal("3.5") else Decimal("0")
        if n:
            m.LeaveLedger.objects.create(employee=obj.employee, leave_type=t, date=obj.date, kind="comp_off", days=n, expires_on=obj.date + DAY * (p.comp_off_expiry_days if p else 60), reference=f"ot:{obj.pk}", created_by=user)
    check_overtime_threshold(obj)


def check_overtime_threshold(obj):
    from core.automation import emit

    first = obj.date.replace(day=1)
    hours = m.OvertimeRequest.objects.filter(employee=obj.employee, status="approved", date__gte=first, date__lte=obj.date).aggregate(t=Sum("approved_hours"))["t"] or 0
    emit("overtime.approved", obj, month_hours=hours)


wf.workflow("overtime", "Overtime", "overtime-requests", lambda o: {"Date": o.date.isoformat(), "Hours asked": str(o.hours), "Hours worked": str(o.worked_hours or "Not recorded yet"), "Treat as": o.get_treat_as_display(), "Reason": o.reason}, approved=approve_overtime)
wf.KINDS["overtime"].fields = ["approved_hours"]
event("leave.approved", "Leave is approved", "/r/leave-requests/{id}")
event("overtime.approved", "Overtime is approved", "/r/overtime-requests/{id}")

# ---------------------------------------------------------------- leave

simple("leave-types", m.LeaveType, "leave", MASTER, search=("code", "name"), natural_key=("code",), lookup=True, children=(("leave-policies", "leave_type"),))
simple("leave-policies", m.LeavePolicy, "leave", {**MASTER, "employee": "own:v"}, label_plural="Leave policies", filters=("leave_type", "company", "state", "site", "category"), company_path="company", shared_when_blank=True,
       list_fields=("leave_type", "company", "state", "site", "category", "days_per_year", "accrual", "sandwich", "carry_forward_max"))


def cancel_leave(obj, user, data):
    a = Access.of(user)
    if obj.start <= timezone.localdate() and obj.status == "approved" and not a.beyond_own("leave-requests", "process"):
        raise Problem("This leave has already started. Ask HR to cancel it.", code=403)
    if obj.status == "pending":
        wf.withdraw("leave-requests", obj, user)
        return "Your request was withdrawn."
    leave.cancel(obj, user)
    from core.notify import notify, users_of

    notify(users_of([obj.employee.manager]), f"Leave cancelled: {obj}", data["reason"], f"/r/leave-requests/{obj.pk}", "leave")
    return "The leave was cancelled and the days are back in the balance."


@register
class LeaveRequests(Resource):
    key, module, model, emp_path, workflow = "leave-requests", "leave", m.LeaveRequest, "employee", "leave"
    label, label_plural = "Leave request", "Leave requests"
    list_fields = ("employee", "leave_type", "start", "end", "days", "status")
    filters, search, date_field = ("employee", "leave_type", "status", "start", "end", "employee__site", "employee__department"), ("employee__search",), "start"
    grants = {**REQ, "hr_exec": "scope:vcxp", "hr_head": "all:vcxp"}
    actions = [Action("cancel", "Cancel leave", cancel_leave, "create", [F("reason", "longtext", required=True)], when=lambda o: o.status == "approved", danger=True)]

    def clean(self, obj, user, created):
        leave.check(obj, created)


wf.workflow("leave", "Leave", "leave-requests", lambda o: {"Leave": str(o.leave_type), "From": o.start.isoformat(), "To": o.end.isoformat(), "Days": f"{o.days.normalize():f}", "Balance now": f"{leave.balance(o.employee, o.leave_type).normalize():f}", "Reason": o.reason}, approved=leave.approve)


def adjust(obj, user, data):
    e = Access.of(user).employees("leave-ledger", "create").filter(pk=data["employee"].pk).first()
    if not e:
        raise Problem("This person is not in your companies or sites.", "employee")
    if e.pk == user.employee_id:
        raise Problem("You cannot adjust your own balance.", code=403)
    m.LeaveLedger.objects.create(employee=e, leave_type=data["leave_type"], date=data["date"], kind="adjustment", days=data["days"], note=data["note"], created_by=user)
    return f"The balance is now {leave.balance(e, data['leave_type']).normalize():f} days."


def close(obj, user, data):
    if data["year_end"] >= timezone.localdate():
        raise Problem("Close the year after it has ended.", "year_end")
    r = leave.close_year(data["year_end"], user, scoped_people(user, "leave-ledger", "process"))
    return f"{r['employees']} people: {r['carried']} days carried forward, {r['lapsed']} lapsed."


def accrue_now(obj, user, data):
    return f"{leave.accrue(data['month'], scoped_people(user, 'leave-ledger', 'process'))} credits were added."


@register
class Ledger(Resource):
    key, module, model, emp_path = "leave-ledger", "leave", m.LeaveLedger, "employee"
    label, label_plural = "Leave ledger entry", "Leave ledger"
    help = "Every credit and debit. The balance is the sum, and entries are never edited."
    creatable = editable = deletable = False
    list_fields = ("employee", "leave_type", "date", "kind", "days", "expires_on", "note")
    filters, search, date_field = ("employee", "leave_type", "kind", "date"), ("employee__search",), "date"
    grants = {"employee": "own:v", "manager": "team:v", "hr_exec": "scope:vcxip", "hr_head": "all:vcxip", "payroll": "scope:v"}
    actions = [Action("adjust", "Adjust a balance", adjust, "create", [F("employee", "link", target="employees", required=True), F("leave_type", "link", target="leave-types", required=True), F("date", "date", required=True), F("days", "number", "Days (use a minus sign to reduce)", True), F("note", "longtext", "Reason", True)], collection=True),
               Action("accrue", "Credit leave now", accrue_now, "process", [F("month", "date", "Any day in the month", True)], collection=True), Action("close-year", "Close the leave year", close, "process", [F("year_end", "date", "Last day of the leave year", True)], collection=True, danger=True)]


@register
class Encashments(Resource):
    key, module, model, emp_path, workflow = "leave-encashments", "leave", m.LeaveEncashment, "employee", "leave-encashment"
    list_fields = ("employee", "leave_type", "days", "status", "paid_in")
    filters = ("employee", "status")
    grants = {**REQ, "manager": "team:v", "site_supervisor": "site:v"}

    def clean(self, obj, user, created):
        p = leave.policy_for(obj.employee, obj.leave_type)
        wait = m.LeaveEncashment.objects.filter(employee=obj.employee, leave_type=obj.leave_type, status__in=["pending", "approved"], paid_in__isnull=True).exclude(pk=obj.pk).aggregate(t=Sum("days"))["t"] or 0
        most = min(p.encash_max if p else 0, leave.balance(obj.employee, obj.leave_type) - wait)
        if obj.days <= 0 or obj.days > most:
            raise Problem(f"You can encash up to {max(most, 0)} days of {obj.leave_type.name}.", "days")


wf.workflow("leave-encashment", "Leave encashment", "leave-encashments", lambda o: {"Leave": str(o.leave_type), "Days": str(o.days)})

# ---------------------------------------------------------------- shared phone


def remove_face(obj, user, data):
    pk = obj.pk
    obj.delete()
    return f"Face data {pk} was deleted. The worker can still use a code and photo."


simple("face-templates", m.FaceTemplate, "attendance", {"employee": "own:vp", "hr_exec": "scope:vp", "hr_head": "all:vp", "site_supervisor": "site:vp"}, emp_path="employee", exclude=("data",), label="Face registration", creatable=False, editable=False, deletable=False, filters=("employee",), search=("employee__search",), list_fields=("employee", "adapter", "consent_at", "consent_witness"),
       actions=[Action("remove", "Delete face data", remove_face, "process", danger=True)])
simple("kiosk-devices", m.KioskDevice, "attendance", {"site_supervisor": "site:vu", "hr_exec": "scope:vu", "hr_head": "all:vud", "sysadmin": "all:vud"}, exclude=("token_hash",), site_path="site", company_path="site__company", label="Shared phone", creatable=False, list_fields=("name", "site", "activated_by", "last_seen", "active"))


def test_camera(obj, user, data):
    from .cameras import test

    return test(obj)


def set_camera_password(obj, user, data):
    obj.password = data["password"]
    obj.save()
    return "Saved. Now test the camera."


@register
class Cameras(Resource):
    key, module, model = "cameras", "attendance", m.Camera
    label = "Camera"
    help = "Network cameras that record attendance by face. Only workers who agreed are recognised."
    grants = {"site_supervisor": "site:vp", "hr_exec": "scope:vp", "hr_head": "all:vcudp", "sysadmin": "all:vcudp"}
    site_path, company_path = "site", "site__company"
    list_fields, filters, search = ("name", "site", "direction", "status", "last_seen", "last_error", "active"), ("site", "status", "active"), ("name", "site__name")
    exclude = ("password", "told_at", "lost_at")
    computed = {"has_password": ("Password saved", "bool", lambda c: bool(c.password))}
    actions = [Action("test", "Test the camera", test_camera, "process", primary=True),
               Action("password", "Change the password", set_camera_password, "update", [F("password", "secret", required=True, help="Stored encrypted and never shown again.")])]

    def clean(self, obj, user, created):
        from .cameras import tidy

        sent = bool(obj.address and "@" in obj.address)
        tidy(obj)
        if not created and not sent:
            old = m.Camera.objects.get(pk=obj.pk)
            if obj.password and urlsplit(old.address).netloc != urlsplit(obj.address).netloc:
                obj.password = ""  # a saved password must not be sent to a different machine


def decide_review(accept):
    def run(obj, user, data):
        from .kiosk import accept_review

        if accept:
            who = data["employee"] or obj.suggestion
            if not who:
                raise Problem("Choose the worker in the photo.", "employee")
            accept_review(obj, who, user)
            return f"Recorded for {who}."
        obj.status, obj.decided_by = "rejected", user
        obj.save()
        return "The photo was rejected. No attendance was recorded."
    return run


simple("kiosk-reviews", m.KioskReview, "attendance", {"site_supervisor": "site:vp", "hr_exec": "scope:vp", "hr_head": "all:vp"}, site_path="site", company_path="site__company", label="Uncertain match", label_plural="Uncertain matches", creatable=False, editable=False, deletable=False, filters=("status", "site"), exclude=("client_id",),
       list_fields=("at", "site", "claimed_code", "suggestion", "score", "reason", "status"), actions=[Action("accept", "This is the worker", decide_review(True), "process", [F("employee", "link", "Worker", target="employees")], when=lambda r: r.status == "open", primary=True),
                                                                                                    Action("reject", "Reject", decide_review(False), "process", when=lambda r: r.status == "open", danger=True)])

# ---------------------------------------------------------------- triggers


@dates("punch.missing", "A punch is missing", window=3, url="/my-attendance")
def _missing(a, b):
    last = min(b, timezone.localdate() - DAY)
    return [(d, d.date) for d in m.AttendanceDay.objects.filter(date__range=(a, last), exception__in=["missing_in", "missing_out"], frozen=False).select_related("employee__manager")[:3000]]


@dates("regularisation.waiting", "An attendance correction is waiting", url="/approvals")
def _waiting(a, b):
    return [(r, r.created_at.date()) for r in m.Regularisation.objects.filter(status="pending", created_at__date__range=(a, b)).select_related("employee__manager")]


@action("credit_leave", "Credit leave that is due")
def _credit(obj, rule, url, extra):
    return f"{leave.accrue()} credits"


@dates("month.start", "A new month starts", window=5)
def _month(a, b):
    from org.models import Company

    first = b.replace(day=1)
    c = Company.objects.first()
    return [(c, first)] if c and first >= a else []


__all__ = ["HR_RECORD", "REGISTRY", "Employee"]
