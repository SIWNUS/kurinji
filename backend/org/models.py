from django.db import models

from core.fields import Money, Qty, choices
from core.models import Base


class Master(Base):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=150)
    active = models.BooleanField(default=True)

    class Meta:
        abstract = True
        ordering = ["name"]


class Group(Master):
    pass


class Company(Master):
    group = models.ForeignKey(Group, models.PROTECT, null=True, blank=True)
    legal_name = models.CharField(max_length=200, blank=True)
    address = models.TextField(blank=True)
    state = models.ForeignKey("org.State", models.PROTECT, null=True, blank=True)
    pan = models.CharField(max_length=10, blank=True)
    tan = models.CharField(max_length=10, blank=True)
    pf_code = models.CharField(max_length=30, blank=True)
    esi_code = models.CharField(max_length=30, blank=True)
    lin = models.CharField(max_length=30, blank=True, verbose_name="Labour identification number", help_text="Printed on appointment letters.")
    employee_code_prefix = models.CharField(max_length=10, default="EMP")
    next_employee_number = models.PositiveIntegerField(default=1)
    signatory_name = models.CharField(max_length=120, blank=True)
    signatory_title = models.CharField(max_length=120, blank=True)


class BusinessUnit(Master):
    company = models.ForeignKey(Company, models.PROTECT)


class State(Master):
    country = models.CharField(max_length=60, default="India")


class Region(Master):
    states = models.ManyToManyField(State, blank=True)


class Site(Master):
    KINDS = choices("head_office", "branch", "plant", "project_site", "warehouse")
    company = models.ForeignKey(Company, models.PROTECT, related_name="sites")
    kind = models.CharField(max_length=20, choices=KINDS, default="branch")
    state = models.ForeignKey(State, models.PROTECT)
    region = models.ForeignKey(Region, models.SET_NULL, null=True, blank=True)
    local_body = models.CharField(max_length=80, blank=True, help_text="Used for professional tax where the local body sets the rate.")
    address = models.TextField(blank=True)
    city = models.CharField(max_length=80, blank=True)
    pincode = models.CharField(max_length=10, blank=True)
    timezone = models.CharField(max_length=40, default="Asia/Kolkata")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    geofence_m = models.PositiveIntegerField(default=0, help_text="Allowed distance in metres. 0 turns the check off.")


class Department(Master):
    parent = models.ForeignKey("self", models.PROTECT, null=True, blank=True, related_name="children")
    division = models.CharField(max_length=80, blank=True)
    head = models.ForeignKey("people.Employee", models.SET_NULL, null=True, blank=True, related_name="+")


class Band(Master):
    level = models.PositiveIntegerField(default=1)


class Grade(Master):
    band = models.ForeignKey(Band, models.SET_NULL, null=True, blank=True)
    level = models.PositiveIntegerField(default=1)
    notice_days = models.PositiveIntegerField(default=30)
    probation_months = models.PositiveIntegerField(default=6)


class Designation(Master):
    grade = models.ForeignKey(Grade, models.SET_NULL, null=True, blank=True)
    skill = models.CharField(max_length=20, choices=choices("unskilled", "semi_skilled", "skilled", "highly_skilled"), blank=True, verbose_name="Skill category", help_text="Printed on appointment letters.")


class Position(Master):
    company = models.ForeignKey(Company, models.PROTECT)
    site = models.ForeignKey(Site, models.PROTECT, null=True, blank=True)
    department = models.ForeignKey(Department, models.PROTECT)
    designation = models.ForeignKey(Designation, models.PROTECT)
    critical = models.BooleanField(default=False, help_text="Business-critical: needs a succession plan.")
    impact = models.TextField(blank=True)


class EmployeeCategory(Master):
    """Monthly staff, daily-wage labour, contract worker, trainee, apprentice."""

    PAY = [("monthly", "Monthly salary"), ("daily", "Daily wage")]
    pay_basis = models.CharField(max_length=10, choices=PAY, default="monthly")
    employment_type = models.CharField(max_length=20, choices=choices("permanent", "temporary", "trainee", "apprentice", "contract", "fixed_term"), default="permanent")
    probation_months = models.PositiveIntegerField(null=True, blank=True, help_text="Overrides the grade's period.")


class CostCentre(Master):
    company = models.ForeignKey(Company, models.PROTECT)
    ledger_code = models.CharField(max_length=30, blank=True)


class ProfitCentre(Master):
    company = models.ForeignKey(Company, models.PROTECT)


class Project(Master):
    company = models.ForeignKey(Company, models.PROTECT)
    site = models.ForeignKey(Site, models.PROTECT, null=True, blank=True)
    start = models.DateField(null=True, blank=True)
    end = models.DateField(null=True, blank=True)


class DocumentType(Master):
    category = models.CharField(max_length=20, choices=choices("identity", "education", "experience", "statutory", "medical", "certificate", "contractor", "other"), default="other")
    mandatory = models.BooleanField(default=False)
    has_expiry = models.BooleanField(default=False)


class HolidayCalendar(Master):
    company = models.ForeignKey(Company, models.CASCADE, null=True, blank=True)
    state = models.ForeignKey(State, models.CASCADE, null=True, blank=True)
    site = models.ForeignKey(Site, models.CASCADE, null=True, blank=True)


class Holiday(Base):
    calendar = models.ForeignKey(HolidayCalendar, models.CASCADE, related_name="holidays")
    date = models.DateField()
    name = models.CharField(max_length=100)
    optional = models.BooleanField(default=False)

    class Meta(Base.Meta):
        ordering = ["date"]
        unique_together = [("calendar", "date")]


class HeadcountPlan(Base):
    """Approved manpower and budget for one year, site, department and designation."""

    year = models.CharField(max_length=7, help_text="Financial year, for example 2026-27.")
    company = models.ForeignKey(Company, models.PROTECT)
    site = models.ForeignKey(Site, models.PROTECT)
    department = models.ForeignKey(Department, models.PROTECT)
    designation = models.ForeignKey(Designation, models.PROTECT)
    approved = models.PositiveIntegerField(default=0)
    salary_budget = Money(help_text="Yearly salary budget.")
    recruitment_budget = Money()
    overtime_budget_hours = Qty(help_text="Monthly overtime hours.")
    training_budget = Money()
    status = models.CharField(max_length=20, choices=choices("draft", "pending", "approved", "returned", "rejected", "withdrawn", "cancelled"), default="draft")

    class Meta(Base.Meta):
        unique_together = [("year", "site", "department", "designation")]

    def __str__(self):
        return f"{self.year} {self.designation} at {self.site}"
