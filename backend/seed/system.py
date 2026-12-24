"""Setup data that every installation needs. Running it again adds what is missing and never changes what an admin has edited."""
from core.access import PSEUDO, ROLES, parse
from core.models import AutomationRule, ChecklistTemplateItem, CustomForm, Guide, LetterTemplate, MonitoringParameter, ReportDefinition, RetentionRule, Role, RolePermission, Setting, WorkflowDefinition, WorkflowStep
from core.resources import REGISTRY
from org.models import DocumentType, State
from payroll.models import SalaryComponent, StatutoryRule

from .forms import FORMS
from .guides import GUIDES
from .letters import LETTERS
from .rules import COMPONENTS, RULES

STATES = {"AP": "Andhra Pradesh", "AR": "Arunachal Pradesh", "AS": "Assam", "BR": "Bihar", "CG": "Chhattisgarh", "GA": "Goa", "GJ": "Gujarat", "HR": "Haryana", "HP": "Himachal Pradesh", "JH": "Jharkhand", "KA": "Karnataka", "KL": "Kerala", "MP": "Madhya Pradesh",
          "MH": "Maharashtra", "MN": "Manipur", "ML": "Meghalaya", "MZ": "Mizoram", "NL": "Nagaland", "OD": "Odisha", "PB": "Punjab", "RJ": "Rajasthan", "SK": "Sikkim", "TN": "Tamil Nadu", "TS": "Telangana", "TR": "Tripura", "UP": "Uttar Pradesh", "UK": "Uttarakhand",
          "WB": "West Bengal", "AN": "Andaman and Nicobar Islands", "CH": "Chandigarh", "DN": "Dadra and Nagar Haveli and Daman and Diu", "DL": "Delhi", "JK": "Jammu and Kashmir", "LA": "Ladakh", "LD": "Lakshadweep", "PY": "Puducherry"}


def c(field, op, value=None):
    return {"field": field, "op": op, "value": value}


M, M2, DH = ("manager", None), ("manager2", None), ("department_head", None)


def R(key):
    return ("role", key)


# key, name, conditions, steps (name, approver, hours, conditions, escalate to)
WORKFLOWS = [
    ("requisition", "Manpower requisition", [], [("Department head", DH, 48, []), ("HR", R("hr_exec"), 48, []), ("Finance", R("payroll"), 48, []), ("Management", R("management"), 120, [])]),
    ("headcount-plan", "Headcount plan", [], [("HR head", R("hr_head"), 72, []), ("Management", R("management"), 120, [])]),
    ("offer", "Job offer", [], [("HR head", R("hr_head"), 24, []), ("Management, above the budget", R("management"), 48, [c("over_budget", "gt", 0)])]),
    ("correction", "Profile correction", [], [("HR", R("hr_exec"), 72, [])]),
    ("movement", "Employee movement", [], [("Manager", M, 48, []), ("HR head", R("hr_head"), 72, [])]),
    ("probation", "Probation review", [], [("HR", R("hr_exec"), 72, [])]),
    ("contract", "Contract", [], [("HR head", R("hr_head"), 72, [])]),
    ("regularisation", "Attendance correction", [], [("Manager", M, 48, [])]),
    ("outdoor", "On duty, home or gate pass", [], [("Manager", M, 24, [])]),
    ("shift-request", "Shift change or swap", [], [("Manager", M, 24, [])]),
    ("overtime", "Overtime", [], [("Manager", M, 48, []), ("HR, above four hours", R("hr_exec"), 48, [c("hours", "gt", 4)])]),
    ("leave", "Leave", [], [("Manager", M, 48, []), ("HR, above ten days", R("hr_exec"), 48, [c("days", "gt", 10)])]),
    ("leave-encashment", "Leave encashment", [], [("HR", R("hr_exec"), 72, [])]),
    ("wage-statement", "Contractor bill", [], [("HR head", R("hr_head"), 72, [])]),
    ("adjustment", "Pay adjustment", [], [("HR head", R("hr_head"), 48, [])]),
    ("loan", "Loan or advance", [], [("Manager", M, 48, []), ("Payroll", R("payroll"), 48, []), ("HR head, above 50,000", R("hr_head"), 72, [c("amount", "gt", 50000)])]),
    ("claim", "Expense claim", [], [("Manager", M, 48, []), ("Finance", R("payroll"), 72, [])]),
    ("travel", "Travel", [], [("Manager", M, 48, []), ("Finance, when an advance is asked for", R("payroll"), 48, [c("advance_requested", "gt", 0)])]),
    ("tax-declaration", "Tax declaration", [], [("Payroll", R("payroll"), 120, [])]),
    ("enrolment", "Training", [], [("Manager", M, 72, [])]),
    ("award", "Award", [], [("HR head", R("hr_head"), 120, [])]),
    ("exit", "Exit", [], [("Manager", M, 48, []), ("HR", R("hr_exec"), 72, [])]),
    ("policy", "HR policy", [], [("HR head", R("hr_head"), 120, [])]),
    ("form", "Custom form", [c("form.needs_approval", "eq", True)], [("Manager", M, 72, [])]),
]

# key, name, trigger, offset, repeat, conditions, action, recipients, subject, message, escalate after, escalate to
AUTOMATION = [
    ("requisition-position", "Create the position when a requisition is approved", "requisition.approved", 0, 0, [], "create_position", [], "", "", 0, []),
    ("offer-checklist", "Pre-joining checklist when an offer is accepted", "offer.accepted", 0, 0, [], "pre_joining_checklist", [], "", "", 0, []),
    ("joined-onboarding", "Onboarding tasks for every department when someone joins", "employee.joined", 0, 0, [], "onboarding_checklist", [], "", "", 0, []),
    ("probation-expiry", "Probation about to end", "probation.ending", 30, 10, [], "notify", ["manager", "role:hr_exec"], "Probation of {{ employee_name }} ends on {{ date }}", "Give your feedback and recommend confirmation, an extension or an exit.", 25, ["role:hr_head"]),
    ("contract-expiry", "Contract about to end", "contract.ending", 30, 10, [], "notify", ["role:hr_exec", "department_head"], "The contract of {{ employee_name }} ends on {{ date }}", "Renew it or plan the exit.", 25, ["role:hr_head"]),
    ("missing-punch", "Missing punch", "punch.missing", -1, 0, [], "notify", ["employee"], "A punch is missing on {{ date }}", "Send an attendance correction, or the day may be unpaid.", 0, []),
    ("regularisation-overdue", "Attendance correction overdue", "regularisation.waiting", -2, 2, [], "notify", ["manager"], "An attendance correction for {{ employee_name }} is overdue", "It has waited for more than two days. Please decide it before payroll closes.", 4, ["role:hr_exec"]),
    ("leave-approved", "Tell the employee and team when leave is approved", "leave.approved", 0, 0, [], "notify", ["employee"], "Your leave from {{ start }} to {{ end }} is approved", "The leave balance and attendance are already updated.", 0, []),
    ("leave-accrual", "Credit leave on the accrual date", "month.start", 0, 0, [], "credit_leave", [], "", "", 0, []),
    ("overtime-threshold", "Overtime threshold reached", "overtime.approved", 0, 0, [c("month_hours", "gt", 40)], "notify", ["manager", "role:hr_exec"], "{{ employee_name }} has reached {{ month_hours }} overtime hours this month", "Check the limits on working hours before approving more.", 0, []),
    ("payroll-cutoff", "Payroll cut-off approaching", "payroll.cutoff", 2, 0, [], "remind_approvers", [], "Payroll closes on {{ date }}", "Requests still waiting for you will miss this month's salary.", 0, []),
    ("payroll-lock", "Lock payroll when it is approved", "payroll.approved", 0, 0, [], "lock_payroll", [], "", "", 0, []),
    ("payslip-publish", "Publish payslips when salary is paid", "salary.paid", 0, 0, [], "publish_payslips", [], "", "", 0, []),
    ("statutory-deadline", "Statutory deadline approaching", "compliance.due", 7, 3, [], "notify", ["owner", "role:payroll"], "{{ name }} is due on {{ date }}", "File it and attach the challan.", 6, ["role:hr_head"]),
    ("birthday", "Birthday wishes", "birthday", 0, 0, [], "publish_wish", [], "Happy birthday, {{ first_name }}!", "Wishing you a wonderful year ahead.", 0, []),
    ("anniversary", "Work anniversary", "anniversary", 0, 0, [], "publish_wish", [], "Congratulations on your work anniversary, {{ first_name }}!", "Thank you for everything you do.", 0, []),
    ("certificate-expiry", "Training certificate expiring", "certificate.expiring", 30, 0, [], "renew_training", [], "", "", 0, []),
    ("cycle-started", "Assign appraisals when a cycle starts", "cycle.started", 0, 0, [], "assign_appraisals", [], "", "", 0, []),
    ("exit-checklist", "Exit checklist when a resignation is accepted", "exit.approved", 0, 0, [], "exit_checklist", [], "", "", 0, []),
    ("last-day", "Turn off access after the last working day", "lastday.reached", -1, 0, [], "revoke_access", [], "", "", 0, []),
    ("settlement-overdue", "Final settlement overdue", "settlement.overdue", -1, 2, [], "notify", ["role:hr_exec", "role:payroll"], "The final settlement of {{ employee_name }} is overdue", "It was due on {{ date }}.", 3, ["role:hr_head"]),
    # useful extras
    ("asset-replacement", "Safety equipment or uniform to replace", "asset.replacement", 7, 7, [], "notify", ["role:hr_exec", "role:site_supervisor"], "{{ employee_name }} needs a new {{ asset }} by {{ date }}", "Record the return of the old item, then issue a new one.", 0, []),
    ("document-expiry", "Employee document expiring", "document.expiring", 30, 10, [], "notify", ["employee", "role:hr_exec"], "A document of {{ employee_name }} expires on {{ date }}", "Upload the renewed document.", 0, []),
    ("training-overdue", "Mandatory training overdue", "training.overdue", -1, 7, [], "notify", ["employee", "manager"], "Mandatory training for {{ employee_name }} is overdue", "It was due on {{ date }}.", 14, ["role:hr_exec"]),
    ("workorder-expiry", "Work order expiring", "workorder.ending", 30, 10, [], "notify", ["role:hr_exec"], "Work order {{ number }} ends on {{ date }}", "Renew it before the workers' deployment ends.", 0, []),
    ("contractor-licence", "Contractor document expiring", "contractor.document.expiring", 30, 10, [], "notify", ["role:hr_exec"], "A contractor document expires on {{ date }}", "Ask the contractor for the renewed document.", 0, []),
    ("interview-reminder", "Interview reminder", "interview.tomorrow", 1, 0, [], "notify", ["owner"], "You have an interview on {{ date }}", "Open it to see the candidate and the scorecard.", 0, []),
    ("insurance-renewal", "Insurance renewal", "insurance.renewal", 45, 15, [], "notify", ["role:hr_exec"], "{{ name }} is due for renewal on {{ date }}", "Ask the provider for renewal terms.", 0, []),
    ("policy-review", "Policy review due", "policy.review", 30, 0, [], "notify", ["role:hr_head"], "“{{ title }}” is due for review on {{ date }}", "Check that it still matches the law and how you work.", 0, []),
    ("case-due", "Confidential case near its due date", "case.due", 2, 2, [], "notify", ["assignee"], "A case assigned to you is due on {{ date }}", "", 4, ["role:hr_head"]),
]

CHECKLIST = {
    "pre_joining": [("Upload identity and address proof", "candidate", -7), ("Upload education and experience documents", "candidate", -7), ("Upload bank account proof", "candidate", -5), ("Confirm the joining date", "hr", -3), ("Check references and documents", "hr", -3), ("Prepare a laptop or tools", "it", -2)],
    "onboarding": [("Collect signed letters and forms", "hr", 0), ("Create email and system accounts", "it", 0), ("Choose a buddy for the first month", "manager", 0), ("Issue laptop, phone or tools", "it", 1), ("Issue the ID card and access card", "admin", 1), ("Show the workplace and seat", "admin", 0), ("Safety induction and protective equipment", "ehs", 1), ("Check bank, PAN and UAN details", "finance", 3),
                   ("Meet the team and agree on first goals", "manager", 2), ("Read and accept company policies", "employee", 7), ("Complete the profile and nominees", "employee", 7), ("30-day check-in", "manager", 30)],
    "exit_clearance": [("Hand over work and files", "manager", 0), ("Return laptop, phone and accounts", "it", 0), ("Return the ID card, keys and access card", "admin", 0), ("Return safety equipment", "ehs", 0), ("Return stores and tools", "stores", 0), ("Clear loans, advances and claims", "finance", 0), ("Exit interview", "hr", 0)],
}

MONITORING = [  # name, frequency, KPI, target, higher is better
    ("Employee attendance and absenteeism", "daily", "attendance_rate", 92, True), ("New employee joining", "daily", "joining_ratio", 90, True), ("Pending leave and attendance approvals", "daily", "pending_approvals", 25, False), ("HR grievances and service tickets", "daily", "ticket_sla", 90, True),
    ("Employee resignations", "daily", "on_notice", None, False), ("Shift coverage and overtime", "daily", "overtime_percentage", 8, False), ("Recruitment position status", "weekly", "vacancy_rate", 5, False), ("Manpower shortage and deployment", "weekly", "manpower_utilization", 95, True),
    ("Onboarding completion", "weekly", "onboarding_completion", 95, True), ("Probation confirmation", "weekly", "confirmation_compliance", 95, True), ("Contract and document expiry", "weekly", "expiring_documents", 10, False), ("Pending employee exit clearance", "weekly", "exit_clearance", 90, True),
    ("Attendance freeze and payroll", "monthly", "payroll_accuracy", 99, True), ("Salary disbursement", "monthly", "on_time_salary", 100, True), ("Statutory compliance", "monthly", "statutory_compliance", 100, True), ("Employee turnover analysis", "monthly", "attrition_rate", 15, False),
    ("HR expenditure and budget variance", "monthly", "payroll_cost_variance", 5, False), ("Employee rewards and recognition", "monthly", "recognition_rate", 3, True), ("Training completion", "monthly", "training_completion", 90, True), ("Performance review", "quarterly", "appraisal_completion", 95, True),
    ("Employee engagement survey", "quarterly", "engagement_score", 75, True), ("Succession and talent review", "half_yearly", "succession_coverage", 80, True), ("Annual appraisal", "annual", "appraisal_completion", 100, True), ("Manpower budgeting", "annual", "manpower_utilization", 95, True),
    ("Compensation review", "annual", "payroll_cost_variance", 5, False), ("HR policy review", "annual", "policy_review", 100, True),
]

SETTINGS = [
    ("ai", {"personal_keys": False}, "personal_keys lets people use their own AI key."),
    ("leave-year", {"start_month": 1}, "The month in which the leave year starts."),
    ("careers", {"title": "Work with us", "intro": "See our open positions and apply in a few minutes.", "retention_months": 12}, "Text on the public careers site."),
    ("face-consent", {"text": "I agree that the company stores a mathematical description of my face, in encrypted form, only to record my attendance on the shared phone at my site. I can refuse or withdraw at any time and use my worker code and a photo instead. The description is deleted when I withdraw or leave."}, "Shown before a face is enrolled."),
    ("hiring", {"exam_by_itself": True, "pause_months": 3, "exam_picture_days": 30, "create_staff_by_itself": True, "confirm_by_itself": True}, "Three things that happen by themselves: exam invitations, staff records and confirmations after probation. pause_months is how long somebody who failed a round or turned an offer down cannot apply again; 0 switches it off. exam_picture_days is how long camera pictures of exams are kept."),
    ("face-turn", {"on": True}, "The shared phone asks people to turn their head, so that nobody can hold up a photograph. It takes about three seconds."),
]

RETENTION = [("Documents of people who left", "documents_of_leavers", 96, "Wage and tax records; check the period with your adviser."), ("Candidates who were not selected", "rejected_candidates", 12, "Consent given on the application form."), ("Attendance photos", "attendance_photos", 6, "Needed only while attendance can be disputed."),
             ("Face templates of people who left", "face_templates_of_leavers", 0, "Consent ends with employment."), ("Old notifications", "notifications", 12, "")]

DOCUMENT_TYPES = [("AADHAAR", "Aadhaar (last four digits only)", "identity", False, False), ("PAN", "PAN card", "identity", True, False), ("PASSPORT", "Passport", "identity", False, True), ("DL", "Driving licence", "identity", False, True), ("EDU", "Education certificate", "education", True, False), ("EXP", "Experience letter", "experience", False, False),
                  ("BANKPROOF", "Bank account proof", "statutory", True, False), ("MEDICAL", "Medical fitness certificate", "medical", False, True), ("SAFETY", "Safety training certificate", "certificate", False, True), ("LICENCE", "Contract labour licence", "contractor", False, True), ("OTHER", "Other", "other", False, False)]

REPORTS = [  # name, category, resource, columns, filters, group by, aggregates
    ("Employee list", "Workforce", "employees", ["code", "first_name", "last_name", "company", "site", "department", "designation", "joined_on", "status"], [], [], []),
    ("Headcount by site", "Workforce", "employees", [], [c("status", "in", "active,on_notice")], ["company", "site"], [{"fn": "count"}]),
    ("New joiners by month", "Workforce", "employees", [], [], ["joined_on.month"], [{"fn": "count"}]),
    ("Attrition by month", "Workforce", "alumni", [], [], ["left_on.month"], [{"fn": "count"}]),
    ("Attendance summary", "Attendance", "attendance-days", [], [], ["date.month", "status"], [{"fn": "count"}]),
    ("Late arrivals", "Attendance", "attendance-days", ["employee", "date", "late_minutes"], [c("late_minutes", "gt", 0)], [], []),
    ("Leave taken by type", "Leave", "leave-requests", [], [c("status", "eq", "approved")], ["leave_type"], [{"fn": "count"}, {"fn": "sum", "field": "days"}]),
    ("Overtime by site", "Attendance", "overtime-requests", [], [c("status", "eq", "approved")], ["employee.site"], [{"fn": "sum", "field": "hours"}]),
    ("Payroll register", "Payroll", "payslips", ["employee", "end", "payable_days", "gross", "deductions", "net"], [], [], []),
    ("Payroll cost by department", "Payroll", "payslips", [], [], ["end.month", "department"], [{"fn": "sum", "field": "gross"}, {"fn": "sum", "field": "employer_cost"}, {"fn": "sum", "field": "net"}]),
    ("Loans outstanding", "Payroll", "loans", ["employee", "type", "amount", "instalments", "start_recovery", "closed_on"], [c("status", "eq", "approved")], [], []),
    ("Claims by type", "Payroll", "claims", [], [], ["type", "status"], [{"fn": "count"}, {"fn": "sum", "field": "amount"}]),
    ("Statutory filing status", "Compliance", "compliance-items", ["company", "name", "due", "status", "liability", "paid_amount"], [], [], []),
    ("Recruitment funnel", "Recruitment", "applications", [], [], ["job", "stage"], [{"fn": "count"}]),
    ("Candidate sources", "Recruitment", "applications", [], [], ["candidate.source"], [{"fn": "count"}]),
    ("Training completion", "Learning", "enrolments", [], [], ["course", "status"], [{"fn": "count"}]),
    ("Helpdesk ageing", "Helpdesk", "tickets", ["employee", "subject", "category", "status", "created_at", "resolve_by"], [], [], []),
    ("Documents expiring", "Compliance", "employee-documents", ["employee", "type", "expires_on", "status"], [c("expires_on", "next_days", 90)], [], []),
]


def add(model, match, values):
    return model.objects.get_or_create(**match, defaults=values)


def permissions(role, only=None):
    grants = {r.key: r.grants.get(role.key, "") for r in REGISTRY.values()} | {k: p["grants"].get(role.key, "") for k, p in PSEUDO.items()}
    have = set(RolePermission.objects.filter(role=role).values_list("resource", "action"))
    RolePermission.objects.bulk_create([RolePermission(role=role, resource=res, action=a, scope=s) for res, g in grants.items() if only is None or res in only
                                        for a, s in {(a, s): 0 for a, s in parse(g)} if (res, a) not in have])


def run():
    known = Setting.objects.filter(key="known-resources").first()
    seen = set((known.value if known else {}).get("keys", []))
    every = set(REGISTRY) | set(PSEUDO)
    roles = {}
    for key, name, text in ROLES:
        roles[key], new = add(Role, {"key": key}, {"name": name, "description": text, "is_system": True})
        permissions(roles[key], None if new else every - seen)  # a permission an admin has taken away is not given back
    Setting.objects.update_or_create(key="known-resources", defaults={"value": {"keys": sorted(every)}, "description": "Written by setup: which records already have permissions."})
    for code, name in STATES.items():
        add(State, {"code": code}, {"name": name})
    for code, name, kind, prorate, taxable, pf, esi, grat, bonus, excl, variable, order in COMPONENTS:
        add(SalaryComponent, {"code": code}, dict(name=name, kind=kind, prorate=bool(prorate), taxable=bool(taxable), pf_wage=bool(pf), esi_wage=bool(esi), gratuity_wage=bool(grat), bonus_wage=bool(bonus), code_exclusion=bool(excl), variable=bool(variable), in_ctc=kind != "deduction" and not variable, order=order))
    for key, place, start, end, value, source, url, note in RULES:
        add(StatutoryRule, {"key": key, "jurisdiction": place, "start": start, "company": None}, dict(end=end, value=value, source=source, source_url=url, note=note))
    for key, name, stage, subject, body in LETTERS:
        if not LetterTemplate.objects.filter(key=key).exists():
            LetterTemplate.objects.create(key=key, name=name, stage=stage, subject=subject, body=body, requires_signature=key not in ("id-card", "award", "training-certificate", "salary-proposal"))
    for key, name, conditions, steps in WORKFLOWS:
        if WorkflowDefinition.objects.filter(key=key).exists():
            continue
        d = WorkflowDefinition.objects.create(key=key, name=name, conditions=conditions)
        for i, (label, (kind, role), hours, when) in enumerate(steps, 1):
            WorkflowStep.objects.create(definition=d, order=i, name=label, approver_type=kind, role=roles.get(role), sla_hours=hours, conditions=when, escalate_to=roles["hr_head"] if kind == "role" and role != "hr_head" else None)
    for key, name, trigger, offset, repeat, conditions, action, people, subject, message, after, to in AUTOMATION:
        add(AutomationRule, {"key": key}, dict(name=name, trigger=trigger, offset_days=offset, repeat_days=repeat, conditions=conditions, action=action, recipients=people, subject=subject, message=message, escalate_after_days=after, escalate_to=to))
    if not ChecklistTemplateItem.objects.exists():
        for kind, items in CHECKLIST.items():
            for i, (title, dept, offset) in enumerate(items, 1):
                ChecklistTemplateItem.objects.create(kind=kind, title=title, department=dept, due_offset=offset, order=i)
    for name, frequency, kpi, target, higher in MONITORING:
        add(MonitoringParameter, {"name": name}, dict(kpi=kpi, frequency=frequency, target=target, higher_is_better=higher))
    for key, value, text in SETTINGS:
        add(Setting, {"key": key}, dict(value=value, description=text))
    for f in FORMS:
        add(CustomForm, {"name": f["name"]}, {k: v for k, v in f.items() if k != "name"})
    for name, target, months, basis in RETENTION:
        add(RetentionRule, {"target": target}, dict(name=name, keep_months=months, legal_basis=basis))
    for code, name, category, mandatory, expiry in DOCUMENT_TYPES:
        add(DocumentType, {"code": code}, dict(name=name, category=category, mandatory=mandatory, has_expiry=expiry))
    for name, category, resource, columns, filters, group, aggregates in REPORTS:
        add(ReportDefinition, {"name": name, "owner": None}, dict(category=category, resource=resource, columns=columns, filters=filters, group_by=group, aggregates=aggregates, shared=True))
    for g in GUIDES:
        g = dict(g)
        role = g.pop("role")
        add(Guide, {"screen": g.pop("screen"), "role": roles.get(role), "title": g.pop("title")}, g)
