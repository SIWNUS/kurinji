"""The register on the manager's and supervisor's home: six earlier days, in order, with the right mark."""
import datetime

import pytest
from django.utils import timezone

from workforce.models import AttendanceDay

pytestmark = pytest.mark.django_db


def test_the_register_shows_the_six_days_before_today(w, web):
    boss = w.employee()
    e = w.employee(manager=boss)
    t = timezone.localdate()
    for back, status, exception in ((6, "present", ""), (5, "absent", ""), (4, "week_off", ""), (3, "half_day", "missing_out"), (1, "leave", ""), (7, "holiday", "")):
        AttendanceDay.objects.update_or_create(employee=e, date=t - datetime.timedelta(days=back), defaults={"status": status, "exception": exception})
    d = web(w.user(boss, "manager")).read("home/manager/")
    row = next(x for x in d["team"] if x["id"] == e.pk)
    assert row["week"] == ["present", "absent", "week_off", "punch", "", "leave"]
