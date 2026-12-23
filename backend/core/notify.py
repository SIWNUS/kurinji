import json
import logging
from contextvars import ContextVar

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail

from .db import in_practice, on_commit
from .models import Notification, PushSubscription, User

log = logging.getLogger(__name__)
inside_only: ContextVar[bool] = ContextVar("inside_only", default=False)  # set while invented data is created


def notify(users, title, body="", url="", category="general", email=True):
    """In-app always; email and web push when the person has them. Practice mode stays in-app."""
    out = []
    for u in {u.pk: u for u in users if u and u.is_active}.values():
        out.append(Notification(user=u, title=title[:200], body=body, url=url[:300], category=category))
    Notification.objects.bulk_create(out)
    if not in_practice() and not inside_only.get():
        ids = [n.pk for n in out]
        if ids:
            on_commit(lambda: deliver.delay(ids, email))
    return out


@shared_task
def deliver(ids, email=True):
    for n in Notification.objects.filter(pk__in=ids).select_related("user"):
        prefs = n.user.preferences.get("notify", {})
        result = {}
        if email and n.user.email and prefs.get("email", True):
            try:
                link = f"\n\nOpen: {settings.SITE_URL}{n.url}" if n.url else ""
                send_mail(n.title, f"{n.body}{link}", settings.DEFAULT_FROM_EMAIL, [n.user.email])
                result["email"] = "sent"
            except Exception as e:
                log.warning("Email for notification %s failed: %s", n.pk, type(e).__name__)
                result["email"] = "failed"
        if prefs.get("push", True):
            result.update(push(n))
        if result:
            Notification.objects.filter(pk=n.pk).update(channels=result)


def push(n):
    if not settings.VAPID_PRIVATE_KEY:
        return {}
    from pywebpush import WebPushException, webpush

    sent = 0
    for s in PushSubscription.objects.filter(user=n.user):
        try:
            webpush({"endpoint": s.endpoint, "keys": s.keys}, json.dumps({"title": n.title, "url": n.url}),
                    vapid_private_key=settings.VAPID_PRIVATE_KEY, vapid_claims={"sub": f"mailto:{settings.DEFAULT_FROM_EMAIL}"}, timeout=10)
            sent += 1
        except WebPushException as e:
            if e.response is not None and e.response.status_code in (404, 410):
                s.delete()
    return {"push": sent} if sent else {}


def users_of(employees):
    return list(User.objects.filter(employee__in=[e for e in employees if e], is_active=True))
