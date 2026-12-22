"""Triggers, conditions, recipients and actions that HR can edit without code."""
import datetime
import logging
from dataclasses import dataclass
from typing import Any

from django.utils import timezone

from .access import users_with_role
from .conditions import fill, match, subject_of
from .db import atomic
from .models import AutomationRule, AutomationRun, User
from .notify import notify

log = logging.getLogger(__name__)


@dataclass
class Trigger:
    key: str
    label: str
    find: Any = None  # for date triggers: find(first, last) -> [(object, date)]
    window: int = 45
    url: str = ""


TRIGGERS: dict[str, Trigger] = {}
ACTIONS: dict[str, tuple] = {}


def event(key, label, url=""):
    TRIGGERS[key] = Trigger(key, label, url=url)


def dates(key, label, window=45, url=""):
    def wrap(fn):
        TRIGGERS[key] = Trigger(key, label, fn, window, url)
        return fn
    return wrap


def action(key, label):
    def wrap(fn):
        ACTIONS[key] = (label, fn)
        return fn
    return wrap


RECIPIENTS = {"employee": "The employee", "manager": "Their manager", "department_head": "Their department head", "owner": "The owner of the record",
              "assignee": "The person it is assigned to", "requester": "The person who created it", "approvers": "Everyone it is waiting for"}


def recipients(tokens, obj):
    subject = subject_of(obj)
    out = []
    for t in tokens or []:
        if t.startswith("role:"):
            company = getattr(obj, "company_id", None) or getattr(subject, "company_id", None)
            site = getattr(obj, "site_id", None) or getattr(subject, "site_id", None)
            out += list(users_with_role(t[5:], company, site))
        elif t in ("employee", "manager", "department_head"):
            emp = {"employee": subject, "manager": getattr(subject, "manager", None),
                   "department_head": getattr(getattr(subject, "department", None), "head", None)}[t]
            if emp:
                out += list(User.objects.filter(employee=emp, is_active=True))
        elif t in ("owner", "assignee"):
            u = getattr(obj, t, None) or getattr(obj, "recruiter", None)
            if isinstance(u, User):
                out.append(u)
        elif t == "requester" and getattr(obj, "created_by", None):
            out.append(obj.created_by)
        elif t == "approvers":
            from .models import WorkflowTask

            out += list(User.objects.filter(tasks__in=WorkflowTask.objects.filter(status="open", instance__object_id=obj.pk, instance__title=str(obj)[:250])))
    return list({u.pk: u for u in out}.values())


def run_rule(rule, obj, dedupe, url="", extra=None):
    if not match(obj, rule.conditions, extra):
        return None
    if AutomationRun.objects.filter(rule=rule, dedupe=dedupe).exists():
        return None
    ok, detail = True, ""
    try:
        with atomic():
            detail = str(ACTIONS[rule.action][1](obj, rule, url=url, extra=extra or {}) or "")
    except Exception as e:
        log.exception("Automation rule %s failed", rule.key)
        ok, detail = False, f"{type(e).__name__}: {e}"[:500]
    return AutomationRun.objects.create(rule=rule, model=obj._meta.label, object_id=str(obj.pk), label=str(obj)[:200], dedupe=dedupe, ok=ok, detail=detail)


def emit(key, obj, **extra):
    """Something happened. Run the rules that listen for it."""
    t = TRIGGERS.get(key)
    if not t:
        return
    stamp = timezone.now().isoformat()
    for rule in AutomationRule.objects.filter(trigger=key, active=True):
        run_rule(rule, obj, f"{obj._meta.label}:{obj.pk}:{stamp}", t.url.format(id=obj.pk), extra)


def scan(today=None):
    """Runs daily. Catches up on missed days, and repeats reminders until the record no longer matches."""
    today = today or timezone.localdate()
    n = 0
    for rule in AutomationRule.objects.filter(active=True):
        t = TRIGGERS.get(rule.trigger)
        if not t or not t.find:
            continue
        last = today + datetime.timedelta(days=rule.offset_days)
        for obj, date in t.find(last - datetime.timedelta(days=t.window), last):
            due_for = (last - date).days
            turn = due_for // rule.repeat_days if rule.repeat_days else 0
            if run_rule(rule, obj, f"{obj._meta.label}:{obj.pk}:{date}:{turn}", t.url.format(id=obj.pk), {"date": date}):
                n += 1
            if rule.escalate_after_days and due_for >= rule.escalate_after_days:
                # The first reminder may have been a later turn, for example when the rule was switched on late.
                first = AutomationRun.objects.filter(rule=rule, dedupe__startswith=f"{obj._meta.label}:{obj.pk}:{date}:").order_by("id").first()
                if first and not first.escalated_at:
                    AutomationRun.objects.filter(pk=first.pk).update(escalated_at=timezone.now())
                    notify(recipients(rule.escalate_to, obj), f"Overdue: {fill(rule.subject, obj, {'date': date})}", fill(rule.message, obj, {"date": date}), t.url.format(id=obj.pk), "alert")
    return n


@action("notify", "Send a message")
def _notify(obj, rule, url, extra):
    people = recipients(rule.recipients, obj)
    notify(people, fill(rule.subject, obj, extra), fill(rule.message, obj, extra), url, "alert")
    return f"Sent to {len(people)}"
