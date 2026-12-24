"""Demo mode: signing in with one press, the story, and data that stays up to date."""
import datetime

import pytest
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from core.models import User
from seed import story
from workforce.models import AttendanceDay, Punch

IST = timezone.get_fixed_timezone(330)


def test_outside_demo_mode_there_is_no_way_in(w, client):
    cache.clear()
    User.objects.filter(pk=w.user(None, "hr_head", everywhere=True).pk).update(username="demo.hr_head")
    assert client.get("/api/auth/state/").json()["demo"] is False
    assert client.get("/api/auth/demo/").status_code == 404
    assert client.post("/api/auth/demo/", {"who": "hr_head"}, content_type="application/json").status_code == 404
    assert client.get("/api/me/").status_code in (401, 403)


def test_one_press_signs_in_only_as_a_demo_person(w, client, settings):
    cache.clear()
    settings.DEMO_MODE = True
    boss, real = w.user(None, "hr_head", everywhere=True), w.user(None, "sysadmin", everywhere=True)
    User.objects.filter(pk=boss.pk).update(username="demo.hr_head")
    User.objects.filter(pk=real.pk).update(username="asha")
    post = lambda who: client.post("/api/auth/demo/", {"who": who}, content_type="application/json").status_code  # noqa: E731
    assert [post(x) for x in ("asha", "../asha", "", "manager")] == [400] * 4
    assert post("hr_head") == 200 and client.get("/api/me/").json()["id"] == boss.pk
    d = client.get("/api/auth/demo/").json()
    assert d["me"] == "hr_head" and [p["who"] for p in d["people"]] == ["hr_head"] and {s["who"] for s in d["steps"]} == {"hr_head"}


@pytest.mark.django_db(databases=["default", "practice"])
def test_every_step_of_the_story_opens_for_its_person(as_role, settings):
    """Reads what each screen reads, as the person who shows it, in the invented company."""
    from core.db import use_db
    from payroll.models import PayrollRun, Payslip

    with use_db("practice"):
        e = User.objects.get(username="practice.employee").employee_id
        slip, run = Payslip.objects.filter(employee=e, run__published_at__isnull=False).order_by("-end").first(), PayrollRun.objects.filter(status="verified").first()
    assert slip and run
    data = {"/": "home/{role}/", "/leave": "r/leave-requests/", "/approvals": "approvals/", "/pipeline": "pipeline/", "/permissions": "permissions/", "/people/{person}": f"person/{e}/", "/payroll/{run}": f"payroll/{run.pk}/", "/payslip/{slip}": f"payslips/{slip.pk}/"}
    for who, title, *_, url, _ in story.STEPS:
        role = story.PEOPLE[who][0]
        r = as_role(role).get("/api/" + data[url].format(role=role))
        assert r.status_code == 200, (title, r.content[:200])


@pytest.fixture
def crew(w):
    return [w.employee(joined=datetime.date(2024, 1, 1)) for _ in range(12)]


def test_the_day_fills_up_and_missed_days_are_added(crew, monkeypatch):
    from seed.live import keep_alive

    day = timezone.now().astimezone(IST).date() - datetime.timedelta(days=1)
    while day.weekday() != 2:
        day -= datetime.timedelta(days=1)
    clock = lambda d, h: datetime.datetime.combine(d, datetime.time(h), IST)  # noqa: E731
    assert keep_alive(clock(day, 12)) == 0  # not a demo that was ever filled
    old = day - datetime.timedelta(days=6)
    Punch.objects.create(employee=crew[0], at=clock(old, 9), direction="in", source="web")
    n = keep_alive(clock(day, 12))
    today = Punch.objects.filter(at__gte=clock(day, 0))
    assert n > 40 and today.count() >= 8 and set(today.values_list("direction", flat=True)) == {"in"}
    assert Punch.objects.filter(employee=crew[0], at__gte=clock(old, 12), at__lt=clock(old, 23), direction="out").count() == 1  # that day is finished
    assert keep_alive(clock(day, 12)) == 0  # nothing twice
    later = keep_alive(clock(day, 23))
    assert later == today.filter(direction="in").count() == today.filter(direction="out").count()
    assert AttendanceDay.objects.filter(date=day, status="present").count() == later
    assert not Punch.objects.filter(at__gt=clock(day, 23)).exists()


def test_whoever_gives_the_demo_makes_the_punches_of_the_demo_people(crew, w):
    from seed.live import keep_alive

    now = timezone.now().astimezone(IST)
    u = w.user(crew[0], "employee")
    User.objects.filter(pk=u.pk).update(username="demo.employee")
    Punch.objects.create(employee=crew[1], at=now - datetime.timedelta(days=5), direction="in", source="web")
    keep_alive(now)
    mine = Punch.objects.filter(employee=crew[0])
    assert mine.exists() and not mine.filter(at__gte=now.replace(hour=0, minute=0)).exists()


def test_the_task_does_nothing_outside_demo_mode(crew):
    from core.tasks import keep_demo_alive

    Punch.objects.create(employee=crew[1], at=timezone.now() - datetime.timedelta(days=5), direction="in", source="web")
    assert keep_demo_alive() == 0 and Punch.objects.count() == 1


def test_changing_demo_person_ends_the_earlier_session(w, settings):
    cache.clear()
    settings.DEMO_MODE = True
    for role in ("employee", "manager"):
        User.objects.filter(pk=w.user(w.employee(), role).pk).update(username=f"demo.{role}")
    c = Client()
    c.post("/api/auth/demo/", {"who": "employee"}, content_type="application/json")
    first = c.cookies["sessionid"].value
    c.post("/api/auth/demo/", {"who": "manager"}, content_type="application/json")
    assert c.get("/api/me/").json()["username"] == "demo.manager"
    old = Client()
    old.cookies["sessionid"] = first
    assert old.get("/api/me/").status_code in (401, 403)


def test_half_a_payroll_is_not_compared_with_the_whole_budget(w):
    from analytics import kpis
    from payroll.models import PayrollRun

    D = datetime.date
    for month, status in ((9, "paid"), (10, "paid"), (11, "verified")):
        PayrollRun.objects.create(pay_cycle=w.cycle, company=w.company, start=D(2026, month, 1), end=D(2026, month, 28), pay_date=D(2026, month, 28), status=status)
    assert kpis.paid_month(D(2026, 12, 24)).start == D(2026, 10, 1)
    other = lambda company, site: kpis.Q(**{company: w.other.pk})  # noqa: E731
    assert kpis.paid_month(D(2026, 12, 24), other).start == D(2026, 11, 1)  # no payroll at all: simply last month
    PayrollRun.objects.filter(status="verified").update(status="locked")
    assert kpis.paid_month(D(2026, 12, 24)).start == D(2026, 11, 1)
