import calendar
import datetime
from zoneinfo import ZoneInfo

DAY = datetime.timedelta(days=1)


def add_months(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return datetime.date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def days(start, end):
    while start <= end:
        yield start
        start += DAY


def tax_year(d):
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{(y + 1) % 100:02d}"


def tax_year_bounds(year):
    y = int(year[:4])
    return datetime.date(y, 4, 1), datetime.date(y + 1, 3, 31)


def period_for(cycle, day):
    """The pay period of a cycle that contains a day. A 26-25 cycle crosses two calendar months."""
    if cycle.start_day == 1:
        return day.replace(day=1), day.replace(day=calendar.monthrange(day.year, day.month)[1])
    start = day.replace(day=cycle.start_day) if day.day >= cycle.start_day else add_months(day.replace(day=cycle.start_day), -1)
    return start, add_months(start, 1) - DAY


def local(dt, tz):
    return dt.astimezone(ZoneInfo(tz))


def at(day, time, tz):
    return datetime.datetime.combine(day, time, ZoneInfo(tz))


def months_between(a, b):
    return (b.year - a.year) * 12 + b.month - a.month - (1 if b.day < a.day else 0)
