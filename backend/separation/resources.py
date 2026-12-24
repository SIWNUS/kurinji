import datetime

from django.db.models import Q
from django.utils import timezone

from core import workflow as wf
from core.access import Access, users_with_role
from core.automation import action, dates, event
from core.dates import DAY
from core.db import atomic
from core.errors import Problem
from core.letters import issue
from core.models import Checklist, ChecklistItem, User, UserSession
from core.notify import notify, users_of
from core.resources import Action, F, Resource, register, simple
from payroll.models import Settlement
from people.models import Employee, JobRecord
from people.services import notice_days
from talent.flows import make_checklist

from .models import ExitCase


def clearance(case):
    return Checklist.objects.filter(employee=case.employee, kind="exit_clearance", created_at__gte=case.created_at).first()


def interview(obj, user, data):
    obj.interview = {k: data[k] for k in ("liked", "improve", "manager", "return")}
    obj.interview["score"] = data["score"]
    obj.interview_on = timezone.localdate()
    obj.save()
    return "The exit interview is saved."


def retention(obj, user, data):
    obj.retention_offer, obj.retention_outcome = data["offer"], data["outcome"]
    obj.save()
    return "Saved." if data["outcome"] != "retained" else "Saved. Cancel the exit to keep this person."


def confirm_day(obj, user, data):
    if data["last_day"] < obj.notice_given_on:
        raise Problem("The last day cannot be before notice was given.", "last_day")
    if obj.completed_on:
        raise Problem("This person has already left.", code=409)
    if Settlement.objects.filter(exit=obj).exclude(status="draft").exists():
        raise Problem("The settlement is already verified. Send it back first.", code=409)
    obj.last_day, obj.waive_shortfall = data["last_day"], data["waive"]
    obj.save()
    Settlement.objects.filter(exit=obj).update(due=settlement_due(obj.last_day, obj.employee.company))
    return f"The last working day is {obj.last_day:%d %b %Y}."


def settlement_due(last, company=None):
    from payroll.rules import Rules

    r = Rules(company).find("settlement.due", last) or {"working_days": 2}
    d, n = last, 0
    while n < int(r["working_days"]):
        d += DAY
        n += d.weekday() != 6
    return d


def ask_withdraw(obj, user, data):
    if obj.employee_id != user.employee_id:
        raise Problem("Only the employee can ask to withdraw a resignation.", code=403)
    obj.withdrawal_requested, obj.details = True, f"{obj.details}\nWithdrawal reason: {data['reason']}".strip()
    obj.save()
    notify(users_with_role("hr_head") | users_with_role("hr_exec", obj.employee.company_id, obj.employee.site_id), f"{obj.employee} wants to withdraw their resignation", data["reason"], f"/r/exits/{obj.pk}", "alert")
    return "HR will decide on your request."


def cancel_exit(obj, user, data):
    if obj.employee_id == user.employee_id:
        raise Problem("Someone else must decide this.", code=403)
    if obj.completed_on:
        raise Problem("This person has already left. Use rehire instead.", code=409)
    if Settlement.objects.filter(exit=obj).exclude(status="draft").exists():
        raise Problem("The settlement is already verified, so the exit cannot be cancelled.", code=409)
    obj.status = "cancelled"
    obj.save()
    Settlement.objects.filter(exit=obj).delete()
    Checklist.objects.filter(employee=obj.employee, kind__in=["exit_clearance", "handover"], created_at__gte=obj.created_at, completed_at__isnull=True).delete()
    e = obj.employee
    e.status = "active"
    e.save()
    notify(users_of([e, e.manager]), "The exit was cancelled", data["reason"], f"/r/exits/{obj.pk}", "request")
    return f"Cancelled. {e.name} stays on."


def leave_now(obj, today=None):
    """Ends employment on the last day: closes the job, ends every session and turns off the account."""
    e = obj.employee
    with atomic():
        e.status, e.left_on = "separated", obj.last_day
        e.save()
        JobRecord.objects.filter(employee=e, start__gt=obj.last_day).delete()
        JobRecord.objects.filter(employee=e).filter(Q(end__isnull=True) | Q(end__gt=obj.last_day)).update(end=obj.last_day)
        for u in User.objects.filter(employee=e):
            u.is_active = False
            u.save()
            UserSession.objects.filter(user=u, ended_at__isnull=True).update(ended_at=timezone.now())
            wf.reassign(u)
        for r in Employee.objects.filter(manager=e, status__in=["active", "on_notice"]):
            if e.manager_id:
                from people.services import change_job

                change_job(r, max(obj.last_day + DAY, r.joined_on), {"manager": e.manager}, "manager_change")
        obj.access_revoked_at = timezone.now()
        obj.completed_on = today or timezone.localdate()
        obj.save()
        from payroll.models import BenefitEnrolment

        BenefitEnrolment.objects.filter(employee=e, end__isnull=True).update(end=obj.last_day)
    return e


def finish(obj, user, data):
    if not obj.last_day or obj.last_day > timezone.localdate():
        raise Problem("The last working day has not arrived yet.")
    leave_now(obj)
    return "The employment has ended and access is off."


def letters(obj, user, data):
    c = clearance(obj)
    if c and c.items.filter(mandatory=True, status="open").exists():
        raise Problem("Some clearance tasks are still open.")
    if obj.employee.status != "separated":
        raise Problem("Issue these letters after the last working day.")
    e = obj.employee
    x = {"last_day": obj.last_day}
    for key in ("no-dues", "relieving", "experience"):
        issue(key, employee=e, user=user, extra=x)
    return "The no-dues, relieving and experience letters were issued."


def replacement(obj, user, data):
    from core import services
    from core.resources import REGISTRY

    e = obj.employee
    r = services.save(REGISTRY["requisitions"], user, {"title": f"Replacement for {e.designation or e.name}", "company": e.company_id, "site": e.site_id, "department": e.department_id, "designation": e.designation_id, "grade": e.grade_id, "category": e.category_id, "openings": 1,
                                                       "reason": "replacement", "replaces": e.pk, "needed_by": obj.last_day.isoformat() if obj.last_day else None, "justification": data["justification"]})
    return f"Requisition {r.pk} was sent for approval."


def eligibility(obj, user, data):
    e = obj.employee
    e.rehire_eligible, e.rehire_note = data["eligible"], data["note"]
    e.save()
    return "Saved."


@register
class Exits(Resource):
    key, module, model, emp_path, workflow = "exits", "exit", ExitCase, "employee", "exit"
    label, label_plural = "Exit", "Exits"
    help = "Resignation, retirement and other exits, from notice to letters. Access ends on the last working day even if the settlement is not finished."
    list_fields = ("employee", "kind", "notice_given_on", "last_day", "status", "clearance", "completed_on")
    filters, search, date_field = ("employee", "kind", "status", "last_day", "reason", "completed_on"), ("employee__search",), "last_day"
    readonly = ("interview", "interview_on", "retention_offer", "retention_outcome")
    staff_fields = ("last_day", "waive_shortfall")
    computed = {"clearance": ("Clearance %", "int", lambda c: (lambda x: x.progress if x else None)(clearance(c)))}
    grants = {"employee": "own:vc", "manager": "team:v", "hr_exec": "scope:vcxp", "hr_head": "all:vcxp", "payroll": "scope:v"}
    OPEN = staticmethod(lambda c: c.status == "approved" and not c.completed_on)
    actions = [
        Action("last-day", "Confirm the last day", confirm_day, "process", [F("last_day", "date", required=True), F("waive", "bool", "Do not recover pay for unserved notice")], when=OPEN, primary=True),
        Action("retention", "Record a retention discussion", retention, "process", [F("offer", "longtext", "What was offered", True), F("outcome", "choice", options=["retained", "leaving"], required=True)], when=lambda c: c.status in ("pending", "approved") and not c.completed_on),
        Action("interview", "Record the exit interview", interview, "process", [F("liked", "longtext", "What did you like?"), F("improve", "longtext", "What should improve?"), F("manager", "longtext", "How was your manager?"), F("return", "choice", "Would you come back?", options=["yes", "no", "maybe"]), F("score", "int", "Overall, 1 to 5")], when=lambda c: c.status == "approved" and not c.interview_on),
        Action("ask-withdraw", "Ask to withdraw", ask_withdraw, "create", [F("reason", "longtext", required=True)], when=lambda c: c.status == "approved" and c.kind == "resignation" and not c.withdrawal_requested and not c.completed_on),
        Action("cancel", "Cancel the exit", cancel_exit, "process", [F("reason", "longtext", required=True)], when=OPEN, danger=True), Action("replace", "Request a replacement", replacement, "process", [F("justification", "longtext", required=True)], when=lambda c: c.status == "approved"),
        Action("finish", "End employment now", finish, "process", when=lambda c: Exits.OPEN(c), danger=True), Action("letters", "Issue relieving letters", letters, "process", when=lambda c: bool(c.completed_on), primary=True),
        Action("eligibility", "Set rehire eligibility", eligibility, "process", [F("eligible", "bool", "Can be rehired"), F("note")], when=lambda c: c.status == "approved"),
    ]

    def available_actions(self, obj, access):
        mine = obj.employee_id in access.own_ids
        return [a for a in super().available_actions(obj, access) if (a.name == "ask-withdraw") <= mine]

    def hidden_fields(self, access, obj=None):
        if obj is not None and not access.has_role("hr_exec", "hr_head"):
            return {"interview", "retention_offer", "retention_outcome", "waive_shortfall", *(() if obj.employee_id in access.own_ids else ("details",))}
        return set()

    def clean(self, obj, user, created):
        a = Access.of(user)
        e = obj.employee
        if created:
            if obj.kind != "resignation" and not a.beyond_own(self, "process"):
                raise Problem("You can submit a resignation. HR records other kinds of exit.", "kind")
            if e.status not in ("active", "on_notice"):
                raise Problem("This person is not in employment.", "employee")
            if ExitCase.objects.filter(employee=e, status__in=["pending", "approved"]).exists():
                raise Problem("There is already an open exit for this person.")
        obj.notice_days = notice_days(e) if obj.kind in ("resignation", "termination", "redundancy", "abandonment") else 0
        if not a.beyond_own(self, "process") and obj.notice_given_on != timezone.localdate():
            obj.notice_given_on = timezone.localdate()
        natural = obj.notice_given_on + DAY * max(obj.notice_days - 1, 0)
        obj.requested_last_day = obj.requested_last_day or natural
        obj.last_day = obj.last_day or obj.requested_last_day
        if obj.last_day < obj.notice_given_on:
            raise Problem("The last day cannot be before notice was given.", "requested_last_day")




def exit_approved(obj, user):
    e = obj.employee
    e.status = "on_notice"
    e.save()
    Settlement.objects.get_or_create(exit=obj, defaults={"employee": e, "due": settlement_due(obj.last_day), "created_by": user})
    if obj.kind == "resignation":
        issue("resignation-acceptance", employee=e, user=user, extra={"last_day": obj.last_day, "notice_given_on": obj.notice_given_on})


wf.workflow("exit", "Exit", "exits", lambda o: {"Kind": o.get_kind_display(), "Notice given": o.notice_given_on.isoformat(), "Notice period": f"{o.notice_days} days", "Last day": o.last_day.isoformat() if o.last_day else "", "Reason": o.get_reason_display()}, approved=exit_approved)
event("exit.approved", "A resignation or other exit is accepted", "/r/exits/{id}")


@action("exit_checklist", "Create the clearance and handover tasks")
def _exit_checklist(obj, rule, url, extra):
    e = obj.employee
    # A rehired person may have finished checklists from an earlier exit, so look only at this one.
    for kind, title in (("exit_clearance", f"Exit clearance for {e.name}"), ("handover", f"Handover from {e.name}")):
        if not Checklist.objects.filter(employee=e, kind=kind, created_at__gte=obj.created_at).exists():
            make_checklist(kind, title, employee=e, start=obj.last_day)
    n = 0
    from people.models import AssetAllocation

    c = clearance(obj)
    who = users_with_role("sysadmin").first()
    for a in AssetAllocation.objects.filter(employee=e, returned_on__isnull=True).select_related("asset"):
        ChecklistItem.objects.create(checklist=c, title=f"Collect {a.asset}", department="it", assignee=who, due=obj.last_day)
        n += 1
    return f"Tasks created, {n} assets to collect"


@dates("lastday.reached", "An employee's last working day has passed", window=10, url="/r/exits/{id}")
def _last(a, b):
    return [(c, c.last_day) for c in ExitCase.objects.filter(status="approved", completed_on__isnull=True, last_day__range=(a, min(b, timezone.localdate() - DAY))).select_related("employee")]


@action("revoke_access", "End employment and turn off access")
def _revoke(obj, rule, url, extra):
    leave_now(obj)
    notify(users_with_role("sysadmin"), f"Access ended for {obj.employee}", "Turn off any accounts outside this system.", "/r/users", "alert")
    return "Access is off"


@register
class Alumni(Resource):
    """People who have left, kept as a directory for references and rehiring."""

    key, module, model, emp_path = "alumni", "exit", Employee, ""
    label, label_plural = "Former employee", "Former employees"
    creatable = editable = deletable = False
    list_fields = ("code", "first_name", "last_name", "designation", "joined_on", "left_on", "rehire_eligible")
    search, filters, date_field = ("search",), ("company", "site", "department", "left_on", "rehire_eligible"), "left_on"
    exclude = ("pan", "uan", "pf_number", "esi_number", "aadhaar_last4", "search")
    sensitive = {"phone": "private", "personal_email": "private", "current_address": "private", "permanent_address": "private", "birth_date": "private", "marital_status": "private", "disability": "medical", "blood_group": "medical", "tax_regime": "salary", "pay_hold": "salary"}
    grants = {"hr_exec": "scope:vx", "hr_head": "all:vx", "recruiter": "all:v"}

    def prepare(self, qs):
        return qs.filter(status="separated")


__all__ = ["datetime", "simple"]
