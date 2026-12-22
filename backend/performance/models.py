import uuid

from django.db import models
from django.utils import timezone

from core.fields import Money, Qty, choices
from core.models import Base, Requestable
from people.models import EmployeeChild


class Kra(Base):
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    department = models.ForeignKey("org.Department", models.CASCADE, null=True, blank=True)


class Kpi(Base):
    kra = models.ForeignKey(Kra, models.CASCADE, related_name="kpis")
    name = models.CharField(max_length=150)
    unit = models.CharField(max_length=30, default="%")
    higher_is_better = models.BooleanField(default=True)
    designation = models.ForeignKey("org.Designation", models.CASCADE, null=True, blank=True)


class ReviewCycle(Base):
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=20, choices=choices("monthly", "quarterly", "half_yearly", "annual"), default="annual")
    company = models.ForeignKey("org.Company", models.CASCADE, null=True, blank=True)
    start = models.DateField()
    end = models.DateField()
    self_due = models.DateField()
    manager_due = models.DateField()
    status = models.CharField(max_length=20, choices=choices("planned", "active", "calibration", "closed"), default="planned", editable=False)
    increment_guide = models.JSONField(default=dict, blank=True, help_text="Suggested increment percent for each rating.")


class Goal(EmployeeChild):
    title = models.CharField(max_length=200)
    level = models.CharField(max_length=15, choices=choices("organisation", "department", "individual"), default="individual")
    parent = models.ForeignKey("self", models.SET_NULL, null=True, blank=True, related_name="children")
    cycle = models.ForeignKey(ReviewCycle, models.CASCADE, related_name="goals")
    kpi = models.ForeignKey(Kpi, models.SET_NULL, null=True, blank=True)
    target = Qty(max_digits=14)
    achieved = Qty(max_digits=14)
    weight = models.PositiveIntegerField(default=20, help_text="Percent of the total score.")
    due = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=choices("proposed", "agreed", "completed", "dropped"), default="proposed")
    midyear_note = models.TextField(blank=True)

    @property
    def score(self):
        if not self.target:
            return 0
        ratio = float(self.achieved / self.target) if not self.kpi or self.kpi.higher_is_better else float(self.target / self.achieved) if self.achieved else 1
        return round(min(ratio, 1.2) * 100, 1)


class Appraisal(EmployeeChild):
    STAGES = choices("self", "manager", "calibration", "approval", "completed")
    cycle = models.ForeignKey(ReviewCycle, models.CASCADE, related_name="appraisals")
    reviewer = models.ForeignKey("people.Employee", models.SET_NULL, null=True, blank=True, related_name="+")
    stage = models.CharField(max_length=20, choices=STAGES, default="self", editable=False, db_index=True)
    self_comment = models.TextField(blank=True)
    self_rating = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True)
    midyear_comment = models.TextField(blank=True)
    manager_comment = models.TextField(blank=True)
    manager_rating = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True)
    goal_score = Qty(null=True, blank=True, editable=False)
    final_rating = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True, editable=False)
    calibration_note = models.TextField(blank=True)
    recommended_increment = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, help_text="Percent. A person must approve it.")
    promotion_recommended = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta(Base.Meta):
        unique_together = [("employee", "cycle")]

    def __str__(self):
        return f"{self.cycle} appraisal of {self.employee}"


class Feedback(Base):
    """Peer and 360-degree feedback. The person being reviewed sees the content without the name."""

    appraisal = models.ForeignKey(Appraisal, models.CASCADE, related_name="feedback")
    giver = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    relation = models.CharField(max_length=20, choices=choices("peer", "report", "stakeholder", "manager"), default="peer")
    rating = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True)
    strengths = models.TextField(blank=True)
    improvements = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True, editable=False)

    def __str__(self):
        return f"Feedback on {self.appraisal}"


class ImprovementPlan(EmployeeChild):
    start = models.DateField()
    end = models.DateField()
    goals = models.TextField()
    support = models.TextField(blank=True)
    review_notes = models.TextField(blank=True)
    outcome = models.CharField(max_length=20, choices=choices("in_progress", "improved", "extended", "not_improved"), default="in_progress")

    def __str__(self):
        return f"Improvement plan for {self.employee}"


# ---------------------------------------------------------------- learning


class Trainer(Base):
    name = models.CharField(max_length=120)
    employee = models.ForeignKey("people.Employee", models.SET_NULL, null=True, blank=True, related_name="+")
    vendor = models.CharField(max_length=150, blank=True)
    expertise = models.CharField(max_length=250, blank=True)
    phone = models.CharField(max_length=20, blank=True)


class Course(Base):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=150)
    kind = models.CharField(max_length=20, choices=choices("classroom", "online", "on_the_job"), default="classroom")
    category = models.CharField(max_length=20, choices=choices("safety", "compliance", "technical", "behavioural", "induction"), default="technical")
    description = models.TextField(blank=True)
    hours = Qty(default=1)
    mandatory = models.BooleanField(default=False)
    applies_to = models.JSONField(default=list, blank=True, help_text="Conditions on the employee, for mandatory courses.")
    validity_months = models.PositiveIntegerField(default=0, help_text="0 means the certificate does not expire.")
    pass_percent = models.PositiveIntegerField(default=60)
    skill = models.ForeignKey("performance.Skill", models.SET_NULL, null=True, blank=True)
    active = models.BooleanField(default=True)


class Lesson(Base):
    course = models.ForeignKey(Course, models.CASCADE, related_name="lessons")
    order = models.PositiveIntegerField(default=1)
    title = models.CharField(max_length=150)
    body = models.TextField(blank=True)
    video_url = models.URLField(blank=True)
    file = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta(Base.Meta):
        ordering = ["course", "order"]


class Question(Base):
    course = models.ForeignKey(Course, models.CASCADE, related_name="questions")
    text = models.TextField()
    options = models.JSONField(default=list)
    answer = models.PositiveSmallIntegerField(help_text="Position of the right option, starting at 0.")

    def __str__(self):
        return self.text[:60]


class TrainingSession(Base):
    course = models.ForeignKey(Course, models.PROTECT, related_name="sessions")
    company = models.ForeignKey("org.Company", models.CASCADE, null=True, blank=True)
    site = models.ForeignKey("org.Site", models.SET_NULL, null=True, blank=True)
    trainer = models.ForeignKey(Trainer, models.SET_NULL, null=True, blank=True)
    start = models.DateField()
    end = models.DateField()
    place = models.CharField(max_length=200, blank=True)
    seats = models.PositiveIntegerField(default=30)
    budget = Money()
    actual_cost = Money()
    status = models.CharField(max_length=20, choices=choices("planned", "completed", "cancelled"), default="planned")

    def __str__(self):
        return f"{self.course} {self.start:%d %b %Y}"


class Enrolment(Requestable):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="enrolments")
    course = models.ForeignKey(Course, models.PROTECT, related_name="enrolments")
    session = models.ForeignKey(TrainingSession, models.SET_NULL, null=True, blank=True, related_name="enrolments")
    due = models.DateField(null=True, blank=True)
    attended = models.BooleanField(null=True, blank=True)
    lessons_done = models.JSONField(default=list, editable=False)
    pre_score = Qty(null=True, blank=True)
    post_score = Qty(null=True, blank=True)
    feedback_rating = models.PositiveSmallIntegerField(null=True, blank=True)
    feedback = models.TextField(blank=True)
    effectiveness = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Manager's rating three months later, 1 to 5.")
    completed_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField(null=True, blank=True, db_index=True)
    certificate_number = models.CharField(max_length=40, blank=True, editable=False)

    def __str__(self):
        return f"{self.course} for {self.employee}"

    def certify(self):
        self.certificate_number = self.certificate_number or f"C{uuid.uuid4().hex[:10].upper()}"


# ---------------------------------------------------------------- skills, careers, succession


class Skill(Base):
    name = models.CharField(max_length=120, unique=True)
    kind = models.CharField(max_length=20, choices=choices("technical", "behavioural"), default="technical")


class CompetencyRequirement(Base):
    designation = models.ForeignKey("org.Designation", models.CASCADE)
    skill = models.ForeignKey(Skill, models.CASCADE)
    level = models.PositiveSmallIntegerField(default=3, help_text="1 to 5")

    class Meta(Base.Meta):
        unique_together = [("designation", "skill")]

    def __str__(self):
        return f"{self.designation}: {self.skill} at {self.level}"


class EmployeeSkill(EmployeeChild):
    skill = models.ForeignKey(Skill, models.CASCADE)
    level = models.PositiveSmallIntegerField(default=1, help_text="1 to 5")
    assessed_on = models.DateField(default=timezone.localdate)
    verified = models.BooleanField(default=False)

    class Meta(Base.Meta):
        unique_together = [("employee", "skill")]

    def __str__(self):
        return f"{self.skill} at {self.level}"


class Certification(EmployeeChild):
    name = models.CharField(max_length=150)
    issuer = models.CharField(max_length=150, blank=True)
    number = models.CharField(max_length=80, blank=True)
    issued_on = models.DateField()
    expires_on = models.DateField(null=True, blank=True, db_index=True)
    file = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")


class CareerPath(Base):
    name = models.CharField(max_length=150)
    from_designation = models.ForeignKey("org.Designation", models.CASCADE, related_name="+")
    to_designation = models.ForeignKey("org.Designation", models.CASCADE, related_name="+")
    min_service_months = models.PositiveIntegerField(default=24)
    min_rating = models.DecimalField(max_digits=3, decimal_places=1, default=3)
    notes = models.TextField(blank=True)


class DevelopmentPlan(EmployeeChild):
    goal = models.CharField(max_length=250)
    skill = models.ForeignKey(Skill, models.SET_NULL, null=True, blank=True)
    actions = models.TextField()
    due = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=choices("planned", "in_progress", "done"), default="planned")

    def __str__(self):
        return self.goal


class TalentReview(EmployeeChild):
    reviewed_on = models.DateField(default=timezone.localdate)
    performance = models.PositiveSmallIntegerField(help_text="1 low, 2 medium, 3 high")
    potential = models.PositiveSmallIntegerField(help_text="1 low, 2 medium, 3 high")
    high_potential = models.BooleanField(default=False)
    flight_risk = models.CharField(max_length=10, choices=choices("low", "medium", "high"), default="low")
    retention_action = models.TextField(blank=True)

    def __str__(self):
        return f"Talent review of {self.employee}"


class Successor(Base):
    position = models.ForeignKey("org.Position", models.CASCADE, related_name="successors")
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    readiness = models.CharField(max_length=20, choices=[("now", "Ready now"), ("1_year", "Ready in a year"), ("2_years", "Ready in two years or more")])
    rank = models.PositiveSmallIntegerField(default=1)
    gaps = models.TextField(blank=True)

    def __str__(self):
        return f"{self.employee} for {self.position}"


# ---------------------------------------------------------------- recognition


class AwardCategory(Base):
    name = models.CharField(max_length=120)
    frequency = models.CharField(max_length=20, choices=choices("monthly", "quarterly", "annual"), default="monthly")
    criteria = models.JSONField(default=list, help_text="A list of criterion and weight. Weights add up to 100.")
    department = models.ForeignKey("org.Department", models.SET_NULL, null=True, blank=True)
    reward_amount = Money()
    active = models.BooleanField(default=True)


class AwardNomination(Requestable):
    category = models.ForeignKey(AwardCategory, models.PROTECT, related_name="nominations")
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="awards")
    nominated_by = models.ForeignKey("people.Employee", models.SET_NULL, null=True, blank=True, related_name="+", editable=False)
    period = models.CharField(max_length=30)
    reason = models.TextField()
    evidence = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")
    score = Qty(null=True, blank=True, editable=False)
    announced_at = models.DateTimeField(null=True, blank=True, editable=False)

    def __str__(self):
        return f"{self.category} for {self.employee}"


class AwardScore(Base):
    nomination = models.ForeignKey(AwardNomination, models.CASCADE, related_name="scores")
    judge = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    scores = models.JSONField(default=dict)
    comment = models.TextField(blank=True)

    class Meta(Base.Meta):
        unique_together = [("nomination", "judge")]

    def __str__(self):
        return f"Score by {self.judge}"
