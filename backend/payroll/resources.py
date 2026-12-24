from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from core import audit
from core import workflow as wf
from core.access import Access
from core.automation import action, dates, event
from core.dates import period_for
from core.errors import Problem
from core.resources import Action, F, Resource, register, simple

from . import engine, process
from . import models as m
from .structure import breakup, default_structure, set_salary

PAY = {"payroll": "scope:vcuxip", "hr_head": "all:vcuxip"}
PAYM = {"payroll": "scope:vcudxi", "hr_head": "all:vcudxi"}
READ = {**PAYM, "hr_exec": "scope:v", "recruiter": "all:v"}

simple("pay-cycles", m.PayCycle, "payroll", READ, search=("code", "name"), natural_key=("code",), lookup=True, company_path="company", shared_when_blank=True, list_fields=("code", "name", "start_day", "pay_day", "day_basis", "active"),
       computed={"now": ("Current period", "text", lambda c: "{:%d %b} to {:%d %b %Y}".format(*period_for(c, timezone.localdate())))}, clean=lambda self, o, u, c: _cycle(o))


def _cycle(o):
    if not 1 <= o.start_day <= 28:
        raise Problem("The first day must be from 1 to 28, so that every month has it.", "start_day")


simple("salary-components", m.SalaryComponent, "compensation", READ, search=("code", "name"), natural_key=("code",), lookup=True, filters=("kind", "variable"), list_fields=("code", "name", "kind", "prorate", "taxable", "pf_wage", "esi_wage", "code_exclusion"), help="Choose for each component whether it counts towards PF, ESI, gratuity and bonus wages, and whether unpaid days reduce it.")


def has_lines(o, created):
    if o.is_default and (created or not o.lines.exists()):
        raise Problem("Save it and add its components first. Then make it the default.", "is_default")


def only_default(o):
    """One default for each company, grade and category."""
    if o.is_default:
        m.SalaryStructure.objects.filter(company=o.company, grade=o.grade, category=o.category, is_default=True).exclude(pk=o.pk).update(is_default=False)


def preview(obj, user, data):
    from talent.flows import breakup_rows

    return {"detail": f"Monthly total ₹{sum(Decimal(r['monthly']) for r in breakup_rows(obj, data['annual_ctc'])):,.2f}", "rows": breakup_rows(obj, data["annual_ctc"])}


simple("salary-structures", m.SalaryStructure, "compensation", {**READ, "payroll": "scope:vcudxip", "hr_head": "all:vcudxip"}, search=("name",), natural_key=("name",), company_path="company", shared_when_blank=True, children=(("structure-lines", "structure"),), 
       actions=[Action("preview", "Try a CTC", preview, "view", [F("annual_ctc", "money", "Yearly CTC", True)], primary=True)], clean=lambda self, o, u, c: has_lines(o, c), saved=lambda self, o, u, c: only_default(o))


@register
class Lines(Resource):
    key, module, model = "structure-lines", "compensation", m.StructureLine
    label, label_plural = "Structure line", "Structure lines"
    list_fields = ("order", "component", "calc", "amount", "of_component", "formula")
    filters = ("structure",)
    company_path, shared_when_blank = "structure__company", True
    grants = PAYM
    nav = False

    def saved(self, obj, user, created):
        breakup(obj.structure, Decimal(10_000_000))  # refuses a structure that cannot be calculated


@register
class Salaries(Resource):
    key, module, model, emp_path = "salaries", "compensation", m.EmployeeSalary, "employee"
    label, label_plural = "Salary", "Salaries"
    help = "A revision opens a new row and closes the old one. If the start date is in a locked month, the difference is paid as an arrear."
    list_fields = ("employee", "structure", "start", "end", "annual_ctc", "daily_rate", "reason")
    filters, search, date_field = ("employee", "structure", "end"), ("employee__search",), "start"
    natural_key = ("employee", "start")
    readonly = ("end",)
    editable = deletable = False
    grants = {"employee": "own:v", "payroll": "scope:vcxi", "hr_head": "all:vcxi"}
    sensitive = {"annual_ctc": "salary", "daily_rate": "salary", "amounts": "salary"}

    def clean(self, obj, user, created):
        if obj.employee_id == user.employee_id:
            raise Problem("You cannot set your own salary.", code=403)
        if not obj.annual_ctc and not obj.daily_rate:
            raise Problem("Enter the yearly CTC, or a daily rate for a daily-wage worker.", "annual_ctc")
        if not obj.structure_id:
            obj.structure = default_structure(obj.employee.company, obj.employee.grade, obj.employee.category)
        obj.amounts = {}

    def saved(self, obj, user, created):
        # Replace the plain row with one that closes the old record and posts arrears.
        args = (obj.employee, obj.structure, obj.annual_ctc, obj.start, obj.reason, obj.daily_rate, user)
        pk = obj.pk
        m.EmployeeSalary.objects.filter(pk=pk).delete()
        new = set_salary(*args)
        m.EmployeeSalary.objects.filter(pk=new.pk).update(id=pk)


def unverified(r):
    return "Verified" if r.verified_by else "Needs checking"


simple("statutory-rules", m.StatutoryRule, "statutory", company_path="company", shared_when_blank=True, grants={"payroll": "all:vcux", "hr_head": "all:vcux", "hr_exec": "all:v"}, search=("key", "jurisdiction", "source"), filters=("key", "jurisdiction", "company"), label="Statutory rule", computed={"check": ("Check", "text", unverified)}, list_fields=("key", "company", "jurisdiction", "start", "end", "value", "check", "verified_by"), deletable=False,
       help="Rates, limits and slabs with their dates and sources. Add a new row when a rate changes. Do not edit the old one.", clean=lambda self, o, u, c: _rule(o, c))


def _rule(o, created):
    if o.end and o.end < o.start:
        raise Problem("The end date is before the start date.", "end")
    if not created:
        old = m.StatutoryRule.objects.get(pk=o.pk)
        if old.value != o.value and m.PayrollRun.objects.filter(status__in=["locked", "paid"], end__gte=o.start).filter(Q() if not o.end else Q(start__lte=o.end)).exists():
            raise Problem("Locked payroll has used this rule. Close it with an end date and add a new row instead.", "value", 409)
    if created:
        for r in m.StatutoryRule.objects.filter(key=o.key, jurisdiction=o.jurisdiction, company=o.company, end__isnull=True, start__lt=o.start):
            r.end = o.start - process.DAY
            r.save()


simple("minimum-wages", m.MinimumWage, "statutory", {"payroll": "all:vcudxi", "hr_head": "all:vcudxi", "hr_exec": "all:v"}, filters=("state", "skill"), natural_key=("state", "skill", "zone", "start"), list_fields=("state", "skill", "zone", "daily_amount", "start", "end", "verified_by"))

# ---------------------------------------------------------------- runs


def calc(obj, user, data):
    from workforce.engine import calculate as attendance

    if obj.status in ("draft", "simulated"):  # pick up late punches and changes to rosters
        people, leavers = engine.eligible(obj)
        attendance([e.pk for e in people + leavers], obj.start, obj.end)
    r = engine.calculate(obj, user)
    return f"{r.totals['employees']} payslips calculated in {r.seconds} seconds."


def act(fn, text):
    def run(obj, user, data):
        fn(obj, user)
        return text
    return run


def back(obj, user, data):
    process.send_back(obj, user, data["reason"])
    return "The run can be recalculated."


@register
class Runs(Resource):
    key, module, model = "payroll-runs", "payroll", m.PayrollRun
    help = "Calculate, look at the exceptions, verify, approve, lock, then pay. You can recalculate as often as you like before it is verified."
    company_path = "company"
    list_fields = ("company", "pay_cycle", "start", "end", "status", "kind", "pay_date")
    filters, date_field = ("company", "pay_cycle", "status", "kind", "end"), "end"
    editable = False
    grants = {"payroll": "scope:vcdxpa", "hr_head": "all:vcdxpa"}
    sensitive = {"totals": "salary"}
    children = (("payslips", "run"), ("payroll-exceptions", "run"), ("payments", "payslip__run"), ("journals", "run"))
    actions = [Action("calculate", "Calculate", calc, "process", when=lambda r: r.status in ("draft", "simulated") and r.kind == "regular", primary=True), Action("verify", "Verify", act(process.verify, "Verified. It now needs approval."), "process", when=lambda r: r.status == "simulated", primary=True),
               Action("approve", "Approve", act(process.approve, "Approved."), "approve", when=lambda r: r.status == "verified", who=lambda r, u: r.prepared_by_id != u.pk, primary=True, help="Someone other than the person who prepared it."), Action("send-back", "Send back", back, "process", [F("reason", "longtext", required=True)], when=lambda r: r.status in ("verified", "approved")),
               Action("lock", "Lock", act(process.lock, "Locked. Payslips can no longer change."), "approve", when=lambda r: r.status == "approved", primary=True, danger=True), Action("publish", "Publish payslips", act(process.publish, "Payslips are visible to employees."), "process", when=lambda r: r.status in ("locked", "paid") and not r.published_at and r.kind == "regular")]

    def clean(self, obj, user, created):
        a, b = period_for(obj.pay_cycle, obj.start)
        if (a, b) != (obj.start, obj.end):
            raise Problem(f"This cycle runs from {a:%d %b} to {b:%d %b %Y}.", "start")
        if obj.pay_cycle.company_id not in (None, obj.company_id):
            raise Problem("This pay cycle belongs to another company.", "pay_cycle")


simple("payroll-exceptions", m.PayrollException, "payroll", {"payroll": "scope:vxp", "hr_head": "all:vxp"}, emp_path="employee", company_path="run__company", creatable=False, editable=False, deletable=False, label="Payroll exception", filters=("run", "severity", "code", "employee"), search=("employee__search", "message"), list_fields=("employee", "severity", "code", "message", "accepted_by"),
       actions=[Action("accept", "Accept with a reason", lambda o, u, d: _accept(o, u, d), "process", [F("note", required=True)], when=lambda x: not x.accepted_by_id)])


def _accept(o, user, data):
    o.accepted_by, o.accepted_note = user, data["note"]
    o.save()
    audit.note("accept exception", f"{o.message}", {"note": [None, data["note"]]}, "payroll.PayrollRun", o.run_id)
    return "Accepted."


@register
class Payslips(Resource):
    key, module, model, emp_path = "payslips", "payroll", m.Payslip, "employee"
    creatable = editable = deletable = False
    company_path, site_path = "company", "site"
    list_fields = ("employee", "end", "payable_days", "lop_days", "gross", "deductions", "net", "held")
    filters, search, date_field = ("run", "employee", "end", "site", "department", "held"), ("employee__search",), "end"
    grants = {"employee": "own:v", "payroll": "scope:vx", "hr_head": "all:vx"}
    exclude = ("data",)
    sensitive = dict.fromkeys(("gross", "deductions", "net", "employer_cost", "pf_wage", "eps_wage", "esi_wage", "taxable", "tds"), "salary")
    children = (("payslip-lines", "payslip"),)

    def restrict(self, qs, access, action):
        """Employees see a payslip only after it is published."""
        if access.beyond_own(self, action):
            return qs.exclude(Q(employee__in=access.own_ids) & Q(run__published_at__isnull=True) & Q(run__status__in=["draft", "simulated", "verified", "approved"]))
        return qs.filter(run__published_at__isnull=False)


@register
class PayslipLines(Resource):
    key, module, model, emp_path = "payslip-lines", "payroll", m.PayslipLine, "payslip__employee"
    creatable = editable = deletable = nav = False
    company_path, site_path = "payslip__company", "payslip__site"
    list_fields = ("name", "kind", "full_amount", "amount", "explanation")
    filters = ("payslip", "code", "kind", "payslip__run", "payslip__end")
    ordering = ("order", "id")
    grants = {"employee": "own:v", "payroll": "scope:vx", "hr_head": "all:vx"}

    def restrict(self, qs, access, action):
        return qs if access.beyond_own(self, action) else qs.filter(payslip__run__published_at__isnull=False)


@register
class Adjustments(Resource):
    key, module, model, emp_path, workflow = "adjustments", "payroll", m.PayAdjustment, "employee", "adjustment"
    label, label_plural = "Pay adjustment", "Pay adjustments"
    help = "Incentives, bonuses, arrears and other one-off amounts for the next payroll."
    list_fields = ("employee", "component", "amount", "pay_on", "source", "status", "paid_in")
    filters, search, date_field = ("employee", "component", "status", "source", "paid_in"), ("employee__search", "reason"), "pay_on"
    grants = {"employee": "own:v", "payroll": "scope:vcxi", "hr_head": "all:vcxi"}
    sensitive = {"amount": "salary"}

    def clean(self, obj, user, created):
        if obj.amount <= 0:
            raise Problem("Enter an amount above zero.", "amount")
        if obj.component.kind == "employer":
            raise Problem("Choose an earning or a deduction.", "component")


wf.workflow("adjustment", "Pay adjustment", "adjustments", lambda o: {"Component": str(o.component), "Amount": f"₹{o.amount:,.2f}", "Reason": o.reason})


def mark_paid(obj, user, data):
    obj.status, obj.reference, obj.paid_on, obj.failure = "paid", data["reference"], data["paid_on"], ""
    obj.save()
    process.finish_payment(obj.payslip.run)
    return "Marked as paid."


def mark_failed(obj, user, data):
    obj.status, obj.failure = "failed", data["reason"]
    obj.save()
    return "Marked as failed. It is included in the next bank file."


def hold(obj, user, data):
    obj.status, obj.hold_reason = "held", data["reason"]
    obj.save()
    return "Payment is on hold."


def release(obj, user, data):
    obj.status, obj.hold_reason = "pending", ""
    obj.save()
    return "Released. It is included in the next bank file."


simple("payments", m.SalaryPayment, "payroll", {"payroll": "scope:vxp", "hr_head": "all:vxp"}, emp_path="employee", label="Salary payment", label_plural="Salary payments", creatable=False, editable=False, deletable=False, filters=("status", "employee", "payslip__run"), search=("employee__search", "reference"), sensitive={"amount": "salary"},
       list_fields=("employee", "payslip", "amount", "status", "reference", "paid_on", "failure"), actions=[Action("paid", "Mark as paid", mark_paid, "process", [F("reference", label="Bank reference", required=True), F("paid_on", "date", required=True)], when=lambda p: p.status in ("pending", "sent", "failed"), primary=True),
                                                                                                        Action("failed", "Mark as failed", mark_failed, "process", [F("reason", required=True)], when=lambda p: p.status in ("pending", "sent"), danger=True), Action("hold", "Hold", hold, "process", [F("reason", required=True)], when=lambda p: p.status in ("pending", "failed")),
                                                                                                        Action("release", "Release", release, "process", when=lambda p: p.status == "held", primary=True)])


def post_journal(obj, user, data):
    from core.connectors import send

    if obj.posted_at:
        raise Problem("This journal is already posted.")
    text = send("accounting", "journal", {"company": obj.company.code, "date": obj.date.isoformat(), "lines": obj.lines}, optional=True)
    obj.posted_at, obj.reference = timezone.now(), data["reference"] or f"JV-{obj.pk}"
    obj.save()
    return f"Marked as posted. {text}"


simple("journals", m.Journal, "payroll", {"payroll": "scope:vxp", "hr_head": "all:vxp"}, company_path="company", label="Accounting journal", creatable=False, editable=False, deletable=False, filters=("run", "company"), sensitive={"lines": "salary", "total": "salary"}, list_fields=("run", "company", "date", "total", "posted_at", "reference"),
       actions=[Action("post", "Post to accounts", post_journal, "process", [F("reference", label="Voucher number")], when=lambda j: not j.posted_at, primary=True)])

# ---------------------------------------------------------------- loans

simple("loan-types", m.LoanType, "loans", {**READ, "employee": "own:v"}, lookup=True, search=("name",), natural_key=("name",))


def owed(loan):
    return process.outstanding(loan)


def disburse(obj, user, data):
    process.disburse(obj, data["paid_on"], data["reference"], user)
    return "Payment recorded. Recovery starts with the next payroll."


def adjust_loan(obj, user, data):
    if data["amount"] == 0:
        raise Problem("Enter an amount.", "amount")
    if owed(obj) + data["amount"] < 0:
        raise Problem("This is more than the balance.", "amount")
    m.LoanEntry.objects.create(loan=obj, date=timezone.localdate(), kind=data["kind"], amount=data["amount"], note=data["note"], created_by=user)
    process.close_paid_loans([obj.pk], timezone.localdate())
    return f"The balance is ₹{owed(obj):,.2f}."


def reschedule(obj, user, data):
    left = owed(obj)
    if data["instalments"] < 1:
        raise Problem("Enter at least one instalment.", "instalments")
    _, rows = process.schedule(left, data["instalments"], 0, data["start"])
    obj.schedule = done_schedule(obj, rows)
    obj.instalments = len(rows)
    obj.save()
    return "The remaining balance was spread again."


def _recovered(obj):
    return -(obj.entries.filter(kind__in=["recovery", "settlement"]).aggregate(t=Sum("amount"))["t"] or Decimal(0))


def done_schedule(obj, rows):
    """Past recoveries become the first line, so that what is due to date starts from what was actually paid."""
    paid = _recovered(obj)
    first = [{"due": rows[0]["due"], "amount": str(paid), "interest": "0", "balance": str(owed(obj)), "note": "Recovered before the change"}] if paid else []
    return first + rows


@register
class Loans(Resource):
    key, module, model, emp_path, workflow = "loans", "loans", m.Loan, "employee", "loan"
    label, label_plural = "Loan or advance", "Loans and advances"
    list_fields = ("employee", "type", "amount", "emi", "outstanding", "status", "closed_on")
    filters, search = ("employee", "type", "status", "closed_on", "disbursed_on"), ("employee__search",)
    computed = {"outstanding": ("Outstanding", "money", owed)}
    grants = {"employee": "own:vc", "payroll": "scope:vcxip", "hr_head": "all:vcxip"}
    children = (("loan-entries", "loan"),)
    actions = [Action("disburse", "Record payment", disburse, "process", [F("paid_on", "date", required=True), F("reference", label="Bank reference", required=True)], when=lambda x: x.status == "approved" and not x.disbursed_on, primary=True),
               Action("adjust", "Adjust the balance", adjust_loan, "process", [F("kind", "choice", options=["adjustment", "waiver"], required=True), F("amount", "number", "Amount (minus reduces the balance)", True), F("note", required=True)], when=lambda x: x.disbursed_on and not x.closed_on),
               Action("reschedule", "Change the instalments", reschedule, "process", [F("instalments", "int", required=True), F("start", "date", "First instalment", True)], when=lambda x: x.disbursed_on and not x.closed_on)]

    def clean(self, obj, user, created):
        process.loan_limits(obj)
        obj.emi, obj.schedule = process.schedule(obj.amount, obj.instalments, obj.type.interest_percent, obj.start_recovery)


wf.workflow("loan", "Loan or advance", "loans", lambda o: {"Type": str(o.type), "Amount": f"₹{o.amount:,.0f}", "Instalments": f"{o.instalments} of ₹{o.emi:,.0f}", "Purpose": o.purpose})
simple("loan-entries", m.LoanEntry, "loans", {"employee": "own:v", "payroll": "scope:vx", "hr_head": "all:vx"}, emp_path="loan__employee", label="Loan ledger entry", label_plural="Loan ledger", creatable=False, editable=False, deletable=False, filters=("loan", "kind"), list_fields=("loan", "date", "kind", "amount", "note"))

# ---------------------------------------------------------------- claims

simple("claim-types", m.ClaimType, "claims", {**READ, "employee": "own:v"}, lookup=True, search=("name",), natural_key=("name",), children=(("claim-limits", "claim_type"),))
simple("claim-limits", m.ClaimLimit, "claims", {**READ, "employee": "own:v"}, filters=("claim_type", "grade"), list_fields=("claim_type", "grade", "category", "designation", "per_claim", "per_month"))


def limit_for(claim):
    e = claim.employee
    best, score = None, -1
    for x in claim.type.limits.all():
        if x.grade_id not in (None, e.grade_id) or x.category_id not in (None, e.category_id) or x.designation_id not in (None, e.designation_id):
            continue
        s = 4 * bool(x.designation_id) + 2 * bool(x.grade_id) + bool(x.category_id)
        if s > score:
            best, score = x, s
    return best


def pay_claim(obj, user, data):
    obj.paid_on, obj.payment_reference = data["paid_on"], data["reference"]
    obj.save()
    return "Payment recorded."


CLAIM = {"employee": "own:vc", "manager": "team:v", "hr_exec": "scope:v", "payroll": "scope:vxp", "hr_head": "all:vcxp", "site_supervisor": "own:vc"}


@register
class Claims(Resource):
    key, module, model, emp_path, workflow = "claims", "claims", m.Claim, "employee", "claim"
    list_fields = ("employee", "type", "expense_date", "amount", "approved_amount", "over_limit", "status", "paid_on", "age")
    filters, search, date_field = ("employee", "type", "status", "paid_on", "over_limit", "travel"), ("employee__search", "invoice_number", "vendor"), "expense_date"
    staff_fields = ("approved_amount",)
    grants = CLAIM
    computed = {"age": ("Days waiting", "int", lambda c: (timezone.localdate() - c.created_at.date()).days if not c.paid_on and c.status in ("pending", "approved") else None)}
    actions = [Action("pay", "Record payment", pay_claim, "process", [F("paid_on", "date", required=True), F("reference", required=True)], when=lambda c: c.status == "approved" and not c.paid_on and c.pay_with == "separate" and not c.travel_id, primary=True)]

    def clean(self, obj, user, created):
        if obj.amount <= 0:
            raise Problem("Enter an amount above zero.", "amount")
        if obj.expense_date > timezone.localdate():
            raise Problem("The expense date is in the future.", "expense_date")
        if obj.type.needs_bill and not obj.bill_id:
            raise Problem(f"Attach the bill for a {obj.type.name.lower()} claim.", "bill")
        same = m.Claim.objects.exclude(pk=obj.pk).exclude(status__in=["rejected", "withdrawn", "cancelled"])
        dup = None
        if obj.invoice_number:
            dup = same.filter(invoice_number__iexact=obj.invoice_number.strip(), vendor__iexact=obj.vendor.strip()).first()
        if not dup and obj.bill_id:
            dup = same.filter(bill__sha256=obj.bill.sha256).first()
        if dup:
            raise Problem("This bill has already been claimed" + (f" in your claim of {dup.expense_date:%d %b %Y}." if dup.employee_id == obj.employee_id else " by someone else. Ask finance if you think this is wrong."), "invoice_number")
        obj.duplicate_of = same.filter(employee=obj.employee, type=obj.type, expense_date=obj.expense_date, amount=obj.amount).first()
        lim = limit_for(obj)
        month = same.filter(employee=obj.employee, type=obj.type, expense_date__year=obj.expense_date.year, expense_date__month=obj.expense_date.month).aggregate(t=Sum("amount"))["t"] or 0
        obj.over_limit = bool(lim and ((lim.per_claim and obj.amount > lim.per_claim) or (lim.per_month and month + obj.amount > lim.per_month)))


def claim_approved(obj, user):
    if obj.approved_amount is None:
        obj.approved_amount = obj.amount
        obj.save()


wf.workflow("claim", "Expense claim", "claims", lambda o: {"Type": str(o.type), "Amount": f"₹{o.amount:,.2f}", "Date": o.expense_date.isoformat(), "Vendor": o.vendor, "Details": o.description, **({"Over the limit": "Yes"} if o.over_limit else {}), **({"Possible duplicate": str(o.duplicate_of)} if o.duplicate_of_id else {})}, approved=claim_approved)
wf.KINDS["claim"].fields = ["approved_amount"]


def advance(obj, user, data):
    if data["amount"] > obj.advance_requested:
        raise Problem(f"The approved advance is ₹{obj.advance_requested:,.2f}.", "amount")
    obj.advance_paid, obj.advance_paid_on = data["amount"], data["paid_on"]
    obj.save()
    return "The advance was recorded."


def settle(obj, user, data):
    """Compares approved claims with the advance, and pays or recovers the difference through payroll."""
    if obj.claims.filter(status="pending").exists():
        raise Problem("Some claims for this trip are still waiting for approval.")
    claims = obj.claims.filter(status="approved", paid_on__isnull=True)
    spent = sum((c.approved_amount or c.amount for c in claims), Decimal(0))
    diff = spent - obj.advance_paid
    comps = {c.code: c for c in m.SalaryComponent.objects.filter(code__in=["REIMB", "TRAVEL_REC"])}
    if diff:
        m.PayAdjustment.objects.create(employee=obj.employee, component=comps["REIMB" if diff > 0 else "TRAVEL_REC"], amount=abs(diff), pay_on=timezone.localdate(), reason=f"Settlement of trip to {obj.destination}", source="travel", source_key=f"travel:{obj.pk}", status="approved", created_by=user)
    claims.update(paid_on=timezone.localdate(), payment_reference=f"Trip {obj.pk}")
    obj.settled = True
    obj.save()
    return f"Spent ₹{spent:,.2f} against an advance of ₹{obj.advance_paid:,.2f}. " + ("Nothing is due." if not diff else f"₹{abs(diff):,.2f} will be {'paid' if diff > 0 else 'recovered'} with the next salary.")


@register
class Travel(Resource):
    key, module, model, emp_path, workflow = "travel-requests", "claims", m.TravelRequest, "employee", "travel"
    label, label_plural = "Travel request", "Travel requests"
    list_fields = ("employee", "destination", "start", "end", "estimated_cost", "advance_paid", "status", "settled")
    filters, search = ("employee", "status", "settled"), ("employee__search", "destination")
    grants = CLAIM
    children = (("claims", "travel"),)
    actions = [Action("advance", "Pay the advance", advance, "process", [F("amount", "money", required=True), F("paid_on", "date", required=True)], when=lambda t: t.status == "approved" and t.advance_requested and not t.advance_paid_on, primary=True), Action("settle", "Settle the trip", settle, "process", when=lambda t: t.status == "approved" and not t.settled)]

    def clean(self, obj, user, created):
        if obj.end < obj.start:
            raise Problem("The return date is before the start.", "end")
        if obj.advance_requested > obj.estimated_cost:
            raise Problem("The advance cannot be more than the estimated cost.", "advance_requested")


wf.workflow("travel", "Travel", "travel-requests", lambda o: {"Destination": o.destination, "Dates": f"{o.start} to {o.end}", "Estimated cost": f"₹{o.estimated_cost:,.0f}", "Advance": f"₹{o.advance_requested:,.0f}", "Purpose": o.purpose})

# ---------------------------------------------------------------- tax and compliance


@register
class Declarations(Resource):
    key, module, model, emp_path, workflow = "tax-declarations", "statutory", m.TaxDeclaration, "employee", "tax-declaration"
    list_fields = ("employee", "year", "regime", "status")
    filters, search = ("employee", "year", "regime", "status"), ("employee__search",)
    grants = {"employee": "own:vcu", "payroll": "scope:vx", "hr_head": "all:vx"}
    children = (("tax-proofs", "declaration"),)
    sensitive = dict.fromkeys(("rent_paid", "section_80c", "section_80d", "home_loan_interest", "other_deductions", "other_income", "previous_income", "previous_tds", "previous_pf"), "salary")


wf.workflow("tax-declaration", "Tax declaration", "tax-declarations", lambda o: {"Year": o.year, "Regime": o.get_regime_display()})


def proof(status):
    def run(obj, user, data):
        obj.status, obj.remarks = status, data.get("remarks") or ""
        obj.accepted_amount = data["amount"] if status == "accepted" and data["amount"] is not None else (obj.amount if status == "accepted" else None)
        if obj.accepted_amount and obj.accepted_amount > obj.amount:
            raise Problem("You cannot accept more than was claimed.", "amount")
        obj.save()
        return "Saved."
    return run


simple("tax-proofs", m.TaxProof, "statutory", {"employee": "own:vc", "payroll": "scope:vxp", "hr_head": "all:vxp"}, emp_path="declaration__employee", label="Investment proof", filters=("declaration", "status"), list_fields=("declaration", "section", "amount", "accepted_amount", "status"), readonly=("status", "accepted_amount"), staff_fields=("remarks",), sensitive={"amount": "salary", "accepted_amount": "salary"},
       actions=[Action("accept", "Accept", proof("accepted"), "process", [F("amount", "money", "Accepted amount"), F("remarks")], when=lambda p: p.status != "accepted", primary=True), Action("reject", "Reject", proof("rejected"), "process", [F("amount", "money"), F("remarks", required=True)], when=lambda p: p.status != "rejected", danger=True)])


def file_item(obj, user, data):
    obj.status, obj.filed_on, obj.challan_number, obj.paid_on, obj.paid_amount = "filed", data["filed_on"], data["challan"] or "", data["paid_on"], data["paid_amount"] or 0
    if data["evidence"]:
        obj.evidence = data["evidence"]
        type(data["evidence"]).objects.filter(pk=data["evidence"].pk).update(owner_resource="compliance-items", owner_id=obj.pk)
    obj.save()
    return "Filed." + ("" if obj.paid_amount == obj.liability or not obj.liability else f" The payment differs from the liability by ₹{obj.paid_amount - obj.liability:,.2f}.")


simple("compliance-items", m.ComplianceItem, "statutory", {"payroll": "scope:vcuxip", "hr_exec": "scope:v", "hr_head": "all:vcuxip"}, company_path="company", label="Compliance item", label_plural="Compliance calendar", search=("name", "period"), natural_key=("law", "company", "period"), filters=("law", "company", "status", "due"), date_field="due",
       list_fields=("due", "name", "company", "period", "liability", "paid_amount", "status", "owner"), readonly=("filed_on",), computed={"difference": ("Paid less liability", "money", lambda c: c.paid_amount - c.liability)},
       actions=[Action("file", "Record filing", file_item, "process", [F("filed_on", "date", required=True), F("challan", label="Challan number"), F("paid_on", "date"), F("paid_amount", "money"), F("evidence", "file", "Proof")], when=lambda c: c.status == "pending", primary=True)])

# ---------------------------------------------------------------- benefits

BEN = {"employee": "own:v", "hr_exec": "scope:vcuxi", "hr_head": "all:vcudxi", "payroll": "scope:v"}
simple("benefit-schemes", m.BenefitScheme, "benefits", BEN, search=("name", "provider"), natural_key=("name",), company_path="company", shared_when_blank=True, lookup=True, filters=("kind", "active", "renews_on"), date_field="renews_on", list_fields=("name", "kind", "provider", "renews_on", "members", "active"), computed={"members": ("Members", "int", lambda s: s.enrolments.filter(end__isnull=True).count())}, children=(("benefit-enrolments", "scheme"),))


@register
class Enrolments(Resource):
    key, module, model, emp_path = "benefit-enrolments", "benefits", m.BenefitEnrolment, "employee"
    label, label_plural = "Benefit enrolment", "Benefit enrolments"
    list_fields = ("employee", "scheme", "start", "end", "member_number", "detail")
    filters, search = ("employee", "scheme", "scheme__kind", "end"), ("employee__search",)
    natural_key = ("employee", "scheme", "start")
    grants = BEN

    def clean(self, obj, user, created):
        from core.conditions import match

        s = obj.scheme
        if not match(obj.employee, s.eligibility):
            raise Problem(f"{obj.employee.name} does not meet the conditions for {s.name}.", "scheme")
        open_ = m.BenefitEnrolment.objects.filter(scheme=s, end__isnull=True).exclude(pk=obj.pk)
        if created and open_.filter(employee=obj.employee).exists():
            raise Problem("Already enrolled in this scheme.", "scheme")
        if s.capacity and created and open_.count() >= s.capacity:
            raise Problem(f"{s.name} is full ({s.capacity}).", "scheme")

    def saved(self, obj, user, created):
        people = list(obj.dependants.all())
        if people and not obj.scheme.covers_dependants:
            raise Problem(f"{obj.scheme.name} covers only the employee.", "dependants")
        wrong = next((p for p in people if p.employee_id != obj.employee_id or not p.dependent), None)
        if wrong:
            raise Problem(f"{wrong.name} is not recorded as a dependant of {obj.employee.name}.", "dependants")


simple("medical-claims", m.MedicalClaim, "benefits", {"employee": "own:vc", "hr_exec": "scope:vcux", "hr_head": "all:vcux"}, emp_path="employee", staff_fields=("settled_amount", "status"), sensitive={"patient": "medical", "hospital": "medical", "amount": "medical", "settled_amount": "medical", "treated_on": "medical"}, filters=("employee", "status"), list_fields=("employee", "patient", "treated_on", "amount", "settled_amount", "status"))

# ---------------------------------------------------------------- final settlement


def s_calc(obj, user, data):
    process.calculate_settlement(obj, user)
    return f"Net settlement: ₹{obj.net:,.2f}."


def s_verify(obj, user, data):
    from core.models import ChecklistItem

    left = ChecklistItem.objects.filter(checklist__employee=obj.employee, checklist__kind="exit_clearance", mandatory=True, status="open").count()
    if left:
        raise Problem(f"{left} clearance tasks are still open.")
    if not obj.lines:
        raise Problem("Calculate the settlement first.")
    obj.status, obj.verified_by = "hr_verified", user
    obj.save()
    return "Verified. Finance can now approve it."


def s_approve(obj, user, data):
    process.approve_settlement(obj, user)
    return "Approved. The last salary is recorded and loans are closed."


def s_back(obj, user, data):
    obj.status, obj.verified_by = "draft", None
    obj.save()
    return "Sent back to draft."


def s_pay(obj, user, data):
    from core.letters import issue

    obj.status, obj.paid_on, obj.reference = "paid", data["paid_on"], data["reference"]
    obj.save()
    rows = "".join(f"<tr><td>{x['name']}</td><td>{x['explanation']}</td><td>{Decimal(x['amount']):,.2f}</td></tr>" for x in obj.lines)
    issue("settlement", employee=obj.employee, user=user, extra={"net": f"₹{obj.net:,.2f}", "paid_on": obj.paid_on, "reference": obj.reference, "settlement_table": f"<table><tr><th>Item</th><th>How it was worked out</th><th>₹</th></tr>{rows}</table>"})
    return "Paid. The settlement statement was issued."


@register
class Settlements(Resource):
    key, module, model, emp_path = "settlements", "settlement", m.Settlement, "employee"
    label, label_plural = "Final settlement", "Final settlements"
    list_fields = ("employee", "status", "payable", "recoverable", "net", "due", "age")
    filters, search, date_field = ("status", "employee"), ("employee__search",), "due"
    creatable = deletable = False
    readonly = ("exit", "employee")
    grants = {"employee": "own:v", "hr_exec": "scope:vp", "payroll": "scope:vuxpa", "hr_head": "all:vuxpa"}
    sensitive = dict.fromkeys(("lines", "payable", "recoverable", "net"), "salary")
    computed = {"age": ("Days since last day", "int", lambda s: (timezone.localdate() - s.exit.last_day).days if s.exit.last_day and s.status != "paid" else None)}
    actions = [Action("calculate", "Calculate", s_calc, "process", when=lambda s: s.status == "draft", primary=True), Action("verify", "Verify", s_verify, "process", when=lambda s: s.status == "draft", primary=True), Action("approve", "Approve", s_approve, "approve", when=lambda s: s.status == "hr_verified", who=lambda s, u: s.prepared_by_id != u.pk, primary=True),
               Action("send-back", "Send back", s_back, "process", [F("reason", required=True)], when=lambda s: s.status == "hr_verified"), Action("pay", "Record payment", s_pay, "approve", [F("paid_on", "date", required=True), F("reference", required=True)], when=lambda s: s.status == "approved", primary=True)]

    def prepare(self, qs):
        return qs.select_related("exit")

    def restrict(self, qs, access, action):
        return qs if access.beyond_own(self, action) else qs.filter(status="paid")


# ---------------------------------------------------------------- triggers and actions

event("payroll.approved", "Payroll is approved", "/payroll/{id}")
event("payroll.locked", "Payroll is locked", "/payroll/{id}")
event("salary.paid", "Every salary in a run has been paid", "/payroll/{id}")


@action("lock_payroll", "Lock the approved payroll")
def _lock(obj, rule, url, extra):
    from core.context import actor
    from core.models import User

    process.lock(obj, User.objects.filter(pk=actor.get().user_id).first())
    return "Locked"


@action("publish_payslips", "Publish payslips to employees")
def _publish(obj, rule, url, extra):
    process.publish(m.PayrollRun.objects.get(pk=obj.pk))
    return "Published"


@dates("payroll.cutoff", "The payroll cut-off is near", window=0, url="/approvals")
def _cutoff(a, b):
    from core.dates import DAY
    from org.models import Company

    out = []
    for c in m.PayCycle.objects.filter(active=True):
        _, end = period_for(c, b - DAY * c.cutoff_days)
        if end + DAY * c.cutoff_days == b:
            out += [(co, b) for co in Company.objects.filter(active=True, employees__pay_cycle=c).distinct()]
    return out


@action("remind_approvers", "Remind everyone with approvals waiting")
def _remind(obj, rule, url, extra):
    from core.conditions import fill
    from core.models import User, WorkflowTask
    from core.notify import notify

    people = User.objects.filter(tasks__in=WorkflowTask.objects.filter(status="open", instance__subject__company=obj)).distinct()
    notify(people, fill(rule.subject or "Finish your approvals before payroll closes", obj, extra), fill(rule.message, obj, extra), "/approvals", "approval")
    return f"{people.count()} people"


@dates("compliance.due", "A statutory deadline is near", url="/r/compliance-items/{id}")
def _due(a, b):
    return [(c, c.due) for c in m.ComplianceItem.objects.filter(due__range=(a, b), status="pending").select_related("company", "owner")]


@dates("insurance.renewal", "An insurance policy needs renewal", url="/r/benefit-schemes/{id}")
def _renew(a, b):
    return [(s, s.renews_on) for s in m.BenefitScheme.objects.filter(renews_on__range=(a, b), active=True)]


@dates("settlement.overdue", "A final settlement is overdue", url="/r/settlements/{id}")
def _late(a, b):
    return [(s, s.due) for s in m.Settlement.objects.filter(due__range=(a, b)).exclude(status="paid").select_related("employee")]


__all__ = ["Access"]
