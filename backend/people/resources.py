import datetime
import re

from django.utils import timezone

from core import workflow as wf
from core.automation import dates, emit, event
from core.db import atomic
from core.errors import Problem
from core.resources import HR_RECORD, Action, F, Resource, low, register, simple

from . import models as m
from . import services

ACTIVE = ("active", "on_notice")
SELF = {"employee": "own:vcu", "hr_exec": "scope:vcudxi", "hr_head": "all:vcudxi"}


def service(e):
    d = ((e.left_on or timezone.localdate()) - e.joined_on).days
    return f"{d // 365} years {d % 365 // 30} months" if d >= 0 else "Not joined yet"


def rehire(obj, user, data):
    """A new employment record linked to the old one, so earlier history stays as it was."""
    if obj.status != "separated":
        raise Problem("Only someone who has left can be rehired.")
    if not obj.rehire_eligible:
        raise Problem(f"This person is marked as not eligible for rehire. {obj.rehire_note}")
    if data["joined_on"] <= obj.left_on:
        raise Problem("The new joining date must be after the last working day.", "joined_on")
    with atomic():
        old = m.Employee.objects.get(pk=obj.pk)
        copy = m.Employee.objects.get(pk=obj.pk)
        copy.pk, copy._state.adding = None, True
        copy.code = services.next_code(data["company"] or old.company)
        copy.previous, copy.joined_on, copy.group_joined_on, copy.left_on, copy.status = old, data["joined_on"], None, None, "active" if data["joined_on"] <= timezone.localdate() else "pre_joining"
        copy.confirmed_on, copy.created_by, copy.buddy, copy.pay_hold = None, user, None, False
        for f in ("company", "site", "department", "designation", "manager"):
            if data[f]:
                setattr(copy, f, data[f])
        if copy.site.company_id != copy.company_id:
            raise Problem("This site belongs to another company.", "site")
        copy.probation_end = services.probation_end(copy)
        copy.save()
        services.open_job(copy, reason="rehire")
        from core.models import User

        User.objects.filter(employee=old).update(employee=copy, is_active=True)
        for model in (m.FamilyMember, m.EmergencyContact, m.Education, m.BankAccount, m.Nominee):
            for row in model.objects.filter(employee=old):
                row.pk, row._state.adding, row.employee = None, True, copy
                row.save()
        emit("employee.joined", copy)
    return {"detail": f"Rehired as {copy.code}. Earlier records stay on {old.code}.", "go": f"/r/employees/{copy.pk}"}


def joined(obj, user, data):
    with atomic():
        obj.status = "active"
        obj.save()
        emit("employee.joined", obj)
    return "Marked as joined. Tasks were created for each department."


@register
class Employees(Resource):
    key, module, model = "employees", "employees", m.Employee
    emp_path = ""
    help = "One record for each person, with their current job. Use a movement to change the job, so that history is kept."
    list_fields = ("code", "first_name", "last_name", "company", "site", "department", "designation", "status", "joined_on")
    search = ("search",)
    filters = ("company", "site", "department", "designation", "category", "status", "manager", "gender")
    ordering = ("code",)
    natural_key = ("code",)
    lookup = True
    deletable = False
    date_field = "joined_on"
    readonly = ("status", "left_on", "confirmed_on", "previous", "rehire_eligible", "rehire_note", "search")
    exclude = ("search",)
    sensitive = {"pan": "identity", "uan": "identity", "pf_number": "identity", "esi_number": "identity", "aadhaar_last4": "identity", "pf_member": "identity", "pf_on_full_wages": "identity", "eps_member": "identity",
                 "tax_regime": "salary", "pay_hold": "salary", "phone": "private", "personal_email": "private", "current_address": "private", "permanent_address": "private", "birth_date": "private",
                 "marital_status": "private", "disability": "medical", "blood_group": "medical", "rehire_note": "private", "rehire_eligible": "private"}
    grants = {"employee": "own:v", "manager": "team:v", "hr_exec": "scope:vcuxip", "hr_head": "all:vcuxip", "payroll": "scope:vx", "site_supervisor": "site:v"}
    computed = {"service": ("Length of service", "text", service)}
    children = (("job-history", "employee"), ("movements", "employee"), ("contracts", "employee"), ("family", "employee"), ("emergency-contacts", "employee"), ("education", "employee"), ("experience", "employee"),
                ("bank-accounts", "employee"), ("nominees", "employee"), ("employee-documents", "employee"), ("salaries", "employee"), ("payslips", "employee"), ("loans", "employee"), ("attendance-days", "employee"),
                ("leave-requests", "employee"), ("leave-ledger", "employee"), ("goals", "employee"), ("appraisals", "employee"), ("enrolments", "employee"), ("employee-skills", "employee"), ("certifications", "employee"),
                ("award-nominations", "employee"), ("asset-allocations", "employee"), ("letters", "employee"), ("benefit-enrolments", "employee"), ("exits", "employee"))
    actions = [
        Action("joined", "Confirm joining", joined, "process", when=lambda e: e.status == "pre_joining", primary=True, help="Starts the onboarding tasks."),
        Action("rehire", "Rehire", rehire, "process", [F("joined_on", "date", "New joining date", True), F("company", "link", target="companies"), F("site", "link", target="sites"), F("department", "link", target="departments"),
                                                       F("designation", "link", target="designations"), F("manager", "link", target="employees")], when=lambda e: e.status == "separated"),
    ]
    JOB = {"company", "site", "department", "designation", "grade", "category", "manager", "functional_manager", "cost_centre", "project", "pay_cycle", "holiday_calendar", "contractor"}

    def clean(self, obj, user, created):
        if obj.pan and not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", obj.pan):
            raise Problem("A PAN looks like ABCDE1234F.", "pan")
        if obj.uan and not re.fullmatch(r"\d{12}", obj.uan):
            raise Problem("A UAN has 12 digits.", "uan")
        if obj.aadhaar_last4 and not re.fullmatch(r"\d{4}", obj.aadhaar_last4):
            raise Problem("Enter only the last four digits. The full Aadhaar number must not be stored.", "aadhaar_last4")
        if obj.birth_date and obj.birth_date > obj.joined_on - datetime.timedelta(days=14 * 365):
            raise Problem("The date of birth makes this person younger than 14 on joining.", "birth_date")
        if obj.site.company_id != obj.company_id:
            raise Problem("This site belongs to another company.", "site")
        if not created:
            old = m.Employee.objects.get(pk=obj.pk)
            changed = [f for f in self.JOB if getattr(old, f"{f}_id") != getattr(obj, f"{f}_id")]
            if changed:
                raise Problem(f"Use an employee movement to change the {', '.join(sorted(changed)).replace('_', ' ')}, so that history is kept.", changed[0], 409)
            if old.joined_on != obj.joined_on:
                if old.payslips.exists():
                    raise Problem("The joining date cannot change after pay has been calculated.", "joined_on")
                m.JobRecord.objects.filter(employee=obj, reason__in=["joining", "rehire"]).update(start=obj.joined_on)
        elif obj.probation_end is None:
            obj.probation_end = services.probation_end(obj)

    def saved(self, obj, user, created):
        if created:
            services.open_job(obj)


simple("job-history", m.JobRecord, "movements", {"employee": "own:v", "manager": "team:v", "hr_exec": "scope:vx", "hr_head": "all:vx", "payroll": "scope:v"}, emp_path="employee", label="Job history", label_plural="Job history", creatable=False,
       editable=False, deletable=False, list_fields=("start", "end", "reason", "company", "site", "department", "designation", "manager"), filters=("employee", "reason"), help="Every job a person has held. These rows are never changed.")

P = dict(emp_path="employee", filters=("employee",))
simple("family", m.FamilyMember, "employees", SELF, label="Family member", sensitive={"phone": "private", "birth_date": "private", "name": "private"}, **P)
simple("emergency-contacts", m.EmergencyContact, "employees", {**SELF, "site_supervisor": "site:v", "manager": "team:v"}, **P)
simple("education", m.Education, "employees", {**SELF, "manager": "team:v"}, label_plural="Education", **P)
simple("experience", m.Experience, "employees", {**SELF, "manager": "team:v"}, label="Previous job", label_plural="Previous jobs", **P)
def nominee_shares(o):
    others = m.Nominee.objects.filter(employee_id=o.employee_id, scheme=o.scheme).exclude(pk=o.pk).values_list("share_percent", flat=True)
    if not 0 < o.share_percent <= 100 - sum(others):
        raise Problem(f"The shares of one scheme cannot pass 100%. {100 - sum(others):g}% is left.", "share_percent")


simple("nominees", m.Nominee, "employees", SELF, clean=lambda self, o, u, c: nominee_shares(o), sensitive={"name": "private", "birth_date": "private"}, **P)


@register
class BankAccounts(Resource):
    key, module, model, emp_path = "bank-accounts", "employees", m.BankAccount, "employee"
    help = "Add a new account with a start date to change where salary goes. The number is encrypted and shown only as its last four digits."
    sensitive = {"account_number": "bank", "ifsc": "bank", "account_holder": "bank", "bank_name": "bank"}
    staff_fields = ("verified",)
    filters = ("employee", "verified")
    search = ("employee__search",)
    deletable = False
    list_fields = ("employee", "bank_name", "account_number", "ifsc", "effective_from", "verified")
    grants = {"employee": "own:vc", "hr_exec": "scope:vcu", "hr_head": "all:vcu", "payroll": "scope:vcu"}

    def clean(self, obj, user, created):
        if not re.fullmatch(r"\d{6,18}", obj.account_number or ""):
            raise Problem("An account number has 6 to 18 digits.", "account_number")
        obj.ifsc = obj.ifsc.upper()
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", obj.ifsc):
            raise Problem("An IFSC looks like ABCD0123456.", "ifsc")
        if not created:
            old = m.BankAccount.objects.get(pk=obj.pk)
            if old.verified and old.account_number != obj.account_number:
                raise Problem("A verified account cannot be changed. Add a new one instead.", "account_number", 409)


def verify_doc(status):
    def run(obj, user, data):
        obj.status, obj.remarks = status, data.get("remarks") or ""
        obj.save()
        return f"Marked as {status}."
    return run


@register
class EmployeeDocuments(Resource):
    key, module, model, emp_path = "employee-documents", "documents", m.EmployeeDocument, "employee"
    list_fields = ("employee", "type", "file", "expires_on", "status")
    filters, search, date_field = ("employee", "type", "status", "expires_on"), ("employee__search", "type__name"), "expires_on"
    readonly = ("status",)
    staff_fields = ("remarks",)
    grants = {"employee": "own:vc", "hr_exec": "scope:vcudxp", "hr_head": "all:vcudxp"}

    def clean(self, obj, user, created):
        if obj.type.has_expiry and not obj.expires_on:
            raise Problem(f"Enter the date on which this {low(obj.type.name)} expires.", "expires_on")

    actions = [Action("verify", "Verify", verify_doc("verified"), "process", when=lambda d: d.status != "verified", primary=True),
               Action("reject", "Reject", verify_doc("rejected"), "process", [F("remarks", required=True)], when=lambda d: d.status != "rejected", danger=True)]


@register
class Corrections(Resource):
    key, module, model, emp_path, workflow = "corrections", "selfservice", m.CorrectionRequest, "employee", "correction"
    label, label_plural = "Profile correction", "Profile corrections"
    help = "Ask HR to correct your details. The change is made when it is approved."
    list_fields = ("employee", "field", "new_value", "status")
    filters, search = ("employee", "status", "field"), ("employee__search",)
    sensitive = {"old_value": "private", "new_value": "private"}
    grants = {"employee": "own:vc", "hr_exec": "scope:vc", "hr_head": "all:vc"}

    def clean(self, obj, user, created):
        obj.old_value = str(getattr(obj.employee, obj.field) or "")
        try:
            m.Employee._meta.get_field(obj.field).clean(obj.new_value, obj.employee)
        except Exception:
            raise Problem("The new value is not valid for this field. Dates look like 1990-05-31.", "new_value")


def apply_correction(obj, user):
    e = m.Employee.objects.get(pk=obj.employee_id)
    setattr(e, obj.field, m.Employee._meta.get_field(obj.field).to_python(obj.new_value))
    e.save()


wf.workflow("correction", "Profile correction", "corrections", lambda o: {"Field": o.get_field_display(), "From": o.old_value, "To": o.new_value, "Reason": o.reason}, approved=apply_correction)

# ---------------------------------------------------------------- movements

MOVES = {"new_company": "company", "new_site": "site", "new_department": "department", "new_designation": "designation", "new_grade": "grade", "new_category": "category", "new_manager": "manager", "new_cost_centre": "cost_centre", "new_pay_cycle": "pay_cycle"}
LETTER = {"transfer": "transfer", "department_change": "transfer", "promotion": "promotion", "deputation": "deputation", "salary_revision": "salary-revision", "demotion": "transfer", "designation_change": "promotion", "employment_conversion": "promotion", "manager_change": "transfer"}


@register
class Movements(Resource):
    key, module, model, emp_path, workflow = "movements", "movements", m.Movement, "employee", "movement"
    help = "Transfers, promotions, pay revisions and other changes, each with a start date. Nothing already recorded is overwritten."
    list_fields = ("employee", "kind", "effective_from", "status", "applied")
    filters, search, date_field = ("employee", "kind", "status"), ("employee__search",), "effective_from"
    sensitive = {"new_ctc": "salary"}
    grants = {"employee": "own:v", "manager": "team:vc", "hr_exec": "scope:vcx", "hr_head": "all:vcxp", "payroll": "scope:v"}

    def clean(self, obj, user, created):
        changes = {k: getattr(obj, k) for k in MOVES if getattr(obj, f"{k}_id")}
        if not changes and not obj.new_ctc:
            raise Problem("Choose at least one thing to change.")
        if obj.employee.status == "separated":
            raise Problem("This person has left. Rehire them instead.", "employee")
        if obj.effective_from < obj.employee.joined_on:
            raise Problem("The change cannot start before the person joined.", "effective_from")
        if obj.kind == "deputation" and not obj.effective_to:
            raise Problem("Enter the date the deputation ends.", "effective_to")
        company = obj.new_company or obj.employee.company
        site = obj.new_site or obj.employee.site
        if site.company_id != company.pk:
            raise Problem("The site and company do not match. Choose a site of the new company.", "new_site")
        up, seen = obj.new_manager, set()
        while up and up.pk not in seen:
            if up.pk == obj.employee_id:
                raise Problem("This person already manages the new manager, so it would form a loop.", "new_manager")
            seen.add(up.pk)
            up = up.manager
        job = services.job_on(obj.employee, obj.effective_from) or obj.employee
        obj.previous_values = {v: [getattr(job, f"{v}_id"), str(getattr(job, v) or "")] for k, v in MOVES.items() if k in changes}


def apply_movement(obj, user):
    changes = {v: getattr(obj, k) for k, v in MOVES.items() if getattr(obj, f"{k}_id")}
    if changes:
        services.change_job(obj.employee, obj.effective_from, changes, obj.kind, obj, obj.effective_to)
    if obj.new_ctc:
        from payroll.structure import set_salary

        s = obj.employee.salaries.filter(start__lte=obj.effective_from).order_by("-start").first()
        if not s:
            raise Problem("Set a first salary for this person before revising it.")
        set_salary(obj.employee, s.structure, obj.new_ctc, obj.effective_from, "promotion" if obj.kind == "promotion" else "increment", user=user, movement=obj)
    obj.applied = True
    obj.save()
    from core.letters import issue

    issue(LETTER[obj.kind], employee=obj.employee, user=user, extra={"effective_from": obj.effective_from, "effective_to": obj.effective_to or "further notice", "salary_table": "", "change_summary": ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in changes.items()), "annual_ctc": f"₹{obj.new_ctc:,.0f}" if obj.new_ctc else ""})


wf.workflow("movement", "Employee movement", "movements", lambda o: {"Change": o.get_kind_display(), "From": o.effective_from.isoformat(), **{k.replace("new_", "New ").replace("_", " "): str(getattr(o, k)) for k in MOVES if getattr(o, f"{k}_id")}, "Pay change": "Yes" if o.new_ctc else "No"}, approved=apply_movement)

# ---------------------------------------------------------------- probation


@register
class Probation(Resource):
    key, module, model, emp_path, workflow = "probation-reviews", "probation", m.ProbationReview, "employee", "probation"
    help = "The manager reviews the person, and HR approves confirming, extending or ending the employment."
    list_fields = ("employee", "due", "decision", "extend_to", "status")
    filters, search, date_field = ("employee", "decision", "status"), ("employee__search",), "due"
    auto_submit = False
    grants = {"employee": "own:v", "manager": "team:vcu", "hr_exec": "scope:vcux", "hr_head": "all:vcux"}
    sensitive = {}

    def clean(self, obj, user, created):
        if obj.decision == "extend" and (not obj.extend_to or (obj.employee.probation_end and obj.extend_to <= obj.employee.probation_end)):
            raise Problem("Enter an end date later than the present one.", "extend_to")
        for f in ("performance", "conduct", "attendance_rating"):
            v = getattr(obj, f)
            if v is not None and not 1 <= v <= 5:
                raise Problem("Use a rating from 1 to 5.", f)
        if not created and not obj.decision:
            raise Problem("Choose a decision before you send the review.", "decision")
        obj.previous_end = obj.employee.probation_end


def decide_probation(obj, user):
    from core.letters import issue

    e = m.Employee.objects.get(pk=obj.employee_id)
    if obj.decision == "confirm":
        e.confirmed_on = max(e.probation_end or timezone.localdate(), e.joined_on)
        e.save()
        issue("confirmation", employee=e, user=user, extra={"confirmed_on": e.confirmed_on})
    elif obj.decision == "extend":
        e.probation_end = obj.extend_to
        e.save()
        issue("probation-extension", employee=e, user=user, extra={"extend_to": obj.extend_to})
    else:
        from core.access import users_with_role
        from core.notify import notify

        notify(users_with_role("hr_head"), f"Probation not confirmed: {e}", "The approved review recommends ending employment. Record an exit to continue.", f"/r/employees/{e.pk}", "alert")


wf.workflow("probation", "Probation review", "probation-reviews", lambda o: {"Decision": o.get_decision_display(), "Extend to": str(o.extend_to or ""), "Feedback": o.feedback}, approved=decide_probation)

# ---------------------------------------------------------------- contracts and assets


def renew(obj, user, data):
    if obj.renewals.exclude(status__in=["rejected", "withdrawn"]).exists():
        raise Problem("A renewal already exists for this contract.")
    if data["start"] <= obj.start or data["end"] <= data["start"]:
        raise Problem("Check the dates. The renewal must start after the old contract and end after it starts.", "start")
    n = m.Contract.objects.create(employee=obj.employee, kind=obj.kind, start=data["start"], end=data["end"], terms=data["terms"] or obj.terms, template=obj.template, renewal_of=obj, created_by=user)
    wf.submit("contract", n, user)
    return {"detail": "The renewal was sent for approval.", "go": f"/r/contracts/{n.pk}"}


def complete(obj, user, data):
    obj.completed_on = data["completed_on"]
    obj.save()
    return "Apprenticeship marked as complete."


def contract_letter(obj, user, data):
    from core.letters import issue

    letter = issue({"nda": "nda", "apprenticeship": "apprenticeship"}.get(obj.kind, "agreement"), employee=obj.employee, user=user, extra={"start": obj.start, "end": obj.end or "further notice", "terms": obj.terms, "trade": obj.employee.designation or ""})
    return {"detail": "The document was created.", "go": f"/letter/{letter.pk}"}


@register
class Contracts(Resource):
    key, module, model, emp_path, workflow = "contracts", "contracts", m.Contract, "employee", "contract"
    list_fields = ("employee", "kind", "number", "start", "end", "status")
    filters, search, date_field = ("employee", "kind", "status", "end"), ("employee__search", "number"), "end"
    grants = {**HR_RECORD, "manager": "team:v"}
    children = ()
    actions = [Action("renew", "Renew", renew, "create", [F("start", "date", required=True), F("end", "date", required=True), F("terms", "longtext")], when=lambda c: c.status == "approved" and c.end),
               Action("document", "Create the document", contract_letter, "process", when=lambda c: c.status == "approved"),
               Action("complete", "Mark as completed", complete, "process", [F("completed_on", "date", required=True)], when=lambda c: c.kind == "apprenticeship" and c.status == "approved" and not c.completed_on)]

    def clean(self, obj, user, created):
        if obj.end and obj.end <= obj.start:
            raise Problem("The end date must be after the start date.", "end")
        if obj.kind in ("fixed_term", "apprenticeship") and not obj.end:
            raise Problem("Enter the end date for this kind of contract.", "end")


wf.workflow("contract", "Contract", "contracts", lambda o: {"Kind": o.get_kind_display(), "Start": o.start.isoformat(), "End": str(o.end or "Open")})

simple("assets", m.Asset, "onboarding", {"hr_exec": "scope:vcuxi", "hr_head": "all:vcudxi", "sysadmin": "all:vcu", "site_supervisor": "site:v"}, company_path="company", site_path="site", search=("tag", "name", "serial"), natural_key=("tag",), filters=("kind", "status", "site"), children=(("asset-allocations", "asset"),))


def acknowledge_asset(obj, user, data):
    if user.employee_id != obj.employee_id:
        raise Problem("Only the person who received the item can confirm it.", code=403)
    obj.acknowledged_at = timezone.now()
    obj.save()
    return "Thank you. Receipt confirmed."


def return_asset(obj, user, data):
    obj.returned_on, obj.condition, obj.recovery_amount, obj.remarks = data["returned_on"], data["condition"], data["recovery_amount"] or 0, data["remarks"] or ""
    obj.save()
    obj.asset.status = {"good": "available", "damaged": "retired", "lost": "lost"}[obj.condition]
    obj.asset.save()
    return "Return recorded."


@register
class Allocations(Resource):
    key, module, model, emp_path = "asset-allocations", "onboarding", m.AssetAllocation, "employee"
    label, label_plural = "Asset allocation", "Asset allocations"
    list_fields = ("employee", "asset", "issued_on", "acknowledged_at", "returned_on", "condition")
    filters, search = ("employee", "asset", "condition", "returned_on"), ("employee__search", "asset__tag")
    readonly = ("returned_on", "condition", "recovery_amount")
    grants = {"employee": "own:v", "manager": "team:v", "hr_exec": "scope:vcuxp", "hr_head": "all:vcuxp", "site_supervisor": "site:vc"}
    deletable = False
    actions = [Action("acknowledge", "Confirm receipt", acknowledge_asset, "view", when=lambda a: not a.acknowledged_at and not a.returned_on, primary=True),
               Action("return", "Record return", return_asset, "process", [F("returned_on", "date", required=True), F("condition", "choice", options=["good", "damaged", "lost"], required=True), F("recovery_amount", "money", "Agreed recovery"), F("remarks")], when=lambda a: not a.returned_on)]

    def clean(self, obj, user, created):
        if created and obj.asset.status != "available":
            raise Problem("This item is not available. Choose another one or record its return first.", "asset")

    def saved(self, obj, user, created):
        if created:
            obj.asset.status = "allocated"
            obj.asset.save()


# ---------------------------------------------------------------- triggers

event("employee.joined", "An employee joins", "/r/employees/{id}")
event("movement.approved", "An employee movement is approved", "/r/movements/{id}")


@dates("probation.ending", "Probation is about to end", url="/r/employees/{id}")
def _probation(a, b):
    return [(e, e.probation_end) for e in m.Employee.objects.filter(probation_end__range=(a, b), confirmed_on__isnull=True, status__in=ACTIVE).select_related("manager", "department")]


@dates("contract.ending", "A contract is about to end", url="/r/contracts/{id}")
def _contract(a, b):
    return [(c, c.end) for c in m.Contract.objects.filter(end__range=(a, b), status="approved", completed_on__isnull=True, renewals__isnull=True, employee__status__in=ACTIVE).select_related("employee")]


@dates("asset.replacement", "Safety equipment or a uniform is due for replacement", url="/r/asset-allocations/{id}")
def _replacement(a, b):
    return [(x, x.replacement_due) for x in m.AssetAllocation.objects.filter(replacement_due__range=(a, b), returned_on__isnull=True, employee__status__in=ACTIVE).select_related("employee", "asset")]


@dates("document.expiring", "An employee document is about to expire", url="/r/employee-documents/{id}")
def _document(a, b):
    return [(d, d.expires_on) for d in m.EmployeeDocument.objects.filter(expires_on__range=(a, b), employee__status__in=ACTIVE).select_related("employee", "type")]


def yearly(field):
    def find(a, b):
        out = []
        for e in m.Employee.objects.filter(status__in=ACTIVE, **{f"{field}__isnull": False, f"{field}__month": b.month, f"{field}__day": b.day}):
            if getattr(e, field).year < b.year:
                out.append((e, b))
        return out
    return find


dates("birthday", "An employee has a birthday", window=0, url="/directory")(yearly("birth_date"))
dates("anniversary", "An employee has a work anniversary", window=0, url="/directory")(yearly("joined_on"))
