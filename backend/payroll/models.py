from decimal import Decimal

from django.db import models
from django.utils import timezone

from core.fields import Money, Qty, choices
from core.models import Base, Requestable


class PayCycle(Base):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=80)
    start_day = models.PositiveSmallIntegerField(default=1, help_text="1 for the first to the last day of the month; 26 for the 26th to the 25th.")
    pay_day = models.PositiveSmallIntegerField(default=1, help_text="Day of the following month on which salary is due.")
    cutoff_days = models.PositiveSmallIntegerField(default=3, help_text="Approvals must be finished this many days after the period ends.")
    day_basis = models.CharField(max_length=20, choices=[("calendar", "Calendar days in the period"), ("fixed_26", "26 days"), ("fixed_30", "30 days")], default="calendar")
    company = models.ForeignKey("org.Company", models.CASCADE, null=True, blank=True)
    active = models.BooleanField(default=True)


class SalaryComponent(Base):
    KINDS = [("earning", "Earning"), ("deduction", "Deduction"), ("employer", "Employer contribution")]
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=10, choices=KINDS, default="earning")
    prorate = models.BooleanField(default=True, help_text="Reduce for unpaid days. The full amount is paid for full attendance.")
    taxable = models.BooleanField(default=True)
    pf_wage = models.BooleanField(default=False, help_text="Counts towards provident fund wages.")
    esi_wage = models.BooleanField(default=True, help_text="Counts towards ESI wages.")
    gratuity_wage = models.BooleanField(default=False)
    bonus_wage = models.BooleanField(default=False)
    code_exclusion = models.BooleanField(default=False, help_text="An exclusion under the labour codes, tested against the 50% limit.")
    variable = models.BooleanField(default=False, help_text="Entered each month instead of coming from the structure.")
    in_ctc = models.BooleanField("Part of the CTC", default=True, help_text="Switch off for pay that comes on top of the CTC.")
    ledger_code = models.CharField(max_length=30, blank=True)
    order = models.PositiveIntegerField(default=10)
    active = models.BooleanField(default=True)

    class Meta(Base.Meta):
        ordering = ["order", "id"]


class SalaryStructure(Base):
    name = models.CharField(max_length=100)
    company = models.ForeignKey("org.Company", models.CASCADE, null=True, blank=True)
    grade = models.ForeignKey("org.Grade", models.SET_NULL, null=True, blank=True)
    category = models.ForeignKey("org.EmployeeCategory", models.SET_NULL, null=True, blank=True)
    is_default = models.BooleanField(default=False, verbose_name="Use it when only the CTC is entered", help_text="One for each company, grade and category. The closest match is used.")
    employer_in_ctc = models.BooleanField(default=False, verbose_name="The CTC includes the employer's provident fund and ESI", help_text="The balance component is lowered by the employer's share, so that everything together is the CTC.")
    active = models.BooleanField(default=True)


class StructureLine(Base):
    CALC = [("fixed", "Fixed amount"), ("percent_ctc", "Percent of monthly CTC"), ("percent_of", "Percent of another component"),
            ("formula", "Formula"), ("balance", "Whatever is left of the CTC")]
    structure = models.ForeignKey(SalaryStructure, models.CASCADE, related_name="lines")
    component = models.ForeignKey(SalaryComponent, models.PROTECT)
    calc = models.CharField(max_length=15, choices=CALC, default="fixed")
    amount = Money(help_text="Rupees, or a percentage.")
    of_component = models.ForeignKey(SalaryComponent, models.PROTECT, null=True, blank=True, related_name="+")
    formula = models.CharField(max_length=300, blank=True, help_text="For example: min(BASIC * 0.4, 20000)")
    order = models.PositiveIntegerField(default=10)

    class Meta(Base.Meta):
        ordering = ["structure", "order", "id"]


class EmployeeSalary(Base):
    """Effective-dated pay. A revision closes the old row and opens a new one."""

    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="salaries")
    structure = models.ForeignKey(SalaryStructure, models.PROTECT, blank=True, help_text="Empty: the default of the company.")
    start = models.DateField(db_index=True)
    end = models.DateField(null=True, blank=True)
    annual_ctc = Money()
    daily_rate = Money(help_text="For daily-wage workers.")
    amounts = models.JSONField(default=dict, editable=False, help_text="Monthly amount by component code, frozen when saved.")
    reason = models.CharField(max_length=30, choices=choices("joining", "increment", "promotion", "correction", "market", "import"), default="joining")
    movement = models.ForeignKey("people.Movement", models.SET_NULL, null=True, blank=True, editable=False)

    class Meta(Base.Meta):
        ordering = ["employee", "-start", "-id"]

    def __str__(self):
        return f"Salary of {self.employee} from {self.start}"


class StatutoryRule(Base):
    """Every statutory number lives here, with its dates and its source. None is written into code."""

    key = models.CharField(max_length=40, db_index=True)
    company = models.ForeignKey("org.Company", models.CASCADE, null=True, blank=True, related_name="+", help_text="Empty for the rule of the law. A row for a company is used there instead.")
    jurisdiction = models.CharField(max_length=80, blank=True, help_text="Empty for all India; a state code; or STATE/Local body.")
    start = models.DateField()
    end = models.DateField(null=True, blank=True)
    value = models.JSONField(default=dict)
    source = models.CharField(max_length=300)
    source_url = models.URLField(max_length=400, blank=True)
    verified_by = models.CharField(max_length=120, blank=True, help_text="The payroll professional who checked this value.")
    verified_on = models.DateField(null=True, blank=True)
    note = models.TextField(blank=True)

    class Meta(Base.Meta):
        ordering = ["key", "jurisdiction", "-start"]

    def __str__(self):
        return f"{self.key} {self.jurisdiction or 'India'} from {self.start}"


class PayrollRun(Base):
    STATUS = choices("draft", "simulated", "verified", "approved", "locked", "paid")
    pay_cycle = models.ForeignKey(PayCycle, models.PROTECT)
    company = models.ForeignKey("org.Company", models.PROTECT)
    start = models.DateField()
    end = models.DateField()
    pay_date = models.DateField()
    kind = models.CharField(max_length=12, choices=choices("regular", "settlement"), default="regular", editable=False)
    status = models.CharField(max_length=20, choices=STATUS, default="draft", editable=False, db_index=True)
    prepared_by = models.ForeignKey("core.User", models.PROTECT, null=True, related_name="+", editable=False)
    verified_by = models.ForeignKey("core.User", models.PROTECT, null=True, related_name="+", editable=False)
    approved_by = models.ForeignKey("core.User", models.PROTECT, null=True, related_name="+", editable=False)
    calculated_at = models.DateTimeField(null=True, editable=False)
    locked_at = models.DateTimeField(null=True, editable=False)
    published_at = models.DateTimeField(null=True, editable=False)
    totals = models.JSONField(default=dict, editable=False)
    seconds = models.DecimalField(max_digits=8, decimal_places=2, null=True, editable=False)

    class Meta(Base.Meta):
        ordering = ["-end", "company"]
        constraints = [models.UniqueConstraint(fields=["pay_cycle", "company", "start"], condition=models.Q(kind="regular"), name="one_run_per_period")]

    def __str__(self):
        return f"{self.company} {self.pay_cycle} {self.end:%b %Y}"


class Payslip(models.Model):
    """Rewritten on every recalculation, then unchangeable once the run is locked (a trigger enforces it)."""

    AUDIT = False
    run = models.ForeignKey(PayrollRun, models.CASCADE, related_name="payslips")
    employee = models.ForeignKey("people.Employee", models.PROTECT, related_name="payslips")
    company = models.ForeignKey("org.Company", models.PROTECT, related_name="+")
    site = models.ForeignKey("org.Site", models.PROTECT, related_name="+")
    department = models.ForeignKey("org.Department", models.PROTECT, null=True, related_name="+")
    cost_centre = models.ForeignKey("org.CostCentre", models.PROTECT, null=True, related_name="+")
    start = models.DateField()
    end = models.DateField(db_index=True)
    period_days = Qty()
    payable_days = Qty()
    lop_days = Qty()
    overtime_hours = Qty()
    gross = Money()
    deductions = Money()
    net = Money()
    employer_cost = Money()
    pf_wage = Money()
    eps_wage = Money()
    esi_wage = Money()
    taxable = Money()
    tds = Money()
    held = models.BooleanField(default=False)
    data = models.JSONField(default=dict)

    class Meta:
        ordering = ["-end", "employee"]
        unique_together = [("run", "employee")]

    def __str__(self):
        return f"Payslip {self.end:%b %Y}"


class PayslipLine(models.Model):
    AUDIT = False
    payslip = models.ForeignKey(Payslip, models.CASCADE, related_name="lines")
    code = models.CharField(max_length=20, db_index=True)
    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=10)
    full_amount = Money()
    amount = Money()
    explanation = models.TextField(blank=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["payslip", "order", "id"]


class PayrollException(models.Model):
    AUDIT = False
    run = models.ForeignKey(PayrollRun, models.CASCADE, related_name="exceptions")
    employee = models.ForeignKey("people.Employee", models.CASCADE, null=True, related_name="+")
    severity = models.CharField(max_length=10, choices=choices("blocker", "warning", "info"))
    code = models.CharField(max_length=40)
    message = models.CharField(max_length=300)
    accepted_by = models.ForeignKey("core.User", models.SET_NULL, null=True, related_name="+")
    accepted_note = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["severity", "code", "id"]

    def __str__(self):
        return self.message[:120]


class PayAdjustment(Requestable):
    """One-off earnings, deductions and arrears that go into the next run."""

    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="adjustments")
    component = models.ForeignKey(SalaryComponent, models.PROTECT)
    amount = Money(help_text="Always positive. The component decides whether it adds or deducts.")
    pay_on = models.DateField(help_text="Goes into the run whose period contains this date, or the next one.")
    reason = models.CharField(max_length=250)
    source = models.CharField(max_length=30, default="manual", editable=False)
    source_key = models.CharField(max_length=100, blank=True, editable=False, db_index=True)
    paid_in = models.ForeignKey(PayrollRun, models.SET_NULL, null=True, blank=True, editable=False, related_name="adjustments")

    def __str__(self):
        return f"{self.component} for {self.employee}"


class SalaryPayment(Base):
    payslip = models.OneToOneField(Payslip, models.PROTECT, related_name="payment")
    employee = models.ForeignKey("people.Employee", models.PROTECT, related_name="+")
    amount = Money()
    status = models.CharField(max_length=20, choices=choices("pending", "sent", "paid", "failed", "held"), default="pending", db_index=True)
    reference = models.CharField(max_length=80, blank=True)
    paid_on = models.DateField(null=True, blank=True)
    failure = models.CharField(max_length=250, blank=True)
    hold_reason = models.CharField(max_length=250, blank=True)

    def __str__(self):
        return f"Payment to {self.employee}"


class Journal(Base):
    run = models.ForeignKey(PayrollRun, models.PROTECT, related_name="journals")
    company = models.ForeignKey("org.Company", models.PROTECT, related_name="+")
    date = models.DateField()
    lines = models.JSONField(default=list)
    total = Money()
    posted_at = models.DateTimeField(null=True, blank=True)
    reference = models.CharField(max_length=80, blank=True)

    def __str__(self):
        return f"Journal for {self.run}"


# ---------------------------------------------------------------- loans and claims


class LoanType(Base):
    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=10, choices=choices("loan", "advance"), default="loan")
    interest_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    max_months_pay = Qty(default=3, help_text="Limit, as a multiple of monthly gross.")
    max_instalments = models.PositiveIntegerField(default=12)
    min_service_months = models.PositiveIntegerField(default=6)
    active = models.BooleanField(default=True)


class Loan(Requestable):
    employee = models.ForeignKey("people.Employee", models.PROTECT, related_name="loans")
    type = models.ForeignKey(LoanType, models.PROTECT)
    amount = Money()
    instalments = models.PositiveIntegerField(default=1)
    emi = Money(editable=False)
    start_recovery = models.DateField()
    purpose = models.TextField(blank=True)
    disbursed_on = models.DateField(null=True, blank=True, editable=False)
    disbursement_reference = models.CharField(max_length=80, blank=True, editable=False)
    schedule = models.JSONField(default=list, editable=False)
    closed_on = models.DateField(null=True, blank=True, editable=False)

    def __str__(self):
        return f"{self.type} for {self.employee}"


class LoanEntry(Base):
    """The loan ledger. Outstanding is the sum of the amounts."""

    loan = models.ForeignKey(Loan, models.CASCADE, related_name="entries")
    date = models.DateField()
    kind = models.CharField(max_length=20, choices=choices("disbursed", "interest", "recovery", "adjustment", "settlement", "waiver"))
    amount = Money(help_text="Positive adds to what is owed; negative reduces it.")
    run = models.ForeignKey(PayrollRun, models.SET_NULL, null=True, blank=True, related_name="+")
    note = models.CharField(max_length=250, blank=True)

    class Meta(Base.Meta):
        ordering = ["date", "id"]


class ClaimType(Base):
    name = models.CharField(max_length=80)
    needs_bill = models.BooleanField(default=True)
    taxable = models.BooleanField(default=False)
    active = models.BooleanField(default=True)


class ClaimLimit(Base):
    claim_type = models.ForeignKey(ClaimType, models.CASCADE, related_name="limits")
    grade = models.ForeignKey("org.Grade", models.CASCADE, null=True, blank=True)
    category = models.ForeignKey("org.EmployeeCategory", models.CASCADE, null=True, blank=True)
    designation = models.ForeignKey("org.Designation", models.CASCADE, null=True, blank=True)
    per_claim = Money(null=True, blank=True)
    per_month = Money(null=True, blank=True)


class TravelRequest(Requestable):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    purpose = models.CharField(max_length=250)
    destination = models.CharField(max_length=150)
    start = models.DateField()
    end = models.DateField()
    estimated_cost = Money()
    advance_requested = Money()
    advance_paid = Money(editable=False)
    advance_paid_on = models.DateField(null=True, blank=True, editable=False)
    settled = models.BooleanField(default=False, editable=False)

    def __str__(self):
        return f"{self.employee} to {self.destination}"


class Claim(Requestable):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="claims")
    type = models.ForeignKey(ClaimType, models.PROTECT)
    travel = models.ForeignKey(TravelRequest, models.SET_NULL, null=True, blank=True, related_name="claims")
    expense_date = models.DateField()
    amount = Money()
    approved_amount = Money(null=True, blank=True)
    vendor = models.CharField(max_length=150, blank=True)
    invoice_number = models.CharField(max_length=60, blank=True)
    description = models.TextField(blank=True)
    bill = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")
    duplicate_of = models.ForeignKey("self", models.SET_NULL, null=True, blank=True, related_name="+", editable=False)
    over_limit = models.BooleanField(default=False, editable=False)
    pay_with = models.CharField(max_length=10, choices=[("payroll", "With salary"), ("separate", "Separate payment")], default="payroll")
    paid_on = models.DateField(null=True, blank=True, editable=False)
    paid_in = models.ForeignKey(PayrollRun, models.SET_NULL, null=True, blank=True, editable=False, related_name="+")
    payment_reference = models.CharField(max_length=80, blank=True, editable=False)

    def __str__(self):
        return f"{self.type} claim by {self.employee}"


# ---------------------------------------------------------------- tax and compliance


class TaxDeclaration(Requestable):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="tax_declarations")
    year = models.CharField(max_length=7, help_text="Tax year, for example 2026-27.")
    regime = models.CharField(max_length=5, choices=[("new", "New regime"), ("old", "Old regime")], default="new")
    rent_paid = Money(help_text="Rent paid in the year.")
    metro = models.BooleanField(default=False)
    section_80c = Money(verbose_name="Investments and savings (old 80C)")
    section_80d = Money(verbose_name="Health insurance (old 80D)")
    home_loan_interest = Money()
    other_deductions = Money()
    other_income = Money()
    previous_income = Money(help_text="Salary from an earlier employer this year.")
    previous_tds = Money()
    previous_pf = Money()

    class Meta(Base.Meta):
        unique_together = [("employee", "year")]

    def __str__(self):
        return f"Tax declaration {self.year} by {self.employee}"


class TaxProof(Base):
    declaration = models.ForeignKey(TaxDeclaration, models.CASCADE, related_name="proofs")
    section = models.CharField(max_length=30, choices=[("rent_paid", "Rent"), ("section_80c", "Investments and savings"), ("section_80d", "Health insurance"), ("home_loan_interest", "Home loan interest"), ("other_deductions", "Other")])
    amount = Money()
    accepted_amount = Money(null=True, blank=True)
    file = models.ForeignKey("core.Document", models.PROTECT, null=True, blank=True, related_name="+")
    status = models.CharField(max_length=20, choices=choices("submitted", "accepted", "rejected"), default="submitted")
    remarks = models.CharField(max_length=250, blank=True)

    def __str__(self):
        return f"{self.get_section_display()} proof"


class ComplianceItem(Base):
    name = models.CharField(max_length=150)
    law = models.CharField(max_length=30, choices=[("pf", "Provident fund"), ("esi", "ESI"), ("pt", "Professional tax"), ("lwf", "Labour welfare fund"), ("tds", "Income tax"), ("gratuity", "Gratuity"), ("bonus", "Bonus"), ("labour", "Labour law"), ("other", "Other")])
    company = models.ForeignKey("org.Company", models.CASCADE)
    state = models.ForeignKey("org.State", models.SET_NULL, null=True, blank=True)
    period = models.CharField(max_length=30, blank=True)
    due = models.DateField(db_index=True)
    owner = models.ForeignKey("core.User", models.SET_NULL, null=True, blank=True, related_name="+")
    status = models.CharField(max_length=20, choices=choices("pending", "filed", "not_applicable"), default="pending", db_index=True)
    liability = Money()
    paid_amount = Money()
    challan_number = models.CharField(max_length=80, blank=True)
    paid_on = models.DateField(null=True, blank=True)
    filed_on = models.DateField(null=True, blank=True)
    evidence = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")
    remarks = models.TextField(blank=True)

    class Meta(Base.Meta):
        ordering = ["due"]


class MinimumWage(Base):
    state = models.ForeignKey("org.State", models.CASCADE)
    skill = models.CharField(max_length=20, choices=choices("unskilled", "semi_skilled", "skilled", "highly_skilled"))
    zone = models.CharField(max_length=40, blank=True)
    category = models.ForeignKey("org.EmployeeCategory", models.CASCADE, null=True, blank=True)
    daily_amount = Money()
    start = models.DateField()
    end = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=300)
    verified_by = models.CharField(max_length=120, blank=True)

    def __str__(self):
        return f"{self.state} {self.skill} from {self.start}"


# ---------------------------------------------------------------- benefits


class BenefitScheme(Base):
    KINDS = choices("medical_insurance", "accident_insurance", "life_insurance", "welfare", "canteen", "transport", "accommodation", "uniform_ppe", "other")
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=20, choices=KINDS)
    company = models.ForeignKey("org.Company", models.CASCADE, null=True, blank=True)
    provider = models.CharField(max_length=150, blank=True)
    policy_number = models.CharField(max_length=80, blank=True)
    start = models.DateField(null=True, blank=True)
    renews_on = models.DateField(null=True, blank=True, db_index=True)
    cover_amount = Money()
    employer_cost = Money(help_text="For one employee each month.")
    employee_cost = Money(help_text="Taken from salary each month.")
    eligibility = models.JSONField(default=list, blank=True, help_text="Conditions on the employee.")
    covers_dependants = models.BooleanField(default=False)
    capacity = models.PositiveIntegerField(default=0, help_text="Seats or rooms. 0 means no limit.")
    helpline = models.CharField(max_length=60, blank=True, help_text="The number people call at the hospital. Shown on their first screen.")
    claim_help = models.TextField(blank=True, verbose_name="How to claim", help_text="One step on each line. Shown on the first screen of everybody who is covered.")
    active = models.BooleanField(default=True)


class BenefitEnrolment(Base):
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="benefits")
    scheme = models.ForeignKey(BenefitScheme, models.PROTECT, related_name="enrolments")
    start = models.DateField(default=timezone.localdate)
    end = models.DateField(null=True, blank=True)
    member_number = models.CharField(max_length=60, blank=True)
    dependants: models.ManyToManyField = models.ManyToManyField("people.FamilyMember", blank=True)
    detail = models.CharField(max_length=200, blank=True, help_text="Route and stop, room number, or size issued.")
    card = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Insurance card", help_text="The person can open it from their first screen.")

    def __str__(self):
        return f"{self.employee} in {self.scheme}"


class MedicalClaim(Base):
    enrolment = models.ForeignKey(BenefitEnrolment, models.CASCADE)
    employee = models.ForeignKey("people.Employee", models.CASCADE, related_name="+")
    patient = models.CharField(max_length=120)
    hospital = models.CharField(max_length=200, blank=True)
    treated_on = models.DateField()
    amount = Money()
    settled_amount = Money()
    status = models.CharField(max_length=20, choices=choices("submitted", "with_insurer", "settled", "rejected"), default="submitted")
    bill = models.ForeignKey("core.Document", models.SET_NULL, null=True, blank=True, related_name="+")

    def __str__(self):
        return f"Medical claim by {self.employee}"


# ---------------------------------------------------------------- final settlement


class Settlement(Base):
    STATUS = choices("draft", "hr_verified", "approved", "paid")
    exit = models.OneToOneField("separation.ExitCase", models.PROTECT, related_name="settlement")
    employee = models.ForeignKey("people.Employee", models.PROTECT, related_name="settlements")
    status = models.CharField(max_length=20, choices=STATUS, default="draft", editable=False)
    due = models.DateField(null=True, blank=True)
    lines = models.JSONField(default=list, editable=False)
    payable = Money(editable=False)
    recoverable = Money(editable=False)
    net = Money(editable=False, help_text="Negative means the employee owes the company.")
    prepared_by = models.ForeignKey("core.User", models.PROTECT, null=True, related_name="+", editable=False)
    verified_by = models.ForeignKey("core.User", models.PROTECT, null=True, related_name="+", editable=False)
    approved_by = models.ForeignKey("core.User", models.PROTECT, null=True, related_name="+", editable=False)
    paid_on = models.DateField(null=True, blank=True, editable=False)
    reference = models.CharField(max_length=80, blank=True, editable=False)
    runs = models.ManyToManyField(PayrollRun, blank=True, editable=False, related_name="settlements")

    def __str__(self):
        return f"Settlement of {self.employee}"


ZERO = Decimal("0")
