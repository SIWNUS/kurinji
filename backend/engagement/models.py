from django.db import models
from django.utils import timezone

from core.fields import choices
from core.models import Base


class Audience(Base):
    """Who something is for. Empty lists mean everyone."""

    companies: models.ManyToManyField = models.ManyToManyField("org.Company", blank=True, related_name="+")
    sites: models.ManyToManyField = models.ManyToManyField("org.Site", blank=True, related_name="+")
    departments: models.ManyToManyField = models.ManyToManyField("org.Department", blank=True, related_name="+")

    class Meta(Base.Meta):
        abstract = True


class Announcement(Audience):
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=20, choices=choices("circular", "announcement", "broadcast", "celebration", "award"), default="announcement")
    body = models.TextField()
    publish_on = models.DateField(default=timezone.localdate)
    expires_on = models.DateField(null=True, blank=True)
    needs_acknowledgement = models.BooleanField(default=False)
    attachment = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")
    published = models.BooleanField(default=False)


class Acknowledgement(Base):
    announcement = models.ForeignKey(Announcement, models.CASCADE, related_name="acknowledgements")
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")

    class Meta(Base.Meta):
        unique_together = [("announcement", "employee")]


class Survey(Audience):
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=20, choices=choices("engagement", "satisfaction", "pulse", "exit"), default="engagement")
    intro = models.TextField(blank=True)
    questions = models.JSONField(default=list, help_text="A list of key, text, type (scale, choice or text) and options.")
    anonymous = models.BooleanField(default=True)
    opens_on = models.DateField()
    closes_on = models.DateField()
    status = models.CharField(max_length=20, choices=choices("draft", "open", "closed"), default="draft")


class SurveyResponse(models.Model):
    """For an anonymous survey the employee is not stored; only SurveyParticipation records who answered."""

    AUDIT = False
    survey = models.ForeignKey(Survey, models.CASCADE, related_name="responses")
    employee = models.ForeignKey("people.Employee", models.SET_NULL, null=True, related_name="+")
    company = models.ForeignKey("org.Company", models.SET_NULL, null=True, related_name="+")
    answers = models.JSONField(default=dict)
    submitted_on = models.DateField(default=timezone.localdate)


class SurveyParticipation(models.Model):
    AUDIT = False
    survey = models.ForeignKey(Survey, models.CASCADE, related_name="participation")
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")

    class Meta:
        unique_together = [("survey", "employee")]


class Suggestion(Base):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    title = models.CharField(max_length=200)
    body = models.TextField()
    category = models.CharField(max_length=20, choices=choices("safety", "cost", "process", "workplace", "other"), default="process")
    status = models.CharField(max_length=20, choices=choices("new", "under_review", "accepted", "implemented", "declined"), default="new")
    reply = models.TextField(blank=True)


class Event(Audience):
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    starts_at = models.DateTimeField()
    place = models.CharField(max_length=200, blank=True)
    capacity = models.PositiveIntegerField(default=0)


class EventRsvp(Base):
    event = models.ForeignKey(Event, models.CASCADE, related_name="rsvps")
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    going = models.BooleanField(default=True)
    attended = models.BooleanField(null=True, blank=True)

    class Meta(Base.Meta):
        unique_together = [("event", "employee")]


class Article(Base):
    """HR knowledge base."""

    title = models.CharField(max_length=200)
    category = models.CharField(max_length=60, default="General")
    body = models.TextField()
    language = models.CharField(max_length=5, choices=[("en", "English"), ("ta", "Tamil"), ("hi", "Hindi")], default="en")
    published = models.BooleanField(default=True)
