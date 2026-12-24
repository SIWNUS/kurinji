"""Sixteen dashboards. They show totals only, never a person's name, and link to a list only if the viewer may open it."""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, F, Max, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import Http404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from core.access import EVERY, LED, Access, pseudo
from core.dates import DAY, add_months, tax_year
from core.errors import Problem
from core.views_auth import docs

from . import kpis
from .kpis import KPIS, Scope

SMALL = 3  # a group smaller than this is folded into "Other", so that pay and leavers cannot be traced to a person

DASHBOARDS: dict = {}


def dashboard(key, label, **grants):
    pseudo(f"dashboard.{key}", f"{label} dashboard", "analytics", **{"hr_head": "all:v", "management": "scope:v", **grants})

    def wrap(fn):
        DASHBOARDS[key] = (label, fn)
        return fn
    return wrap


HRX = {"hr_exec": "scope:v"}


class Page:
    def __init__(self, access, x):
        self.access, self.x, self.cards, self.charts = access, x, [], []

    def card(self, label, value, unit="", link=None, need=None, tone="", hint=""):
        if isinstance(value, Decimal):
            value = float(value)
        self.cards.append({"label": label, "value": value, "unit": unit, "link": link if link and (not need or self.access.beyond_own(need, "view")) else None, "tone": tone, "hint": hint})

    def kpi(self, key, link=None, need=None):
        k = KPIS[key]
        self.card(k["label"], kpis.measured(key, min(self.x.end, timezone.localdate()), self.x.q) if self.current else kpis.value(key, self.x), k["unit"], link, need, hint=k["formula"])

    @property
    def current(self):
        return self.x.end >= timezone.localdate()

    def chart(self, title, kind, labels, series, unit=""):
        self.charts.append({"title": title, "kind": kind, "labels": [str(v) for v in labels], "series": [{"name": n, "values": [float(v) if v is not None else None for v in vals]} for n, vals in series], "unit": unit})

    def groups(self, title, qs, by, unit="", fold=False, name="People", kind="bar", labels=None):
        rows = [(k, n) for k, n in qs.order_by().values_list(by).annotate(n=Count("pk", distinct=True)).order_by("-n")]
        if fold:
            small = sum(n for _, n in rows if n < SMALL)
            rows = [r for r in rows if r[1] >= SMALL] + ([("Other", small)] if small else [])
        head, rest = rows[:12], rows[12:]
        if rest:
            head.append(("Other", sum(n for _, n in rest)))
        self.chart(title, kind, [(labels or {}).get(k, k) or "Not set" for k, _ in head], [(name, [n for _, n in head])], unit)

    def trend(self, title, keys, months=6):
        """Stored monthly values, so later corrections do not rewrite the trend."""
        ms = [add_months(self.x.end.replace(day=1), -i) for i in reversed(range(months))]
        series = []
        for k in keys:
            series.append((KPIS[k]["label"], [kpis.value(k, Scope(m, add_months(m, 1) - DAY, self.x.q)) for m in ms]))
        self.chart(title, "line", [f"{m:%b %Y}" for m in ms], series, KPIS[keys[0]]["unit"])

    def out(self):
        return {"cards": self.cards, "charts": self.charts}


def months(x, n=6):
    return [add_months(x.end.replace(day=1), -i) for i in reversed(range(n))]


def headcount_trend(p, n=12):
    ms = months(p.x, n)
    p.chart("Headcount", "line", [f"{m:%b %Y}" for m in ms], [("People", [p.x.people(min(add_months(m, 1) - DAY, timezone.localdate())).count() for m in ms])])


@dashboard("workforce", "Workforce", **HRX)
def workforce(p):
    from people.models import Employee

    x, now = p.x, p.x.people()
    p.card("Employees", now.count(), link="/r/employees", need="employees")
    p.card("Joined", Employee.objects.filter(x.at(), joined_on__range=(x.start, x.end)).exclude(status="pre_joining").count())
    p.card("Left", kpis.leavers(x).count(), link="/r/exits", need="exits")
    p.card("On notice", now.filter(status="on_notice").count(), link="/r/exits", need="exits")
    p.card("On probation", now.filter(probation_end__gte=timezone.localdate(), confirmed_on__isnull=True).count(), link="/r/probation-reviews", need="probation-reviews")
    p.card("Contract workers", now.filter(contractor__isnull=False).count(), link="/r/deployments", need="deployments")
    headcount_trend(p)
    p.groups("By site", now, "site__name")
    p.groups("By department", now, "department__name")
    p.groups("By category", now, "category__name")
    p.groups("By gender", now, "gender", labels=dict(Employee._meta.get_field("gender").choices), fold=True)


def budget(x, field, by=None):
    """Approved yearly plan for the financial year at the end of the period."""
    from org.models import HeadcountPlan

    qs = HeadcountPlan.objects.filter(x.at(), status="approved", year=tax_year(x.end))
    return dict(qs.order_by().values_list(by).annotate(t=Sum(field))) if by else qs.aggregate(t=Sum(field))["t"] or 0


def budget_year(x):
    first = x.end.replace(year=x.end.year - (x.end.month < 4), month=4, day=1)
    return first, x.end


@dashboard("manpower", "Manpower", **HRX, recruiter="all:v")
def manpower(p):
    from org.models import HeadcountPlan
    from talent.models import Requisition

    x = p.x
    plan = HeadcountPlan.objects.filter(x.at(), status="approved", year=tax_year(x.end))
    a, n = plan.aggregate(t=Sum("approved"))["t"] or 0, x.people().count()
    p.card("Approved positions", a, link="/r/headcount-plans", need="headcount-plans")
    p.card("People now", n)
    p.card("Net vacancies", max(a - n, 0), link="/r/requisitions", need="requisitions")
    p.kpi("manpower_utilization")
    p.kpi("vacancy_rate")
    p.card("Requisitions waiting", Requisition.objects.filter(x.at(), status="pending").count(), link="/r/requisitions?status=pending", need="requisitions")
    by = defaultdict(lambda: [0, 0])
    for s, t in plan.order_by().values_list("site__name").annotate(t=Sum("approved")):
        by[s][0] = t
    for s, t in x.people().order_by().values_list("site__name").annotate(t=Count("id")):
        by[s][1] = t
    rows = sorted(by.items(), key=lambda r: -r[1][0])[:15]
    p.chart("Approved and actual, by site", "bar", [r[0] for r in rows], [("Approved", [r[1][0] for r in rows]), ("Actual", [r[1][1] for r in rows])])
    p.chart("Shortage (−) and excess (+), by site", "bar", [r[0] for r in rows], [("Difference", [r[1][1] - r[1][0] for r in rows])])


STAGE_ORDER = ["applied", "screening", "shortlisted", "assessment", "interview", "onsite", "hr_interview", "selected", "offered", "hired"]


def funnel(p):
    from talent.models import STAGES, Application, StageChange

    names = dict(STAGES)
    apps = Application.objects.filter(p.x.at("job__company", "job__site"), applied_on__range=(add_months(p.x.start, -5), p.x.end))
    reached = dict.fromkeys(STAGE_ORDER, 0)
    past = defaultdict(set)
    for a, new in StageChange.objects.filter(application__in=apps).values_list("application", "new"):
        past[a].add(new)
    for a, stage in apps.values_list("pk", "stage"):
        furthest = max((STAGE_ORDER.index(s) for s in {stage, *past[a]} if s in STAGE_ORDER), default=0)
        for s in STAGE_ORDER[:furthest + 1]:
            reached[s] += 1
    p.chart("Recruitment funnel, last six months", "funnel", [names[s] for s in STAGE_ORDER], [("Candidates", [reached[s] for s in STAGE_ORDER])])


@dashboard("recruitment", "Recruitment", **HRX, recruiter="all:v")
def recruitment(p):
    from talent.models import Application, Job, Offer

    x = p.x
    jobs = Job.objects.filter(x.at(), status="open")
    apps = Application.objects.filter(x.at("job__company", "job__site"))
    p.card("Open jobs", jobs.count(), link="/r/jobs?status=open", need="jobs")
    p.card("Open positions", jobs.aggregate(t=Sum("openings"))["t"] or 0)
    p.card("Candidates in progress", apps.exclude(stage__in=["hired", "rejected", "withdrawn"]).count(), link="/pipeline", need="applications")
    p.card("Offers waiting for an answer", Offer.objects.filter(x.at("application__job__company", "application__job__site"), response="sent").count(), link="/r/offers", need="offers")
    for k in ("time_to_fill", "time_to_hire", "cost_per_hire", "offer_acceptance"):
        p.kpi(k)
    funnel(p)
    p.groups("Where candidates come from", apps.filter(applied_on__range=(add_months(x.start, -5), x.end)), "candidate__source", name="Candidates", labels=dict(Application._meta.get_field("candidate").related_model._meta.get_field("source").choices))
    ages = [0, 0, 0, 0]
    for d in jobs.exclude(posted_on=None).values_list("posted_on", flat=True):
        n = (timezone.localdate() - d).days
        ages[0 if n <= 15 else 1 if n <= 30 else 2 if n <= 60 else 3] += 1
    p.chart("How long jobs have been open", "bar", ["Up to 15 days", "16 to 30", "31 to 60", "Over 60"], [("Jobs", ages)])


@dashboard("onboarding", "Onboarding", **HRX, recruiter="all:v")
def onboarding(p):
    from core.models import Checklist, ChecklistItem
    from people.models import AssetAllocation, Employee

    x = p.x
    live = Checklist.objects.filter(x.emp(), kind="onboarding", completed_at__isnull=True)
    items = ChecklistItem.objects.filter(checklist__in=live, status="open")
    p.card("New joiners", Employee.objects.filter(x.at(), joined_on__range=(x.start, x.end)).exclude(status="pre_joining").count())
    p.card("Joining soon", Employee.objects.filter(x.at(), status="pre_joining").count(), link="/r/employees?status=pre_joining", need="employees")
    p.card("Onboarding in progress", live.count(), link="/r/checklists?kind=onboarding", need="checklists")
    p.card("Overdue tasks", items.filter(due__lt=timezone.localdate()).count(), link="/r/checklist-items?status=open", need="checklist-items", tone="bad")
    p.kpi("onboarding_completion")
    p.kpi("joining_ratio")
    p.card("Assets given out", AssetAllocation.objects.filter(x.emp(), issued_on__range=(x.start, x.end)).count(), link="/r/asset-allocations", need="asset-allocations")
    p.groups("Open tasks, by department", items, "department", name="Tasks", labels=dict(ChecklistItem._meta.get_field("department").choices))


@dashboard("attendance", "Attendance", **HRX, payroll="scope:v", site_supervisor="site:v", manager="team:v")
def attendance(p):
    from workforce.models import DAY_STATUS, AttendanceDay, Regularisation

    x = p.x
    day = AttendanceDay.objects.filter(x.emp(), date__lte=min(timezone.localdate(), x.end), date__gte=x.end - DAY * 40 if x.end < timezone.localdate() else timezone.localdate() - DAY * 7).aggregate(d=Max("date"))["d"]
    last = AttendanceDay.objects.filter(x.emp(), date=day)
    n = last.filter(status__in=kpis.WORKED).count()
    p.card(f"Present on {day:%d %b}" if day else "Present", n, link=f"/r/attendance-days?date={day}" if day else None, need="attendance-days")
    p.card(f"Absent on {day:%d %b}" if day else "Absent", last.filter(status="absent").count(), link=f"/r/attendance-days?date={day}&status=absent" if day else None, need="attendance-days", tone="bad")
    for k in ("attendance_rate", "absenteeism_rate", "overtime_percentage"):
        p.kpi(k)
    p.card("Late arrivals", x.days()["late"])
    p.card("Records to check", AttendanceDay.objects.filter(x.emp(), date__range=(x.start, x.end)).exclude(exception="").count(), link="/r/attendance-days?exception__ne=", need="attendance-days")
    p.card("Corrections waiting", Regularisation.objects.filter(x.emp(), status="pending").count(), link="/r/regularisations?status=pending", need="regularisations")
    rows = defaultdict(lambda: [0, 0])
    for d, w, s in AttendanceDay.objects.filter(x.emp(), date__range=(x.end - DAY * 29 if not p.current else timezone.localdate() - DAY * 29, min(x.end, timezone.localdate()))).order_by().values_list("date").annotate(w=Count("id", filter=Q(status__in=kpis.WORKED)), s=Count("id", filter=Q(status__in=kpis.SCHEDULED))):
        rows[d] = [w, s]
    ds = sorted(d for d in rows if rows[d][1] > 0)
    p.chart("Attendance rate, day by day", "line", [f"{d:%d %b}" for d in ds], [("Attendance", [kpis.percent(*rows[d]) for d in ds])], "%")
    p.groups("How days were spent", AttendanceDay.objects.filter(x.emp(), date__range=(x.start, x.end)), "status", name="Days", labels=dict(DAY_STATUS))
    by = AttendanceDay.objects.filter(x.emp(), date__range=(x.start, x.end), overtime_minutes__gt=0).order_by().values_list("employee__site__name").annotate(t=Sum("overtime_minutes")).order_by("-t")[:12]
    plan = budget(x, "overtime_budget_hours", by="site__name")
    p.chart("Overtime hours and monthly budget, by site", "bar", [r[0] for r in by], [("Hours", [round(r[1] / 60, 1) for r in by]), ("Budget", [plan.get(r[0], 0) for r in by])], "h")


@dashboard("leave", "Leave", **HRX, site_supervisor="site:v", manager="team:v")
def leave(p):
    from workforce.models import LeaveLedger, LeaveRequest

    x, t = p.x, timezone.localdate()
    qs = LeaveRequest.objects.filter(x.emp())
    p.card("On leave today", qs.filter(status="approved", start__lte=t, end__gte=t).count(), link="/r/leave-requests?status=approved", need="leave-requests")
    p.card("Waiting for approval", qs.filter(status="pending").count(), link="/r/leave-requests?status=pending", need="leave-requests")
    used = qs.filter(status="approved", start__range=(x.start, x.end))
    p.card("Days taken", used.aggregate(t=Sum("days"))["t"] or 0)
    owed = LeaveLedger.objects.filter(x.emp(), leave_type__paid=True, employee__status__in=kpis.ON_ROLL).aggregate(t=Sum("days"))["t"] or 0
    p.card("Paid leave not yet used", owed, "days")
    by = used.order_by().values_list("leave_type__name").annotate(t=Sum("days")).order_by("-t")
    p.chart("Days taken, by kind", "bar", [r[0] for r in by], [("Days", [r[1] for r in by])])
    ms = months(x, 12)
    got = dict(qs.filter(status="approved", start__gte=ms[0]).order_by().annotate(m=TruncMonth("start")).values_list("m").annotate(t=Sum("days")))
    p.chart("Days taken, month by month", "line", [f"{m:%b %Y}" for m in ms], [("Days", [got.get(m, 0) for m in ms])])


def money_by(p, title, field):
    rows = kpis.slips(p.x).order_by().values_list(field).annotate(n=Count("employee", distinct=True), g=Sum("gross"), e=Sum("employer_cost")).order_by("-g")
    small = [r for r in rows if r[1] < SMALL]
    head = [(r[0] or "Not set", r[2] + r[3]) for r in rows if r[1] >= SMALL][:12]
    if len(small) > 1 or sum(r[1] for r in small) >= SMALL:
        head.append(("Other", sum(r[2] + r[3] for r in small)))
    p.chart(title, "bar", [h[0] for h in head], [("Cost", [h[1] for h in head])], "₹")


@dashboard("payroll", "Payroll", payroll="scope:v")
def payroll(p):
    from payroll.models import PayrollException, PayrollRun

    x = p.x
    d = kpis.slips(x).aggregate(g=Sum("gross"), d=Sum("deductions"), n=Sum("net"), e=Sum("employer_cost"), t=Sum("tds"), c=Count("employee", distinct=True))
    p.card("People paid", d["c"], link="/r/payslips", need="payslips")
    p.card("Gross pay", d["g"] or 0, "₹")
    p.card("Net pay", d["n"] or 0, "₹")
    p.card("Employer contributions", d["e"] or 0, "₹")
    p.card("Income tax deducted", d["t"] or 0, "₹")
    p.kpi("payroll_accuracy")
    p.kpi("on_time_salary")
    p.card("Exceptions to settle", PayrollException.objects.filter(x.at("run__company", None) if x.q else Q(), run__status__in=["draft", "simulated", "verified"], accepted_by__isnull=True).exclude(severity="info").count(), link="/r/payroll-exceptions", need="payroll-exceptions", tone="bad")
    p.card("Runs not locked", PayrollRun.objects.filter(x.at("company", None) if x.q else Q()).exclude(status__in=["locked", "paid"]).count(), link="/payroll", need="payroll-runs")
    ms = months(x, 12)
    got = {r[0]: r[1:] for r in kpis.slips(Scope(ms[0], x.end, x.q)).order_by().annotate(m=TruncMonth("end")).values_list("m").annotate(g=Sum("gross"), n=Sum("net"))}
    p.chart("Gross and net pay", "line", [f"{m:%b %Y}" for m in ms], [("Gross", [got.get(m, (0, 0))[0] for m in ms]), ("Net", [got.get(m, (0, 0))[1] for m in ms])], "₹")
    money_by(p, "Pay cost, by site", "site__name")


@dashboard("compliance", "Compliance", payroll="scope:v", **HRX)
def compliance(p):
    from payroll.models import ComplianceItem, StatutoryRule

    x, t = p.x, timezone.localdate()
    qs = ComplianceItem.objects.filter(x.at("company", None) if x.q else Q())
    p.card("Due in the next 15 days", qs.filter(status="pending", due__range=(t, t + DAY * 15)).count(), link="/r/compliance-items?status=pending", need="compliance-items")
    p.card("Overdue", qs.filter(status="pending", due__lt=t).count(), link="/r/compliance-items?status=pending", need="compliance-items", tone="bad")
    p.card("Filed", qs.filter(status="filed", due__range=(x.start, x.end)).count())
    p.kpi("statutory_compliance")
    p.card("Rules nobody has verified", StatutoryRule.objects.filter(Q(end__isnull=True) | Q(end__gte=t), verified_by="").count(), link="/r/statutory-rules", need="statutory-rules", tone="bad")
    p.card("Contractor papers missing or expired", _contractor_papers(x, t), link="/r/contractor-documents", need="contractor-documents")
    laws = dict(ComplianceItem._meta.get_field("law").choices)
    rows = qs.filter(due__range=(add_months(x.start, -5), x.end)).order_by().values_list("law").annotate(a=Count("id", filter=Q(status="filed", filed_on__lte=F("due"))), b=Count("id", filter=Q(status="filed", filed_on__gt=F("due"))), c=Count("id", filter=Q(status="pending")))
    p.chart("Returns and payments, last six months", "stack", [laws.get(r[0], r[0]) for r in rows], [("On time", [r[1] for r in rows]), ("Late", [r[2] for r in rows]), ("Not done", [r[3] for r in rows])])


def _contractor_papers(x, t):
    from contractors.models import ContractorDocument

    qs = ContractorDocument.objects.filter(Q(status__in=["pending", "rejected"]) | Q(expires_on__lt=t))
    return (qs.filter(x.at("contractor__work_orders__company", "contractor__work_orders__site")).distinct() if x.q else qs).count()


@dashboard("performance", "Performance", **HRX)
def performance(p):
    from performance.models import Appraisal, Goal, ImprovementPlan

    x = p.x
    live = Appraisal.objects.filter(x.emp(), cycle__status__in=["active", "calibration"])
    p.card("Appraisals open", live.exclude(stage="completed").count(), link="/r/appraisals", need="appraisals")
    p.kpi("appraisal_completion")
    p.card("Goals agreed", Goal.objects.filter(x.emp(), status="agreed").count(), link="/r/goals", need="goals")
    p.card("Improvement plans running", ImprovementPlan.objects.filter(x.emp(), outcome__in=["in_progress", "extended"]).count(), link="/r/improvement-plans", need="improvement-plans")
    p.groups("Where appraisals stand", live, "stage", name="Appraisals", labels=dict(Appraisal.STAGES))
    done = Appraisal.objects.filter(x.emp(), stage="completed", final_rating__isnull=False)
    last = done.order_by("-cycle__end").values_list("cycle", flat=True).first()
    rate = defaultdict(int)
    for r in done.filter(cycle=last).values_list("final_rating", flat=True):
        rate[round(r)] += 1
    p.chart("Ratings in the last finished cycle", "bar", ["1", "2", "3", "4", "5"], [("People", [rate[i] for i in range(1, 6)] if sum(rate.values()) >= 10 else [0] * 5)])


@dashboard("training", "Training", **HRX)
def training(p):
    from performance.models import Enrolment, TrainingSession

    x, t = p.x, timezone.localdate()
    qs = Enrolment.objects.filter(x.emp(), status="approved")
    p.kpi("training_completion")
    p.kpi("training_hours")
    year = budget_year(x)
    p.card("Training spending this year", TrainingSession.objects.filter(x.at(), start__range=year).aggregate(t=Sum("actual_cost"))["t"] or 0, "₹", link="/r/training-sessions", need="training-sessions", hint=f"Budget for the year: ₹{budget(x, 'training_budget'):,.0f}")
    p.card("Mandatory training overdue", qs.filter(course__mandatory=True, completed_on__isnull=True, due__lt=t).count(), link="/r/enrolments", need="enrolments", tone="bad")
    p.card("Certificates expiring in 30 days", qs.filter(expires_on__range=(t, t + DAY * 30)).count(), link="/r/enrolments", need="enrolments")
    p.card("Sessions planned", TrainingSession.objects.filter(x.at(), status="planned", start__gte=t).count(), link="/r/training-sessions", need="training-sessions")
    rows = qs.filter(due__range=(add_months(x.start, -5), x.end)).order_by().values_list("course__name").annotate(a=Count("id", filter=Q(completed_on__isnull=False)), b=Count("id", filter=Q(completed_on__isnull=True))).order_by("-a")[:10]
    p.chart("Completed and pending, by course", "stack", [r[0] for r in rows], [("Completed", [r[1] for r in rows]), ("Pending", [r[2] for r in rows])])


@dashboard("engagement", "Engagement", **HRX)
def engagement(p):
    from engagement.models import Suggestion, Survey, SurveyParticipation

    x = p.x
    for k in ("engagement_score", "satisfaction_score", "recognition_rate"):
        p.kpi(k)
    open_ = Survey.objects.filter(status="open")
    p.card("Surveys open", open_.count(), link="/r/surveys?status=open", need="surveys")
    p.card("Answers so far", SurveyParticipation.objects.filter(x.emp(), survey__in=open_).count())
    s = Suggestion.objects.filter(x.emp(), created_at__date__range=(add_months(x.start, -5), x.end))
    p.card("Suggestions put into practice", s.filter(status="implemented").count(), link="/r/suggestions", need="suggestions")
    p.groups("Suggestions, last six months", s, "category", name="Suggestions", labels=dict(Suggestion._meta.get_field("category").choices))
    p.trend("Scores, month by month", ["engagement_score", "satisfaction_score"], 6)


@dashboard("helpdesk", "Helpdesk", **HRX)
def helpdesk(p):
    from django.db.models import Avg

    from relations.models import Ticket

    x, now = p.x, timezone.now()
    live = Ticket.objects.filter(x.emp(), status__in=["open", "in_progress", "waiting"])
    p.card("Open requests", live.count(), link="/helpdesk", need="tickets")
    p.card("Past their time limit", live.filter(resolve_by__lt=now).count(), link="/helpdesk", need="tickets", tone="bad")
    p.kpi("ticket_sla")
    done = kpis.tickets(x).filter(resolved_at__isnull=False)
    a = done.aggregate(t=Avg(F("resolved_at") - F("created_at")), r=Avg("rating"))
    p.card("Average time to solve", round(a["t"].total_seconds() / 3600, 1) if a["t"] else None, "hours")
    p.card("Average rating", round(a["r"], 1) if a["r"] else None, "of 5")
    p.groups("Requests, by category", kpis.tickets(x), "category__name", name="Requests")
    ms = months(x)
    got = dict(Ticket.objects.filter(x.emp(), created_at__date__gte=ms[0]).order_by().annotate(m=TruncMonth("created_at")).values_list("m").annotate(n=Count("id")))
    got = {k.date() if hasattr(k, "date") else k: v for k, v in got.items()}
    p.chart("Requests, month by month", "line", [f"{m:%b %Y}" for m in ms], [("Requests", [got.get(m, 0) for m in ms])])


@dashboard("attrition", "Attrition", **HRX)
def attrition(p):
    from separation.models import ExitCase

    x = p.x
    year = Scope(add_months(x.end.replace(day=1), -11), x.end, x.q)
    p.card("Left in the last 12 months", kpis.leavers(year).count())
    p.card("Attrition, last 12 months", kpis.value("attrition_rate", year), "%", hint=KPIS["attrition_rate"]["formula"])
    p.card("Retention, last 12 months", kpis.value("retention_rate", year), "%", hint=KPIS["retention_rate"]["formula"])
    p.card("On notice now", x.people().filter(status="on_notice").count(), link="/r/exits", need="exits")
    p.trend("Attrition, month by month", ["attrition_rate"], 12)
    p.groups("Why people leave, last 12 months", ExitCase.objects.filter(x.emp(), status="approved", last_day__range=(year.start, year.end)), "reason", fold=True, labels=dict(ExitCase._meta.get_field("reason").choices))
    p.groups("Leavers, by department", kpis.leavers(year), "department__name", fold=True)
    spans = [0, 0, 0, 0]
    for a, b in kpis.leavers(year).values_list("joined_on", "left_on"):
        y = (b - a).days / 365
        spans[0 if y < 1 else 1 if y < 3 else 2 if y < 5 else 3] += 1
    p.chart("How long leavers had stayed", "bar", ["Under 1 year", "1 to 3 years", "3 to 5 years", "Over 5 years"], [("People", spans)])


@dashboard("exit", "Exit and settlement", **HRX, payroll="scope:v")
def exits(p):
    from core.models import ChecklistItem
    from payroll.models import Settlement
    from separation.models import ExitCase

    x, t = p.x, timezone.localdate()
    live = ExitCase.objects.filter(x.emp(), status="approved", completed_on__isnull=True)
    p.card("Exits in progress", live.count(), link="/r/exits", need="exits")
    p.card("Last day in the next 30 days", live.filter(last_day__range=(t, t + DAY * 30)).count())
    p.card("Settlements to pay", Settlement.objects.filter(x.emp()).exclude(status="paid").count(), link="/r/settlements", need="settlements")
    p.card("Settlements overdue", Settlement.objects.filter(x.emp(), due__lt=t).exclude(status="paid").count(), link="/r/settlements", need="settlements", tone="bad")
    p.kpi("exit_clearance")
    p.kpi("settlement_compliance")
    p.card("Exit interviews held", ExitCase.objects.filter(x.emp(), interview_on__range=(x.start, x.end)).count())
    p.groups("Clearance still open, by department", ChecklistItem.objects.filter(x.emp("checklist__employee"), checklist__kind="exit_clearance", status="open"), "department", name="Tasks", labels=dict(ChecklistItem._meta.get_field("department").choices))


@dashboard("cost", "HR cost", payroll="scope:v")
def cost(p):
    from talent.models import RecruitmentCost

    x = p.x
    total, n = kpis.payroll_cost(x), x.people().count()
    p.card("Payroll cost", total, "₹")
    p.card("Cost per employee", round(total / n) if n else None, "₹")
    p.kpi("payroll_cost_variance")
    p.kpi("cost_per_hire")
    hire = RecruitmentCost.objects.filter(x.at("job__company", "job__site"), date__range=(x.start, x.end)).aggregate(t=Sum("amount"))["t"] or 0
    p.card("Recruitment spending", hire, "₹")
    spent = RecruitmentCost.objects.filter(x.at("job__company", "job__site"), date__range=budget_year(x)).aggregate(t=Sum("amount"))["t"] or 0
    p.card("Recruitment spending this year", spent, "₹", hint=f"Budget for the year: ₹{budget(x, 'recruitment_budget'):,.0f}")
    ms = months(x)
    p.chart("Payroll cost against budget", "bar", [f"{m:%b %Y}" for m in ms], [("Actual", [kpis.payroll_cost(Scope(m, add_months(m, 1) - DAY, x.q)) for m in ms]), ("Budget", [kpis.salary_budget(Scope(m, add_months(m, 1) - DAY, x.q)) / 12 for m in ms])], "₹")
    money_by(p, "Cost, by department", "department__name")
    money_by(p, "Cost, by company", "company__name")


@dashboard("executive", "Executive")
def executive(p):
    x = p.x
    p.card("Employees", x.people().count())
    for k in ("manpower_utilization", "attendance_rate", "attrition_rate", "payroll_cost_variance", "statutory_compliance", "time_to_fill", "engagement_score"):
        p.kpi(k)
    headcount_trend(p)
    p.trend("Attendance", ["attendance_rate"], 6)
    p.trend("Attrition", ["attrition_rate"], 6)
    ms = months(x)
    p.chart("Payroll cost", "bar", [f"{m:%b %Y}" for m in ms], [("Cost", [kpis.payroll_cost(Scope(m, add_months(m, 1) - DAY, x.q)) for m in ms])], "₹")


def scope_of(request, perm):
    """The period and place asked for, cut down to what the person is allowed to see."""
    from django.utils.dateparse import parse_date

    access, t = Access.of(request.user), timezone.localdate()
    month = parse_date(f"{request.GET.get('month', '')}-01") or t.replace(day=1)
    if month > t:
        raise Problem("Choose this month or an earlier one.", "month")
    pick = {k: int(request.GET[k]) for k in ("company", "site") if request.GET.get(k, "").isdigit()}
    team = None
    if not access.can(perm):
        raise Problem("You do not have permission to see this dashboard.", code=403)
    scopes = {s for s, _ in access.grants[(perm, "view")]}
    if scopes <= {*LED, "own"}:
        team = sorted({pk for s in scopes if s in LED for pk in access.people_ids(s)})

    def q(company, site):
        if team is not None:
            emp = site.removesuffix("site").removesuffix("__") if site and site.endswith("site") else None
            base = Q(**{f"{emp}__in" if emp else "pk__in": team})
        else:
            base = access.place_filter(perm, "view", company, site) if site else _company_only(access, perm, company)
        if pick.get("company"):
            base &= Q(**{company: pick["company"]})
        if pick.get("site"):
            base &= Q(**{site: pick["site"]}) if site else Q()
        return base

    everything = team is None and "all" in scopes and not pick
    return access, Scope(month, add_months(month, 1) - DAY, None if everything else q)


def _company_only(access, perm, company):
    q = Q(pk__in=[])
    for scope, a in access.grants[(perm, "view")]:
        if scope == "all" or a["all"]:
            return EVERY
        q |= Q(**{f"{company}__in": a["companies"] if scope == "scope" else access._companies_of_sites(a["sites"])})
    return q


class Dashboards(APIView):
    @docs("dashboards", "Dashboards this person may open, and places to filter by", tag="Analytics")
    def get(self, request):
        from org.models import Company, Site

        a = Access.of(request.user)
        mine = [{"key": k, "label": v[0]} for k, v in DASHBOARDS.items() if a.can(f"dashboard.{k}")]
        if not mine:
            raise Problem("You do not have permission to see dashboards.", code=403)
        q, qc = Q(pk__in=[]), Q(pk__in=[])
        for d in mine:
            q |= a.place_filter(f"dashboard.{d['key']}", "view", "company", "pk")
            qc |= _company_only(a, f"dashboard.{d['key']}", "pk")
        return Response({"dashboards": mine, "companies": [{"id": c.pk, "name": c.name} for c in Company.objects.filter(qc, active=True)], "sites": [{"id": x.pk, "name": x.name, "company": x.company_id} for x in Site.objects.filter(q, active=True)]})


class DashboardView(APIView):
    @docs("dashboard", "Numbers and charts for one dashboard", tag="Analytics")
    def get(self, request, key):
        if key not in DASHBOARDS:
            raise Http404
        access, x = scope_of(request, f"dashboard.{key}")
        p = Page(access, x)
        DASHBOARDS[key][1](p)
        return Response({"key": key, "label": DASHBOARDS[key][0], "month": x.start, **p.out()})


class KpiList(APIView):
    @docs("kpis", "KPI dictionary with values and targets", tag="Analytics")
    def get(self, request):
        from core.models import MonitoringParameter

        from .models import KpiSnapshot

        a = Access.of(request.user)
        if not a.can("monitoring") or not a.beyond_own("monitoring", "view"):
            raise Problem("You do not have permission to see this.", code=403)
        trend = defaultdict(list)
        for k, m, v in KpiSnapshot.objects.filter(company=None, month__gte=add_months(timezone.localdate().replace(day=1), -11)).order_by("month").values_list("kpi", "month", "value"):
            trend[k].append({"month": m, "value": v})
        target = {p.kpi: p for p in MonitoringParameter.objects.filter(active=True)}
        return Response([{**{x: k[x] for x in ("key", "label", "unit", "higher", "formula")}, "trend": trend[k["key"]], "target": target[k["key"]].target if k["key"] in target else None} for k in KPIS.values()])

