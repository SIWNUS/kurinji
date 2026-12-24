"""Effective-dated job history. Rows are closed and opened, never rewritten."""
import datetime

from django.db.models import Q
from django.utils import timezone

from core.db import atomic
from core.errors import Problem

from .models import JOB_FIELDS, Employee, JobRecord


def job_values(source):
    return {f: getattr(source, f) for f in JOB_FIELDS}


def job_on(employee, date):
    return JobRecord.objects.filter(Q(end__isnull=True) | Q(end__gte=date), employee=employee, start__lte=date).order_by("-start", "-id").first()


def open_job(employee, start=None, reason="joining", movement=None):
    return JobRecord.objects.create(employee=employee, start=start or employee.joined_on, reason=reason, movement=movement, **job_values(employee))


def change_job(employee, start, changes, reason, movement=None, end=None):
    """Apply changes from a date. Later records keep their own explicit changes and inherit the rest."""
    with atomic():
        current = job_on(employee, start)
        if not current:
            raise Problem(f"{employee} had no job on {start:%d %b %Y}. Choose a date after joining.", "effective_from")
        values = job_values(current)
        old = {k: values[k] for k in changes}
        values.update(changes)
        later_end = current.end
        if current.start == start:
            # Same-day change: the earlier row is kept with a zero-length period, so nothing is lost.
            JobRecord.objects.filter(pk=current.pk).update(end=start - datetime.timedelta(days=1))
        else:
            current.end = start - datetime.timedelta(days=1)
            current.save()
        if end and (later_end is None or end < later_end):
            JobRecord.objects.create(employee=employee, start=start, end=end, reason=reason, movement=movement, **values)
            JobRecord.objects.create(employee=employee, start=end + datetime.timedelta(days=1), end=later_end, reason="return", movement=movement, **job_values(current))
        else:
            JobRecord.objects.create(employee=employee, start=start, end=later_end, reason=reason, movement=movement, **values)
            for row in JobRecord.objects.filter(employee=employee, start__gt=start, end__gte=start).order_by("start") | JobRecord.objects.filter(employee=employee, start__gt=start, end__isnull=True).order_by("start"):
                touched = False
                for k, v in changes.items():
                    if getattr(row, k) == old[k]:
                        setattr(row, k, v)
                        touched = True
                if touched:
                    row.save()
        refresh_snapshot(employee)
    return old


def refresh_snapshot(employee, today=None):
    job = job_on(employee, today or timezone.localdate())
    if not job:
        return False
    changed = [f for f in JOB_FIELDS if getattr(employee, f"{f}_id") != getattr(job, f"{f}_id")]
    if changed:
        for f in changed:
            setattr(employee, f, getattr(job, f))
        employee.save()
        if "site" in changed or "company" in changed:
            sync_access(employee)
    return bool(changed)


def sync_access(employee):
    """A transfer moves a supervisor's site access with them. Company-wide roles are left for an admin to review."""
    from core.models import User, UserRole
    from core.notify import notify

    user = User.objects.filter(employee=employee).first()
    if not user:
        return
    for ur in UserRole.objects.filter(user=user, role__key="site_supervisor"):
        ur.sites.set([employee.site])
    if UserRole.objects.filter(user=user).exclude(role__key__in=["employee", "manager", "site_supervisor"]).exists():
        from core.access import users_with_role

        notify(users_with_role("sysadmin"), f"Review access for {employee}", "This person moved to another company or site. Check that their roles still fit.", "/r/users", "alert")


def refresh_all(today=None):
    """Runs daily, so that a future-dated change takes effect on its day."""
    today = today or timezone.localdate()
    n = 0
    ids = JobRecord.objects.filter(Q(start=today) | Q(start__gte=today - datetime.timedelta(days=5), start__lte=today)).values_list("employee", flat=True)
    for e in Employee.objects.filter(pk__in=set(ids)):
        n += refresh_snapshot(e, today)
    return n


def next_code(company):
    company = type(company).objects.select_for_update().get(pk=company.pk)
    while True:
        code = f"{company.employee_code_prefix}{company.next_employee_number:05d}"
        company.next_employee_number += 1
        if not Employee.objects.filter(code=code).exists():
            company.save(update_fields=["next_employee_number"])
            return code


def probation_end(employee):
    from core.dates import add_months

    months = employee.category.probation_months
    if months is None:
        months = employee.grade.probation_months if employee.grade else 6
    return add_months(employee.joined_on, months) - datetime.timedelta(days=1) if months else None


def notice_days(employee):
    return employee.grade.notice_days if employee.grade else 30


# ---------------------------------------------------------------- probation to appointment


def pay_now(e):
    """The present pay as the letters print it."""
    from decimal import Decimal

    from payroll.models import SalaryComponent
    from talent.flows import salary_table

    s = e.salaries.order_by("-start", "-id").first()
    if not s:
        return {"annual_ctc": "", "salary_table": ""}
    if s.daily_rate:
        return {"annual_ctc": f"₹{s.daily_rate:,.0f} for each day worked", "salary_table": ""}
    names = dict(SalaryComponent.objects.values_list("code", "name"))
    return {"annual_ctc": f"₹{s.annual_ctc:,.0f}", "salary_table": salary_table([{"name": names.get(k, k), "monthly": v, "yearly": str(Decimal(v) * 12)} for k, v in s.amounts.items()])}


def confirm(e, user=None):
    """The probation is over: the person is accepted, and gets the appointment letter to sign."""
    from core.letters import issue

    if e.confirmed_on:
        return None
    with atomic():
        e.confirmed_on = max((e.probation_end + datetime.timedelta(days=1)) if e.probation_end else timezone.localdate(), e.joined_on)
        e.save()
        return issue("appointment", employee=e, company=e.company, user=user, extra={"confirmed_on": e.confirmed_on, **pay_now(e)},
                     tell=(f"You are accepted, {e.first_name}. Please sign your appointment letter", f"Your probation is complete and you are accepted from {e.confirmed_on:%d %B %Y}. Your appointment letter is ready. Sign it online, or print it, sign it and upload the scan."))


def held(e):
    """Why somebody is not confirmed without a person: an exit, or a review that says otherwise."""
    if e.status == "on_notice" or e.exits.exclude(status__in=["rejected", "withdrawn", "cancelled"]).exists():
        return "an exit is open"
    r = e.probation_reviews.exclude(status__in=["rejected", "withdrawn", "cancelled"]).order_by("-id").first()
    if r and r.decision in ("extend", "end") and (r.status != "approved" or r.decision == "end"):
        return "the review does not recommend it"
    return ""


def confirm_due(today):
    """Confirms everybody whose probation ended, up to a month back. Older open cases are left to HR."""
    from core.access import users_with_role
    from core.notify import notify
    from talent.rounds import option

    if not option("confirm_by_itself", True):
        return 0
    n = 0
    rows = Employee.objects.filter(status__in=["active", "on_notice"], confirmed_on__isnull=True, probation_end__lt=today, probation_end__gte=today - datetime.timedelta(days=31), contractor__isnull=True).select_related("company", "grade", "category")
    for e in rows:
        why = held(e)
        if not why:
            confirm(e)
            n += 1
        elif e.probation_end == today - datetime.timedelta(days=1):
            notify(users_with_role("hr_exec", e.company_id, e.site_id), f"Not confirmed: {e}", f"The probation ended, but {why}. Decide now.", f"/r/employees/{e.pk}", "alert")
    return n


def remind_unsigned(today):
    """Letters that change somebody's employment are asked for again after 3, 7 and 14 days."""
    from core.access import users_with_role
    from core.models import Letter
    from core.notify import notify, users_of

    n = 0
    for x in Letter.objects.filter(template__key__in=["probation", "appointment"], status="issued", employee__status__in=["pre_joining", "active"], issued_at__date__in=[today - datetime.timedelta(days=d) for d in (3, 7, 14)]).select_related("employee"):
        notify(users_of([x.employee]), f"Please sign: {x.subject}", "Sign it online, or upload the signed scan.", f"/letter/{x.pk}", "letter")
        if x.issued_at.date() <= today - datetime.timedelta(days=14):
            notify(users_with_role("hr_exec", x.employee.company_id, x.employee.site_id), f"Not signed for two weeks: {x.subject}, {x.employee}", "Ask them to sign, or to upload the scan.", f"/r/employees/{x.employee_id}", "letter")
        n += 1
    return n
