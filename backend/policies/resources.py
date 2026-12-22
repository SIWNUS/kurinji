from django.utils import timezone

from core import workflow as wf
from core.automation import dates
from core.errors import Problem
from core.resources import Action, F, register, simple
from engagement.resources import ForAudience, tell

from .models import Policy, PolicyAcknowledgement


def new_version(obj, user, data):
    last = Policy.objects.filter(code=obj.code).order_by("-version").first()
    if last.status != "approved":
        raise Problem(f"Version {last.version} is still being written. Finish it first.")
    p = Policy.objects.create(code=obj.code, title=obj.title, category=obj.category, version=last.version + 1, summary=obj.summary, body=obj.body, change_note=data["change_note"], effective_from=data["effective_from"], needs_acknowledgement=obj.needs_acknowledgement,
                              acknowledge_days=obj.acknowledge_days, created_by=user)
    for f in ("companies", "sites", "departments"):
        getattr(p, f).set(getattr(obj, f).all())
    return {"detail": f"Version {p.version} was created as a draft.", "open": f"/r/policies/{p.pk}"}


def acknowledge(obj, user, data):
    if not user.employee_id:
        raise Problem("Only employees can acknowledge a policy.")
    from core.context import actor

    PolicyAcknowledgement.objects.get_or_create(policy=obj, employee_id=user.employee_id, defaults={"ip": actor.get().ip})
    return "Thank you. Your acknowledgement is recorded."


def publish(obj, user):
    Policy.objects.filter(code=obj.code, published=True).exclude(pk=obj.pk).update(superseded=True)
    obj.published, obj.published_at = True, timezone.now()
    obj.save()
    tell(obj, f"{'Updated' if obj.version > 1 else 'New'} policy: {obj.title}", obj.change_note or obj.summary, f"/policies/{obj.pk}", "policy")
    from ai.rag import index_later

    for pk in Policy.objects.filter(code=obj.code).values_list("pk", flat=True):
        index_later("policies", pk)


@register
class Policies(ForAudience):
    key, module, model, workflow = "policies", "documents", Policy, "policy"
    label, label_plural = "HR policy", "HR policies"
    list_fields = ("code", "title", "category", "version", "effective_from", "review_on", "published", "acknowledged", "status")
    filters, search, date_field = ("category", "published", "superseded", "status", "review_on"), ("title", "body", "code"), "effective_from"
    auto_submit = False
    computed = {"acknowledged": ("Acknowledged", "int", lambda p: p.acknowledgements.count())}
    actions = [Action("acknowledge", "I have read this policy", acknowledge, "view", when=lambda p: p.published and not p.superseded and p.needs_acknowledgement, primary=True),
               Action("new-version", "Write a new version", new_version, "update", [F("change_note", "longtext", "What changes", True), F("effective_from", "date", required=True)], when=lambda p: p.published and not p.superseded)]

    @property
    def published_q(self):
        from django.db.models import Q

        return Q(published=True, superseded=False)

    def clean(self, obj, user, created):
        if created and Policy.objects.filter(code=obj.code).exists():
            raise Problem("This code is used by another policy. Open it and write a new version.", "code")


wf.workflow("policy", "HR policy", "policies", lambda o: {"Policy": o.title, "Version": o.version, "Effective from": o.effective_from.isoformat(), "What changes": o.change_note}, approved=publish)
simple("policy-acknowledgements", PolicyAcknowledgement, "documents", {"employee": "own:v", "hr_exec": "scope:vx", "hr_head": "all:vx"}, emp_path="employee", label="Policy acknowledgement", creatable=False, editable=False, deletable=False, filters=("policy", "employee"), list_fields=("policy", "employee", "at"))


@dates("policy.review", "A policy is due for review", url="/r/policies/{id}")
def _review(a, b):
    return [(p, p.review_on) for p in Policy.objects.filter(review_on__range=(a, b), published=True, superseded=False)]
