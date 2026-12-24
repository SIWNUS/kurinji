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
    from talent import joining
    from talent.flows import expire_offers
    from workforce import daily as attendance
    from workforce import leave

    from . import automation, forms, privacy, reports

    today = datetime.date.fromisoformat(day) if day else timezone.localdate(timezone=timezone.get_fixed_timezone(330))
    return steps([
        ("future-dated changes", lambda: people.refresh_all(today)), ("attendance", lambda: attendance.run(today)), ("leave credits", lambda: leave.accrue(today)), ("leave expiry", lambda: leave.expire(today)),
        ("offers", lambda: expire_offers(today)), ("confirmations", lambda: people.confirm_due(today)), ("unsigned letters", lambda: people.remind_unsigned(today)), ("forms owed", lambda: forms.remind(today)), ("new staff", lambda: joining.run(today)), ("automation", lambda: automation.scan(today)), ("reports", lambda: reports.send_due(today)), ("KPIs", lambda: kpis.snapshot(today)), ("retention", lambda: privacy.run_all(today))])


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
def screen(application_id):
    from talent import screening
    from talent.models import Application

    app = Application.objects.select_related("candidate", "job").filter(pk=application_id).first()
    if app:
        with acting(source="schedule"):
            screening.run(app)


@shared_task
def check_links():
    from talent.screening import run_due

    with acting(source="schedule"):
        return run_due()


@shared_task
def close_exams():
    from talent.exams import sweep

    with acting(source="schedule"):
        return sweep()


@shared_task
def deliver_later(connector_id, operation, payload):
    from .connectors import deliver
    from .models import Connector

    c = Connector.objects.filter(pk=connector_id, enabled=True).first()
    if c:
        deliver(c, operation, payload)


@shared_task
def reset_practice():
    """Empties and refills the practice database. The alias is fixed, so this can never touch live records."""
    from django.core.management import call_command

    call_command("flush", database="practice", interactive=False, verbosity=0)
    call_command("seed_demo", practice=True, size=90, verbosity=0)


@shared_task
def keep_demo_alive():
    from django.conf import settings

    from seed.live import keep_alive

    return keep_alive() if settings.DEMO_MODE else 0


@shared_task
def load_demo(password):
    """Runs as a program of its own, because it uses several processes and a worker may not start any."""
    import os
    import subprocess
    import sys

    from django.conf import settings
    from django.core.cache import cache

    try:
        subprocess.run([sys.executable, "manage.py", "seed_demo", "-v0"], cwd=settings.BASE_DIR, env={**os.environ, "DEMO_PASSWORD": password}, check=True)  # noqa: S603
    finally:
        cache.delete("demo-loading")


@shared_task
def run_import(job_id, user_id, commit, practice=False):
    from . import imports
    from .db import use_db
    from .errors import Problem
    from .models import ImportJob, User

    with use_db("practice" if practice else "default"):
        job, user = ImportJob.objects.get(pk=job_id), User.objects.get(pk=user_id)
        with acting(user, "import"):
            def progress(n):
                from django.core.cache import cache

                cache.set(f"import:{job_id}", n, 3600)
            try:
                result, errors = imports.process(job, user, commit, progress)
                stopped = commit and errors and not job.options.get("skip_errors")
                job.result, job.errors = {**result, "running": False, "stopped": bool(stopped)}, errors[:2000]
                job.status = "committed" if commit and not stopped else "checked"
                if job.status == "committed":
                    from .audit import note

                    note("import", f"{job.kind}: {job.filename}", {k: [None, v] for k, v in result.items()}, "core.ImportJob", job.pk)
                    job.rows = []  # personal data is not kept once it has been imported
            except Problem as e:
                job.result, job.errors, job.status = {"running": False}, [{"row": 0, "column": "", "error": e.message, "value": ""}], "failed"
            except Exception:
                log.exception("Import %s failed", job_id)
                job.result, job.errors, job.status = {"running": False}, [{"row": 0, "column": "", "error": "The import stopped unexpectedly. Nothing was saved. Try again, or import fewer rows.", "value": ""}], "failed"
            job.save()
