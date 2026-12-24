"""Keeps the demo alive: people arrive and leave through the day, and days that passed while it was switched off are filled in."""
import datetime
import random

from django.db.models import Max
from django.utils import timezone

from core.dates import DAY, at, days
from core.db import atomic

from .demo import FIXED, HOURS, IST, LOCAL, crew_shift, month_start

MOST_DAYS = 45
AROUND = datetime.timedelta(hours=4)


def plan(e, day, off):
    """When this person comes and goes on this day, or None. The same day always gives the same answer."""
    r = random.Random(f"{e.pk}/{day}")
    office = e.pay_cycle.code == "CORP"
    if r.random() < 0.05:
        return None
    if day.weekday() == 6 or day in off or (office and day.weekday() == 5):
        if office or r.random() > 0.4:  # sites keep a smaller crew on rest days
            return None
    a, b = HOURS[crew_shift(e.pk, month_start(day)) if e.department and e.department.code == "PROD" else "G"]
    late = r.randrange(12, 45) if r.random() < 0.06 else -r.randrange(0, 15)
    start = at(day, datetime.time(a), IST) + datetime.timedelta(minutes=late, seconds=r.randrange(60))
    end = at(day + DAY if b < a else day, datetime.time(b), IST) + datetime.timedelta(minutes=r.randrange(0, 20), seconds=r.randrange(60))
    return start, end, "web" if office else "kiosk"


def keep_alive(now=None):
    """Adds the punches that are due by now. Safe to run as often as you like. Returns how many were added."""
    from people.models import Employee
    from workforce import engine
    from workforce.models import LeaveRequest, Punch

    now = now or timezone.now()
    today = now.astimezone(timezone.get_fixed_timezone(330)).date()
    last = Punch.objects.filter(at__lte=now).aggregate(x=Max("at"))["x"]
    if not last:
        return 0
    first = max(min(last.astimezone(timezone.get_fixed_timezone(330)).date(), today - DAY), today - DAY * MOST_DAYS)
    people = list(Employee.objects.filter(status__in=["active", "on_notice"], pay_cycle__isnull=False, site__isnull=False).select_related("site__state", "department", "pay_cycle", "user"))
    have = {}
    for who, when, way in Punch.objects.filter(at__gte=at(first, datetime.time(0), IST) - AROUND, ignored=False).values_list("employee", "at", "direction"):
        have.setdefault(who, []).append((when, way))
    away = {(q.employee_id, d) for q in LeaveRequest.objects.filter(status="approved", end__gte=first, start__lte=today) for d in days(q.start, q.end)}
    off = {code: {datetime.date(y, m, d) for y in (first.year, today.year) for m, d, _ in FIXED + more} for code, more in LOCAL.items()}
    new = []
    for e in people:
        shown = getattr(e, "user", None) and e.user.username.startswith("demo.")
        for day in days(max(first, e.joined_on), min(today, e.left_on or today)):
            if (e.pk, day) in away or (shown and day == today):  # whoever gives the demo punches for the demo accounts
                continue
            p = plan(e, day, off.get(e.site.state.code, set()))
            if not p:
                continue
            start, end, source = p
            near = [way for when, way in have.get(e.pk, []) if start - AROUND <= when <= end + AROUND]
            if start <= now and not near:
                new.append(Punch(employee=e, at=start, direction="in", source=source, site=e.site, client_id=f"demo-{e.pk}-{day}-in"))
                near = ["in"]
            if end <= now and near == ["in"]:
                new.append(Punch(employee=e, at=end, direction="out", source=source, site=e.site, client_id=f"demo-{e.pk}-{day}-out"))
    with atomic():
        Punch.objects.bulk_create(new, batch_size=2000, ignore_conflicts=True)
        if new:
            engine.calculate(sorted({p.employee_id for p in new}), first, today)
    return len(new)
