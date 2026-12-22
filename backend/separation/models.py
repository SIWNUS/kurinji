from django.db import models
from django.utils import timezone

from core.fields import choices
from core.models import Requestable


class ExitCase(Requestable):
    KINDS = choices("resignation", "retirement", "termination", "contract_expiry", "death", "abandonment", "redundancy")
    employee = models.ForeignKey("people.Employee", models.PROTECT, related_name="exits")
    kind = models.CharField(max_length=20, choices=KINDS, default="resignation")
    notice_given_on = models.DateField(default=timezone.localdate)
    notice_days = models.PositiveIntegerField(default=0, editable=False)
    requested_last_day = models.DateField(null=True, blank=True)
    last_day = models.DateField(null=True, blank=True, help_text="Confirmed last working day.")
    waive_shortfall = models.BooleanField(default=False, help_text="Do not recover pay for unserved notice.")
    reason = models.CharField(max_length=30, choices=choices("better_opportunity", "compensation", "manager", "relocation", "health", "family", "studies", "work_conditions", "retirement", "other"), default="other")
    details = models.TextField(blank=True)
    withdrawal_requested = models.BooleanField(default=False, editable=False)
    retention_offer = models.TextField(blank=True)
    retention_outcome = models.CharField(max_length=20, choices=choices("not_held", "retained", "leaving"), default="not_held")
    interview = models.JSONField(default=dict, blank=True)
    interview_on = models.DateField(null=True, blank=True)
    access_revoked_at = models.DateTimeField(null=True, blank=True, editable=False)
    completed_on = models.DateField(null=True, blank=True, editable=False)

    def __str__(self):
        return f"{self.get_kind_display()} of {self.employee}"
