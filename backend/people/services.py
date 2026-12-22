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
