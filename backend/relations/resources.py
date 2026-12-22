import datetime

from django.db.models import Q
from django.utils import timezone

from core.access import Access, users_with_role
from core.automation import dates, emit, event
from core.errors import Problem
from core.models import User
from core.notify import notify, users_of
from core.resources import Action, F, Resource, register, simple

from . import models as m

simple("ticket-categories", m.TicketCategory, "relations", {"employee": "own:v", "hr_exec": "all:v", "hr_head": "all:vcud"}, label="Request category", label_plural="Request categories", search=("name",), natural_key=("name",), lookup=True)


def reply(obj, user, data):
    mine = obj.employee_id == user.employee_id
    if data["internal"] and mine:
        raise Problem("Only HR can add an internal note.", "internal")
    if obj.status == "closed":
        raise Problem("This request is closed. Open a new one.", code=409)
    m.TicketMessage.objects.create(ticket=obj, body=data["body"], internal=data["internal"] or False, attachment=data["file"], created_by=user)
    if data["file"]:
        type(data["file"]).objects.filter(pk=data["file"].pk).update(owner_resource="tickets", owner_id=obj.pk)
    if not mine and not data["internal"]:
        obj.first_response_at = obj.first_response_at or timezone.now()
        obj.status = "waiting" if data["wait"] else "in_progress"
        notify(users_of([obj.employee]), f"Reply on {obj}", data["body"][:300], f"/helpdesk/{obj.pk}", "helpdesk")
    elif mine:
        obj.status = "in_progress" if obj.status in ("waiting", "resolved") else obj.status
        if obj.assignee:
            notify([obj.assignee], f"New message on {obj}", data["body"][:300], f"/helpdesk/{obj.pk}", "helpdesk")
    obj.save()
    return "Sent."


def resolve(obj, user, data):
    obj.status, obj.resolved_at = "resolved", timezone.now()
    obj.first_response_at = obj.first_response_at or obj.resolved_at
    obj.save()
    m.TicketMessage.objects.create(ticket=obj, body=data["answer"], created_by=user)
    notify(users_of([obj.employee]), f"Resolved: {obj}", data["answer"][:300], f"/helpdesk/{obj.pk}", "helpdesk")
    return "Resolved."


def rate(obj, user, data):
    if obj.employee_id != user.employee_id:
        raise Problem("Only the person who asked can rate this.", code=403)
    if not 1 <= data["rating"] <= 5:
        raise Problem("Choose from 1 to 5.", "rating")
    obj.rating, obj.status = data["rating"], "closed"
    obj.save()
    return "Thank you. The request is closed."


def assign(obj, user, data):
    obj.assignee = data["assignee"]
    obj.save()
    notify([obj.assignee], f"Assigned to you: {obj}", obj.description[:300], f"/helpdesk/{obj.pk}", "helpdesk")
    return f"Assigned to {obj.assignee}."


@register
class Tickets(Resource):
    key, module, model, emp_path = "tickets", "relations", m.Ticket, "employee"
    label, label_plural = "HR request", "HR helpdesk"
    help = "Ask HR a question or report a problem. Do not use this for a confidential complaint. Raise a grievance instead."
    list_fields = ("subject", "employee", "category", "priority", "status", "assignee", "resolve_by", "created_at")
    filters, search, date_field = ("status", "category", "priority", "assignee", "employee"), ("subject", "description", "employee__search"), "created_at"
    readonly = ("status", "rating")
    staff_fields = ("assignee",)
    editable = deletable = False
    grants = {"employee": "own:vc", "hr_exec": "scope:vcxp", "hr_head": "all:vcxp", "payroll": "scope:vp"}
    computed = {"late": ("Past its time limit", "bool", lambda t: bool(t.resolve_by and (t.resolved_at or timezone.now()) > t.resolve_by))}
    actions = [Action("reply", "Reply", reply, "view", [F("body", "longtext", "Message", True), F("internal", "bool", "Internal note, not shown to the employee"), F("wait", "bool", "Waiting for the employee"), F("file", "file", "Attachment")], when=lambda t: t.status != "closed", primary=True),
               Action("assign", "Assign", assign, "process", [F("assignee", "link", target="users", required=True)], when=lambda t: t.status not in ("resolved", "closed")), Action("resolve", "Resolve", resolve, "process", [F("answer", "longtext", required=True)], when=lambda t: t.status not in ("resolved", "closed")),
               Action("rate", "Rate and close", rate, "create", [F("rating", "int", "1 to 5", True)], when=lambda t: t.status == "resolved")]

    def restrict(self, qs, access, action):
        """Payroll sees only pay-related requests."""
        if access.has_role("payroll") and not access.has_role("hr_exec", "hr_head"):
            return qs.filter(Q(category__area__in=["payroll", "benefits"]) | Q(employee__in=access.own_ids) | Q(assignee=access.user))
        return qs

    def available_actions(self, obj, access):
        mine = obj.employee_id in access.own_ids
        return [a for a in super().available_actions(obj, access) if a.name != "rate" or mine]

    def clean(self, obj, user, created):
        if created:
            c, now = obj.category, timezone.now()
            obj.respond_by, obj.resolve_by = now + datetime.timedelta(hours=c.respond_hours), now + datetime.timedelta(hours=c.resolve_hours)
            if not obj.assignee_id:
                pool = [c.owner] if c.owner and c.owner.is_active else list(users_with_role(c.owner_role.key if c.owner_role else "hr_exec", obj.employee.company_id, obj.employee.site_id))
                pool = [u for u in pool if u.employee_id != obj.employee_id]
                load = {u.pk: m.Ticket.objects.filter(assignee=u, status__in=["open", "in_progress"]).count() for u in pool}
                obj.assignee = min(pool, key=lambda u: load[u.pk]) if pool else None

    def saved(self, obj, user, created):
        if created and obj.assignee:
            notify([obj.assignee], f"New request: {obj}", obj.description[:300], f"/helpdesk/{obj.pk}", "helpdesk")


@register
class TicketMessages(Resource):
    key, module, model, emp_path = "ticket-messages", "relations", m.TicketMessage, "ticket__employee"
    label = "Message"
    creatable = editable = deletable = nav = False
    list_fields = ("ticket", "body", "internal", "attachment", "created_at", "author")
    filters = ("ticket",)
    ordering = ("id",)
    computed = {"author": ("From", "text", lambda x: str(x.created_by or "System"))}
    grants = {"employee": "own:v", "hr_exec": "scope:v", "hr_head": "all:v", "payroll": "scope:v"}

    def prepare(self, qs):
        return qs.select_related("created_by")

    def restrict(self, qs, access, action):
        from core.resources import REGISTRY

        qs = qs.filter(ticket__in=access.filter(REGISTRY["tickets"]).values("pk"))
        return qs.exclude(internal=True, ticket__employee__in=access.own_ids) if access.own_ids else qs


def escalate_tickets():
    late = m.Ticket.objects.filter(status__in=["open", "in_progress"], resolve_by__lt=timezone.now(), escalated_at__isnull=True)
    n = 0
    for t in late:
        t.escalated_at = timezone.now()
        t.save()
        notify(users_with_role("hr_head"), f"Overdue HR request: {t}", "The time limit has passed.", f"/helpdesk/{t.pk}", "helpdesk")
        n += 1
    return n


# ---------------------------------------------------------------- cases


def case_access(access):
    """Who may open a case: the person who raised it, the investigator, and the HR head unless the case is about them."""
    q = Q(investigator=access.user) | (Q(raised_by__in=access.own_ids) if access.own_ids else Q(pk__in=[]))
    if access.has_role("hr_head"):
        q |= ~Q(about__in=access.own_ids) | Q(about__isnull=True)
    if access.own_ids:
        return q & (Q(about__isnull=True) | ~Q(about__in=access.own_ids))
    return q


def is_staff(access, case):
    return case.investigator_id == access.user.pk or access.has_role("hr_head")


def require_staff(case, user):
    if not is_staff(Access.of(user), case):
        raise Problem("Only the investigator or the HR head can do this.", code=403)


def add_entry(obj, user, data):
    a = Access.of(user)
    if not is_staff(a, obj) and data["kind"] not in ("evidence", "statement"):
        raise Problem("You can add evidence or a statement.", "kind")
    e = m.CaseEntry.objects.create(case=obj, kind=data["kind"], body=data["body"], file=data["file"], created_by=user)
    if data["file"]:
        type(data["file"]).objects.filter(pk=data["file"].pk).update(owner_resource="case-entries", owner_id=e.pk)
    return "Added to the case."


def assign_case(obj, user, data):
    who = data["investigator"]
    if who.employee_id and who.employee_id in (obj.about_id, obj.raised_by_id):
        raise Problem("Choose someone who is not part of this case.", "investigator")
    obj.investigator, obj.due, obj.status = who, data["due"], "investigating"
    obj.save()
    notify([who], "A confidential case was assigned to you", "Open it to read the details.", f"/cases/{obj.pk}", "case")
    return f"Assigned to {who}."


def notice(obj, user, data):
    """A show-cause or warning goes to the person the case is about, as a notice and a letter. They never see the file."""
    from core.letters import issue

    require_staff(obj, user)
    if not obj.about:
        raise Problem("Enter who this case is about first.")
    letter = issue(data["kind"].replace("_", "-"), employee=obj.about, user=user, extra={"details": data["body"], "respond_by": data["respond_by"] or ""}, restricted=True)
    n = m.CaseNotice.objects.create(case=obj, employee=obj.about, kind=data["kind"], body=data["body"], letter=letter, respond_by=data["respond_by"], created_by=user)
    m.CaseEntry.objects.create(case=obj, kind=data["kind"], body=data["body"], respond_by=data["respond_by"], created_by=user)
    notify(users_of([obj.about]), "You have received a notice from HR", "Open it to read and reply.", f"/r/case-notices/{n.pk}", "case")
    return "The notice was sent."


def decide(obj, user, data):
    a = Access.of(user)
    if not a.has_role("hr_head"):
        raise Problem("The HR head records the decision.", code=403)
    if user.employee_id and user.employee_id in (obj.about_id, obj.raised_by_id):
        raise Problem("You are part of this case, so someone else must decide it.", code=403)
    obj.decision, obj.action, obj.decided_by, obj.decided_on, obj.status = data["decision"], data["action"], user, timezone.localdate(), "decided"
    obj.save()
    if obj.about and data["action"] != "none":
        m.CaseNotice.objects.create(case=obj, employee=obj.about, kind="decision", body=f"Decision: {obj.get_action_display()}. {data['message']}", created_by=user)
        notify(users_of([obj.about]), "You have received a notice from HR", "Open it to read it.", "/r/case-notices", "case")
    notify(users_of([obj.raised_by]), "Your case has a decision", "Open the case to read it. You can appeal.", f"/cases/{obj.pk}", "case")
    return "The decision is recorded."


def appeal(obj, user, data):
    if user.employee_id != obj.raised_by_id:
        raise Problem("Only the person who raised this case can appeal here.", code=403)
    obj.appeal, obj.status = data["reason"], "appealed"
    obj.save()
    notify(users_with_role("hr_head"), f"Appeal on case {obj.pk}", "", f"/cases/{obj.pk}", "case")
    return "Your appeal was sent."


def close_case(obj, user, data):
    require_staff(obj, user)
    obj.status, obj.closed_on, obj.appeal_outcome = "closed", timezone.localdate(), data["outcome"] or obj.appeal_outcome
    obj.save()
    return "The case is closed."


@register
class Cases(Resource):
    key, module, model = "cases", "relations", m.Case
    label, label_plural = "Confidential case", "Grievances and disciplinary cases"
    help = "Only the person who raised it, the investigator and the HR head can open a case. It never appears in dashboards, reports or the assistant."
    list_fields = ("kind", "title", "status", "due", "investigator", "created_at")
    filters = ("kind", "status")
    deletable = False
    grants = {"employee": "own:vc", "hr_exec": "own:v", "hr_head": "all:vcuxp"}
    staff_fields = ("investigator", "due", "decision", "action", "appeal_outcome", "raised_by")
    colleague_fields = ("about",)
    readonly = ("status", "decision", "action", "appeal_outcome", "investigator")
    children = (("case-entries", "case"),)
    actions = [Action("entry", "Add to the case", add_entry, "view", [F("kind", "choice", options=["evidence", "statement", "finding", "response", "note"], required=True), F("body", "longtext", "Details", True), F("file", "file")], when=lambda c: c.status != "closed", primary=True),
               Action("assign", "Assign an investigator", assign_case, "process", [F("investigator", "link", target="users", required=True), F("due", "date", required=True)], when=lambda c: c.status in ("open", "investigating"), primary=True),
               Action("notice", "Send a notice", notice, "view", [F("kind", "choice", options=[["show_cause", "Show-cause notice"], ["warning", "Warning"]], required=True), F("body", "longtext", "What it says", True), F("respond_by", "date", "Reply by")], when=lambda c: c.kind == "disciplinary" and c.status != "closed"),
               Action("decide", "Record the decision", decide, "process", [F("decision", "longtext", "Decision and reasons", True), F("action", "choice", options=["none", "counselling", "warning", "suspension", "termination", "other"], required=True), F("message", "longtext", "Message to the person it is about")], when=lambda c: c.status in ("investigating", "appealed"), primary=True),
               Action("appeal", "Appeal", appeal, "create", [F("reason", "longtext", required=True)], when=lambda c: c.status == "decided"), Action("close", "Close the case", close_case, "view", [F("outcome", "longtext", "Outcome of the appeal, if any")], when=lambda c: c.status in ("decided", "appealed"))]

    def own_q(self, access):
        return case_access(access)

    def restrict(self, qs, access, action):
        return qs.filter(case_access(access))

    def available_actions(self, obj, access):
        staff = is_staff(access, obj)
        return [a for a in super().available_actions(obj, access) if a.name in ("entry",) or (a.name == "appeal" and obj.raised_by_id in access.own_ids) or (staff and a.name != "appeal")]

    def clean(self, obj, user, created):
        a = Access.of(user)
        if created and not a.has_role("hr_head"):
            obj.raised_by_id = user.employee_id
            if obj.kind == "disciplinary":
                raise Problem("The HR head opens disciplinary cases.", "kind", 403)
        if obj.about_id and obj.about_id == obj.raised_by_id:
            raise Problem("Choose someone else.", "about")

    def saved(self, obj, user, created):
        if created:
            people = [u for u in users_with_role("hr_head") if u.employee_id != obj.about_id]
            notify([u for u in people if u.pk != user.pk], "A new confidential case was raised", "Open it to read the details and assign an investigator.", f"/cases/{obj.pk}", "case")


@register
class CaseEntries(Resource):
    key, module, model = "case-entries", "relations", m.CaseEntry
    creatable = editable = deletable = nav = False
    label, label_plural = "Case entry", "Case file"
    list_fields = ("kind", "body", "file", "respond_by", "created_at", "author")
    filters = ("case",)
    ordering = ("id",)
    computed = {"author": ("Added by", "text", lambda x: str(x.created_by or ""))}
    grants = {"employee": "own:v", "hr_exec": "own:v", "hr_head": "all:v"}

    def restrict(self, qs, access, action):
        """The person who raised the case sees what they and the investigator shared, but not internal findings and notes."""
        qs = qs.filter(case__in=m.Case.objects.filter(case_access(access)).values("pk"))
        if access.has_role("hr_head"):
            return qs
        return qs.filter(Q(case__investigator=access.user) | Q(kind__in=["evidence", "statement", "response"]))


def answer(obj, user, data):
    if obj.employee_id != user.employee_id:
        raise Problem("Only the person who received this notice can reply.", code=403)
    obj.response, obj.responded_at = data["response"], timezone.now()
    obj.save()
    m.CaseEntry.objects.create(case=obj.case, kind="response", body=data["response"], created_by=user)
    if obj.case.investigator:
        notify([obj.case.investigator], f"Reply received on case {obj.case_id}", "", f"/cases/{obj.case_id}", "case")
    return "Your reply was sent."


@register
class Notices(Resource):
    key, module, model, emp_path = "case-notices", "relations", m.CaseNotice, "employee"
    label, label_plural = "Notice", "Notices to me"
    creatable = editable = deletable = False
    list_fields = ("kind", "body", "respond_by", "responded_at", "created_at")
    exclude = ("case",)
    grants = {"employee": "own:v"}
    actions = [Action("answer", "Reply", answer, "view", [F("response", "longtext", required=True)], when=lambda n: not n.responded_at, primary=True)]


event("tickets.created", "An HR request is raised", "/helpdesk/{id}")


@dates("case.due", "A confidential case is near its due date", url="/cases/{id}")
def _cases(a, b):
    return [(c, c.due) for c in m.Case.objects.filter(due__range=(a, b)).exclude(status__in=["decided", "closed"])]


__all__ = ["User", "emit"]
