from django.utils import timezone

from core.dates import DAY


def run(today=None):
    """Works out yesterday and the day before, so that night shifts and late punches are included."""
    from people.models import Employee

    from . import engine

    today = today or timezone.localdate()
    ids = Employee.objects.filter(joined_on__lte=today).exclude(left_on__lt=today - DAY * 2).exclude(status="pre_joining").values_list("pk", flat=True)
    return engine.calculate(ids, today - DAY * 2, today - DAY)
