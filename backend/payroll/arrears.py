"""Changes that reach back into locked pay become an adjustment in the next run. A locked payslip is never edited."""
import datetime
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from .models import PayAdjustment, Payslip, SalaryComponent
from .statutory import ZERO, paise

LOCKED = ("locked", "paid")


def next_pay_date(employee):
    last = Payslip.objects.filter(employee=employee, run__status__in=LOCKED).order_by("-end").values_list("end", flat=True).first()
    return last + datetime.timedelta(days=1) if last else timezone.localdate()


def post(employee, amounts, reason, source, key, user=None):
    """`amounts` maps ARREAR (counts for PF), ARREAR_OTH and their recovery to rupees."""
    out = []
    comps = {c.code: c for c in SalaryComponent.objects.filter(code__in=["ARREAR", "ARREAR_OTH", "ARREAR_REC"])}
    for code, amount in amounts.items():
        amount = paise(amount)
        if not amount:
            continue
        if amount < 0:
            code, amount = "ARREAR_REC", -amount
        out.append(PayAdjustment.objects.create(employee=employee, component=comps[code], amount=amount, pay_on=next_pay_date(employee), reason=reason[:250], source=source,
                                                source_key=f"{key}:{code}", status="approved", created_by=user))
    return out


def attendance_arrear(employee, date, lop_change, user=None):
    """`lop_change` is positive when unpaid days became paid, and negative the other way round."""
    slip = Payslip.objects.filter(employee=employee, start__lte=date, end__gte=date, run__status__in=LOCKED).prefetch_related("lines").order_by("-id").first()
    if not slip:
        return []
    basis = Decimal(str(slip.data.get("basis") or slip.period_days))
    flags = dict(SalaryComponent.objects.values_list("code", "pf_wage"))
    prorated = set(SalaryComponent.objects.filter(prorate=True).values_list("code", flat=True))
    pf = other = ZERO
    for line in slip.lines.all():
        if line.kind == "earning" and line.code in prorated and line.code in slip.data.get("structured", []):
            day = line.full_amount if slip.data.get("daily") else line.full_amount / basis
            if flags.get(line.code):
                pf += day
            else:
                other += day
    n = PayAdjustment.objects.filter(source="attendance", source_key__startswith=f"att:{employee.pk}:{date}:").count()
    return post(employee, {"ARREAR": pf * lop_change, "ARREAR_OTH": other * lop_change}, f"Attendance for {date:%d %b %Y} corrected after payroll was locked ({lop_change:+} day)", "attendance", f"att:{employee.pk}:{date}:{n}", user)


def salary_arrear(employee, salary, user=None):
    """The difference between what locked payslips paid and what the new salary would have paid."""
    from .engine import component_amount

    comps = {c.code: c for c in SalaryComponent.objects.all()}
    out = []
    slips = Payslip.objects.filter(employee=employee, run__status__in=LOCKED, end__gte=salary.start).filter(Q() if salary.end is None else Q(start__lte=salary.end)).prefetch_related("lines")
    for slip in slips:
        fractions = {datetime.date.fromisoformat(k): Decimal(str(v)) for k, v in slip.data.get("days", {}).items()}
        segments = []
        for s in employee.salaries.order_by("start"):
            part = {d: f for d, f in fractions.items() if s.start <= d and (s.end is None or d <= s.end)}
            if part:
                segments.append((s, part))
        if not segments:
            continue
        codes = {c for s, _ in segments for c in s.amounts} | set(slip.data.get("structured", []))
        old = {}
        for line in slip.lines.all():
            if line.kind == "earning" and line.code in slip.data.get("structured", []):
                old[line.code] = line.amount
        pf = other = ZERO
        for code in codes:
            c = comps.get(code)
            if not c or c.kind != "earning":
                continue
            new, _, _ = component_amount(c, segments, Decimal(str(slip.data["basis"])), Decimal(str(slip.data["unpaid"])), slip.data.get("daily", False))
            diff = new - old.get(code, ZERO)
            if c.pf_wage:
                pf += diff
            else:
                other += diff
        # Take off what earlier corrections for the same payslip already paid.
        for a in PayAdjustment.objects.filter(employee=employee, source="salary", source_key__startswith=f"sal:{slip.pk}:"):
            signed = -a.amount if a.component.code == "ARREAR_REC" else a.amount
            if a.source_key.split(":")[3] == "ARREAR":
                pf -= signed
            else:
                other -= signed
        out += post(employee, {"ARREAR": pf, "ARREAR_OTH": other}, f"Salary revised from {salary.start:%d %b %Y}: difference for {slip.end:%b %Y}", "salary", f"sal:{slip.pk}:{salary.pk}", user)
    return out
