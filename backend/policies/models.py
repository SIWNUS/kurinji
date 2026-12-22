from django.db import models

from core.models import Requestable
from engagement.models import Audience


class Policy(Audience, Requestable):
    code = models.CharField(max_length=30)
    title = models.CharField(max_length=200)
    category = models.CharField(max_length=60, default="General")
    version = models.PositiveIntegerField(default=1, editable=False)
    summary = models.TextField(blank=True)
    body = models.TextField(help_text="Use # for headings. Answers from the assistant cite these headings.")
    change_note = models.TextField(blank=True)
    effective_from = models.DateField()
    review_on = models.DateField(null=True, blank=True)
    needs_acknowledgement = models.BooleanField(default=True)
    acknowledge_days = models.PositiveIntegerField(default=14)
    published = models.BooleanField(default=False, editable=False)
    published_at = models.DateTimeField(null=True, blank=True, editable=False)
    superseded = models.BooleanField(default=False, editable=False)

    class Meta(Requestable.Meta):
        unique_together = [("code", "version")]
        verbose_name_plural = "policies"

    def __str__(self):
        return f"{self.title} v{self.version}"


class PolicyAcknowledgement(models.Model):
    AUDIT = False
    policy = models.ForeignKey(Policy, models.CASCADE, related_name="acknowledgements")
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    at = models.DateTimeField(auto_now_add=True)
    ip = models.CharField(max_length=45, blank=True)

    class Meta:
        unique_together = [("policy", "employee")]
