import os

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
app = Celery("kurinji")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
app.conf.beat_schedule = {
    "daily": {"task": "core.tasks.daily", "schedule": crontab(hour=0, minute=20)},
    "hourly": {"task": "core.tasks.hourly", "schedule": crontab(minute=5)},
    "links": {"task": "core.tasks.check_links", "schedule": 600.0},
    "exams": {"task": "core.tasks.close_exams", "schedule": 120.0},
    "retries": {"task": "core.tasks.retry_connectors", "schedule": 300.0},
}
if os.environ.get("DEMO_MODE") == "1":
    app.conf.beat_schedule["demo"] = {"task": "core.tasks.keep_demo_alive", "schedule": 600.0}
