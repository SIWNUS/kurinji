"""Administration: users, roles, workflows, automation, letters, reports, forms, settings and data protection."""
import secrets
import string

from django.db.models import Q
from django.utils import timezone

from . import models as m
from . import workflow as wf
from .automation import ACTIONS, TRIGGERS
from .conditions import OPS
from .errors import Problem
from .forms import FILLS, waiting
from .resources import REGISTRY, Action, F, Resource, register, simple

ADMIN = {"sysadmin": "all:vcud", "hr_head": "all:vcud"}
# The system administrator manages configuration only. No setting can give that role these permissions.
NEVER_ADMIN = {"field.salary", "field.bank", "field.identity", "field.private", "field.medical", "field.candidate_pay", "salaries", "payslips", "payslip-lines", "payments", "cases", "case-entries", "case-notices", "settlements", "loans", "tickets"}


def allowed_grant(role_key, resource):
    return not (role_key == "sysadmin" and resource in NEVER_ADMIN)


# ---------------------------------------------------------------- users


def temporary_password():
    a = string.ascii_letters.translate(str.maketrans("", "", "lIO")) + "23456789"
    return "-".join("".join(secrets.choice(a) for _ in range(4)) for _ in range(3))


def end_sessions(user, keep=None):
    from django.contrib.sessions.models import Session

    rows = m.UserSession.objects.filter(user=user, ended_at__isnull=True).exclude(session_key=keep or "")
    keys = list(rows.values_list("session_key", flat=True))
    rows.update(ended_at=timezone.now())
    Session.objects.filter(session_key__in=keys).delete()
    return len(keys)


def not_self(obj, user):
    if obj.pk == user.pk:
        raise Problem("Use your own profile page for your own account.", code=403)


def reset_password(obj, user, data):
    not_self(obj, user)
    p = temporary_password()
    obj.set_password(p)
    obj.must_change_password = True
    obj.save()
    end_sessions(obj)
    return {"detail": f"Temporary password: {p}. Give it to {obj.full_name} in person. It is shown only once, and they must change it when they sign in."}


def reset_mfa(obj, user, data):
    not_self(obj, user)
    obj.mfa_secret, obj.mfa_enabled = "", False
    obj.save()
    return "Two-step sign-in is off for this person. Ask them to set it up again."


def create_accounts(obj, user, data):
    """An account for every current employee who has none. They sign in with their employee code."""

    from people.models import Employee

    n = 0
    role = m.Role.objects.get(key="employee")
    qs = Employee.objects.filter(user__isnull=True, status__in=["active", "on_notice"], contractor__isnull=True)
    if data["company"]:
        qs = qs.filter(company=data["company"])
    for e in qs[:5000]:
        u = m.User(username=e.code.lower(), email=e.work_email, full_name=e.name, employee=e, must_change_password=True)
        u.set_unusable_password()
        u.save()
        m.UserRole.objects.create(user=u, role=role, created_by=user)
        n += 1
    return f"{n} accounts were created. People with a work email can set a password from the sign-in page. For the others, use “Reset password”."


@register
class Users(Resource):
    key, module, model = "users", "platform", m.User
    own_path = "pk"
    list_fields = ("full_name", "username", "email", "employee", "is_active", "mfa_enabled", "last_login")
    exclude = ("password", "mfa_secret", "preferences", "oidc_subject")
    readonly = ("mfa_enabled", "last_login", "candidate", "must_change_password")
    search, filters, ordering = ("full_name", "username", "email"), ("is_active", "employee"), ("full_name",)
    natural_key = ("username",)
    lookup = True
    deletable = False
    grants = {"sysadmin": "all:vcupi", "hr_head": "all:v"}
    children = (("user-roles", "user"),)
    computed = {"roles": ("Roles", "text", lambda u: ", ".join(r.role.name for r in u.user_roles.all()))}
    actions = [Action("reset-password", "Reset password", reset_password, "process"), Action("reset-mfa", "Turn off two-step sign-in", reset_mfa, "process", when=lambda u: u.mfa_enabled),
               Action("end-sessions", "Sign out everywhere", lambda o, u, d: f"{end_sessions(o)} sessions ended.", "process"),
               Action("create-accounts", "Create accounts for employees", create_accounts, "process", [F("company", "link", target="companies")], collection=True)]

    def prepare(self, qs):
        return qs.prefetch_related("user_roles__role")

    def clean(self, obj, user, created):
        obj.username = m.UserManager.normalise(obj.username)
        if not created:
            old = m.User.objects.get(pk=obj.pk)
            if obj.pk == user.pk and (not obj.is_active or old.employee_id != obj.employee_id):
                raise Problem("You cannot turn off your own account or link it to another person.", code=403)
            if old.is_active and not obj.is_active:
                end_sessions(obj)

    def saved(self, obj, user, created):
        if created:
            obj.set_unusable_password()
            obj.save()
            if obj.employee_id:
                m.UserRole.objects.get_or_create(user=obj, role=m.Role.objects.get(key="employee"))


simple("roles", m.Role, "platform", {"sysadmin": "all:vcud", "hr_head": "all:v"}, lookup=True, search=("name",), list_fields=("name", "description", "is_system"), readonly=("is_system",))


@register
class UserRoles(Resource):
    key, module, model = "user-roles", "platform", m.UserRole
    label = "Role of a user"
    label_plural = "Roles of users"
    help = "A person can have several roles. Choose the companies or sites where each one applies."
    own_path = "user"
    filters, search = ("user", "role"), ("user__full_name", "user__username")
    natural_key = ("user", "role")
    list_fields = ("user", "role", "all_companies", "companies", "sites")
    grants = {"sysadmin": "all:vcudi", "hr_head": "all:v"}

    def clean(self, obj, user, created):
        if obj.user_id == user.pk:
            raise Problem("Another administrator must change your own roles.", code=403)


# ---------------------------------------------------------------- workflows and automation


def check_conditions(conditions, model):
    for c in conditions or []:
        if not isinstance(c, dict) or not c.get("field") or c.get("op", "eq") not in OPS:
            raise Problem("Each condition needs a field, a comparison and a value.", "conditions")
        if model is not None and c["field"].split(".")[0] not in {f.name for f in model._meta.get_fields()} | {"days", "progress"}:
            raise Problem(f"There is no field “{c['field']}” on this kind of record.", "conditions")


@register
class WorkflowDefinitions(Resource):
    key, module, model = "workflows", "platform", m.WorkflowDefinition
    label = "Approval workflow"
    label_plural = "Approval workflows"
    help = "Who approves each kind of request, and in what order. A request with no matching workflow is approved at once."
    list_fields, filters, search = ("name", "key", "company", "priority", "active"), ("key", "company", "active"), ("name", "key")
    grants, children = ADMIN, (("workflow-steps", "definition"),)

    def clean(self, obj, user, created):
        if obj.key not in wf.KINDS:
            raise Problem(f"Choose one of: {', '.join(wf.KINDS)}.", "key")
        check_conditions(obj.conditions, REGISTRY[wf.KINDS[obj.key].resource].model)


@register
class WorkflowSteps(Resource):
    key, module, model = "workflow-steps", "platform", m.WorkflowStep
    label = "Approval step"
    list_fields, filters = ("definition", "order", "name", "approver_type", "role", "person", "sla_hours", "escalate_to"), ("definition",)
    grants = ADMIN

    def clean(self, obj, user, created):
        if obj.approver_type == "role" and not obj.role:
            raise Problem("Choose the role that approves.", "role")
        if obj.approver_type == "person" and not obj.person:
            raise Problem("Choose the person who approves.", "person")
        check_conditions(obj.conditions, REGISTRY[wf.KINDS[obj.definition.key].resource].model)


@register
class MyRequests(Resource):
    key, module, model = "requests", "selfservice", m.WorkflowInstance
    label = "Request"
    own_path = "requester"
    list_fields, filters, search = ("title", "key", "status", "created_at", "finished_at"), ("status", "key"), ("title",)
    exclude = ("summary", "restricted", "definition")
    grants = {"employee": "own:v"}
    creatable = editable = deletable = False


@register
class Delegations(Resource):
    key, module, model = "delegations", "selfservice", m.Delegation
    help = "Let someone else decide your approvals while you are away. They still cannot approve their own requests."
    own_path = "delegator"
    list_fields, filters = ("delegator", "delegate", "start", "end", "active"), ("active", "delegator", "delegate")
    grants = {"employee": "own:vcud", "hr_head": "all:vcud", "sysadmin": "all:v"}

    def defaults(self, user):
        return {"delegator": user.pk}

    def clean(self, obj, user, created):
        if obj.delegator_id == obj.delegate_id:
            raise Problem("Choose another person.", "delegate")
        if obj.end < obj.start:
            raise Problem("The end date is before the start date.", "end")
        if obj.delegate.candidate_id or not obj.delegate.is_active:
            raise Problem("This person does not have an active staff account.", "delegate")


@register
class AutomationRules(Resource):
    key, module, model = "automation-rules", "platform", m.AutomationRule
    help = "What happens by itself: the trigger, who is told, and when. Changes take effect at once."
    list_fields, filters, search = ("name", "trigger", "offset_days", "action", "active"), ("active", "trigger", "action"), ("name", "subject")
    grants = {"hr_head": "all:vcud", "sysadmin": "all:v", "hr_exec": "scope:v"}
    children = (("automation-runs", "rule"),)

    def clean(self, obj, user, created):
        if obj.trigger not in TRIGGERS:
            raise Problem("Choose a trigger from the list.", "trigger")
        if obj.action not in ACTIONS:
            raise Problem("Choose an action from the list.", "action")
        check_conditions(obj.conditions, None)


simple("automation-runs", m.AutomationRun, "platform", {"hr_head": "all:v", "sysadmin": "all:v"}, label="Automation run", creatable=False, editable=False, deletable=False, filters=("rule", "ok"), date_field="at", list_fields=("at", "rule", "label", "ok", "detail"), exclude=("dedupe",))


# ---------------------------------------------------------------- letters

PAY_LETTERS = ["offer", "appointment", "probation", "salary-revision", "settlement", "salary-proposal"]


def new_template_version(obj, user, data):
    last = m.LetterTemplate.objects.filter(key=obj.key).order_by("-version").first()
    n = m.LetterTemplate.objects.create(key=obj.key, name=obj.name, stage=obj.stage, subject=obj.subject, body=obj.body, version=last.version + 1, active=False, requires_signature=obj.requires_signature, company=obj.company, look=obj.look, created_by=user)
    return {"detail": f"Version {n.version} was created. Edit it, then make it active.", "open": f"/r/letter-templates/{n.pk}"}


def activate_template(obj, user, data):
    m.LetterTemplate.objects.filter(key=obj.key, company=obj.company, active=True).update(active=False)
    obj.active = True
    obj.save()
    return "New letters now use this version."


@register
class LetterTemplates(Resource):
    key, module, model = "letter-templates", "documents", m.LetterTemplate
    help = "Placeholders such as {{ employee_name }} are filled in when a letter is issued. Letters already issued keep the version they used."
    list_fields, filters, search = ("name", "stage", "company", "version", "active", "requires_signature"), ("stage", "active", "key", "company"), ("name", "key", "body")
    company_path, shared_when_blank = "company", True
    readonly = ("version",)
    grants = {"hr_head": "all:vcudi", "hr_exec": "scope:v", "recruiter": "all:v"}
    actions = [Action("new-version", "Write a new version", new_template_version), Action("activate", "Use this version", activate_template, when=lambda t: not t.active, primary=True)]

    def clean(self, obj, user, created):
        from .letters import clean_html, clean_look

        obj.body, obj.look = clean_html(obj.body), clean_look(obj.look)
        if not created and m.Letter.objects.filter(template=obj).exists():
            old = m.LetterTemplate.objects.get(pk=obj.pk)  # a new font or colour is fine: each issued letter keeps the look it had
            if (old.subject, clean_html(old.body), old.company_id, old.key) != (obj.subject, obj.body, obj.company_id, obj.key):
                raise Problem("Letters have been issued from this version. Write a new version instead.", code=409)


def issue_letter(obj, user, data):
    from .letters import issue

    t = data["template"]
    n = issue(t.key, employee=data["employee"], user=user, draft=data["draft"], extra={"details": data["details"]} if data["details"] else None)
    return {"detail": f"{n.number} was {'saved as a draft' if data['draft'] else 'issued'}.", "open": f"/letter/{n.pk}"}


def addressee(obj, user):
    return bool(obj.employee_id and obj.employee_id == user.employee_id or obj.candidate_id and obj.candidate_id == user.candidate_id)


def sign_letter(obj, user, data):
    from .letters import sign

    if not addressee(obj, user):
        raise Problem("Only the person this letter is for can sign it online. If it was signed on paper, upload the scan.", code=403)
    sign(obj, user, data["name"])
    return "Signed."


def upload_signed(obj, user, data):
    from .access import Access
    from .letters import signed_on_paper

    if not addressee(obj, user) and not Access.of(user).can("letters", "process"):
        raise Problem("Only the person this letter is for, or HR, can do this.", code=403)
    signed_on_paper(obj, data["file"], user)
    return "Thank you. The signed letter is on record."


def issue_draft(obj, user, data):
    obj.status, obj.issued_at = "issued", timezone.now()
    obj.save()
    return "Issued."


def revoke(obj, user, data):
    obj.status = "revoked"
    obj.save()
    return "Revoked. The letter stays on record and is marked as revoked."


def received(obj, user, data):
    if obj.employee_id != user.employee_id and obj.candidate_id != user.candidate_id or not (obj.employee_id or obj.candidate_id):
        raise Problem("Only the person this letter is for can do this.", code=403)
    obj.acknowledged_at = timezone.now()
    obj.save()
    return "Thank you. Recorded."


@register
class Letters(Resource):
    key, module, model = "letters", "documents", m.Letter
    emp_path, candidate_path = "employee", "candidate"
    list_fields, filters, search = ("number", "subject", "employee", "candidate", "status", "issued_at"), ("employee", "candidate", "status", "template"), ("number", "subject", "employee__search", "candidate__name")
    date_field = "issued_at"
    exclude = ("restricted",)
    creatable = editable = deletable = False
    grants = {"employee": "own:v", "candidate": "own:v", "hr_exec": "scope:vp", "hr_head": "all:vp", "payroll": "scope:v", "recruiter": "all:v"}
    actions = [Action("issue", "Issue a letter", issue_letter, "process", [F("employee", "link", required=True, target="employees"), F("template", "link", required=True, target="letter-templates"), F("details", "longtext", "Details", help="Used where the letter has a {{ details }} placeholder."), F("draft", "bool", "Save as a draft first")], collection=True, primary=True),
               Action("issue-draft", "Issue", issue_draft, "process", when=lambda n: n.status == "draft", primary=True), Action("sign", "Sign online", sign_letter, "view", [F("name", label="Type your full name to sign", required=True)], when=lambda n: n.status == "issued", primary=True, help="Your name, the time and a check code of the text are recorded."),
               Action("upload-signed", "Upload the signed scan", upload_signed, "view", [F("file", "file", "Photo or scan of the signed letter", True)], when=lambda n: n.status == "issued", help="Print the PDF, sign it, and take a photo or scan of every page."),
               Action("revoke", "Revoke", revoke, "process", when=lambda n: n.status in ("issued", "signed"), danger=True), Action("acknowledge", "I have received this", received, "view", when=lambda n: n.status in ("issued", "signed") and not n.acknowledged_at)]

    def available_actions(self, obj, access):
        mine, hr = addressee(obj, access.user), access.can("letters", "process")
        return [a for a in super().available_actions(obj, access) if a.name not in ("sign", "upload-signed") or obj.template.requires_signature and (mine or hr and a.name == "upload-signed")]

    def restrict(self, qs, access, action):
        own = Q(employee__in=access.own_ids) if access.own_ids else Q(candidate=access.candidate_id) if access.candidate_id else Q(pk__in=[])
        shown = own & ~Q(status="draft")
        if access.beyond_own(self, action):
            others = Q(pk__isnull=False) if access.has_role("hr_head") else Q(restricted=False)  # an empty Q is dropped by “or”
            if not access.sees("salary"):
                others &= ~Q(template__key__in=PAY_LETTERS)
                if access.can("offers", "view"):
                    others |= Q(template__key="offer")
            shown |= others
        return qs.filter(shown)


# ---------------------------------------------------------------- reports and forms


@register
class Reports(Resource):
    key, module, model = "reports", "analytics", m.ReportDefinition
    help = "A report always shows each reader only the records and columns that reader may see."
    own_path = "owner"
    list_fields, filters, search = ("name", "category", "resource", "shared", "owner"), ("category", "resource", "shared", "is_view"), ("name", "category")
    grants = {"manager": "own:vcudx", "recruiter": "own:vcudx", "hr_exec": "own:vcudx", "payroll": "own:vcudx", "hr_head": "all:vcudx", "management": "own:v", "site_supervisor": "own:vcudx", "sysadmin": "own:v"}

    def own_q(self, access):
        return Q(owner=access.user) | Q(shared=True)

    def restrict(self, qs, access, action):
        if action in ("update", "delete") and not access.beyond_own(self, action):
            return qs.filter(owner=access.user)
        keys = [r.key for r in REGISTRY.values() if access.can(r) and access.beyond_own(r, "view")]
        return qs.filter(Q(resource__in=keys)).filter(Q(owner=access.user) | Q(shared=True)) if not access.has_role("hr_head") else qs.filter(resource__in=keys)

    def clean(self, obj, user, created):
        from .reports import definition, validate

        validate(definition(obj), user)
        if created:
            obj.owner = user


@register
class ReportSchedules(Resource):
    key, module, model = "report-schedules", "analytics", m.ReportSchedule
    label = "Scheduled report"
    list_fields, filters = ("report", "recipient", "frequency", "format", "next_run", "active"), ("report", "recipient", "active")
    grants = {"hr_head": "all:vcud", "manager": "own:vcud", "recruiter": "own:vcud", "hr_exec": "own:vcud", "payroll": "own:vcud", "management": "own:v", "site_supervisor": "own:vcud"}
    own_path = "recipient"

    def defaults(self, user):
        return {"recipient": user.pk}

    def own_q(self, access):
        return Q(created_by=access.user) | Q(recipient=access.user)

    def clean(self, obj, user, created):
        from .reports import definition, validate

        if obj.recipient.candidate_id:
            raise Problem("Choose a member of staff.", "recipient")
        try:
            validate(definition(obj.report), obj.recipient)
        except Problem:
            raise Problem(f"{obj.recipient} does not have permission to see this report.", "recipient")


QUESTION_TYPES = {"text", "longtext", "number", "date", "choice", "bool", "file", "note"}


@register
class CustomForms(Resource):
    key, module, model = "forms", "selfservice", m.CustomForm
    label = "HR form"
    list_fields, filters, search = ("name", "at_joining", "waiting", "signature", "version", "active"), ("active", "at_joining"), ("name",)
    readonly = ("version",)
    help = "Write a form with your own questions, and change it at any time. Answers already given keep the questions they answered."
    grants = {"employee": "own:v", "hr_exec": "scope:v", "hr_head": "all:vcud"}
    children = (("form-submissions", "form"),)
    computed = {"waiting": ("Joiners who still owe it", "int", lambda f: len(waiting(f)))}

    def clean(self, obj, user, created):
        keys = [q.get("key") for q in obj.fields if isinstance(q, dict)]
        if not keys or len(set(keys)) != len(obj.fields) or any(q.get("type") not in QUESTION_TYPES or not q.get("label") for q in obj.fields):
            raise Problem(f"Each question needs its own key, a label and a type: {', '.join(sorted(QUESTION_TYPES))}.", "fields")
        if any(q.get("fill") and q["fill"] not in FILLS for q in obj.fields) or any(q["type"] == "choice" and len(q.get("options") or []) < 2 for q in obj.fields):
            raise Problem("Give each choice at least two answers.", "fields")
        check_conditions(obj.applies_to, None)
        if not created and m.CustomForm.objects.get(pk=obj.pk).fields != obj.fields:
            obj.version += 1


@register
class FormSubmissions(Resource):
    key, module, model, workflow = "form-submissions", "selfservice", m.FormSubmission, "form"
    label = "Form answer"
    emp_path = "employee"
    list_fields, filters = ("form", "employee", "status", "signed_name", "created_at"), ("form", "employee", "status")
    grants = {"employee": "own:vc", "manager": "team:v", "hr_exec": "scope:vx", "hr_head": "all:vx"}

    def clean(self, obj, user, created):
        from ai.ocr import hide_numbers

        out = {}
        if created:
            obj.questions, obj.version = obj.form.fields, obj.form.version
            if user.employee_id and not obj.form.active:
                raise Problem("This form is no longer used.", "form")
        for q in obj.questions or obj.form.fields:
            if q["type"] == "note":
                continue
            v = (obj.answers or {}).get(q["key"])
            if isinstance(v, str):
                v = hide_numbers(v)[:5000]  # a full Aadhaar number is never kept
            if v not in (None, "") and q["type"] == "file":
                d = m.Document.objects.filter(pk=v if str(v).isdigit() else 0).first()
                if not d or d.created_by_id != user.pk and v != (m.FormSubmission.objects.filter(pk=obj.pk).values_list("answers", flat=True).first() or {}).get(q["key"]):
                    raise Problem(f"Upload the file for {q['label']} again.", q["key"])
            if v in (None, "") and q.get("required"):
                raise Problem(f"{q['label']} is required.", q["key"])
            if v not in (None, "") and q["type"] == "choice" and v not in q.get("options", []):
                raise Problem(f"Choose one of the options for {q['label']}.", q["key"])
            out[q["key"]] = v
        obj.answers = out
        if obj.form.signature:
            if len(obj.signed_name.strip()) < 3:
                raise Problem("Type your full name to sign.", "signed_name")
            obj.signed_at = obj.signed_at or timezone.now()

    def saved(self, obj, user, created):
        ids = [obj.answers.get(q["key"]) for q in obj.questions if q["type"] == "file" and obj.answers.get(q["key"])]
        m.Document.objects.filter(pk__in=ids, owner_resource="").update(owner_resource="form-submissions", owner_id=obj.pk, employee=obj.employee)


wf.workflow("form", "HR form", "form-submissions", lambda o: {q["label"]: o.answers.get(q["key"], "") for q in o.questions or o.form.fields if q["type"] not in ("note", "file")})


# ---------------------------------------------------------------- settings, integrations, guides, monitoring

simple("settings", m.Setting, "platform", {"sysadmin": "all:vcu", "hr_head": "all:vcu"}, search=("key", "description"), natural_key=("key",), list_fields=("key", "description", "value"), ordering=("key",), deletable=False)


def test_connector(obj, user, data):
    from .connectors import test

    r = test(obj)
    if not r["ok"]:
        raise Problem(r["detail"])
    return r["detail"]


def store_secret(obj, user, data):
    obj.secret = data["secret"].strip()
    obj.status = "not_connected"
    obj.save()
    return "Saved. Now test the connection."


@register
class Connectors(Resource):
    key, module, model = "connectors", "platform", m.Connector
    label = "Integration"
    help = "A connection counts as connected only after its test has passed."
    list_fields, filters = ("name", "kind", "enabled", "status", "last_checked", "last_error"), ("kind", "status", "enabled")
    exclude = ("secret",)
    grants = {"sysadmin": "all:vcudp", "hr_head": "all:v", "recruiter": "all:v"}
    children = (("connector-logs", "connector"),)
    computed = {"has_secret": ("Secret saved", "bool", lambda c: bool(c.secret))}
    actions = [Action("test", "Test connection", test_connector, "process", primary=True), Action("secret", "Save the secret", store_secret, "process", [F("secret", "secret", required=True, help="It is encrypted and never shown again.")])]

    def restrict(self, qs, access, action):
        return qs

    def clean(self, obj, user, created):
        from .connectors import ADAPTERS

        if obj.kind not in ADAPTERS:
            raise Problem(f"Choose one of: {', '.join(ADAPTERS)}.", "kind")
        if not isinstance(obj.config, dict):
            raise Problem("The settings must be a set of names and values.", "config")
        if not created:
            old = m.Connector.objects.get(pk=obj.pk)
            strip = {"posted"}
            obj.config = {**{k: v for k, v in obj.config.items() if k not in strip}, **{k: old.config[k] for k in strip if k in old.config}}
            if {k: v for k, v in old.config.items() if k not in strip} != {k: v for k, v in obj.config.items() if k not in strip}:
                obj.status = "not_connected"


def retry_log(obj, user, data):
    from .connectors import deliver

    log = deliver(obj.connector, obj.operation, obj.payload, obj)
    return "Delivered." if log.status == "ok" else f"It failed again: {log.response}"


simple("connector-logs", m.ConnectorLog, "platform", {"sysadmin": "all:vp"}, label="Integration log", creatable=False, editable=False, deletable=False, filters=("connector", "status", "direction", "operation"), list_fields=("at", "connector", "direction", "operation", "status", "attempts", "response"), date_field="at",
       exclude=("payload",), actions=[Action("retry", "Try again", retry_log, "process", when=lambda x: x.direction == "out" and x.status != "ok")])

simple("guides", m.Guide, "platform", {"employee": "own:v", "candidate": "own:v", "hr_head": "all:vcudi", "sysadmin": "all:vcudi"}, label="Help guide", search=("title", "purpose", "keywords", "steps"), filters=("screen", "role", "published"), list_fields=("title", "screen", "role", "published"),
       saved=lambda self, o, u, c: index_guide(o))


def index_guide(o):
    from ai.rag import index_later

    index_later("guides", o.pk)


simple("monitoring", m.MonitoringParameter, "analytics", {"hr_head": "all:vcudx", "management": "all:v", "hr_exec": "own:v", "payroll": "own:v"}, label="Monitoring parameter", own_path="owner", search=("name",), filters=("frequency", "status", "owner"), list_fields=("name", "frequency", "target", "actual", "status", "owner", "due_date"))


# ---------------------------------------------------------------- audit and data protection


@register
class AuditTrail(Resource):
    key, module, model = "audit", "platform", m.AuditLog
    label = "Audit entry"
    label_plural = "Audit log"
    help = "Every change, in order. Entries cannot be edited or deleted. You see entries only for records you may see."
    list_fields, filters, search, date_field = ("at", "user", "action", "model", "label", "source", "ip"), ("user", "action", "model", "object_id", "source"), ("label", "object_id"), "at"
    creatable = editable = deletable = False
    grants = {"hr_head": "all:vx", "sysadmin": "all:vx", "hr_exec": "scope:v", "payroll": "scope:v"}

    def restrict(self, qs, access, action):
        if not access.has_role("hr_head"):
            qs = qs.filter(restricted=False)
            # Company-limited roles look at a record's own history; the whole log would show other companies.
            if not any(a["key"] == "sysadmin" for a in access.assignments):
                return qs.filter(user=access.user)
        models = [r.model._meta.label for r in REGISTRY.values() if access.can(r) and access.beyond_own(r, "view")]
        return qs.filter(Q(model__in=models) | Q(model="system") | Q(user=access.user))

    def out(self, obj, access, names=None):
        d = super().out(obj, access, names)
        if "changes" in d:
            r = next((r for r in REGISTRY.values() if r.model._meta.label == obj.model), None)
            hidden = r.hidden_fields(access) if r else set()
            d["changes"] = {k: v for k, v in obj.changes.items() if k not in hidden}
        return d


def complete_request(obj, user, data):
    from . import privacy

    if obj.kind == "erasure":
        n = privacy.erase(obj.employee, user)
        obj.outcome = f"{n} records removed. {data['outcome']}"
    elif obj.kind == "withdraw_consent":
        from workforce.models import FaceTemplate

        n = FaceTemplate.objects.filter(employee=obj.employee).delete()[0]
        obj.outcome = f"Face data removed: {'yes' if n else 'there was none'}. {data['outcome']}"
    else:
        if not data["outcome"]:
            raise Problem("Say what was done.", "outcome")
        obj.outcome = data["outcome"]
    obj.status = "completed"
    obj.save()
    from .notify import notify, users_of

    notify(users_of([obj.employee]), "Your data request is complete", obj.outcome, f"/r/data-requests/{obj.pk}", "privacy")
    return obj.outcome


def decline_request(obj, user, data):
    obj.status, obj.outcome = "declined", data["reason"]
    obj.save()
    return "Declined, with the reason."


@register
class DataRequests(Resource):
    key, module, model, emp_path = "data-requests", "platform", m.DataRequest, "employee"
    label = "Data protection request"
    help = "Ask for a copy, a correction or the removal of your personal data, or withdraw a consent."
    list_fields, filters, date_field = ("employee", "kind", "status", "due", "created_at"), ("kind", "status", "employee"), "due"
    readonly = ("status", "outcome", "due")
    editable = deletable = False
    grants = {"employee": "own:vc", "hr_head": "all:vcp"}
    actions = [Action("complete", "Complete", complete_request, "process", [F("outcome", "longtext", "What was done")], when=lambda o: o.status == "open", primary=True, help="For erasure and consent, this removes the data now."),
               Action("decline", "Decline", decline_request, "process", [F("reason", "longtext", required=True)], when=lambda o: o.status == "open")]

    def clean(self, obj, user, created):
        from .privacy import due_date

        obj.due = obj.due or due_date()

    def saved(self, obj, user, created):
        from .access import users_with_role
        from .notify import notify

        if created:
            notify(users_with_role("hr_head"), f"Data request from {obj.employee}", obj.get_kind_display(), f"/r/data-requests/{obj.pk}", "privacy")


def preview_rule(obj, user, data):
    from .privacy import due

    return f"This would remove {due(obj, timezone.localdate()).count()} records today."


simple("retention-rules", m.RetentionRule, "platform", {"hr_head": "all:vcudp", "sysadmin": "all:v"}, label="Retention rule", list_fields=("name", "target", "keep_months", "legal_basis", "active", "last_run", "last_count"), actions=[Action("preview", "See what would be removed", preview_rule, "process")])

