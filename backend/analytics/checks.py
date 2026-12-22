"""Data checks: plain statistics that point at records to look at. They never change anything."""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from core.access import Access
from core.dates import DAY, add_months
from core.errors import Problem
from core.resources import REGISTRY
from core.views_auth import docs

POLICY_TOPICS = {"Leave": "leave", "Attendance and working hours": "attendance", "Code of conduct": "conduct", "Prevention of sexual harassment": "harassment", "Health and safety": "safety", "Data protection": "data", "Travel and expenses": "travel", "Grievance": "grievance", "Exit": "exit"}


def payroll_checks(access):
    """Compares each person's latest pay with their own earlier months."""
    slips = access.filter(REGISTRY["payslips"], "view").filter(end__gte=add_months(timezone.localdate().replace(day=1), -7))
    by = defaultdict(list)
    for s in slips.order_by("employee", "end").values("id", "employee", "employee__code", "employee__first_name", "employee__last_name", "end", "gross", "net", "lop_days", "overtime_hours", "period_days"):
        by[s["employee"]].append(s)
    out = []
    accounts = access.sees("bank")
    for rows in by.values():
        last, before = rows[-1], rows[:-1]
        full = [r["gross"] for r in before if not r["lop_days"] and not r["overtime_hours"]]
        def add(why, detail, last=last):
            out.append({"kind": "Payroll", "who": f"{last['employee__first_name']} {last['employee__last_name']} ({last['employee__code']})", "why": why, "detail": detail, "link": f"/payslip/{last['id']}", "score": abs(last["net"])})
        if len(full) >= 2 and not last["lop_days"]:
            usual = sorted(full)[len(full) // 2]
            if usual and abs(last["gross"] - usual) > usual * Decimal("0.4"):
                add("Gross pay is far from the usual amount", f"₹{last['gross']:,.0f} now, usually ₹{usual:,.0f}")
        if last["net"] < 0:
            add("Net pay is negative", f"₹{last['net']:,.0f}")
        elif last["net"] == 0 and last["gross"] > 0:
            add("Net pay is zero", "Everything earned was deducted")
        if last["overtime_hours"] > 60:
            add("Very high overtime", f"{last['overtime_hours']:.0f} hours in one period")
        if last["lop_days"] == last["period_days"] and len(rows) >= 2 and rows[-2]["lop_days"] == rows[-2]["period_days"]:
            add("No paid days for two periods", "Check whether this person has left")
    if accounts:
        from people.models import BankAccount

        seen = defaultdict(set)
        for b in BankAccount.objects.filter(employee__in=access.employees("bank-accounts").filter(status__in=["active", "on_notice"])).select_related("employee"):
            seen[(b.ifsc, b.account_number)].add(f"{b.employee.name} ({b.employee.code})")
        for who in seen.values():
            if len(who) > 1:
                out.append({"kind": "Payroll", "who": ", ".join(sorted(who)), "why": "The same bank account is used by more than one person", "detail": f"{len(who)} people", "link": None, "score": 10**9})
    return out


def attendance_checks(access):
    from workforce.models import Punch

    t = timezone.localdate()
    people = access.employees("attendance-days").filter(status__in=["active", "on_notice"])
    days = access.filter(REGISTRY["attendance-days"]).filter(date__range=(t - DAY * 30, t - DAY))
    names = {e.pk: f"{e.name} ({e.code})" for e in people.select_related(None).only("id", "code", "first_name", "last_name")}
    out = []

    def add(pk, why, detail, score):
        if pk in names:
            out.append({"kind": "Attendance", "who": names[pk], "why": why, "detail": detail, "link": f"/r/attendance-days?employee={pk}", "score": score})
    for pk, n in days.order_by().exclude(exception="").values_list("employee").annotate(n=Count("id")).filter(n__gte=6):
        add(pk, "Often has a missing punch", f"{n} days in 30", n)
    for pk, n in days.order_by().filter(worked_minutes__gt=16 * 60).values_list("employee").annotate(n=Count("id")):
        add(pk, "Worked more than 16 hours in a day", f"{n} days in 30", 20 + n)
    for pk, n in days.order_by().filter(status="absent").values_list("employee").annotate(n=Count("id")).filter(n__gte=10):
        add(pk, "Absent for many days without leave", f"{n} days in 30", 30 + n)
    exact = defaultdict(lambda: defaultdict(int))
    for pk, at in Punch.objects.filter(employee__in=list(names), at__date__gte=t - DAY * 30, ignored=False).values_list("employee", "at"):
        exact[pk][at.strftime("%H:%M:%S")] += 1
    for pk, seen in exact.items():
        n = max(seen.values())
        if n >= 10:
            add(pk, "Punches at exactly the same second", f"{n} times in 30 days", 40 + n)
    return out


def policy_checks(access):
    from policies.models import Policy

    live = list(Policy.objects.filter(published=True, superseded=False))
    text = [f"{p.title} {p.category}".lower() for p in live]
    out = [{"kind": "Policies", "who": name, "why": "No published policy covers this", "detail": "", "link": "/r/policies", "score": 5} for name, word in POLICY_TOPICS.items() if not any(word in x for x in text)]
    out += [{"kind": "Policies", "who": p.title, "why": "The review date has passed", "detail": f"Due on {p.review_on:%d %b %Y}", "link": f"/policies/{p.pk}", "score": 4} for p in live if p.review_on and p.review_on < timezone.localdate()]
    return out


def forecast(x, months=6):
    """Headcount ahead: today's people, plus the usual joining rate, less the usual leaving rate and known exits. No AI."""
    from people.models import Employee

    from .kpis import Scope as S
    from .kpis import leavers

    t = timezone.localdate()
    first = t.replace(day=1)
    past = S(add_months(first, -12), first - DAY, x.q)
    joined = Employee.objects.filter(x.at(), joined_on__range=(past.start, past.end)).exclude(status="pre_joining").count() / 12
    left = leavers(past).count() / 12
    now = x.people().count()
    known = list(Employee.objects.filter(x.at(), status="on_notice", left_on__isnull=False).values_list("left_on", flat=True))
    coming = list(Employee.objects.filter(x.at(), status="pre_joining").values_list("joined_on", flat=True))
    retire = list(Employee.objects.filter(x.at(), status__in=["active", "on_notice"], birth_date__isnull=False).values_list("birth_date", flat=True))
    out, level = [], float(now)
    for i in range(1, months + 1):
        a, b = add_months(first, i), add_months(first, i + 1) - DAY
        a = t if i == 1 else a
        exits = max(left, sum(a <= d <= b for d in known)) + sum(a <= add_months(d, 60 * 12) <= b for d in retire)
        level += max(joined, sum(a <= d <= b for d in coming)) - exits
        out.append({"month": b.replace(day=1), "people": round(level)})
    return {"now": now, "joining_per_month": round(joined, 1), "leaving_per_month": round(left, 1), "months": out, "method": "Average joiners and leavers of the last 12 months, known joiners and exits, and retirement at 60. It cannot foresee new projects."}


class Checks(APIView):
    @docs("data_checks", "Records worth looking at", tag="Analytics")
    def get(self, request):
        a = Access.of(request.user)
        out = []
        if a.beyond_own("payslips", "view") and a.sees("salary"):
            out += payroll_checks(a)
        if a.beyond_own("attendance-days", "view"):
            out += attendance_checks(a)
        if a.can("policies", "update"):
            out += policy_checks(a)
        if not (a.beyond_own("payslips", "view") or a.beyond_own("attendance-days", "view")):
            raise Problem("You do not have permission to see data checks.", code=403)
        return Response({"count": len(out), "results": sorted(out, key=lambda r: -r["score"])[:300]})


class Forecast(APIView):
    @docs("headcount_forecast", "Expected headcount for the next months", tag="Analytics")
    def get(self, request):
        from .dashboards import scope_of

        _, x = scope_of(request, "dashboard.manpower")
        return Response(forecast(x))

