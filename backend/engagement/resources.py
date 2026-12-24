from collections import Counter

from django.db.models import Q
from django.utils import timezone

from core.automation import action
from core.errors import Problem
from core.models import Notification
from core.resources import Action, F, Resource, register, simple
from people.models import Employee

from . import models as m

HR = {"hr_exec": "scope:vcudx", "hr_head": "all:vcudx"}
ALL = {"employee": "own:v", **HR}


def audience_q(emp):
    """Records addressed to one person: each list is either empty or contains their company, site or department."""
    q = Q()
    for field, value in (("companies", emp.company_id), ("sites", emp.site_id), ("departments", emp.department_id)):
        q &= Q(**{f"{field}__isnull": True}) | Q(**{field: value})
    return q


def audience(obj):
    qs = Employee.objects.filter(status__in=["active", "on_notice"])
    for field, name in (("companies", "company"), ("sites", "site"), ("departments", "department")):
        ids = list(getattr(obj, field).values_list("pk", flat=True))
        if ids:
            qs = qs.filter(**{f"{name}__in": ids})
    return qs


class ForAudience(Resource):
    """Staff see what is addressed to them and published. HR sees everything in its own companies."""

    published_q = Q()
    grants = ALL

    def restrict(self, qs, access, action):
        if access.beyond_own(self, action):
            if access.can(self, "create") and not access.has_role("hr_head"):
                companies = [c for a in access.assignments if a["key"] in ("hr_exec", "hr_admin") for c in a["companies"]]
                every = any(a["all"] for a in access.assignments if a["key"] in ("hr_exec", "hr_admin"))
                return qs if every else qs.filter(Q(companies__isnull=True) | Q(companies__in=companies)).distinct()
            return qs
        emp = access.user.employee
        return qs.filter(audience_q(emp) & self.published_q).distinct() if emp else qs.none()

    def own_q(self, access):
        return Q(pk__isnull=False) if access.employee_id else Q(pk__in=[])


def tell(obj, title, body, url, category="announcement"):
    from core.db import on_commit
    from core.models import User
    from core.notify import deliver

    users = User.objects.filter(employee__in=audience(obj), is_active=True)
    rows = Notification.objects.bulk_create([Notification(user=u, title=title[:200], body=body[:500], url=url, category=category) for u in users], batch_size=1000)
    ids = [r.pk for r in rows]
    from core.db import in_practice

    if ids and not in_practice():
        on_commit(lambda: deliver.delay(ids, True))
    return len(ids)


def publish(obj, user, data):
    obj.published = True
    obj.save()
    n = tell(obj, obj.title, obj.body, f"/announcements/{obj.pk}")
    return f"Published to {n} people."


def acknowledge(obj, user, data):
    if not user.employee_id:
        raise Problem("Only employees can acknowledge.")
    m.Acknowledgement.objects.get_or_create(announcement=obj, employee_id=user.employee_id)
    return "Thank you. Your acknowledgement is recorded."


@register
class Announcements(ForAudience):
    key, module, model = "announcements", "engagement", m.Announcement
    list_fields = ("title", "kind", "publish_on", "needs_acknowledgement", "published", "acknowledged")
    filters, search, date_field = ("kind", "published", "publish_on"), ("title", "body"), "publish_on"
    readonly = ("published",)
    computed = {"acknowledged": ("Acknowledged", "int", lambda a: a.acknowledgements.count() if a.needs_acknowledgement else None)}
    actions = [Action("publish", "Publish", publish, "update", when=lambda a: not a.published, primary=True), Action("acknowledge", "I have read this", acknowledge, "view", when=lambda a: a.published and a.needs_acknowledgement)]

    @property
    def published_q(self):
        today = timezone.localdate()
        return Q(published=True, publish_on__lte=today) & (Q(expires_on__isnull=True) | Q(expires_on__gte=today))


simple("acknowledgements", m.Acknowledgement, "engagement", {"employee": "own:v", "hr_exec": "scope:vx", "hr_head": "all:vx"}, emp_path="employee", creatable=False, editable=False, deletable=False, filters=("announcement", "employee"), list_fields=("announcement", "employee", "created_at"))

# ---------------------------------------------------------------- surveys


def open_survey(obj, user, data):
    keys = [q.get("key") for q in obj.questions]
    if not obj.questions or None in keys or len(set(keys)) != len(keys):
        raise Problem("Add at least one question. Every question needs its own key.", "questions")
    obj.status = "open"
    obj.save()
    return f"Open. {tell(obj, f'Survey: {obj.title}', obj.intro, f'/surveys/{obj.pk}', 'task')} people were invited."


def respond(obj, employee, answers):
    today = timezone.localdate()
    if obj.status != "open" or not obj.opens_on <= today <= obj.closes_on:
        raise Problem("This survey is not open.", code=409)
    if m.SurveyParticipation.objects.filter(survey=obj, employee=employee).exists():
        raise Problem("You have already answered this survey.", code=409)
    clean = {}
    for q in obj.questions:
        v = answers.get(q["key"])
        if v in (None, ""):
            if q.get("required", True):
                raise Problem(f"Please answer: {q['text']}", q["key"])
            continue
        if q["type"] == "scale" and str(v) not in "12345":
            raise Problem("Choose from 1 to 5.", q["key"])
        if q["type"] == "choice" and v not in q.get("options", []):
            raise Problem("Choose one of the options.", q["key"])
        clean[q["key"]] = int(v) if q["type"] == "scale" else str(v)[:3000]
    m.SurveyParticipation.objects.create(survey=obj, employee=employee)
    m.SurveyResponse.objects.create(survey=obj, employee=None if obj.anonymous else employee, company=employee.company, answers=clean)


SMALLEST_GROUP = 5


def results(obj):
    """Anonymous results are held back until enough people have answered."""
    rows = list(obj.responses.values_list("answers", flat=True))
    invited = audience(obj).count()
    if obj.anonymous and len(rows) < SMALLEST_GROUP:
        return {"responses": len(rows), "invited": invited, "hidden": f"Results appear after {SMALLEST_GROUP} answers, so that nobody can be identified.", "questions": []}
    out = []
    for q in obj.questions:
        vals = [r[q["key"]] for r in rows if q["key"] in r]
        item = {"key": q["key"], "text": q["text"], "type": q["type"], "answers": len(vals)}
        if q["type"] == "scale":
            c = Counter(vals)
            item |= {"average": round(sum(vals) / len(vals), 2) if vals else None, "counts": [c.get(i, 0) for i in range(1, 6)]}
        elif q["type"] == "choice":
            c = Counter(vals)
            item["counts"] = [[o, c.get(o, 0)] for o in q.get("options", [])]
        else:
            item["texts"] = sorted(vals)[:200]
        out.append(item)
    scale = [v for q in obj.questions if q["type"] == "scale" for r in rows if (v := r.get(q["key"])) is not None]
    return {"responses": len(rows), "invited": invited, "questions": out, "score": round((sum(scale) / len(scale) - 1) / 4 * 100, 1) if scale else None}


@register
class Surveys(ForAudience):
    key, module, model = "surveys", "engagement", m.Survey
    list_fields = ("title", "kind", "opens_on", "closes_on", "status", "responses")
    filters, search = ("kind", "status"), ("title",)
    readonly = ("status",)
    published_q = Q(status="open")
    computed = {"responses": ("Answers", "int", lambda s: s.participation.count())}
    actions = [Action("open", "Open the survey", open_survey, "update", when=lambda s: s.status == "draft", primary=True), Action("close", "Close the survey", lambda o, u, d: _close(o), "update", when=lambda s: s.status == "open")]

    def clean(self, obj, user, created):
        if obj.closes_on < obj.opens_on:
            raise Problem("The closing date is before the opening date.", "closes_on")
        if not created and obj.status != "draft" and m.Survey.objects.get(pk=obj.pk).questions != obj.questions:
            raise Problem("Questions cannot change after the survey opens.", "questions")


def _close(o):
    o.status = "closed"
    o.save()
    return "Closed."


# ---------------------------------------------------------------- suggestions, events, articles

simple("suggestions", m.Suggestion, "engagement", {"employee": "own:vc", "hr_exec": "scope:vcux", "hr_head": "all:vcux"}, emp_path="employee", staff_fields=("status", "reply"), filters=("status", "category", "employee"), search=("title", "body"), list_fields=("title", "employee", "category", "status", "created_at"))


def rsvp(obj, user, data):
    if not user.employee_id:
        raise Problem("Only employees can reply.")
    if data["going"] and obj.capacity and obj.rsvps.filter(going=True).exclude(employee=user.employee_id).count() >= obj.capacity:
        raise Problem("This event is full.")
    m.EventRsvp.objects.update_or_create(event=obj, employee_id=user.employee_id, defaults={"going": data["going"]})
    return "Your place is booked." if data["going"] else "Noted. You are not going."


@register
class Events(ForAudience):
    key, module, model = "events", "engagement", m.Event
    list_fields = ("title", "starts_at", "place", "capacity", "going")
    filters, search, date_field = ("starts_at",), ("title",), "starts_at"
    computed = {"going": ("Going", "int", lambda e: e.rsvps.filter(going=True).count())}
    children = (("event-rsvps", "event"),)
    actions = [Action("rsvp", "Reply", rsvp, "view", [F("going", "bool", "I am going")], when=lambda e: e.starts_at > timezone.now(), primary=True)]


simple("event-rsvps", m.EventRsvp, "engagement", {"employee": "own:v", "hr_exec": "scope:vux", "hr_head": "all:vux"}, emp_path="employee", label="Event reply", label_plural="Event replies", creatable=False, filters=("event", "going"), list_fields=("event", "employee", "going", "attended"), nav=False)


@register
class Articles(Resource):
    key, module, model = "articles", "engagement", m.Article
    label, label_plural = "Help article", "HR knowledge base"
    list_fields = ("title", "category", "language", "published")
    filters, search = ("category", "language", "published"), ("title", "body")
    grants = {"employee": "own:v", "hr_exec": "scope:vcu", "hr_head": "all:vcudx"}

    def restrict(self, qs, access, action):
        return qs if access.beyond_own(self, action) else qs.filter(published=True)

    def saved(self, obj, user, created):
        from ai.rag import index_later

        index_later("articles", obj.pk)


# ---------------------------------------------------------------- automated wishes


@action("publish_wish", "Publish a celebration")
def _wish(obj, rule, url, extra):
    from core.conditions import fill

    today = timezone.localdate()
    a = m.Announcement.objects.create(title=fill(rule.subject, obj, extra), body=fill(rule.message, obj, extra), kind="celebration", publish_on=today, expires_on=today, published=True)
    a.sites.add(obj.site)
    return f"Announcement {a.pk}"
