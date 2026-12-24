"""One home for each role. Each answers a different question, so each has its own data."""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Avg, Count, F, Q, Sum, Value
from django.db.models.functions import Coalesce, Least
from django.http import Http404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from core import workflow
from core.access import Access
from core.dates import DAY, add_months, tax_year
from core.models import ChecklistItem
from core.resources import REGISTRY
from core.views_auth import docs

from . import kpis
from .dashboards import DASHBOARDS, SMALL, Page, funnel, scope_of
from .kpis import WORKED, Scope


def tasks(user, n=8):
    qs = ChecklistItem.objects.filter(assignee=user, status="open").select_related("checklist").order_by("due", "id")
    return {"count": qs.count(), "items": [{"id": t.pk, "title": t.title, "about": str(t.checklist), "due": t.due, "late": bool(t.due and t.due < timezone.localdate())} for t in qs[:n]]}


def approvals(user, n=5):
    qs = workflow.inbox(user)
    return {"count": qs.count(), "items": [{"id": t.pk, "title": t.instance.title, "kind": workflow.KINDS[t.instance.key].label if t.instance.key in workflow.KINDS else "", "requester": str(t.instance.requester or ""), "due_at": t.due_at} for t in qs[:n]]}


def employee(request, access):
    from core import forms
    from core.models import Letter
    from engagement.models import Announcement
    from engagement.resources import audience_q
    from payroll.insurance import cover
    from payroll.models import Payslip
    from people.models import Employee
    from policies.models import Policy, PolicyAcknowledgement
    from workforce import leave
    from workforce.models import LeaveRequest, RosterEntry
    from workforce.views import holidays_for, today_card

    u, e, t = request.user, request.user.employee, timezone.localdate()
    if not e:
        return {"unlinked": True, "tasks": tasks(u), "approvals": approvals(u)}
    slip = Payslip.objects.filter(employee__in=access.own_ids, run__status__in=["locked", "paid"], run__published_at__isnull=False).order_by("-end").first()
    read = PolicyAcknowledgement.objects.filter(employee=e).values("policy")
    todo = Policy.objects.filter(audience_q(e), published=True, superseded=False, needs_acknowledgement=True).exclude(pk__in=read).distinct()
    news = Announcement.objects.filter(audience_q(e), published=True, publish_on__lte=t).filter(Q(expires_on__isnull=True) | Q(expires_on__gte=t)).distinct().order_by("-publish_on", "-id")[:4]
    birthdays = Employee.objects.filter(site=e.site, status__in=["active", "on_notice"], birth_date__month=t.month, birth_date__day=t.day).exclude(pk=e.pk)[:5]
    sign = Letter.objects.filter(employee=e, status="issued", template__requires_signature=True, template__key__in=["probation", "appointment"]).order_by("-id")[:2]
    return {"sign": [{"id": x.pk, "subject": x.subject} for x in sign], "forms": len(forms.owed(e)), "insurance": cover(e, access.own_ids), "punch": today_card(e), "balances": [b for b in leave.balances(e) if not b["unlimited"]], "payslip": {"id": slip.pk, "end": slip.end, "net": slip.net} if slip else None, "tasks": tasks(u), "approvals": approvals(u), "holidays": holidays_for(e, 3),
            "leave": [{"id": q.pk, "type": q.leave_type.name, "start": q.start, "end": q.end, "status": q.get_status_display()} for q in LeaveRequest.objects.filter(employee=e, end__gte=t, status__in=["pending", "approved"]).select_related("leave_type").order_by("start")[:3]],
            "policies": [{"id": p.pk, "title": p.title} for p in todo[:3]], "news": [{"id": a.pk, "title": a.title, "kind": a.get_kind_display(), "on": a.publish_on} for a in news], "birthdays": [p.name for p in birthdays],
            "roster": [{"date": r.date, "shift": "Week-off" if r.week_off else str(r.shift or "")} for r in RosterEntry.objects.filter(employee=e, date__range=(t + DAY, t + DAY * 6), published=True).select_related("shift").order_by("date")]}


def presence(people, day):
    """Who is in, who is away and who has not arrived."""
    from workforce.models import AttendanceDay, LeaveRequest

    rows = {r.employee_id: r for r in AttendanceDay.objects.filter(employee__in=people, date=day).select_related("shift")}
    before = [day - DAY * n for n in range(6, 0, -1)]
    marks = {(r.employee_id, r.date): "punch" if r.exception in ("missing_in", "missing_out") else r.status for r in AttendanceDay.objects.filter(employee__in=people, date__range=(before[0], before[-1])).only("employee_id", "date", "status", "exception")}
    away = {q.employee_id: q.leave_type.name for q in LeaveRequest.objects.filter(employee__in=people, status="approved", start__lte=day, end__gte=day).select_related("leave_type")}
    out = []
    for e in people:
        r = rows.get(e.pk)
        state = "in" if r and r.first_in and r.status not in ("leave",) else "leave" if e.pk in away else "off" if r and r.status in ("week_off", "holiday") else "out" if r and r.status in ("on_duty", "wfh") else "missing"
        out.append({"id": e.pk, "name": e.name, "code": e.code, "designation": str(e.designation or ""), "photo": e.photo_id, "state": state, "first_in": r.first_in if r else None, "late": r.late_minutes if r else 0, "week": [marks.get((e.pk, d), "") for d in before], "note": away.get(e.pk) or (r.get_status_display() if r and state in ("off", "out") else "")})
    order = {"missing": 0, "in": 1, "out": 2, "leave": 3, "off": 4}
    return sorted(out, key=lambda x: (order[x["state"]], x["name"]))


def manager(request, access):
    from people.models import Employee, ProbationReview
    from performance.models import Appraisal, Goal
    from workforce.models import AttendanceDay, LeaveRequest

    t = timezone.localdate()
    ids = access.team_ids
    direct = Employee.objects.filter(manager=access.employee_id, status__in=["active", "on_notice"], joined_on__lte=t).select_related("designation").order_by("first_name")
    goals = Goal.objects.filter(employee__in=ids, cycle__status="active", status__in=["agreed", "completed"])
    return {"date": t, "team": presence(list(direct[:200]), t), "team_size": Employee.objects.filter(pk__in=ids, status__in=["active", "on_notice"]).count(), "approvals": approvals(request.user, 8), "tasks": tasks(request.user, 5),
            "away_soon": [{"name": q.employee.name, "type": q.leave_type.name, "start": q.start, "end": q.end} for q in LeaveRequest.objects.filter(employee__in=ids, status="approved", start__range=(t + DAY, t + DAY * 14)).select_related("employee", "leave_type").order_by("start")[:8]],
            "goals": {"count": goals.count(), "progress": goals.filter(target__gt=0).aggregate(a=Avg(Least(F("achieved") * 100 / F("target"), Value(Decimal(100)))))["a"], "late": goals.filter(due__lt=t, status="agreed").count()},
            "reviews": Appraisal.objects.filter(reviewer=access.employee_id, stage="manager").count(), "probation": [{"id": r.pk, "name": r.employee.name, "due": r.due} for r in ProbationReview.objects.filter(employee__in=ids, status__in=["draft", "returned"]).select_related("employee").order_by("due")[:5]],
            "exceptions": AttendanceDay.objects.filter(employee__in=ids, date__gte=t - DAY * 7, date__lt=t, frozen=False, exception__in=["missing_in", "missing_out"]).count()}


def recruiter(request, access):
    from talent.models import STAGES, Interview, Job, Offer, Requisition

    now, t = timezone.now(), timezone.localdate()
    apps = access.filter(REGISTRY["applications"])
    live = apps.exclude(stage__in=["hired", "rejected", "withdrawn"])
    counts = dict(live.order_by().values_list("stage").annotate(n=Count("id")))
    stale = live.filter(stage_since__lt=now - DAY * 7).select_related("candidate", "job").order_by("stage_since")
    return {"stages": [{"key": k, "label": v, "count": counts.get(k, 0)} for k, v in STAGES if k not in ("hired", "rejected", "withdrawn")], "new": apps.filter(stage="applied").count(),
            "interviews": [{"id": i.pk, "candidate": i.application.candidate.name, "job": i.application.job.title, "at": i.starts_at, "round": i.get_round_display(), "place": i.place, "reply": i.reply} for i in Interview.objects.filter(application__in=apps, status="scheduled", starts_at__range=(now - DAY / 12, now + DAY * 7)).select_related("application__candidate", "application__job").order_by("starts_at")[:8]],
            "waiting": [{"id": a.pk, "name": a.candidate.name, "job": a.job.title, "stage": a.get_stage_display(), "days": (now - a.stage_since).days} for a in stale[:8]], "waiting_count": stale.count(),
            "offers": [{"id": o.pk, "name": o.application.candidate.name, "expires_on": o.expires_on, "response": o.get_response_display()} for o in access.filter(REGISTRY["offers"]).filter(response="sent").select_related("application__candidate").order_by("expires_on")[:6]],
            "joining": Offer.objects.filter(application__in=apps, response="accepted", joining_on__gte=t).exclude(application__stage="hired").count(),
            "jobs": [{"id": j.pk, "title": j.title, "site": str(j.site), "applicants": j.n, "days": (t - j.posted_on).days if j.posted_on else 0} for j in Job.objects.filter(status="open").select_related("site").annotate(n=Count("applications")).order_by("posted_on")[:8]],
            "requisitions": Requisition.objects.filter(status="approved", jobs__status="draft").distinct().count(), "approvals": approvals(request.user, 4)}


def action_list(access, x):
    """Work that is late or about to be, with a link to each list."""
    from core.models import Checklist
    from payroll.models import Settlement
    from people.models import Contract, Employee
    from performance.models import Enrolment
    from relations.models import Ticket
    from workforce.models import AttendanceDay, LeaveRequest, Regularisation

    t = timezone.localdate()
    rows = [
        ("Probation reviews overdue", Employee.objects.filter(x.at(), status__in=["active", "on_notice"], probation_end__lt=t, confirmed_on__isnull=True).count(), "/r/probation-reviews", "probation-reviews"),
        ("Attendance corrections waiting", Regularisation.objects.filter(x.emp(), status="pending").count(), "/r/regularisations?status=pending", "regularisations"),
        ("Leave requests waiting", LeaveRequest.objects.filter(x.emp(), status="pending").count(), "/r/leave-requests?status=pending", "leave-requests"),
        ("Contracts ending in 30 days", Contract.objects.filter(x.emp(), status="approved", completed_on__isnull=True, renewals__isnull=True, end__range=(t, t + DAY * 30)).count(), "/r/contracts", "contracts"),
        ("Exit clearances open", Checklist.objects.filter(x.emp(), kind="exit_clearance", completed_at__isnull=True).count(), "/r/checklists?kind=exit_clearance", "checklists"),
        ("Final settlements to finish", Settlement.objects.filter(x.emp()).exclude(status="paid").count(), "/r/settlements", "settlements"),
        ("Mandatory training overdue", Enrolment.objects.filter(x.emp(), course__mandatory=True, status="approved", completed_on__isnull=True, due__lt=t).count(), "/r/enrolments", "enrolments"),
        ("Helpdesk requests past their limit", Ticket.objects.filter(x.emp(), status__in=["open", "in_progress", "waiting"], resolve_by__lt=timezone.now()).count(), "/helpdesk", "tickets"),
        ("Missed punches this week", AttendanceDay.objects.filter(x.emp(), date__range=(t - DAY * 7, t - DAY), exception__in=["missing_in", "missing_out"]).count(), "/r/attendance-days?exception=missing_out", "attendance-days"),
    ]
    return [{"label": a, "count": n, "link": link if access.beyond_own(need, "view") else None} for a, n, link, need in rows]


def hr_exec(request, access):
    from core.models import Checklist
    from people.models import Employee, EmployeeDocument

    _, x = scope_of(request, "dashboard.workforce")
    t = timezone.localdate()
    people = x.people()
    live = Checklist.objects.filter(x.emp(), kind="onboarding", completed_at__isnull=True).annotate(done=Count("items", filter=Q(items__status__in=["done", "not_applicable"])), total=Count("items")).select_related("employee").order_by("due")
    return {"numbers": {"employees": people.count(), "joining": Employee.objects.filter(x.at(), status="pre_joining").count(), "on_notice": people.filter(status="on_notice").count(), "present": kpi_present(x)}, "work": action_list(access, x), "approvals": approvals(request.user, 6), "tasks": tasks(request.user, 6),
            "joiners": [{"id": c.pk, "name": c.employee.name if c.employee else str(c.candidate), "done": c.done, "total": c.total, "joined": c.employee.joined_on if c.employee else None} for c in live[:6]],
            "leaving": [{"id": e.pk, "name": e.name, "last": e.left_on} for e in people.filter(status="on_notice").order_by("left_on")[:6]], "documents": EmployeeDocument.objects.filter(x.emp(), status="submitted").count(), "today": t}


def kpi_present(x):
    from workforce.models import AttendanceDay

    return AttendanceDay.objects.filter(x.emp(), date=timezone.localdate(), status__in=WORKED).count() or AttendanceDay.objects.filter(x.emp(), date=timezone.localdate(), first_in__isnull=False).count()


def payroll(request, access):
    from payroll.models import PayrollException, PayrollRun

    t = timezone.localdate()
    runs = access.filter(REGISTRY["payroll-runs"]).select_related("company", "pay_cycle").order_by("-end", "company__name")
    out = []
    for r in runs.exclude(status="paid")[:8]:
        ex = dict(PayrollException.objects.filter(run=r, accepted_by__isnull=True).values_list("severity").annotate(n=Count("id")))
        out.append({"id": r.pk, "company": str(r.company), "cycle": r.pay_cycle.name, "start": r.start, "end": r.end, "pay_date": r.pay_date, "status": r.status, "label": r.get_status_display(), "totals": r.totals, "exceptions": ex, "mine": r.prepared_by_id == request.user.pk})
    paid = PayrollRun.objects.filter(pk__in=runs.values("pk"), status="paid").order_by("-end")[:4]
    due = access.filter(REGISTRY["compliance-items"]).filter(status="pending").order_by("due")
    return {"runs": out, "paid": [{"id": r.pk, "company": str(r.company), "end": r.end, "net": r.totals.get("net")} for r in paid], "compliance": [{"id": c.pk, "name": c.name, "company": str(c.company), "due": c.due, "late": c.due < t} for c in due[:8]], "overdue": due.filter(due__lt=t).count(),
            "waiting": {"claims": access.filter(REGISTRY["claims"]).filter(status="approved", paid_on__isnull=True, paid_in__isnull=True).count(), "loans": access.filter(REGISTRY["loans"]).filter(status="approved", disbursed_on__isnull=True).count(), "settlements": access.filter(REGISTRY["settlements"]).exclude(status="paid").count(),
                        "holds": access.filter(REGISTRY["payments"]).filter(status="held").count(), "failed": access.filter(REGISTRY["payments"]).filter(status="failed").count()},
            "unverified": access.filter(REGISTRY["statutory-rules"]).filter(Q(end__isnull=True) | Q(end__gte=t), verified_by="").count(), "approvals": approvals(request.user, 5)}


def hr_head(request, access):
    """The HR Command Centre."""
    from core.models import Checklist
    from org.models import HeadcountPlan
    from relations.models import Case

    _, x = scope_of(request, "dashboard.workforce")
    people, ms = x.people(), [add_months(x.end.replace(day=1), -i) for i in reversed(range(6))]
    plan = HeadcountPlan.objects.filter(x.at(), status="approved", year=tax_year(x.end)).aggregate(t=Sum("approved"))["t"] or 0
    n = people.count()
    p = Page(access, x)
    funnel(p)
    from people.models import Employee

    joined, left, heads = [], [], []
    for m in ms:
        last = add_months(m, 1) - DAY
        heads.append(x.people(min(last, timezone.localdate())).count())
        joined.append(Employee.objects.filter(x.at(), joined_on__range=(m, last)).exclude(status="pre_joining").count())
        left.append(Employee.objects.filter(x.at(), left_on__range=(m, last), status="separated").count())
    cases = Case.objects.exclude(status="closed")
    return {"numbers": {"employees": n, "approved": plan, "present": kpi_present(x), "vacancies": max(plan - n, 0), "onboarding": Checklist.objects.filter(x.emp(), kind="onboarding", completed_at__isnull=True).count(), "on_notice": people.filter(status="on_notice").count()},
            "utilisation": float(kpis.percent(n, plan) or 0) if plan else None, "trend": {"labels": [f"{m:%b}" for m in ms], "headcount": heads, "joined": joined, "left": left}, "funnel": p.charts[0], "work": action_list(access, x), "approvals": approvals(request.user, 5),
            "cases": {"open": cases.count(), "unassigned": cases.filter(investigator__isnull=True).count()}, "kpis": [{"key": k, "label": kpis.KPIS[k]["label"], "unit": kpis.KPIS[k]["unit"], "value": num(kpis.measured(k, timezone.localdate(), x.q))} for k in ("attendance_rate", "attrition_rate", "statutory_compliance", "ticket_sla")]}


def num(v):
    return float(v) if isinstance(v, Decimal) else v


HEADLINES = ("attendance_rate", "attrition_rate", "manpower_utilization", "payroll_cost_variance", "statutory_compliance", "time_to_fill", "engagement_score", "overtime_percentage")


def against_targets(x):
    """The main KPIs of one place beside the target the HR head has set for the group."""
    from core.models import MonitoringParameter

    t, out = timezone.localdate(), []
    goals = {m.kpi: m for m in MonitoringParameter.objects.filter(active=True, target__isnull=False, kpi__in=HEADLINES)}
    for k in HEADLINES:
        if k in goals:
            v, m = kpis.measured(k, t, x.q), goals[k]
            ok = None if v is None else (v >= m.target if m.higher_is_better else v <= m.target)
            out.append({"name": kpis.KPIS[k]["label"], "unit": kpis.KPIS[k]["unit"], "actual": num(v), "target": num(m.target), "ok": ok})
    return sorted(out, key=lambda r: (r["ok"] is not False, r["ok"] is None))


def by_place(x, field, day):
    """People and attendance today for each company, site or lead, in one query each."""
    from workforce.models import AttendanceDay

    people = dict(x.people().order_by().values_list(field).annotate(n=Count("id")))
    rows = AttendanceDay.objects.filter(x.emp(), date=day, employee__status__in=kpis.ON_ROLL).order_by().values_list(f"employee__{field}")
    return people, dict(rows.annotate(n=Count("id", filter=Q(first_in__isnull=False) | Q(status__in=WORKED)))), dict(rows.annotate(n=Count("id", filter=Q(status="leave"))))


def management(request, access):
    """The companies given to this person, site by site. Totals only."""
    from org.models import Company, HeadcountPlan, Site

    _, x = scope_of(request, "dashboard.executive")
    p, t = Page(access, x), timezone.localdate()
    DASHBOARDS["executive"][1](p)
    people, present, _ = by_place(x, "site", t)
    plan = dict(HeadcountPlan.objects.filter(x.at(), status="approved", year=tax_year(t)).order_by().values_list("site").annotate(n=Sum("approved")))
    sites = [{"name": s.name, "company": s.company.name, "people": people[s.pk], "present": present.get(s.pk, 0), "approved": plan.get(s.pk, 0)} for s in Site.objects.filter(pk__in=people).select_related("company")]
    names = list(Company.objects.filter(x.at("pk", None) if x.q else Q(), active=True).order_by("name").values_list("name", flat=True)) if not x.q or not any(a["sites"] for a in access.assignments if a["key"] == "management") else sorted({r["company"] for r in sites})
    return {**p.out(), "companies": names, "sites": sorted(sites, key=lambda r: -r["people"]), "targets": against_targets(x), "approvals": approvals(request.user, 5)}


def chief(request, access):
    """The whole group, company against company. Totals only."""
    from org.models import Company, HeadcountPlan
    from payroll.models import ComplianceItem
    from people.models import Contract
    from talent.models import Job

    _, x = scope_of(request, "dashboard.executive")
    t = timezone.localdate()
    ms = [add_months(t.replace(day=1), -i) for i in reversed(range(6))]
    people, present, _ = by_place(x, "company", t)
    plan = dict(HeadcountPlan.objects.filter(status="approved", year=tax_year(t)).order_by().values_list("company").annotate(n=Sum("approved")))
    late = dict(ComplianceItem.objects.filter(status="pending", due__lt=t).order_by().values_list("company").annotate(n=Count("id")))
    jobs = dict(Job.objects.filter(status="open").order_by().values_list("company").annotate(n=Sum("openings")))
    rows, lines = [], []
    for c in Company.objects.filter(active=True, pk__in=people).order_by("name"):
        def q(company, site, pk=c.pk):
            return Q(**{company: pk})

        month = kpis.paid_month(t, q)
        cost, n = kpis.payroll_cost(month), month.people().count()
        rows.append({"name": c.name, "people": people[c.pk], "approved": plan.get(c.pk, 0), "present": present.get(c.pk, 0), "attendance": num(kpis.measured("attendance_rate", t, q)), "attrition": num(kpis.measured("attrition_rate", t, q)), "openings": jobs.get(c.pk, 0), "late": late.get(c.pk, 0),
                     "cost": num(cost) if cost and n >= SMALL else None, "per_head": num(round(cost / n)) if cost and n >= SMALL else None, "cost_month": month.start})
        lines.append({"name": c.name, "values": [Scope(m, add_months(m, 1) - DAY, q).people().count() for m in ms]})
    rows.sort(key=lambda r: -r["people"])
    total = sum(people.values())
    return {"date": t, "numbers": {"people": total, "approved": sum(plan.values()), "present": sum(present.values()), "openings": sum(jobs.values()), "late": sum(late.values()), "contracts": Contract.objects.filter(status="approved", completed_on__isnull=True, end__range=(t, t + DAY * 60)).count()},
            "companies": rows, "headcount": {"title": "People in each company", "kind": "line", "labels": [f"{m:%b %Y}" for m in ms], "series": sorted(lines, key=lambda s: -s["values"][-1])[:6], "unit": ""}, "targets": against_targets(x), "approvals": approvals(request.user, 6)}


def week_ahead(people, t):
    """Who is planned and who is away on each of the next seven days."""
    from org.models import Holiday
    from workforce import engine
    from workforce.models import LeaveRequest, RosterEntry

    ids, cals = [e.pk for e in people], engine.calendars()
    follows = {e.pk: engine.calendar_for(e, cals) for e in people}
    days = [t + DAY * i for i in range(1, 8)]
    off = list(LeaveRequest.objects.filter(employee__in=ids, status="approved", start__lte=days[-1], end__gte=days[0]).select_related("employee"))
    rest, names = defaultdict(set), defaultdict(set)
    for h in Holiday.objects.filter(calendar__in=set(follows.values()) - {None}, date__in=days, optional=False):
        names[h.date].add(h.name)
        rest[h.date] |= {e for e, c in follows.items() if c == h.calendar_id}
    for e, d in RosterEntry.objects.filter(employee__in=ids, date__in=days, week_off=True, published=True).values_list("employee", "date"):
        rest[d].add(e)
    out = []
    for d in days:
        away = {q.employee_id: q.employee.name for q in off if q.start <= d <= q.end}
        out.append({"date": d, "holiday": ", ".join(sorted(names[d])), "away": sorted(away.values()), "off": len(rest[d] - set(away)), "here": len(ids) - len(rest[d] | set(away))})
    return out


def team_lead(request, access):
    """The people who report straight to this person, today and in the coming week."""
    from people.models import Employee, ProbationReview
    from performance.models import Appraisal, Enrolment, Goal
    from workforce.models import AttendanceDay, OvertimeRequest

    t = timezone.localdate()
    people = list(Employee.objects.filter(pk__in=access.direct_ids, status__in=["active", "on_notice"], joined_on__lte=t).select_related("designation", "site").order_by("first_name"))
    ids = [e.pk for e in people]
    return {"date": t, "team": presence(people[:200], t), "week": week_ahead(people, t), "approvals": approvals(request.user, 8), "tasks": tasks(request.user, 5),
            "exceptions": AttendanceDay.objects.filter(employee__in=ids, date__range=(t - DAY * 7, t - DAY), frozen=False, exception__in=["missing_in", "missing_out"]).count(),
            "overtime": num(OvertimeRequest.objects.filter(employee__in=ids, status="approved", date__gte=t.replace(day=1)).aggregate(h=Sum(Coalesce("approved_hours", "hours")))["h"] or Decimal(0)),
            "late_goals": Goal.objects.filter(employee__in=ids, cycle__status="active", status="agreed", due__lt=t).count(), "training": Enrolment.objects.filter(employee__in=ids, course__mandatory=True, status="approved", completed_on__isnull=True, due__lt=t).count(),
            "reviews": Appraisal.objects.filter(reviewer=access.employee_id, employee__in=ids, stage="manager").count(), "probation": [{"id": r.pk, "name": r.employee.name, "due": r.due} for r in ProbationReview.objects.filter(employee__in=ids, status__in=["draft", "returned"]).select_related("employee").order_by("due")[:5]]}


def dept_head(request, access):
    """Everybody in the departments this person heads: positions, attendance and work that is late, by site and by manager."""
    from org.models import Department, HeadcountPlan, Site
    from people.models import Contract, Employee
    from performance.models import Goal
    from separation.models import ExitCase
    from talent.models import Requisition
    from workforce.models import LeaveRequest, OvertimeRequest

    if not access.headed:
        return {"no_department": True}
    t, ids = timezone.localdate(), access.department_ids

    def q(company, site):
        path = site.removesuffix("site").removesuffix("__")
        return Q(**{f"{path}__in" if path else "pk__in": ids})

    x = Scope(t.replace(day=1), t, q)
    plan = HeadcountPlan.objects.filter(department__in=access.headed, status="approved", year=tax_year(t))
    approved = dict(plan.order_by().values_list("site").annotate(n=Sum("approved")))
    people, present, away = by_place(x, "site", t)
    managers, there, _ = by_place(x, "manager", t)
    names = {e.pk: e for e in Employee.objects.filter(pk__in=[k for k in managers if k]).select_related("designation")}
    asked = Requisition.objects.filter(department__in=access.headed).exclude(status__in=["draft", "withdrawn", "cancelled", "rejected"]).select_related("site").order_by("-id")
    ms = [add_months(t.replace(day=1), -i) for i in reversed(range(6))]
    goals = Goal.objects.filter(employee__in=ids, cycle__status="active", status__in=["agreed", "completed"])
    total, wanted = sum(people.values()), sum(approved.values())
    return {"date": t, "departments": list(Department.objects.filter(pk__in=access.headed).values_list("name", flat=True)),
            "numbers": {"people": total, "approved": wanted, "vacancies": max(wanted - total, 0), "present": sum(present.values()), "away": sum(away.values()), "on_notice": Employee.objects.filter(pk__in=ids, status="on_notice").count()},
            "sites": sorted(({"name": s.name, "people": people.get(s.pk, 0), "approved": approved.get(s.pk, 0), "present": present.get(s.pk, 0), "away": away.get(s.pk, 0)} for s in Site.objects.filter(pk__in={*people, *approved})), key=lambda r: -r["people"]),
            "teams": sorted(({"id": k, "name": names[k].name, "designation": str(names[k].designation or ""), "people": n, "present": there.get(k, 0)} for k, n in managers.items() if k in names), key=lambda r: -r["people"])[:12],
            "headcount": {"title": "People, last six months", "kind": "column", "labels": [f"{m:%b}" for m in ms], "series": [{"name": "People", "values": [x.people(min(add_months(m, 1) - DAY, t)).count() for m in ms]}], "unit": ""},
            "work": [{"label": a, "count": n, "link": link} for a, n, link in (
                ("Probation reviews overdue", Employee.objects.filter(pk__in=ids, status__in=["active", "on_notice"], probation_end__lt=t, confirmed_on__isnull=True).count(), "/r/probation-reviews"),
                ("Contracts ending in 30 days", Contract.objects.filter(employee__in=ids, status="approved", completed_on__isnull=True, renewals__isnull=True, end__range=(t, t + DAY * 30)).count(), "/r/contracts"),
                ("Leaving in 60 days", ExitCase.objects.filter(employee__in=ids, status="approved", completed_on__isnull=True, last_day__range=(t, t + DAY * 60)).count(), "/r/exits"),
                ("Goals past their date", goals.filter(due__lt=t, status="agreed").count(), "/r/goals"),
                ("On leave in the next seven days", LeaveRequest.objects.filter(employee__in=ids, status="approved", start__lte=t + DAY * 7, end__gt=t).values("employee").distinct().count(), "/team-calendar"))],
            "requisitions": [{"id": r.pk, "title": r.title, "site": str(r.site), "openings": r.openings, "status": r.status, "label": r.get_status_display()} for r in asked[:6]], "overtime": num(OvertimeRequest.objects.filter(employee__in=ids, status="approved", date__gte=t.replace(day=1)).aggregate(h=Sum(Coalesce("approved_hours", "hours")))["h"] or Decimal(0)),
            "progress": num(goals.filter(target__gt=0).aggregate(a=Avg(Least(F("achieved") * 100 / F("target"), Value(Decimal(100)))))["a"]), "approvals": approvals(request.user, 6), "tasks": tasks(request.user, 5)}


def hr_admin(request, access):
    """Papers, set-up and services that are not in order yet."""
    from core.models import FormSubmission, Letter
    from org.models import HolidayCalendar
    from payroll.insurance import INSURANCE
    from payroll.models import BenefitEnrolment
    from people.models import AssetAllocation, EmergencyContact, EmployeeDocument
    from relations.models import Ticket

    _, x = scope_of(request, "dashboard.workforce")
    t, people = timezone.localdate(), x.people()
    staff = people.filter(contractor__isnull=True)
    tickets = Ticket.objects.filter(x.emp(), status__in=["open", "in_progress", "waiting"])
    papers = [
        ("Documents to verify", EmployeeDocument.objects.filter(x.emp(), status="submitted").count(), "/r/employee-documents?status=submitted"),
        ("Documents expiring in 30 days", EmployeeDocument.objects.filter(x.emp(), employee__status__in=kpis.ON_ROLL, expires_on__range=(t, t + DAY * 30)).count(), "/r/employee-documents"),
        ("Letters not signed yet", Letter.objects.filter(x.emp(), status="issued", template__requires_signature=True, restricted=False, employee__status__in=kpis.ON_ROLL, template__key__in=["probation", "appointment", "nda", "agreement"]).count(), "/r/letters?status=issued"),
        ("Forms sent by people this week", FormSubmission.objects.filter(x.emp(), created_at__date__gte=t - DAY * 7).count(), "/r/form-submissions"),
        ("Assets still with people who left", AssetAllocation.objects.filter(x.emp(), returned_on__isnull=True, employee__status="separated").count(), "/r/asset-allocations"),
    ]
    gaps = [
        ("No manager", staff.filter(manager__isnull=True).count(), "/r/employees?manager__isnull=true&status__in=active,on_notice"),
        ("No emergency contact", staff.exclude(pk__in=EmergencyContact.objects.values("employee")).count(), None),
        ("No insurance and no ESI number", sum(1 for n in staff.exclude(pk__in=BenefitEnrolment.objects.filter(scheme__kind__in=INSURANCE).filter(Q(end__isnull=True) | Q(end__gte=t)).values("employee")).only("esi_number") if not n.esi_number), None),
        ("No UAN", sum(1 for n in staff.only("uan") if not n.uan), None),
    ]
    late = t + DAY * 45
    schemes = access.filter(REGISTRY["benefit-schemes"]).filter(active=True, renews_on__isnull=False, renews_on__lte=late).order_by("renews_on")
    empty = HolidayCalendar.objects.filter(active=True).exclude(holidays__date__year=(t + DAY * 60).year)
    return {"date": t, "papers": [{"label": a, "count": n, "link": link} for a, n, link in papers], "gaps": [{"label": a, "count": n, "link": link} for a, n, link in gaps], "people": people.count(),
            "tickets": {"open": tickets.count(), "late": tickets.filter(resolve_by__lt=timezone.now()).count(), "free": tickets.filter(assignee__isnull=True).count(), "items": [{"id": k.pk, "subject": k.subject, "who": str(k.employee), "late": bool(k.resolve_by and k.resolve_by < timezone.now())} for k in tickets.select_related("employee").order_by("resolve_by")[:5]]},
            "renewals": [{"id": s.pk, "name": s.name, "provider": s.provider, "on": s.renews_on, "late": s.renews_on < t} for s in schemes[:5]], "calendars": {"year": (t + DAY * 60).year, "empty": [c.name for c in empty[:4]], "count": empty.count()},
            "approvals": approvals(request.user, 5), "tasks": tasks(request.user, 6)}


def site_supervisor(request, access):
    from org.models import Site
    from workforce.models import Camera, FaceTemplate, KioskDevice, KioskReview, RosterEntry, Shift

    t = timezone.localdate()
    sites = access.filter(REGISTRY["sites"]).filter(pk__in=[s for a in access.assignments if a["key"] == "site_supervisor" for s in a["sites"]])
    site = sites.filter(pk=request.GET.get("site") if request.GET.get("site", "").isdigit() else 0).first() or sites.first()
    if not site:
        return {"no_site": True}
    people = list(access.employees("attendance-days").filter(Q(site=site) | Q(deployments__site=site, deployments__end__isnull=True), status__in=["active", "on_notice"], joined_on__lte=t).select_related("designation", "site").distinct().order_by("code"))
    who = presence(people, t)
    roster = RosterEntry.objects.filter(employee__in=people, date=t, week_off=False)
    phones = KioskDevice.objects.filter(site=site, active=True)
    return {"site": {"id": site.pk, "name": site.name}, "sites": [{"id": s.pk, "name": s.name} for s in Site.objects.filter(pk__in=sites)], "date": t, "workers": len(people), "states": {k: sum(1 for w in who if w["state"] == k) for k in ("in", "missing", "leave", "off", "out")}, "people": who[:300],
            "shifts": [{"name": s.name, "count": s.n} for s in Shift.objects.annotate(n=Count("rosterentry", filter=Q(rosterentry__in=roster))).filter(n__gt=0)], "reviews": KioskReview.objects.filter(site=site, status="open").count(), "phones": [{"id": d.pk, "name": d.name, "last_seen": d.last_seen} for d in phones],
            "cameras": list(Camera.objects.filter(site=site, active=True).values("id", "name", "status")), "registered": FaceTemplate.objects.filter(employee__in=people).count(), "approvals": approvals(request.user, 5), "tasks": tasks(request.user, 5)}


def sysadmin(request, access):
    from core.models import AutomationRun, Connector, ConnectorLog, User, UserSession

    now = timezone.now()
    users = User.objects.filter(is_active=True)
    staff = users.filter(candidate__isnull=True)
    from ai.models import AiFeature

    return {"users": staff.count(), "no_role": staff.filter(user_roles__isnull=True).count(), "admins": staff.filter(user_roles__role__key__in=["sysadmin", "hr_head"]).distinct().count(), "admins_without_mfa": staff.filter(user_roles__role__key__in=["sysadmin", "hr_head", "payroll"], mfa_enabled=False).distinct().count(),
            "sessions": UserSession.objects.filter(ended_at__isnull=True, last_seen__gte=now - DAY / 24).count(), "connectors": [{"id": c.pk, "name": c.name, "status": c.status, "label": c.get_status_display(), "enabled": c.enabled, "checked": c.last_checked, "error": c.last_error} for c in Connector.objects.order_by("name")],
            "failed_sends": ConnectorLog.objects.filter(status__in=["failed", "given_up"], at__gte=now - DAY * 7).count(), "failed_rules": AutomationRun.objects.filter(ok=False, at__gte=now - DAY * 7).count(), "ai": AiFeature.objects.filter(key__isnull=False, enabled=True).count(), "tasks": tasks(request.user, 5)}


def candidate(request, access):
    from talent import joining
    from talent.careers import PUBLIC_STAGE
    from talent.models import ExamSitting

    c = request.user.candidate
    if not c:
        raise Http404
    return {"name": c.name, "applications": [{"id": a.pk, "reference": a.reference, "job": a.job.title, "company": a.job.company.name, "stage": PUBLIC_STAGE.get(a.stage, "Being reviewed"), "applied_on": a.applied_on, "interviews": [{"id": i.pk, "reply": i.reply, "at": i.starts_at, "place": i.place, "mode": i.get_mode_display(), "minutes": i.minutes} for i in a.interviews.filter(status="scheduled", starts_at__gte=timezone.now())]} for a in c.applications.select_related("job__company")],
            "joining": bool(joining.open_offer(c)), "joining_done": bool(c.joining), "papers": joining.papers(c) if joining.open_offer(c) else [],
            "exams": [{"id": x.pk, "job": x.application.job.title, "status": x.status, "open_until": x.open_until} for x in ExamSitting.objects.filter(application__candidate=c, status__in=["invited", "started"], open_until__gt=timezone.now() - datetime.timedelta(days=1)).select_related("application__job")],
            "offers": [{"id": o.pk, "designation": str(o.designation), "company": o.application.job.company.name, "annual_ctc": o.annual_ctc, "breakup": o.breakup, "joining_on": o.joining_on, "expires_on": o.expires_on, "response": o.response, "label": o.get_response_display(), "letter": o.letter_id} for o in access.filter(REGISTRY["offers"]).exclude(response__in=["not_sent", "superseded"]).select_related("application__job__company", "designation")],
            "documents": [{"id": d.pk, "type": str(d.type), "status": d.get_status_display(), "remarks": d.remarks} for d in c.documents.select_related("type")], "tasks": tasks(request.user, 20)}


HOMES = {"employee": employee, "team_lead": team_lead, "manager": manager, "dept_head": dept_head, "hr_admin": hr_admin, "chief": chief, "recruiter": recruiter, "hr_exec": hr_exec, "payroll": payroll, "hr_head": hr_head, "management": management, "site_supervisor": site_supervisor, "sysadmin": sysadmin, "candidate": candidate}


class Home(APIView):
    @docs("home", "The home screen for one of the person's roles", tag="Me")
    def get(self, request, role):
        access = Access.of(request.user)
        if role not in access.roles or role not in HOMES:
            raise Http404
        return Response({"role": role, **HOMES[role](request, access)})
