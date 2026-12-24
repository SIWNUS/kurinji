"""The KPI dictionary. Each KPI has one formula, used by every dashboard, the monitoring list and the monthly snapshots."""
import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from core.dates import DAY, add_months, tax_year

ON_ROLL = ("active", "on_notice")
WORKED = ("present", "half_day", "half_leave", "on_duty", "wfh")
SCHEDULED = (*WORKED, "absent", "leave")


@dataclass
class Scope:
    """A period, and the companies and sites to count."""

    start: datetime.date
    end: datetime.date
    q: object = None  # a function (company_path, site_path) -> Q
    cache: dict = field(default_factory=dict)

    def at(self, company="company", site="site"):
        return self.q(company, site) if self.q else Q()

    def emp(self, path="employee"):
        return self.at(f"{path}__company", f"{path}__site")

    def people(self, day=None):
        """People employed on a day."""
        from people.models import Employee

        day = day or min(self.end, timezone.localdate())
        return Employee.objects.filter(self.at(), joined_on__lte=day).filter(Q(left_on__isnull=True) | Q(left_on__gte=day)).exclude(status="pre_joining")

    def days(self):
        from workforce.models import AttendanceDay

        if "days" not in self.cache:
            self.cache["days"] = AttendanceDay.objects.filter(self.emp(), date__range=(self.start, self.end)).aggregate(
                scheduled=Count("id", filter=Q(status__in=SCHEDULED)), full=Count("id", filter=Q(status__in=("present", "on_duty", "wfh"))), half=Count("id", filter=Q(status__in=("half_day", "half_leave"))),
                absent=Count("id", filter=Q(status="absent")), leave=Count("id", filter=Q(status__in=("leave", "half_leave"))), ot=Sum("overtime_minutes"), worked=Sum("worked_minutes"), late=Count("id", filter=Q(late_minutes__gt=0)))
        return self.cache["days"]


def percent(a, b):
    return round(Decimal(a or 0) * 100 / Decimal(b), 1) if b else None


KPIS: dict = {}


def kpi(key, label, unit, higher, formula):
    def wrap(fn):
        KPIS[key] = {"key": key, "label": label, "unit": unit, "higher": higher, "formula": formula, "fn": fn}
        return fn
    return wrap


def approved(x):
    from org.models import HeadcountPlan

    return HeadcountPlan.objects.filter(x.at(), status="approved", year=tax_year(x.end)).aggregate(t=Sum("approved"))["t"] or 0


@kpi("manpower_utilization", "Manpower utilisation", "%", True, "Active employees ÷ approved manpower")
def _(x):
    return percent(x.people().count(), approved(x))


@kpi("vacancy_rate", "Vacancy rate", "%", False, "Vacant positions ÷ approved positions")
def _(x):
    a = approved(x)
    return percent(max(a - x.people().count(), 0), a)


def hired(x):
    from talent.models import Offer

    return Offer.objects.filter(x.at("application__job__company", "application__job__site"), response="accepted", responded_at__date__range=(x.start, x.end)).select_related("application__job__requisition")


@kpi("time_to_fill", "Time to fill", "days", False, "Average days from an approved requisition to an accepted offer")
def _(x):
    v = [(o.responded_at.date() - o.application.job.requisition.approved_on).days for o in hired(x) if o.application.job.requisition and o.application.job.requisition.approved_on]
    return round(Decimal(sum(v)) / len(v), 1) if v else None


@kpi("time_to_hire", "Time to hire", "days", False, "Average days from application to accepted offer")
def _(x):
    v = [(o.responded_at.date() - o.application.applied_on).days for o in hired(x)]
    return round(Decimal(sum(v)) / len(v), 1) if v else None


@kpi("cost_per_hire", "Cost per hire", "₹", False, "Recruitment spending ÷ people hired")
def _(x):
    from talent.models import RecruitmentCost

    n = hired(x).count()
    spent = RecruitmentCost.objects.filter(x.at("job__company", "job__site"), date__range=(x.start, x.end)).aggregate(t=Sum("amount"))["t"] or 0
    return round(Decimal(spent) / n, 0) if n else None


@kpi("offer_acceptance", "Offer acceptance rate", "%", True, "Offers accepted ÷ offers answered or expired")
def _(x):
    from talent.models import Offer

    qs = Offer.objects.filter(x.at("application__job__company", "application__job__site"), sent_at__date__range=(x.start, x.end), response__in=["accepted", "declined", "expired"])
    return percent(qs.filter(response="accepted").count(), qs.count())


@kpi("joining_ratio", "Joining ratio", "%", True, "People who joined ÷ accepted offers with a joining date in the period")
def _(x):
    from talent.models import Offer

    qs = Offer.objects.filter(x.at("application__job__company", "application__job__site"), response="accepted", joining_on__range=(x.start, min(x.end, timezone.localdate())))
    return percent(qs.filter(application__stage="hired").count(), qs.count())


@kpi("onboarding_completion", "Onboarding completion", "%", True, "Onboarding tasks done ÷ tasks due")
def _(x):
    from core.models import ChecklistItem

    qs = ChecklistItem.objects.filter(x.emp("checklist__employee"), checklist__kind="onboarding", due__range=(x.start, min(x.end, timezone.localdate()))).exclude(status="not_applicable")
    return percent(qs.filter(status="done").count(), qs.count())


@kpi("confirmation_compliance", "Confirmation compliance", "%", True, "Probation reviews decided by the due date ÷ reviews due")
def _(x):
    from people.models import Employee

    qs = Employee.objects.filter(x.at(), probation_end__range=(x.start, min(x.end, timezone.localdate()))).exclude(left_on__lte=F("probation_end"))
    return percent(qs.filter(confirmed_on__isnull=False, confirmed_on__lte=F("probation_end") + DAY).count(), qs.count())


@kpi("attendance_rate", "Attendance rate", "%", True, "Days worked ÷ days scheduled")
def _(x):
    d = x.days()
    return percent(d["full"] + Decimal(d["half"]) / 2, d["scheduled"])


@kpi("absenteeism_rate", "Absenteeism rate", "%", False, "Unplanned absent days ÷ days scheduled")
def _(x):
    d = x.days()
    return percent(d["absent"], d["scheduled"])


@kpi("overtime_percentage", "Overtime", "%", False, "Overtime hours ÷ hours worked")
def _(x):
    d = x.days()
    return percent(d["ot"], d["worked"])


def leavers(x):
    from people.models import Employee

    return Employee.objects.filter(x.at(), left_on__range=(x.start, x.end), status="separated")


def average_headcount(x):
    return Decimal(x.people(x.start).count() + x.people(min(x.end, timezone.localdate())).count()) / 2


@kpi("attrition_rate", "Attrition rate", "%", False, "Employees who left ÷ average headcount")
def _(x):
    return percent(leavers(x).count(), average_headcount(x))


@kpi("retention_rate", "Retention rate", "%", True, "People employed at the start who are still here ÷ people at the start")
def _(x):
    before = x.people(x.start)
    n = before.count()
    return percent(before.filter(Q(left_on__isnull=True) | Q(left_on__gt=x.end)).count(), n)


def slips(x):
    from payroll.models import Payslip

    return Payslip.objects.filter(x.at(), end__range=(x.start, x.end), run__status__in=["locked", "paid"])


@kpi("payroll_accuracy", "Payroll accuracy", "%", True, "Payslips with no later correction ÷ payslips")
def _(x):
    from payroll.models import PayAdjustment

    n = slips(x).count()
    wrong = PayAdjustment.objects.filter(x.emp(), pay_on__gt=x.start, created_at__date__range=(x.start, x.end), source__in=["arrear", "attendance", "salary"]).values("employee").distinct().count()
    return percent(max(n - wrong, 0), n)


@kpi("on_time_salary", "Salary paid on time", "%", True, "Payments made by the pay date ÷ payments")
def _(x):
    from payroll.models import SalaryPayment

    qs = SalaryPayment.objects.filter(x.at("payslip__company", "payslip__site"), payslip__run__pay_date__range=(x.start, min(x.end, timezone.localdate()))).exclude(status="held")
    return percent(qs.filter(status="paid", paid_on__lte=F("payslip__run__pay_date")).count(), qs.count())


def salary_budget(x):
    from org.models import HeadcountPlan

    return HeadcountPlan.objects.filter(x.at(), status="approved", year=tax_year(x.end)).aggregate(t=Sum("salary_budget"))["t"] or Decimal(0)


def payroll_cost(x):
    d = slips(x).aggregate(g=Sum("gross"), e=Sum("employer_cost"))
    return (d["g"] or Decimal(0)) + (d["e"] or Decimal(0))


@kpi("payroll_cost_variance", "Payroll cost against budget", "%", False, "(Actual cost − budget) ÷ budget, for the last month in which every run is finished")
def _(x):
    months = max((x.end.year - x.start.year) * 12 + x.end.month - x.start.month + 1, 1)
    b, cost = salary_budget(x) * months / 12, payroll_cost(x)
    return percent(cost - b, b) if cost else None


@kpi("statutory_compliance", "Statutory compliance", "%", True, "Returns and payments made by the due date ÷ those due")
def _(x):
    from payroll.models import ComplianceItem

    qs = ComplianceItem.objects.filter(x.at("company", None) if x.q else Q(), due__range=(x.start, min(x.end, timezone.localdate()))).exclude(status="not_applicable")
    return percent(qs.filter(status="filed", filed_on__lte=F("due")).count(), qs.count())


@kpi("training_completion", "Training completion", "%", True, "Training completed ÷ training due")
def _(x):
    from performance.models import Enrolment

    qs = Enrolment.objects.filter(x.emp(), status="approved", due__range=(x.start, x.end))
    return percent(qs.filter(completed_on__isnull=False).count(), qs.count())


@kpi("training_hours", "Training hours per employee", "hours", True, "Training hours ÷ employees")
def _(x):
    from performance.models import Enrolment

    h = Enrolment.objects.filter(x.emp(), completed_on__range=(x.start, x.end)).aggregate(t=Sum("course__hours"))["t"] or 0
    n = x.people().count()
    return round(Decimal(h) / n, 2) if n else None


@kpi("appraisal_completion", "Appraisal completion", "%", True, "Appraisals finished ÷ appraisals in cycles that are open or closed in the period")
def _(x):
    from performance.models import Appraisal

    qs = Appraisal.objects.filter(x.emp(), cycle__start__lte=x.end, cycle__manager_due__gte=x.start).exclude(cycle__status="planned")
    return percent(qs.filter(stage="completed").count(), qs.count())


def tickets(x):
    from relations.models import Ticket

    return Ticket.objects.filter(x.emp(), created_at__date__range=(x.start, x.end))


@kpi("ticket_sla", "Helpdesk within time limit", "%", True, "Requests solved in time ÷ requests solved or past their limit")
def _(x):
    qs = tickets(x).filter(Q(resolved_at__isnull=False) | Q(resolve_by__lt=timezone.now()))
    return percent(qs.filter(resolved_at__lte=F("resolve_by")).count(), qs.count())


@kpi("exit_clearance", "Exit clearance on time", "%", True, "Exits cleared by the last working day ÷ exits")
def _(x):
    from core.models import Checklist

    qs = Checklist.objects.filter(x.emp(), kind="exit_clearance", employee__exits__last_day__range=(x.start, min(x.end, timezone.localdate())), employee__exits__status="approved").distinct()
    return percent(qs.filter(completed_at__date__lte=F("employee__exits__last_day")).count(), qs.count())


@kpi("settlement_compliance", "Final settlement on time", "%", True, "Settlements paid by the due date ÷ settlements due")
def _(x):
    from payroll.models import Settlement

    qs = Settlement.objects.filter(x.emp(), due__range=(x.start, min(x.end, timezone.localdate())))
    return percent(qs.filter(paid_on__lte=F("due")).count(), qs.count())


def survey_score(x, kinds):
    from engagement.models import SurveyResponse

    qs = SurveyResponse.objects.filter(x.at("company", None) if x.q else Q(), survey__kind__in=kinds, submitted_on__range=(x.start, x.end)).select_related("survey")
    v = [int(r.answers[q["key"]]) for r in qs for q in r.survey.questions if q["type"] == "scale" and str(r.answers.get(q["key"], "")) in "12345" and r.answers.get(q["key"])]
    return round((Decimal(sum(v)) / len(v) - 1) * 25, 1) if len(v) >= 5 else None


@kpi("engagement_score", "Engagement score", "/100", True, "Average answer in engagement and pulse surveys, as 0 to 100")
def _(x):
    return survey_score(x, ["engagement", "pulse"])


@kpi("satisfaction_score", "Employee satisfaction", "/100", True, "Average answer in satisfaction surveys, as 0 to 100")
def _(x):
    return survey_score(x, ["satisfaction"])


# ---- further numbers used by the monitoring list


@kpi("pending_approvals", "Approvals waiting", "", False, "Requests waiting for a decision now")
def _(x):
    from core.models import WorkflowInstance

    return Decimal(WorkflowInstance.objects.filter(x.emp("subject"), status="pending").count())


@kpi("on_notice", "People on notice", "", False, "Employees serving notice now")
def _(x):
    return Decimal(x.people().filter(status="on_notice").count())


@kpi("expiring_documents", "Documents and contracts expiring", "", False, "Contracts, documents and certificates that expire in the next 30 days")
def _(x):
    from people.models import Contract, EmployeeDocument
    from performance.models import Enrolment

    t = timezone.localdate()
    r = (t, t + DAY * 30)
    return Decimal(Contract.objects.filter(x.emp(), end__range=r, renewals__isnull=True, completed_on__isnull=True, status="approved").count() + EmployeeDocument.objects.filter(x.emp(), expires_on__range=r).count() + Enrolment.objects.filter(x.emp(), expires_on__range=r).count())


@kpi("recognition_rate", "Employees recognised", "%", True, "People who received an award ÷ employees")
def _(x):
    from performance.models import AwardNomination

    return percent(AwardNomination.objects.filter(x.emp(), status="approved", created_at__date__range=(x.start, x.end)).values("employee").distinct().count(), x.people().count())


@kpi("succession_coverage", "Critical positions with a successor", "%", True, "Critical positions with a named successor ÷ critical positions")
def _(x):
    from org.models import Position
    from performance.models import Successor

    qs = Position.objects.filter(x.at(), critical=True)
    return percent(qs.filter(pk__in=Successor.objects.values("position")).count(), qs.count())


@kpi("policy_review", "Policies reviewed on time", "%", True, "Published policies whose review date has not passed ÷ published policies")
def _(x):
    from policies.models import Policy

    qs = Policy.objects.filter(published=True, superseded=False)
    return percent(qs.filter(Q(review_on__isnull=True) | Q(review_on__gte=timezone.localdate())).count(), qs.count())


def value(key, x):
    return KPIS[key]["fn"](x)


def month_scope(month, company=None):
    first = month.replace(day=1)
    return Scope(first, add_months(first, 1) - DAY, (lambda c, s: Q(**{c: company})) if company else None)


WIDE = {"attrition_rate": 12, "time_to_fill": 6, "time_to_hire": 6, "cost_per_hire": 6, "joining_ratio": 3, "engagement_score": 12, "satisfaction_score": 12, "appraisal_completion": 12, "training_completion": 3, "recognition_rate": 12, "confirmation_compliance": 3, "statutory_compliance": 3}


def snapshot(today=None):
    """Stores this month's value of every KPI for the group and each company, and updates the monitoring list."""
    from core.models import MonitoringParameter
    from org.models import Company

    from .models import KpiSnapshot

    today = today or timezone.localdate()
    n = 0
    for c in [None, *Company.objects.filter(active=True).values_list("pk", flat=True)]:
        x = month_scope(today, c)
        for k in KPIS:
            KpiSnapshot.objects.update_or_create(kpi=k, month=x.start, company_id=c, defaults={"value": value(k, x)})
            n += 1
    for p in MonitoringParameter.objects.filter(active=True, kpi__in=list(KPIS)):
        v = measured(p.kpi, today)
        p.actual, p.measured_at = v, timezone.now()
        if v is None or p.target is None:
            p.status = "not_measured"
        else:
            good = v >= p.target if p.higher_is_better else v <= p.target
            p.status = "on_target" if good else "below_target"
        if p.due_date and p.due_date < today and p.status != "on_target":
            p.status = "overdue"
        p.save()
        if p.status in ("below_target", "overdue") and p.escalate_to_id and not p.escalated_at:
            from core.notify import notify

            notify([p.escalate_to], f"{p.name} is off target", f"Now {v}, target {p.target}.", "/monitoring", "monitoring")
            p.escalated_at = timezone.now()
            p.save()
        elif p.status == "on_target" and p.escalated_at:
            p.escalated_at = None
            p.save()
    return n


def measured(key, today, q=None):
    """The latest useful value: rare events are measured over a longer window than a month."""
    months = WIDE.get(key, 1)
    first = add_months(today.replace(day=1), 1 - months)
    if key in ("attendance_rate", "absenteeism_rate", "overtime_percentage"):
        first = today - DAY * 30
    if key == "payroll_cost_variance":
        return value(key, paid_month(today, q))
    return value(key, Scope(first, today, q))


def paid_month(today, q=None):
    """The last month in which every payroll run is finished. Half a payroll must not be compared with a whole budget."""
    from payroll.models import PayrollRun

    first = today.replace(day=1)
    for back in range(1, 4):
        start = add_months(first, -back)
        x = Scope(start, add_months(start, 1) - DAY, q)
        runs = PayrollRun.objects.filter(x.at("company", None) if q else Q(), end__range=(x.start, x.end))
        if runs.exists() and not runs.exclude(status__in=["locked", "paid"]).exists():
            return x
    return Scope(add_months(first, -1), first - DAY, q)

