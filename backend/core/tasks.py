"""Work that runs in the background or on a schedule. Each step is separate, so one failure does not stop the rest."""
import logging

from celery import shared_task
from django.utils import timezone

from .context import acting

log = logging.getLogger(__name__)


def steps(names):
    done = {}
    for label, fn in names:
        try:
            with acting(source="schedule"):
                done[label] = fn()
        except Exception:
            log.exception("Scheduled step failed: %s", label)
            done[label] = "failed"
    return done


@shared_task
def daily(day=None):
    import datetime

    from analytics import kpis
    from people import services as people
    from talent.flows import expire_offers
    from workforce import daily as attendance
    from workforce import leave

    from . import automation, privacy, reports

    today = datetime.date.fromisoformat(day) if day else timezone.localdate(timezone=timezone.get_fixed_timezone(330))
    return steps([
        ("future-dated changes", lambda: people.refresh_all(today)), ("attendance", lambda: attendance.run(today)), ("leave credits", lambda: leave.accrue(today)), ("leave expiry", lambda: leave.expire(today)),
        ("offers", lambda: expire_offers(today)), ("automation", lambda: automation.scan(today)), ("reports", lambda: reports.send_due(today)), ("KPIs", lambda: kpis.snapshot(today)), ("retention", lambda: privacy.run_all(today))])


@shared_task
def hourly():
    from relations.resources import escalate_tickets

    from . import workflow

    return steps([("approvals", workflow.escalate_overdue), ("tickets", escalate_tickets)])


@shared_task
def retry_connectors():
    from .connectors import retry_due

    return retry_due()


@shared_task
def deliver_later(connector_id, operation, payload):
    from .connectors import deliver
    from .models import Connector

    c = Connector.objects.filter(pk=connector_id, enabled=True).first()
    if c:
        deliver(c, operation, payload)
