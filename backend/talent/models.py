import uuid

from django.db import models
from django.utils import timezone
from django.utils.text import slugify

from core.fields import Money, choices
from core.models import Base, Requestable


class Requisition(Requestable):
    title = models.CharField(max_length=150)
    company = models.ForeignKey("org.Company", models.PROTECT)
    site = models.ForeignKey("org.Site", models.PROTECT)
    department = models.ForeignKey("org.Department", models.PROTECT)
    designation = models.ForeignKey("org.Designation", models.PROTECT)
    openings = models.PositiveIntegerField(default=1)
    reason = models.CharField(max_length=20, choices=choices("new_position", "replacement", "additional"), default="new_position")
    replaces = models.ForeignKey("people.Employee", models.SET_NULL, null=True, blank=True, related_name="+")
    needed_by = models.DateField(null=True, blank=True)
    budget_ctc = Money(help_text="Yearly cost to company for each opening.")
    justification = models.TextField(blank=True)
    requested_by = models.ForeignKey("people.Employee", models.SET_NULL, null=True, blank=True, related_name="+", editable=False)
    approved_on = models.DateField(null=True, blank=True, editable=False)

    def __str__(self):
        return self.title


class JobDescription(Base):
    title = models.CharField(max_length=150)
    designation = models.ForeignKey("org.Designation", models.SET_NULL, null=True, blank=True)
    summary = models.TextField()
    responsibilities = models.TextField(blank=True)
    requirements = models.TextField(blank=True)
    skills = models.JSONField(default=list, blank=True)
    min_experience = models.DecimalField(max_digits=4, decimal_places=1, default=0)


class Job(Base):
    """A posting. It comes from an approved requisition."""

    requisition = models.ForeignKey(Requisition, models.PROTECT, null=True, blank=True, related_name="jobs")
    description = models.ForeignKey(JobDescription, models.PROTECT, null=True, blank=True)
    title = models.CharField(max_length=150)
    slug = models.SlugField(max_length=180, unique=True, editable=False)
    company = models.ForeignKey("org.Company", models.PROTECT)
    site = models.ForeignKey("org.Site", models.PROTECT)
    department = models.ForeignKey("org.Department", models.PROTECT)
    openings = models.PositiveIntegerField(default=1)
    employment_type = models.CharField(max_length=20, choices=[("FULL_TIME", "Full time"), ("PART_TIME", "Part time"), ("CONTRACTOR", "Contract"), ("TEMPORARY", "Temporary"), ("INTERN", "Internship or apprenticeship")], default="FULL_TIME")
    body = models.TextField(help_text="Shown to candidates.")
    skills = models.JSONField(default=list, blank=True)
    min_experience = models.DecimalField(max_digits=4, decimal_places=1, default=0)
    salary_min = Money(null=True, blank=True)
    salary_max = Money(null=True, blank=True)
    show_salary = models.BooleanField(default=False)
    internal = models.BooleanField(default=True, help_text="Show on the internal job board.")
    external = models.BooleanField(default=True, help_text="Show on the careers site and feeds.")
    needs_projects = models.BooleanField(default=False, verbose_name="Ask for proof of projects", help_text="For software and design jobs. Without a working project link the project score is 0.")
    criteria = models.JSONField(default=dict, editable=False)
    status = models.CharField(max_length=20, choices=choices("draft", "open", "on_hold", "filled", "closed"), default="draft", db_index=True)
    posted_on = models.DateField(null=True, blank=True)
    closes_on = models.DateField(null=True, blank=True)
    recruiter = models.ForeignKey("core.User", models.SET_NULL, null=True, blank=True, related_name="+")
    promotion_criteria = models.TextField(blank=True, help_text="Who may apply from inside the company.")

    def __str__(self):
        return self.title

    def save(self, *a, **k):
        if not self.slug:
            self.slug = f"{slugify(self.title)[:150]}-{uuid.uuid4().hex[:8]}"
        if self.status == "open" and not self.posted_on:
            self.posted_on = timezone.localdate()
        super().save(*a, **k)


class Agency(Base):
    name = models.CharField(max_length=150)
    contact = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    fee_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    agreement_end = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=True)


class Candidate(Base):
    name = models.CharField(max_length=150)
    email = models.EmailField(db_index=True)
    phone = models.CharField(max_length=20, blank=True)
    location = models.CharField(max_length=120, blank=True)
    experience_years = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    current_employer = models.CharField(max_length=150, blank=True)
    current_ctc = Money(null=True, blank=True)
    expected_ctc = Money(null=True, blank=True)
    notice_days = models.PositiveIntegerField(null=True, blank=True)
    skills = models.JSONField(default=list, blank=True)
    qualifications = models.TextField(blank=True)
    resume = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")
    resume_text = models.TextField(blank=True, editable=False)
    resume_links = models.JSONField(default=list, editable=False)
    source = models.CharField(max_length=20, choices=choices("careers_site", "referral", "agency", "job_portal", "direct", "internal", "import"), default="direct")
    agency = models.ForeignKey(Agency, models.SET_NULL, null=True, blank=True)
    referred_by = models.ForeignKey("people.Employee", models.SET_NULL, null=True, blank=True, related_name="+")
    employee = models.ForeignKey("people.Employee", models.SET_NULL, null=True, blank=True, related_name="+", editable=False)
    consent_at = models.DateTimeField(null=True, blank=True, editable=False)
    talent_pool = models.BooleanField(default=False)
    pool_note = models.CharField(max_length=250, blank=True)


STAGES = choices("applied", "screening", "shortlisted", "assessment", "interview", "hr_interview", "selected", "offered", "hired", "rejected", "withdrawn")


class Application(Base):
    job = models.ForeignKey(Job, models.PROTECT, related_name="applications")
    candidate = models.ForeignKey(Candidate, models.CASCADE, related_name="applications")
    reference = models.CharField(max_length=20, unique=True, editable=False)
    stage = models.CharField(max_length=20, choices=STAGES, default="applied", db_index=True)
    stage_since = models.DateTimeField(default=timezone.now, editable=False)
    applied_on = models.DateField(default=timezone.localdate, editable=False)
    cover_note = models.TextField(blank=True)
    channel = models.CharField(max_length=60, blank=True, editable=False, help_text="The site this application came through.")
    answers = models.JSONField(default=dict, editable=False, verbose_name="Given on the form")
    screening_note = models.TextField(blank=True)
    eligible = models.BooleanField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=30, choices=choices("not_eligible", "skills", "experience", "salary", "position_filled", "failed_assessment", "failed_verification", "candidate_declined", "other"), blank=True)
    rejection_note = models.TextField(blank=True)
    shortlisted_on = models.DateField(null=True, blank=True, editable=False)
    selected_on = models.DateField(null=True, blank=True, editable=False)

    class Meta(Base.Meta):
        unique_together = [("job", "candidate")]

    def __str__(self):
        return f"{self.candidate} for {self.job}"

    def save(self, *a, **k):
        if not self.reference:
            self.reference = f"A{uuid.uuid4().hex[:9].upper()}"
        super().save(*a, **k)


class StageChange(models.Model):
    AUDIT = False
    application = models.ForeignKey(Application, models.CASCADE, related_name="history")
    at = models.DateTimeField(auto_now_add=True)
    by = models.ForeignKey("core.User", models.SET_NULL, null=True, related_name="+")
    old = models.CharField(max_length=20)
    new = models.CharField(max_length=20)
    note = models.TextField(blank=True)


class Screening(models.Model):
    """What the software found about one application. It advises. Only a person moves or rejects anybody."""

    AUDIT = False
    application = models.OneToOneField(Application, models.CASCADE, related_name="screening")
    status = models.CharField(max_length=20, choices=choices("checking", "done"), default="checking")
    score = models.PositiveSmallIntegerField(null=True, db_index=True)
    match = models.PositiveSmallIntegerField(null=True)
    proof = models.PositiveSmallIntegerField(null=True)
    advice = models.CharField(max_length=20, choices=[("strong", "Strong"), ("possible", "Possible"), ("weak", "Weak"), ("look", "Look yourself"), ("turn_down", "Turn down")], default="look")
    reasons = models.JSONField(default=list)
    requirements = models.JSONField(default=list)
    differences = models.JSONField(default=list)
    links = models.JSONField(default=list)
    by = models.CharField(max_length=10, default="words")
    note = models.CharField(max_length=300, blank=True)
    checked_at = models.DateTimeField(null=True)
    next_check = models.DateTimeField(null=True, db_index=True)


class Interview(Base):
    application = models.ForeignKey(Application, models.CASCADE, related_name="interviews")
    round = models.CharField(max_length=20, choices=choices("technical", "manager", "hr", "panel", "final"), default="technical")
    starts_at = models.DateTimeField()
    minutes = models.PositiveIntegerField(default=45)
    mode = models.CharField(max_length=20, choices=choices("in_person", "video", "phone"), default="in_person")
    place = models.CharField(max_length=250, blank=True, help_text="Room or meeting link.")
    panel: models.ManyToManyField = models.ManyToManyField("people.Employee", related_name="interviews")
    status = models.CharField(max_length=20, choices=choices("scheduled", "completed", "cancelled", "no_show"), default="scheduled")
    reply = models.CharField(max_length=20, choices=choices("waiting", "accepted", "declined", "other_time"), default="waiting", editable=False, verbose_name="Candidate's answer")
    reply_note = models.CharField(max_length=300, blank=True, editable=False)
    replied_at = models.DateTimeField(null=True, blank=True, editable=False)

    def __str__(self):
        return f"{self.get_round_display()} interview: {self.application}"


class Scorecard(Base):
    interview = models.ForeignKey(Interview, models.CASCADE, related_name="scorecards")
    interviewer = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    scores = models.JSONField(default=dict, help_text="Criterion and score from 1 to 5.")
    strengths = models.TextField(blank=True)
    concerns = models.TextField(blank=True)
    salary_discussion = models.TextField(blank=True)
    recommendation = models.CharField(max_length=20, choices=choices("strong_yes", "yes", "no", "strong_no"))

    class Meta(Base.Meta):
        unique_together = [("interview", "interviewer")]

    @property
    def average(self):
        vals = [float(v) for v in self.scores.values() if str(v).replace(".", "", 1).isdigit()]
        return round(sum(vals) / len(vals), 2) if vals else None

    def __str__(self):
        return f"Scorecard by {self.interviewer}"


class CandidateAssessment(Base):
    application = models.ForeignKey(Application, models.CASCADE, related_name="assessments")
    name = models.CharField(max_length=150)
    taken_on = models.DateField()
    score = models.DecimalField(max_digits=6, decimal_places=2)
    max_score = models.DecimalField(max_digits=6, decimal_places=2, default=100)
    pass_score = models.DecimalField(max_digits=6, decimal_places=2, default=50)
    remarks = models.TextField(blank=True)


class RecruitmentCost(Base):
    job = models.ForeignKey(Job, models.CASCADE, related_name="costs")
    agency = models.ForeignKey(Agency, models.SET_NULL, null=True, blank=True)
    kind = models.CharField(max_length=20, choices=choices("agency_fee", "advertising", "travel", "assessment", "other"))
    amount = Money()
    date = models.DateField(default=timezone.localdate)
    invoice_number = models.CharField(max_length=60, blank=True)
    paid_on = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"{self.get_kind_display()} for {self.job}"


class Offer(Requestable):
    application = models.ForeignKey(Application, models.PROTECT, related_name="offers")
    version = models.PositiveIntegerField(default=1, editable=False)
    revises = models.ForeignKey("self", models.SET_NULL, null=True, blank=True, related_name="+", editable=False)
    designation = models.ForeignKey("org.Designation", models.PROTECT)
    grade = models.ForeignKey("org.Grade", models.PROTECT, null=True, blank=True)
    category = models.ForeignKey("org.EmployeeCategory", models.PROTECT)
    manager = models.ForeignKey("people.Employee", models.PROTECT, null=True, blank=True, related_name="+")
    structure = models.ForeignKey("payroll.SalaryStructure", models.PROTECT)
    annual_ctc = Money()
    breakup = models.JSONField(default=list, editable=False)
    over_budget = Money(editable=False, default=0, help_text="Yearly amount above the budget of the requisition.")
    joining_on = models.DateField()
    expires_on = models.DateField()
    response = models.CharField(max_length=20, choices=choices("not_sent", "sent", "accepted", "declined", "withdrawn", "expired", "superseded"), default="not_sent", editable=False)
    sent_at = models.DateTimeField(null=True, blank=True, editable=False)
    responded_at = models.DateTimeField(null=True, blank=True, editable=False)
    accepted_name = models.CharField(max_length=150, blank=True, editable=False)
    response_note = models.TextField(blank=True)
    letter = models.ForeignKey("core.Letter", models.SET_NULL, null=True, blank=True, editable=False)

    def __str__(self):
        return f"Offer v{self.version} to {self.application.candidate}"


class Verification(Base):
    application = models.ForeignKey(Application, models.CASCADE, related_name="verifications")
    kind = models.CharField(max_length=20, choices=choices("employment", "education", "identity", "reference", "medical", "police"))
    contact = models.CharField(max_length=200, blank=True, help_text="Referee, former employer or clinic.")
    status = models.CharField(max_length=20, choices=choices("pending", "clear", "discrepancy", "not_applicable"), default="pending")
    findings = models.TextField(blank=True)
    completed_on = models.DateField(null=True, blank=True)
    document = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")

    def __str__(self):
        return f"{self.get_kind_display()} check: {self.application}"


class CandidateDocument(Base):
    candidate = models.ForeignKey(Candidate, models.CASCADE, related_name="documents")
    type = models.ForeignKey("org.DocumentType", models.PROTECT)
    file = models.ForeignKey("core.Document", models.PROTECT, related_name="+")
    status = models.CharField(max_length=20, choices=choices("submitted", "verified", "rejected"), default="submitted")
    remarks = models.CharField(max_length=250, blank=True)

    def __str__(self):
        return f"{self.type} of {self.candidate}"
