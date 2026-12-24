from django.db import models
from django.utils import timezone

from core.fields import EncryptedField, Money, choices, mask
from core.models import Base, Requestable


class Employee(Base):
    """Personal data plus a snapshot of the current job. The history lives in JobRecord."""

    STATUS = choices("pre_joining", "active", "on_notice", "separated")
    code = models.CharField(max_length=30, unique=True)
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default="active", db_index=True)
    gender = models.CharField(max_length=20, choices=choices("female", "male", "other", "not_stated"), default="not_stated")
    birth_date = models.DateField(null=True, blank=True)
    marital_status = models.CharField(max_length=20, choices=choices("single", "married", "other", "not_stated"), default="not_stated")
    blood_group = models.CharField(max_length=5, blank=True)
    disability = models.BooleanField(default=False, help_text="Used for the ESI wage limit.")
    photo = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")
    work_email = models.EmailField(blank=True)
    personal_email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    current_address = models.TextField(blank=True)
    permanent_address = models.TextField(blank=True)
    joined_on = models.DateField(db_index=True)
    group_joined_on = models.DateField(null=True, blank=True, help_text="Start of continuous service in the group, if earlier.")
    left_on = models.DateField(null=True, blank=True, db_index=True)
    probation_end = models.DateField(null=True, blank=True)
    confirmed_on = models.DateField(null=True, blank=True)
    appointed_on = models.DateField(null=True, blank=True, help_text="The day the appointment letter was signed.")
    previous = models.ForeignKey("self", models.SET_NULL, null=True, blank=True, related_name="rehires", help_text="The earlier employment of a rehired person.")
    rehire_eligible = models.BooleanField(default=True)
    rehire_note = models.CharField(max_length=250, blank=True)
    # snapshot of the current JobRecord, maintained by people.services
    company = models.ForeignKey("org.Company", models.PROTECT, related_name="employees")
    site = models.ForeignKey("org.Site", models.PROTECT, related_name="employees")
    department = models.ForeignKey("org.Department", models.PROTECT, null=True, blank=True, related_name="employees")
    designation = models.ForeignKey("org.Designation", models.PROTECT, null=True, blank=True)
    grade = models.ForeignKey("org.Grade", models.PROTECT, null=True, blank=True)
    category = models.ForeignKey("org.EmployeeCategory", models.PROTECT)
    manager = models.ForeignKey("self", models.SET_NULL, null=True, blank=True, related_name="reports")
    functional_manager = models.ForeignKey("self", models.SET_NULL, null=True, blank=True, related_name="+")
    cost_centre = models.ForeignKey("org.CostCentre", models.SET_NULL, null=True, blank=True)
    project = models.ForeignKey("org.Project", models.SET_NULL, null=True, blank=True)
    pay_cycle = models.ForeignKey("payroll.PayCycle", models.PROTECT, null=True, blank=True)
    holiday_calendar = models.ForeignKey("org.HolidayCalendar", models.SET_NULL, null=True, blank=True)
    contractor = models.ForeignKey("contractors.Contractor", models.PROTECT, null=True, blank=True, related_name="workers")
    buddy = models.ForeignKey("self", models.SET_NULL, null=True, blank=True, related_name="+")
    # statutory identity
    pan = EncryptedField(blank=True, default="")
    uan = EncryptedField(blank=True, default="")
    pf_number = models.CharField(max_length=30, blank=True)
    esi_number = models.CharField(max_length=20, blank=True)
    aadhaar_last4 = models.CharField(max_length=4, blank=True, help_text="Only the last four digits are stored.")
    pf_member = models.BooleanField(default=True, help_text="Already a provident fund member, so stays covered above the wage limit.")
    pf_on_full_wages = models.BooleanField(default=False, help_text="Contributes on wages above the limit by joint option.")
    eps_member = models.BooleanField(default=True)
    tax_regime = models.CharField(max_length=5, choices=[("new", "New regime"), ("old", "Old regime")], default="new")
    pay_hold = models.BooleanField(default=False)
    search = models.CharField(max_length=300, blank=True, editable=False, db_index=True)

    class Meta(Base.Meta):
        ordering = ["code"]
        indexes = [models.Index(fields=["company", "site", "status"])]

    @property
    def name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def __str__(self):
        return f"{self.name} ({self.code})"

    def save(self, *a, **k):
        self.search = f"{self.code} {self.name} {self.work_email}".lower()[:300]
        super().save(*a, **k)


JOB_FIELDS = ["company", "site", "department", "designation", "grade", "category", "manager", "functional_manager", "cost_centre", "project", "pay_cycle", "holiday_calendar", "contractor"]


class JobRecord(Base):
    """One period in one job. Never edited after the fact: a change closes this row and opens another."""

    employee = models.ForeignKey(Employee, models.CASCADE, related_name="jobs")
    start = models.DateField(db_index=True)
    end = models.DateField(null=True, blank=True, db_index=True)
    reason = models.CharField(max_length=30, default="joining")
    movement = models.ForeignKey("people.Movement", models.SET_NULL, null=True, blank=True, related_name="+")
    company = models.ForeignKey("org.Company", models.PROTECT, related_name="+")
    site = models.ForeignKey("org.Site", models.PROTECT, related_name="+")
    department = models.ForeignKey("org.Department", models.PROTECT, null=True, blank=True, related_name="+")
    designation = models.ForeignKey("org.Designation", models.PROTECT, null=True, blank=True, related_name="+")
    grade = models.ForeignKey("org.Grade", models.PROTECT, null=True, blank=True, related_name="+")
    category = models.ForeignKey("org.EmployeeCategory", models.PROTECT, related_name="+")
    manager = models.ForeignKey(Employee, models.SET_NULL, null=True, blank=True, related_name="+")
    functional_manager = models.ForeignKey(Employee, models.SET_NULL, null=True, blank=True, related_name="+")
    cost_centre = models.ForeignKey("org.CostCentre", models.SET_NULL, null=True, blank=True, related_name="+")
    project = models.ForeignKey("org.Project", models.SET_NULL, null=True, blank=True, related_name="+")
    pay_cycle = models.ForeignKey("payroll.PayCycle", models.PROTECT, null=True, blank=True, related_name="+")
    holiday_calendar = models.ForeignKey("org.HolidayCalendar", models.SET_NULL, null=True, blank=True, related_name="+")
    contractor = models.ForeignKey("contractors.Contractor", models.PROTECT, null=True, blank=True, related_name="+")

    class Meta(Base.Meta):
        ordering = ["employee", "-start", "-id"]

    def __str__(self):
        return f"{self.employee} from {self.start}"


class EmployeeChild(Base):
    employee = models.ForeignKey(Employee, models.CASCADE, related_name="+")

    class Meta(Base.Meta):
        abstract = True


class FamilyMember(EmployeeChild):
    name = models.CharField(max_length=120)
    relation = models.CharField(max_length=20, choices=choices("spouse", "child", "father", "mother", "sibling", "other"))
    birth_date = models.DateField(null=True, blank=True)
    dependent = models.BooleanField(default=True)
    phone = models.CharField(max_length=20, blank=True)


class EmergencyContact(EmployeeChild):
    name = models.CharField(max_length=120)
    relation = models.CharField(max_length=40)
    phone = models.CharField(max_length=20)
    address = models.TextField(blank=True)


class Education(EmployeeChild):
    qualification = models.CharField(max_length=120)
    institution = models.CharField(max_length=200)
    year = models.PositiveIntegerField(null=True, blank=True)
    score = models.CharField(max_length=30, blank=True)
    certificate = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")

    def __str__(self):
        return self.qualification


class Experience(EmployeeChild):
    employer = models.CharField(max_length=200)
    designation = models.CharField(max_length=120)
    start = models.DateField()
    end = models.DateField(null=True, blank=True)
    document = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")

    def __str__(self):
        return self.employer


class BankAccount(EmployeeChild):
    bank_name = models.CharField(max_length=120)
    account_holder = models.CharField(max_length=150)
    account_number = EncryptedField()
    ifsc = models.CharField(max_length=11)
    effective_from = models.DateField()
    verified = models.BooleanField(default=False)
    document = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta(Base.Meta):
        ordering = ["employee", "-effective_from", "-id"]

    def __str__(self):
        return f"{self.bank_name} {mask(self.account_number)}"


class Nominee(EmployeeChild):
    scheme = models.CharField(max_length=20, choices=choices("pf", "gratuity", "insurance"))
    name = models.CharField(max_length=120)
    relation = models.CharField(max_length=40)
    birth_date = models.DateField(null=True, blank=True)
    share_percent = models.DecimalField(max_digits=5, decimal_places=2, default=100)


class EmployeeDocument(EmployeeChild):
    type = models.ForeignKey("org.DocumentType", models.PROTECT)
    number_last4 = models.CharField(max_length=4, blank=True)
    file = models.ForeignKey("core.Document", models.PROTECT, null=True, blank=True, related_name="+")
    issued_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField(null=True, blank=True, db_index=True)
    status = models.CharField(max_length=20, choices=choices("submitted", "verified", "rejected"), default="submitted")
    remarks = models.CharField(max_length=250, blank=True)

    def __str__(self):
        return f"{self.type} of {self.employee}"


class CorrectionRequest(Requestable):
    employee = models.ForeignKey(Employee, models.CASCADE, related_name="+")
    field = models.CharField(max_length=40, choices=[(f, f.replace("_", " ").capitalize()) for f in (
        "first_name", "last_name", "birth_date", "gender", "marital_status", "blood_group", "phone", "personal_email",
        "current_address", "permanent_address")])
    old_value = models.TextField(blank=True, editable=False)
    new_value = models.TextField()
    reason = models.TextField(blank=True)
    document = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")

    def __str__(self):
        return f"Correct {self.get_field_display().lower()} for {self.employee}"


class Movement(Requestable):
    KINDS = choices("transfer", "department_change", "designation_change", "promotion", "demotion", "deputation", "manager_change", "employment_conversion", "salary_revision")
    employee = models.ForeignKey(Employee, models.CASCADE, related_name="movements")
    kind = models.CharField(max_length=30, choices=KINDS)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True, help_text="For a deputation: when the person returns.")
    new_company = models.ForeignKey("org.Company", models.PROTECT, null=True, blank=True, related_name="+")
    new_site = models.ForeignKey("org.Site", models.PROTECT, null=True, blank=True, related_name="+")
    new_department = models.ForeignKey("org.Department", models.PROTECT, null=True, blank=True, related_name="+")
    new_designation = models.ForeignKey("org.Designation", models.PROTECT, null=True, blank=True, related_name="+")
    new_grade = models.ForeignKey("org.Grade", models.PROTECT, null=True, blank=True, related_name="+")
    new_category = models.ForeignKey("org.EmployeeCategory", models.PROTECT, null=True, blank=True, related_name="+")
    new_manager = models.ForeignKey(Employee, models.PROTECT, null=True, blank=True, related_name="+")
    new_cost_centre = models.ForeignKey("org.CostCentre", models.PROTECT, null=True, blank=True, related_name="+")
    new_pay_cycle = models.ForeignKey("payroll.PayCycle", models.PROTECT, null=True, blank=True, related_name="+")
    new_ctc = Money(null=True, blank=True, help_text="New yearly cost to company, if pay changes.")
    previous_values = models.JSONField(default=dict, editable=False)
    reason = models.TextField(blank=True)
    document = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")
    applied = models.BooleanField(default=False, editable=False)

    def __str__(self):
        return f"{self.get_kind_display()} of {self.employee}"


class ProbationReview(Requestable):
    employee = models.ForeignKey(Employee, models.CASCADE, related_name="probation_reviews")
    due = models.DateField()
    performance = models.PositiveSmallIntegerField(null=True, blank=True, help_text="1 to 5")
    conduct = models.PositiveSmallIntegerField(null=True, blank=True, help_text="1 to 5")
    attendance_rating = models.PositiveSmallIntegerField(null=True, blank=True, help_text="1 to 5")
    feedback = models.TextField(blank=True)
    decision = models.CharField(max_length=20, choices=choices("confirm", "extend", "end_employment"), blank=True)
    extend_to = models.DateField(null=True, blank=True)
    previous_end = models.DateField(null=True, blank=True, editable=False)

    def __str__(self):
        return f"Probation review of {self.employee}"


class Contract(Requestable):
    KINDS = choices("employment", "fixed_term", "apprenticeship", "service", "nda")
    employee = models.ForeignKey(Employee, models.CASCADE, related_name="contracts")
    kind = models.CharField(max_length=20, choices=KINDS)
    number = models.CharField(max_length=40, blank=True)
    start = models.DateField()
    end = models.DateField(null=True, blank=True, db_index=True)
    terms = models.TextField(blank=True)
    template = models.ForeignKey("core.LetterTemplate", models.SET_NULL, null=True, blank=True)
    signed_document = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")
    renewal_of = models.ForeignKey("self", models.SET_NULL, null=True, blank=True, related_name="renewals")
    trade = models.CharField(max_length=100, blank=True, help_text="Apprenticeship trade.")
    registration_number = models.CharField(max_length=60, blank=True, help_text="Apprenticeship portal registration.")
    completed_on = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"{self.get_kind_display()} contract of {self.employee}"


class Asset(Base):
    tag = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=20, choices=choices("laptop", "mobile", "sim", "id_card", "ppe", "uniform", "tool", "vehicle", "other"))
    serial = models.CharField(max_length=80, blank=True)
    value = Money()
    company = models.ForeignKey("org.Company", models.PROTECT, null=True, blank=True)
    site = models.ForeignKey("org.Site", models.PROTECT, null=True, blank=True)
    status = models.CharField(max_length=20, choices=choices("available", "allocated", "lost", "retired"), default="available")

    def __str__(self):
        return f"{self.name} {self.tag}"


class AssetAllocation(EmployeeChild):
    asset = models.ForeignKey(Asset, models.PROTECT, related_name="allocations")
    issued_on = models.DateField(default=timezone.localdate)
    acknowledged_at = models.DateTimeField(null=True, blank=True, editable=False)
    returned_on = models.DateField(null=True, blank=True)
    condition = models.CharField(max_length=20, choices=choices("good", "damaged", "lost"), default="good")
    recovery_amount = Money(help_text="Agreed and lawful recovery for loss or damage.")
    replacement_due = models.DateField(null=True, blank=True, help_text="A reminder is sent before this date.")
    remarks = models.CharField(max_length=250, blank=True)

    def __str__(self):
        return f"{self.asset} with {self.employee}"
