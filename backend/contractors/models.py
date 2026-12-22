from django.db import models

from core.fields import Money, Qty, choices
from core.models import Base, Requestable


class Contractor(Base):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=150)
    contact = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    licence_number = models.CharField(max_length=60, blank=True)
    licence_expiry = models.DateField(null=True, blank=True)
    pf_code = models.CharField(max_length=30, blank=True)
    esi_code = models.CharField(max_length=30, blank=True)
    active = models.BooleanField(default=True)


class WorkOrder(Base):
    number = models.CharField(max_length=60, unique=True)
    contractor = models.ForeignKey(Contractor, models.PROTECT, related_name="work_orders")
    company = models.ForeignKey("org.Company", models.PROTECT)
    site = models.ForeignKey("org.Site", models.PROTECT)
    start = models.DateField()
    end = models.DateField(db_index=True)
    approved_manpower = models.PositiveIntegerField(default=0)
    daily_rate = Money(help_text="Billing rate for one worker-day.")
    service_charge_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    scope = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=choices("active", "completed", "terminated"), default="active")

    def __str__(self):
        return self.number


class Deployment(Base):
    """A worker placed at a site under a work order."""

    worker = models.ForeignKey("people.Employee", models.CASCADE, related_name="deployments")
    work_order = models.ForeignKey(WorkOrder, models.PROTECT, related_name="deployments")
    site = models.ForeignKey("org.Site", models.PROTECT)
    shift = models.ForeignKey("workforce.Shift", models.SET_NULL, null=True, blank=True)
    start = models.DateField()
    end = models.DateField(null=True, blank=True)
    daily_wage = Money()
    safety_inducted_on = models.DateField(null=True, blank=True)
    ppe_issued = models.JSONField(default=list, blank=True)
    demobilised_on = models.DateField(null=True, blank=True)
    clearance = models.TextField(blank=True, help_text="Demobilisation: items returned, dues settled, pass surrendered.")

    def __str__(self):
        return f"{self.worker} on {self.work_order}"


class ContractorDocument(Base):
    contractor = models.ForeignKey(Contractor, models.CASCADE, related_name="documents")
    type = models.ForeignKey("org.DocumentType", models.PROTECT)
    period = models.CharField(max_length=20, blank=True)
    file = models.ForeignKey("core.Document", models.PROTECT, null=True, blank=True, related_name="+")
    expires_on = models.DateField(null=True, blank=True, db_index=True)
    status = models.CharField(max_length=20, choices=choices("pending", "submitted", "verified", "rejected"), default="pending")

    def __str__(self):
        return f"{self.type} of {self.contractor}"


class WageStatement(Requestable):
    """Days and wages of one contractor for one month, built from attendance."""

    work_order = models.ForeignKey(WorkOrder, models.PROTECT, related_name="statements")
    start = models.DateField()
    end = models.DateField()
    lines = models.JSONField(default=list, editable=False)
    worker_days = Qty(max_digits=12, editable=False)
    overtime_hours = Qty(max_digits=12, editable=False)
    wages = Money(editable=False)
    billed_amount = Money(help_text="Amount on the contractor's invoice.")
    invoice_number = models.CharField(max_length=60, blank=True)
    verified_amount = Money(editable=False)
    payment_evidence = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")
    wages_paid_on = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"{self.work_order} {self.start:%b %Y}"
