from django.db import models

from core.fields import choices
from core.models import Base


class TicketCategory(Base):
    name = models.CharField(max_length=80)
    area = models.CharField(max_length=20, choices=choices("payroll", "attendance", "leave", "documents", "benefits", "it", "other"), default="other")
    owner_role = models.ForeignKey("core.Role", models.SET_NULL, null=True, blank=True)
    owner = models.ForeignKey("core.User", models.SET_NULL, null=True, blank=True, related_name="+")
    respond_hours = models.PositiveIntegerField(default=8)
    resolve_hours = models.PositiveIntegerField(default=48)


class Ticket(Base):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="tickets")
    category = models.ForeignKey(TicketCategory, models.PROTECT)
    subject = models.CharField(max_length=200)
    description = models.TextField()
    priority = models.CharField(max_length=10, choices=choices("low", "normal", "high"), default="normal")
    status = models.CharField(max_length=20, choices=choices("open", "in_progress", "waiting", "resolved", "closed"), default="open", db_index=True)
    assignee = models.ForeignKey("core.User", models.SET_NULL, null=True, blank=True, related_name="+")
    attachment = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")
    respond_by = models.DateTimeField(null=True, editable=False)
    resolve_by = models.DateTimeField(null=True, editable=False)
    first_response_at = models.DateTimeField(null=True, editable=False)
    resolved_at = models.DateTimeField(null=True, editable=False)
    escalated_at = models.DateTimeField(null=True, editable=False)
    rating = models.PositiveSmallIntegerField(null=True, blank=True)

    def __str__(self):
        return f"#{self.pk} {self.subject}"


class TicketMessage(Base):
    ticket = models.ForeignKey(Ticket, models.CASCADE, related_name="messages")
    body = models.TextField()
    internal = models.BooleanField(default=False, help_text="Only HR sees this note.")
    attachment = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta(Base.Meta):
        ordering = ["id"]


class Case(Base):
    """Grievances, workplace complaints and disciplinary cases.

    Visible only to the person who raised a grievance, the assigned investigator and the HR head.
    """

    RESTRICTED = True
    kind = models.CharField(max_length=20, choices=choices("grievance", "complaint", "disciplinary"), default="grievance")
    title = models.CharField(max_length=200)
    description = models.TextField()
    raised_by = models.ForeignKey("people.Employee", models.PROTECT, related_name="+", null=True, blank=True)
    about = models.ForeignKey("people.Employee", models.PROTECT, related_name="+", null=True, blank=True)
    investigator = models.ForeignKey("core.User", models.PROTECT, null=True, blank=True, related_name="+")
    status = models.CharField(max_length=20, choices=choices("open", "investigating", "decided", "appealed", "closed"), default="open")
    incident_on = models.DateField(null=True, blank=True)
    due = models.DateField(null=True, blank=True)
    decision = models.TextField(blank=True)
    action = models.CharField(max_length=20, choices=choices("none", "counselling", "warning", "suspension", "termination", "other"), blank=True)
    decided_by = models.ForeignKey("core.User", models.PROTECT, null=True, blank=True, related_name="+", editable=False)
    decided_on = models.DateField(null=True, blank=True, editable=False)
    appeal = models.TextField(blank=True, editable=False)
    appeal_outcome = models.TextField(blank=True)
    closed_on = models.DateField(null=True, blank=True, editable=False)
    acknowledged_at = models.DateTimeField(null=True, blank=True, editable=False)

    def __str__(self):
        return f"Case {self.pk}"


class CaseEntry(Base):
    RESTRICTED = True
    case = models.ForeignKey(Case, models.CASCADE, related_name="entries")
    kind = models.CharField(max_length=20, choices=choices("evidence", "statement", "finding", "show_cause", "warning", "response", "note"))
    body = models.TextField()
    file = models.ForeignKey("core.Document", models.PROTECT, null=True, blank=True, related_name="+")
    respond_by = models.DateField(null=True, blank=True)

    class Meta(Base.Meta):
        ordering = ["id"]

    def __str__(self):
        return f"{self.get_kind_display()} on case {self.case_id}"


class CaseNotice(Base):
    """What the person a disciplinary case is about receives. It shows the notice, never the case file."""

    RESTRICTED = True
    case = models.ForeignKey(Case, models.CASCADE, related_name="notices")
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    kind = models.CharField(max_length=20, choices=choices("show_cause", "warning", "decision"))
    body = models.TextField()
    letter = models.ForeignKey("core.Letter", models.SET_NULL, null=True, blank=True, editable=False)
    respond_by = models.DateField(null=True, blank=True)
    response = models.TextField(blank=True)
    responded_at = models.DateTimeField(null=True, blank=True, editable=False)

    def __str__(self):
        return f"{self.get_kind_display()} notice {self.pk}"
