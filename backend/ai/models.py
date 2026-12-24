from django.db import models
from pgvector.django import VectorField

from core.fields import EncryptedField, choices
from core.models import Base

PROVIDERS = [("anthropic", "Anthropic"), ("openai", "OpenAI"), ("gemini", "Google Gemini"), ("compatible", "OpenAI-compatible endpoint")]
FEATURES = [("chat", "HR assistant"), ("summary", "Summaries"), ("resume", "Resume parsing and matching"), ("job_text", "Job description drafts"), ("exam", "Exam questions"),
            ("report", "Reports in plain language"), ("ocr", "Reading images"), ("checks", "Data checks"), ("embedding", "Policy search")]


class AiKey(Base):
    provider = models.CharField(max_length=20, choices=PROVIDERS)
    name = models.CharField(max_length=80)
    user = models.ForeignKey("core.User", models.CASCADE, null=True, blank=True, related_name="+", help_text="Empty for the company key.")
    secret = EncryptedField()
    base_url = models.URLField(blank=True)
    active = models.BooleanField(default=True)
    last_tested = models.DateTimeField(null=True, blank=True)
    last_result = models.CharField(max_length=250, blank=True)


class AiFeature(Base):
    feature = models.CharField(max_length=20, choices=FEATURES, unique=True)
    key = models.ForeignKey(AiKey, models.SET_NULL, null=True, blank=True)
    model = models.CharField(max_length=120, blank=True)
    enabled = models.BooleanField(default=True)
    monthly_calls = models.PositiveIntegerField(default=5000)
    monthly_tokens = models.PositiveBigIntegerField(default=5_000_000)

    def __str__(self):
        return self.get_feature_display()


class AiUsage(models.Model):
    AUDIT = False
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey("core.User", models.SET_NULL, null=True, related_name="+")
    feature = models.CharField(max_length=20, db_index=True)
    provider = models.CharField(max_length=20)
    model = models.CharField(max_length=120)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    ok = models.BooleanField(default=True)
    error = models.CharField(max_length=250, blank=True)
    ms = models.PositiveIntegerField(default=0)


class Chunk(models.Model):
    """A section of a policy, circular or article, with who may read it stored beside the text."""

    AUDIT = False
    source = models.CharField(max_length=40)
    source_id = models.BigIntegerField()
    title = models.CharField(max_length=250)
    section = models.CharField(max_length=250, blank=True)
    text = models.TextField()
    roles = models.JSONField(default=list)
    companies = models.JSONField(default=list)
    sites = models.JSONField(default=list)
    departments = models.JSONField(default=list)
    embedding = VectorField(null=True)
    embedding_model = models.CharField(max_length=60, default="local")

    class Meta:
        indexes = [models.Index(fields=["source", "source_id"])]


class Conversation(Base):
    AUDIT = False
    user = models.ForeignKey("core.User", models.CASCADE, related_name="+")
    title = models.CharField(max_length=150, blank=True)
    ticket = models.ForeignKey("relations.Ticket", models.SET_NULL, null=True, blank=True)


class Message(models.Model):
    AUDIT = False
    conversation = models.ForeignKey(Conversation, models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10)
    text = models.TextField()
    data = models.JSONField(default=dict)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class Summary(Base):
    AUDIT = False
    resource = models.CharField(max_length=80)
    object_id = models.CharField(max_length=60)
    text = models.TextField()
    model = models.CharField(max_length=120)
    user = models.ForeignKey("core.User", models.CASCADE, related_name="+")


class OcrJob(Base):
    document = models.ForeignKey("core.Document", models.CASCADE, related_name="+")
    kind = models.CharField(max_length=20, choices=choices("resume", "identity", "education", "bill", "form"))
    adapter = models.CharField(max_length=20)
    text = models.TextField(blank=True)
    extracted = models.JSONField(default=dict)
    corrected = models.JSONField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=choices("to_review", "saved", "failed"), default="to_review")
    error = models.CharField(max_length=250, blank=True)
