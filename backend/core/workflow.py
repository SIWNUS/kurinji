"""The one approval engine. Modules register what happens on approval; the engine does everything else."""
import datetime
from dataclasses import dataclass, field
from typing import Any

from django.db.models import F, Q
from django.utils import timezone

from .access import users_with_role
from .conditions import match, subject_of
from .db import atomic
from .errors import Problem
from .models import Delegation, User, WorkflowDefinition, WorkflowInstance, WorkflowTask
from .notify import notify


@dataclass
class Kind:
    key: str
    label: str
    resource: str
    summary: Any = None
    approved: Any = None
    rejected: Any = None
    returned: Any = None
    withdrawn: Any = None
    status_field: str = "status"
    fields: list = field(default_factory=list)


KINDS: dict[str, Kind] = {}


def workflow(key, label, resource, summary=None, **hooks):
    KINDS[key] = Kind(key, label, resource, summary, **hooks)


def pick_definition(key, obj):
    subject = subject_of(obj)
    company = getattr(obj, "company_id", None) or getattr(subject, "company_id", None)
    for d in WorkflowDefinition.objects.filter(Q(company=company) | Q(company__isnull=True), key=key, active=True).order_by(F("company_id").asc(nulls_last=True), "priority", "id"):
        if match(obj, d.conditions):
            return d
    return None


# ---------------------------------------------------------------- who approves


def _available(emp, barred):
    u = User.objects.filter(employee=emp, is_active=True).first()
    return u if u and u.pk not in barred and emp.status in ("active", "on_notice") else None


def on_leave_today(emp):
    from workforce.models import LeaveRequest

    today = timezone.localdate()
    return LeaveRequest.objects.filter(employee=emp, status="approved", start__lte=today, end__gte=today).exists()


def has_delegate(user, key):
    today = timezone.localdate()
    return any(not d.workflow_keys or key in d.workflow_keys for d in
               Delegation.objects.filter(delegator=user, active=True, start__lte=today, end__gte=today))


def climb(emp, barred, key):
    """The first person at or above `emp` who can act. An absent approver is joined by their manager."""
    seen, note = set(), ""
    while emp and emp.pk not in seen:
        seen.add(emp.pk)
        user = _available(emp, barred)
        if user:
            people = [user]
            if on_leave_today(emp) and not has_delegate(user, key) and emp.manager:
                upper, _ = climb(emp.manager, barred, key)
                people += [u for u in upper if u.pk != user.pk]
                note = f"{emp.name} is on leave today, so their manager can also act."
            return people, note
        note = f"{emp.name} cannot act on this, so it went to the next manager up."
        emp = emp.manager
    return [], note


def resolve(step, instance, obj):
    subject = instance.subject
    barred = {instance.requester_id}
    if subject:
        barred |= set(User.objects.filter(employee=subject).values_list("pk", flat=True))
    barred |= set(getattr(obj, "barred_approvers", lambda: [])())
    company = getattr(obj, "company_id", None) or getattr(subject, "company_id", None)
    site = getattr(obj, "site_id", None) or getattr(subject, "site_id", None)
    people, note = [], ""
    kind = step.approver_type
    if kind in ("manager", "manager2") and subject:
        start = subject.manager
        if kind == "manager2" and start:
            start = start.manager or start
        people, note = climb(start, barred, instance.key)
    elif kind == "department_head":
        dept = getattr(obj, "department", None) or getattr(subject, "department", None)
        if dept and dept.head:
            people, note = climb(dept.head, barred, instance.key)
    elif kind == "role" and step.role:
        people = [u for u in users_with_role(step.role.key, company, site) if u.pk not in barred]
    elif kind == "person" and step.person:
        p = step.person
        if p.is_active and p.pk not in barred:
            people = [p]
        elif p.employee and p.employee.manager:
            people, note = climb(p.employee.manager, barred, instance.key)
    if not people:
        top = kind == "role" and step.role and step.role.key == "management"
        for role in ("chief", "hr_head") if top else ("hr_head", "chief", "management"):
            people = [u for u in (users_with_role(role, company, site) if role == "management" else users_with_role(role)) if u.pk not in barred]
            if people:
                note = (note + " " if note else "") + "No approver was found for this step, so it went to " + {"hr_head": "the HR head.", "chief": "the CEO or COO.", "management": "management."}[role]
                break
    return people, note.strip()


# ---------------------------------------------------------------- lifecycle


def submit(key, obj, user):
    kind = KINDS[key]
    with atomic():
        if WorkflowInstance.objects.filter(resource=kind.resource, object_id=obj.pk, status="pending").exists():
            raise Problem("This request is already waiting for approval.")
        definition = pick_definition(key, obj)
        inst = WorkflowInstance.objects.create(
            key=key, definition=definition, resource=kind.resource, object_id=obj.pk, title=str(obj)[:250], requester=user,
            subject=subject_of(obj), summary=[list(x) for x in kind.summary(obj).items()] if kind.summary else [], created_by=user, restricted=getattr(obj, "RESTRICTED", False))
        obj.status = "pending"
        obj.save(update_fields=["status", "updated_at"])
        steps = [s for s in definition.steps.all() if match(obj, s.conditions)] if definition else []
        for i, s in enumerate(steps, 1):
            WorkflowTask.objects.create(instance=inst, step=s, order=i, name=s.name)
        advance(inst, obj, user)
    return inst


def target(inst):
    from .resources import REGISTRY

    return REGISTRY[inst.resource].model.objects.get(pk=inst.object_id)


def advance(inst, obj, user):
    task = inst.tasks.filter(status="waiting").order_by("order").first()
    if not task:
        finish(inst, obj, "approved", user)
        return
    people, note = resolve(task.step, inst, obj)
    approved_before = set(inst.tasks.filter(status="approved").values_list("acted_by", flat=True))
    if len(people) == 1 and people[0].pk in approved_before and task.step.approver_type in ("manager", "manager2", "department_head"):
        task.status, task.note = "skipped", f"{people[0]} already approved an earlier step."
        task.save()
        advance(inst, obj, user)
        return
    task.status, task.note = "open", note[:300]
    task.due_at = timezone.now() + datetime.timedelta(hours=task.step.sla_hours)
    task.save()
    task.candidates.set(people)
    notify(people, f"Approval needed: {inst.title}", f"{inst.requester or 'The system'} asked for this. Please decide by {timezone.localtime(task.due_at):%d %b %H:%M}.", "/approvals", "approval")


def acting_for(user, key=None):
    """People whose approvals this user can also handle today."""
    today = timezone.localdate()
    return [d.delegator_id for d in Delegation.objects.filter(delegate=user, active=True, start__lte=today, end__gte=today)
            if key is None or not d.workflow_keys or key in d.workflow_keys]


def inbox(user):
    today = timezone.localdate()
    q = Q(candidates=user)
    for d in Delegation.objects.filter(delegate=user, active=True, start__lte=today, end__gte=today):
        part = Q(candidates=d.delegator_id)
        if d.workflow_keys:
            part &= Q(instance__key__in=d.workflow_keys)
        q |= part
    qs = WorkflowTask.objects.filter(q, status="open", instance__status="pending").exclude(instance__requester=user)
    if user.employee_id:
        qs = qs.exclude(instance__subject=user.employee_id)
    return qs.distinct().select_related("instance__requester", "instance__subject", "step").order_by("due_at")


def act(task_id, user, decision, comment="", values=None):
    if decision not in ("approved", "returned", "rejected"):
        raise Problem("Choose approve, return or reject.")
    if decision != "approved" and not comment.strip():
        raise Problem("Add a comment so the requester knows what to change.", "comment")
    with atomic():
        task = WorkflowTask.objects.select_for_update().select_related("instance").get(pk=task_id)
        inst = task.instance
        if task.status != "open" or inst.status != "pending":
            raise Problem("Someone has already decided this request.", code=409)
        if user.pk == inst.requester_id or (user.employee_id and user.employee_id == inst.subject_id):
            raise Problem("You cannot approve your own request.", code=403)
        ids = set(task.candidates.values_list("pk", flat=True))
        behalf = None
        if user.pk not in ids:
            behalf = next((d for d in acting_for(user, inst.key) if d in ids), None)
            if not behalf:
                raise Problem("This request is not assigned to you.", code=403)
        obj = target(inst)
        if user.pk in set(getattr(obj, "barred_approvers", lambda: [])()):
            raise Problem("You prepared this, so someone else must approve it.", code=403)
        kind = KINDS[inst.key]
        if values and kind.fields:
            for k, v in values.items():
                if k in kind.fields:
                    setattr(obj, k, obj._meta.get_field(k).to_python(v))
            obj.full_clean(exclude=[f.name for f in obj._meta.fields if f.name not in kind.fields])
            obj.save()
        task.status, task.acted_by, task.acted_at, task.comment, task.on_behalf_of_id = decision, user, timezone.now(), comment, behalf
        task.save()
        from .audit import record

        record(inst, decision, {"step": [None, task.name], "comment": [None, "" if inst.restricted else comment], "on behalf of": [None, behalf]})
        if decision == "approved":
            advance(inst, obj, user)
        else:
            finish(inst, obj, decision, user, comment)
    return inst


def finish(inst, obj, status, user, comment=""):
    kind = KINDS[inst.key]
    inst.status, inst.finished_at = status, timezone.now()
    inst.save()
    inst.tasks.filter(status__in=["waiting", "open"]).update(status="skipped")
    obj.status = status
    obj.save(update_fields=["status", "updated_at"])
    hook = getattr(kind, status, None)
    if hook:
        hook(obj, user)
    from .automation import emit

    emit(f"{inst.key}.{status}", obj)
    if inst.requester and status != "withdrawn":
        word = {"approved": "approved", "returned": "sent back to you for changes", "rejected": "rejected"}[status]
        notify([inst.requester], f"{inst.title}: {word}", comment, f"/r/{inst.resource}/{inst.object_id}", "request")


def withdraw(resource, obj, user):
    with atomic():
        inst = WorkflowInstance.objects.select_for_update().filter(resource=resource, object_id=obj.pk, status="pending").first()
        if not inst:
            raise Problem("Only a request that is waiting for approval can be withdrawn.")
        if inst.requester_id != user.pk and (not user.employee_id or inst.subject_id != user.employee_id):
            raise Problem("Only the person who asked can withdraw this request.", code=403)
        finish(inst, obj, "withdrawn", user)


def timeline(resource, object_id):
    out = []
    for inst in WorkflowInstance.objects.filter(resource=resource, object_id=object_id).prefetch_related("tasks__candidates", "tasks__acted_by", "tasks__on_behalf_of").select_related("requester"):
        out.append({"id": inst.pk, "status": inst.status, "requested_by": str(inst.requester or "System"), "at": inst.created_at, "steps": [
            {"name": t.name, "status": t.status, "people": [str(u) for u in t.candidates.all()][:6], "note": t.note, "by": str(t.acted_by) if t.acted_by else None,
             "on_behalf_of": str(t.on_behalf_of) if t.on_behalf_of else None, "at": t.acted_at, "comment": t.comment, "due_at": t.due_at} for t in inst.tasks.all()]})
    return out


def escalate_overdue():
    """Runs hourly. Adds a second approver when the time limit has passed; never decides anything itself."""
    n = 0
    for t in WorkflowTask.objects.filter(status="open", escalated_at__isnull=True, due_at__lt=timezone.now(), instance__status="pending").select_related("instance__subject", "step"):
        barred = {t.instance.requester_id} | set(User.objects.filter(employee=t.instance.subject).values_list("pk", flat=True))
        people = []
        if t.step and t.step.escalate_to:
            s = t.instance.subject
            people = [u for u in users_with_role(t.step.escalate_to.key, getattr(s, "company_id", None), getattr(s, "site_id", None)) if u.pk not in barred]
        else:
            for u in t.candidates.select_related("employee__manager"):
                if u.employee and u.employee.manager:
                    people += climb(u.employee.manager, barred, t.instance.key)[0]
        if people:
            t.candidates.add(*people)
        t.escalated_at = timezone.now()
        t.note = f"{t.note} Escalated because the time limit passed.".strip()[:300]
        t.save()
        notify(people, f"Overdue approval: {t.instance.title}", "The time limit passed, so you can now decide this request.", "/approvals", "approval")
        n += 1
    return n


def reassign(user=None):
    """Give open tasks a new approver when everyone they were assigned to has left."""
    qs = WorkflowTask.objects.filter(status="open", instance__status="pending")
    if user:
        qs = qs.filter(candidates=user)
    n = 0
    for t in qs.select_related("instance", "step"):
        if t.step and not t.candidates.filter(is_active=True).exists():
            people, note = resolve(t.step, t.instance, target(t.instance))
            t.candidates.set(people)
            t.note = (note or "Reassigned because the earlier approver has left.")[:300]
            t.save()
            notify(people, f"Approval needed: {t.instance.title}", t.note, "/approvals", "approval")
            n += 1
    return n
