import uuid
from decimal import Decimal

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.db import models
from django.utils import timezone

from .fields import EncryptedField, Qty, choices


def choices_of(model, field) -> list:
    """The choices of a field of another model, so that they are written once."""
    return list(model._meta.get_field(field).choices or [])


class Base(models.Model):
    AUDIT = True
    RESTRICTED = False  # audit rows of restricted models are visible only to the HR head

    created_at = models.DateTimeField(auto_now_add=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True, editable=False)
    created_by = models.ForeignKey("core.User", models.SET_NULL, null=True, blank=True, editable=False, related_name="+")

    class Meta:
        abstract = True
        ordering = ["-id"]

    def __str__(self):
        return str(getattr(self, "name", None) or getattr(self, "title", None) or f"{self._meta.verbose_name} {self.pk}")


REQUEST_STATUS = choices("draft", "pending", "approved", "returned", "rejected", "withdrawn", "cancelled")


class Requestable(Base):
    """Anything that goes through the workflow engine."""

    status = models.CharField(max_length=20, choices=REQUEST_STATUS, default="draft", db_index=True)

    class Meta(Base.Meta):
        abstract = True


# ---------------------------------------------------------------- users and permissions


class UserManager(BaseUserManager):
    def create_user(self, username, password=None, **extra):
        user = self.model(username=self.normalise(username), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    create_superuser = create_user

    @staticmethod
    def normalise(name):
        return (name or "").strip().lower()

    def get_by_natural_key(self, username):
        return self.get(username=self.normalise(username))


class User(AbstractBaseUser):
    """Signs in with an email address or, for workers without one, an employee code."""

    username = models.CharField(max_length=150, unique=True)
    email = models.EmailField(blank=True)
    full_name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)
    language = models.CharField(max_length=5, choices=[("en", "English"), ("ta", "தமிழ்"), ("hi", "हिन्दी")], default="en")
    employee = models.OneToOneField("people.Employee", models.SET_NULL, null=True, blank=True, related_name="user")
    candidate = models.OneToOneField("talent.Candidate", models.SET_NULL, null=True, blank=True, related_name="user")
    must_change_password = models.BooleanField(default=False)
    mfa_secret = EncryptedField(blank=True, default="")
    mfa_enabled = models.BooleanField(default=False)
    oidc_subject = models.CharField(max_length=255, blank=True, db_index=True)
    preferences = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["full_name"]
    AUDIT = True
    RESTRICTED = False
    objects = UserManager()

    def __str__(self):
        return self.full_name or self.username


class Role(Base):
    key = models.SlugField(unique=True)
    name = models.CharField(max_length=80)
    description = models.TextField(blank=True)
    is_system = models.BooleanField(default=False, editable=False)

    class Meta(Base.Meta):
        ordering = ["id"]


SCOPES = [("own", "Own records"), ("direct", "Direct reports only"), ("team", "Direct and indirect reports"), ("department", "Departments they head"), ("site", "Assigned sites"),
          ("scope", "Assigned companies and sites"), ("all", "Everything")]


class RolePermission(Base):
    role = models.ForeignKey(Role, models.CASCADE, related_name="permissions")
    resource = models.CharField(max_length=80, db_index=True)
    action = models.CharField(max_length=20)
    scope = models.CharField(max_length=10, choices=SCOPES)

    class Meta(Base.Meta):
        unique_together = [("role", "resource", "action")]

    def __str__(self):
        return f"{self.role_id}:{self.resource}:{self.action}"


class UserRole(Base):
    user = models.ForeignKey(User, models.CASCADE, related_name="user_roles")
    role = models.ForeignKey(Role, models.PROTECT, related_name="members")
    all_companies = models.BooleanField(default=False)
    companies: models.ManyToManyField = models.ManyToManyField("org.Company", blank=True, related_name="+")
    sites: models.ManyToManyField = models.ManyToManyField("org.Site", blank=True, related_name="+", help_text="Leave empty for every site of the chosen companies.")

    class Meta(Base.Meta):
        unique_together = [("user", "role")]

    def __str__(self):
        return f"{self.user} as {self.role}"


class UserSession(models.Model):
    AUDIT = False
    user = models.ForeignKey(User, models.CASCADE, related_name="sessions")
    session_key = models.CharField(max_length=60, unique=True)
    ip = models.CharField(max_length=45, blank=True)
    agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(null=True, blank=True)


# ---------------------------------------------------------------- audit


class AuditLog(models.Model):
    """Append-only. A database trigger rejects updates and deletes."""

    AUDIT = False
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(User, models.DO_NOTHING, null=True, db_constraint=False, related_name="+")
    action = models.CharField(max_length=40)
    model = models.CharField(max_length=80, db_index=True)
    object_id = models.CharField(max_length=40, db_index=True)
    label = models.CharField(max_length=200, blank=True)
    changes = models.JSONField(default=dict)
    ip = models.CharField(max_length=45, blank=True)
    agent = models.CharField(max_length=200, blank=True)
    source = models.CharField(max_length=30, default="web")
    restricted = models.BooleanField(default=False, db_index=True)

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["model", "object_id"])]


# ---------------------------------------------------------------- workflow


class WorkflowDefinition(Base):
    key = models.CharField(max_length=60, db_index=True, help_text="The kind of request, for example leave or claim.")
    name = models.CharField(max_length=120)
    company = models.ForeignKey("org.Company", models.CASCADE, null=True, blank=True, help_text="Leave empty for every company.")
    conditions = models.JSONField(default=list, blank=True, help_text="Use this workflow only when every condition matches.")
    priority = models.PositiveIntegerField(default=100, help_text="Lower numbers are tried first.")
    active = models.BooleanField(default=True)

    class Meta(Base.Meta):
        ordering = ["key", "priority", "id"]


APPROVERS = [("manager", "Reporting manager"), ("manager2", "Manager's manager"), ("department_head", "Department head"),
             ("role", "Anyone with a role"), ("person", "A named person")]


class WorkflowStep(Base):
    definition = models.ForeignKey(WorkflowDefinition, models.CASCADE, related_name="steps")
    order = models.PositiveIntegerField(default=1)
    name = models.CharField(max_length=80)
    approver_type = models.CharField(max_length=20, choices=APPROVERS)
    role = models.ForeignKey(Role, models.PROTECT, null=True, blank=True)
    person = models.ForeignKey(User, models.PROTECT, null=True, blank=True, related_name="+")
    conditions = models.JSONField(default=list, blank=True, help_text="Skip this step unless every condition matches.")
    sla_hours = models.PositiveIntegerField(default=48)
    escalate_to = models.ForeignKey(Role, models.SET_NULL, null=True, blank=True, related_name="+", help_text="Who can also act once the time limit passes. Empty means the approver's manager.")

    class Meta(Base.Meta):
        ordering = ["definition", "order"]


class WorkflowInstance(Base):
    key = models.CharField(max_length=60, db_index=True)
    definition = models.ForeignKey(WorkflowDefinition, models.PROTECT, null=True)
    resource = models.CharField(max_length=80)
    object_id = models.BigIntegerField()
    title = models.CharField(max_length=250)
    summary = models.JSONField(default=list)
    requester = models.ForeignKey(User, models.PROTECT, null=True, related_name="requests")
    subject = models.ForeignKey("people.Employee", models.CASCADE, null=True, related_name="+")
    status = models.CharField(max_length=20, choices=choices("pending", "approved", "returned", "rejected", "withdrawn"), default="pending", db_index=True)
    finished_at = models.DateTimeField(null=True)
    restricted = models.BooleanField(default=False)

    class Meta(Base.Meta):
        indexes = [models.Index(fields=["resource", "object_id"])]


class WorkflowTask(models.Model):
    AUDIT = False
    instance = models.ForeignKey(WorkflowInstance, models.CASCADE, related_name="tasks")
    step = models.ForeignKey(WorkflowStep, models.SET_NULL, null=True)
    order = models.PositiveIntegerField()
    name = models.CharField(max_length=80)
    candidates = models.ManyToManyField(User, related_name="tasks")
    status = models.CharField(max_length=20, choices=choices("waiting", "open", "approved", "returned", "rejected", "skipped"), default="waiting", db_index=True)
    note = models.CharField(max_length=300, blank=True, help_text="Why it went to these people, for example a manager who has left.")
    due_at = models.DateTimeField(null=True)
    escalated_at = models.DateTimeField(null=True)
    acted_by = models.ForeignKey(User, models.PROTECT, null=True, related_name="+")
    on_behalf_of = models.ForeignKey(User, models.PROTECT, null=True, related_name="+")
    acted_at = models.DateTimeField(null=True)
    comment = models.TextField(blank=True)

    class Meta:
        ordering = ["instance", "order", "id"]


class Delegation(Base):
    delegator = models.ForeignKey(User, models.CASCADE, related_name="delegations_given")
    delegate = models.ForeignKey(User, models.CASCADE, related_name="delegations_received")
    start = models.DateField()
    end = models.DateField()
    workflow_keys = models.JSONField(default=list, blank=True, help_text="Leave empty for every kind of request.")
    reason = models.CharField(max_length=200, blank=True)
    active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.delegator} to {self.delegate}"


# ---------------------------------------------------------------- notifications and automation


class Notification(models.Model):
    AUDIT = False
    user = models.ForeignKey(User, models.CASCADE, related_name="notifications")
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    url = models.CharField(max_length=300, blank=True)
    category = models.CharField(max_length=40, default="general")
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    channels = models.JSONField(default=dict)

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["user", "read_at"])]


class PushSubscription(models.Model):
    AUDIT = False
    user = models.ForeignKey(User, models.CASCADE)
    endpoint = models.TextField(unique=True)
    keys = models.JSONField()


class AutomationRule(Base):
    key = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=150)
    trigger = models.CharField(max_length=60, db_index=True)
    offset_days = models.IntegerField(default=0, help_text="For date triggers: days before the date. Negative means days after it.")
    repeat_days = models.PositiveIntegerField(default=0, help_text="Repeat every so many days until it is dealt with. 0 means once.")
    conditions = models.JSONField(default=list, blank=True)
    action = models.CharField(max_length=60)
    recipients = models.JSONField(default=list, blank=True)
    subject = models.CharField(max_length=200, blank=True)
    message = models.TextField(blank=True)
    escalate_after_days = models.PositiveIntegerField(default=0)
    escalate_to = models.JSONField(default=list, blank=True)
    active = models.BooleanField(default=True)

    class Meta(Base.Meta):
        ordering = ["id"]


class AutomationRun(models.Model):
    AUDIT = False
    rule = models.ForeignKey(AutomationRule, models.CASCADE, related_name="runs")
    at = models.DateTimeField(auto_now_add=True)
    model = models.CharField(max_length=80)
    object_id = models.CharField(max_length=40)
    label = models.CharField(max_length=200, blank=True)
    dedupe = models.CharField(max_length=200, db_index=True)
    ok = models.BooleanField(default=True)
    detail = models.TextField(blank=True)
    escalated_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-id"]


# ---------------------------------------------------------------- documents and letters


def document_path(doc, filename):
    from .db import in_practice

    ext = filename.rsplit(".", 1)[-1].lower()[:8]
    return f"{'practice' if in_practice() else 'live'}/{timezone.now():%Y/%m}/{uuid.uuid4().hex}.{ext}"


class Document(Base):
    name = models.CharField(max_length=200)
    file = models.FileField(upload_to=document_path, max_length=300)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField(default=0)
    sha256 = models.CharField(max_length=64, db_index=True)
    employee = models.ForeignKey("people.Employee", models.CASCADE, null=True, blank=True, related_name="+")
    owner_resource = models.CharField(max_length=80, blank=True)
    owner_id = models.BigIntegerField(null=True, blank=True)
    retain_until = models.DateField(null=True, blank=True)


class LetterTemplate(Base):
    key = models.SlugField(max_length=60)
    name = models.CharField(max_length=120)
    stage = models.CharField(max_length=40, blank=True)
    subject = models.CharField(max_length=200)
    body = models.TextField(help_text="HTML with placeholders such as {{ employee_name }}.")
    version = models.PositiveIntegerField(default=1)
    active = models.BooleanField(default=True)
    requires_signature = models.BooleanField(default=True)
    company = models.ForeignKey("org.Company", models.CASCADE, null=True, blank=True, related_name="+", help_text="Only for this company. Empty means every company without a template of its own.")
    look = models.JSONField(default=dict, blank=True, help_text="Font, size and colours.")

    class Meta(Base.Meta):
        unique_together = [("key", "version")]
        ordering = ["stage", "name", "-version"]

    def __str__(self):
        return f"{self.name} v{self.version}"


class Letter(Base):
    template = models.ForeignKey(LetterTemplate, models.PROTECT)
    employee = models.ForeignKey("people.Employee", models.CASCADE, null=True, blank=True, related_name="letters")
    candidate = models.ForeignKey("talent.Candidate", models.CASCADE, null=True, blank=True, related_name="letters")
    number = models.CharField(max_length=40, unique=True)
    subject = models.CharField(max_length=200)
    html = models.TextField()
    status = models.CharField(max_length=20, choices=choices("draft", "issued", "signed", "revoked"), default="draft")
    issued_at = models.DateTimeField(null=True, blank=True)
    signed_by = models.ForeignKey(User, models.SET_NULL, null=True, blank=True, related_name="+")
    signature_name = models.CharField(max_length=120, blank=True)
    signature_hash = models.CharField(max_length=64, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    signed_at = models.DateTimeField(null=True, blank=True)
    signed_copy = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+", help_text="The scan, if it was signed on paper.")
    look = models.JSONField(default=dict, blank=True)
    restricted = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.number} {self.subject}"


# ---------------------------------------------------------------- reports, import, forms


class ReportDefinition(Base):
    name = models.CharField(max_length=150)
    category = models.CharField(max_length=40, default="Custom")
    resource = models.CharField(max_length=80)
    columns = models.JSONField(default=list)
    filters = models.JSONField(default=list, blank=True)
    group_by = models.JSONField(default=list, blank=True)
    aggregates = models.JSONField(default=list, blank=True)
    sort = models.CharField(max_length=80, blank=True)
    owner = models.ForeignKey(User, models.CASCADE, null=True, blank=True, related_name="reports", editable=False)
    shared = models.BooleanField(default=False, help_text="Others see the report, but only the rows and columns they are allowed to see.")
    is_view = models.BooleanField(default=False, help_text="A saved view of a list screen.")

    class Meta(Base.Meta):
        ordering = ["category", "name"]


class ReportSchedule(Base):
    report = models.ForeignKey(ReportDefinition, models.CASCADE, related_name="schedules")
    recipient = models.ForeignKey(User, models.CASCADE, related_name="+", help_text="The report runs with this person's permissions.")
    frequency = models.CharField(max_length=20, choices=choices("daily", "weekly", "monthly", "quarterly", "yearly"))
    format = models.CharField(max_length=5, choices=[("xlsx", "Excel"), ("csv", "CSV"), ("pdf", "PDF")], default="xlsx")
    next_run = models.DateField(default=timezone.localdate)
    last_run = models.DateTimeField(null=True, blank=True, editable=False)
    active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.report} ({self.frequency})"


class ImportJob(Base):
    kind = models.CharField(max_length=80)
    filename = models.CharField(max_length=200)
    headers = models.JSONField(default=list)
    rows = models.JSONField(default=list)
    mapping = models.JSONField(default=dict)
    options = models.JSONField(default=dict)
    status = models.CharField(max_length=20, choices=choices("uploaded", "checked", "committed", "failed"), default="uploaded")
    errors = models.JSONField(default=list)
    result = models.JSONField(default=dict)
    AUDIT = False


class CustomForm(Base):
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    fields = models.JSONField(default=list, help_text="A list of questions: key, label, type, required and options.")
    needs_approval = models.BooleanField(default=False)
    at_joining = models.BooleanField(default=False, verbose_name="Every new joiner must fill it in")
    applies_to = models.JSONField(default=list, blank=True, help_text="Only for joiners who match.")
    signature = models.BooleanField(default=False, verbose_name="Must be signed")
    basis = models.CharField(max_length=250, blank=True, verbose_name="Why it is needed", help_text="For example the law and rule that asks for it.")
    version = models.PositiveIntegerField(default=1)
    active = models.BooleanField(default=True)


class FormSubmission(Requestable):
    form = models.ForeignKey(CustomForm, models.PROTECT, related_name="submissions")
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    answers = models.JSONField(default=dict)
    questions = models.JSONField(default=list, editable=False, help_text="The questions as they were when it was filled in.")
    version = models.PositiveIntegerField(default=1, editable=False)
    signed_name = models.CharField(max_length=120, blank=True)
    signed_at = models.DateTimeField(null=True, blank=True, editable=False)

    def __str__(self):
        return f"{self.form} from {self.employee}"


class Checklist(Base):
    """A set of tasks for people in several departments: onboarding, exit clearance, handover."""

    kind = models.CharField(max_length=30, choices=choices("pre_joining", "onboarding", "exit_clearance", "handover", "other"))
    title = models.CharField(max_length=200)
    employee = models.ForeignKey("people.Employee", models.CASCADE, null=True, blank=True, related_name="checklists")
    candidate = models.ForeignKey("talent.Candidate", models.CASCADE, null=True, blank=True, related_name="checklists")
    due = models.DateField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    @property
    def progress(self):
        items = list(self.items.all())
        return round(100 * sum(i.status in ("done", "not_applicable") for i in items) / len(items)) if items else 100


class ChecklistTemplateItem(Base):
    kind = models.CharField(max_length=30, choices=choices_of(Checklist, "kind"))
    title = models.CharField(max_length=200)
    department = models.CharField(max_length=30, choices=choices("hr", "it", "admin", "ehs", "finance", "stores", "manager", "employee", "candidate"))
    due_offset = models.IntegerField(default=0, help_text="Days after the start date.")
    mandatory = models.BooleanField(default=True)
    applies_to = models.JSONField(default=list, blank=True, help_text="Conditions on the employee.")
    order = models.PositiveIntegerField(default=1)
    active = models.BooleanField(default=True)

    class Meta(Base.Meta):
        ordering = ["kind", "order", "id"]


class ChecklistItem(Base):
    checklist = models.ForeignKey(Checklist, models.CASCADE, related_name="items")
    title = models.CharField(max_length=200)
    department = models.CharField(max_length=30, choices=choices_of(ChecklistTemplateItem, "department"))
    assignee = models.ForeignKey(User, models.SET_NULL, null=True, blank=True, related_name="+")
    due = models.DateField(null=True, blank=True)
    mandatory = models.BooleanField(default=True)
    status = models.CharField(max_length=20, choices=choices("open", "done", "not_applicable"), default="open")
    recovery_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal(0), help_text="Dues to recover, for exit clearance.")
    remarks = models.TextField(blank=True)
    document = models.ForeignKey(Document, models.SET_NULL, null=True, blank=True, related_name="+")
    done_by = models.ForeignKey(User, models.SET_NULL, null=True, blank=True, related_name="+", editable=False)
    done_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta(Base.Meta):
        ordering = ["checklist", "id"]


# ---------------------------------------------------------------- settings, integrations, guides, monitoring


class Setting(Base):
    key = models.SlugField(max_length=80, unique=True)
    value = models.JSONField(default=dict)
    description = models.CharField(max_length=300, blank=True)

    def __str__(self):
        return self.key


class Connector(Base):
    kind = models.CharField(max_length=40)
    name = models.CharField(max_length=100)
    config = models.JSONField(default=dict, blank=True)
    secret = EncryptedField(blank=True, default="")
    enabled = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=choices("not_connected", "connected", "error"), default="not_connected", editable=False)
    last_checked = models.DateTimeField(null=True, blank=True, editable=False)
    last_error = models.TextField(blank=True, editable=False)


class ConnectorLog(models.Model):
    AUDIT = False
    connector = models.ForeignKey(Connector, models.CASCADE, related_name="logs")
    at = models.DateTimeField(auto_now_add=True)
    direction = models.CharField(max_length=5, choices=[("out", "Outgoing"), ("in", "Incoming")], default="out")
    operation = models.CharField(max_length=60)
    payload = models.JSONField(default=dict)
    response = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=choices("ok", "failed", "retrying", "given_up"), db_index=True)
    attempts = models.PositiveIntegerField(default=1)
    next_retry = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]


class Guide(Base):
    """The help panel for one screen, editable without code. Also indexed for the chatbot."""

    screen = models.CharField(max_length=100, db_index=True)
    role = models.ForeignKey(Role, models.CASCADE, null=True, blank=True, help_text="Leave empty for every role.")
    title = models.CharField(max_length=150)
    purpose = models.TextField()
    steps = models.JSONField(default=list)
    mistakes = models.JSONField(default=list, blank=True)
    highlights = models.JSONField(default=list, blank=True, help_text="Show me: a list of control names and what to say about each.")
    keywords = models.CharField(max_length=300, blank=True)
    published = models.BooleanField(default=True)

    class Meta(Base.Meta):
        ordering = ["title"]


class SetupTask(models.Model):
    AUDIT = False
    user = models.ForeignKey(User, models.CASCADE, related_name="setup_tasks")
    key = models.CharField(max_length=60)
    done_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "key")]


class MonitoringParameter(Base):
    name = models.CharField(max_length=150)
    kpi = models.CharField(max_length=60, blank=True)
    frequency = models.CharField(max_length=30, choices=choices("daily", "weekly", "monthly", "quarterly", "half_yearly", "annual"))
    owner = models.ForeignKey(User, models.SET_NULL, null=True, blank=True, related_name="+")
    escalate_to = models.ForeignKey(User, models.SET_NULL, null=True, blank=True, related_name="+")
    target = Qty(null=True, blank=True, max_digits=12)
    higher_is_better = models.BooleanField(default=True)
    actual = Qty(null=True, blank=True, max_digits=14, editable=False)
    measured_at = models.DateTimeField(null=True, blank=True, editable=False)
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=choices("not_measured", "on_target", "below_target", "overdue"), default="not_measured", editable=False)
    escalated_at = models.DateTimeField(null=True, blank=True, editable=False)
    active = models.BooleanField(default=True)


class DataRequest(Base):
    """Requests under India's data protection law: access, correction, erasure."""

    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    kind = models.CharField(max_length=20, choices=choices("export", "correction", "erasure", "withdraw_consent"))
    detail = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=choices("open", "completed", "declined"), default="open")
    outcome = models.TextField(blank=True)
    due = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"{self.kind} for {self.employee}"


class RetentionRule(Base):
    name = models.CharField(max_length=120)
    target = models.CharField(max_length=40, choices=choices("documents_of_leavers", "rejected_candidates", "attendance_photos", "face_templates_of_leavers", "notifications"))
    keep_months = models.PositiveIntegerField(default=96)
    legal_basis = models.CharField(max_length=250, blank=True)
    active = models.BooleanField(default=False, help_text="Nothing is deleted until you turn this on.")
    last_run = models.DateTimeField(null=True, blank=True, editable=False)
    last_count = models.PositiveIntegerField(default=0, editable=False)
