"""One menu for the whole product: main group, subgroup, screen. Each role sees the part its own permissions open.

A screen is (label, address, icon, need). The need is one of
  None               every signed-in member of staff
  "jobs"             may see jobs of others, not only their own
  ("jobs", "update") may do this with jobs
  own("claims")      may see at least their own
  one_of(a, b)       any of these needs
"""


def own(key):
    return lambda can: can(key, "view", True)


def one_of(*needs):
    return lambda can: any(met(n, can) for n in needs)


def all_of(*needs):
    return lambda can: all(met(n, can) for n in needs)


def met(need, can):
    if need is None:
        return True
    if callable(need):
        return need(can)
    return can(*need, True) if isinstance(need, tuple) else can(need, "view", False)


HOME = {"team_lead": "Team today", "manager": "My team", "dept_head": "My department", "recruiter": "Hiring pipeline", "hr_exec": "HR operations", "hr_admin": "HR admin desk", "payroll": "Payroll status", "hr_head": "HR Command Centre",
        "management": "Company overview", "chief": "Group overview", "site_supervisor": "Site today", "sysadmin": "System status"}
ANY_DASHBOARD = one_of(*(f"dashboard.{k}" for k in ("workforce", "manpower", "recruitment", "onboarding", "attendance", "leave", "payroll", "compliance", "performance", "training", "engagement", "helpdesk", "attrition", "exit", "cost", "executive")))

TREE = [
    ("Overview", "home", [
        ("Today", [("", "/", "home", None), ("Approvals", "/approvals", "inbox", None), ("Tasks", "/tasks", "check", own("checklist-items"))]),
        ("Numbers", [("Dashboards", "/dashboards", "chart", ANY_DASHBOARD), ("KPIs and targets", "/monitoring", "target", "monitoring"), ("Reports", "/reports", "chart", ("reports", "create")), ("Data checks", "/checks", "shield", one_of("payslips", "attendance-days"))]),
    ]),
    ("Talent acquisition", "briefcase", [
        ("Manpower planning", [("Manpower plan", "/r/headcount-plans", "chart", "headcount-plans"), ("Positions", "/r/positions", "grid", all_of("employees", ("positions", "update"))), ("Requisitions", "/r/requisitions", "file", own("requisitions"))]),
        ("Jobs and sources", [("Job descriptions", "/r/job-descriptions", "file", "job-descriptions"), ("Jobs", "/r/jobs", "briefcase", "jobs"), ("Job boards", "/integrations", "link", all_of("connectors", ("jobs", "create"))),
                              ("Agencies", "/r/agencies", "building", "agencies"), ("Talent pool", "/r/candidates?talent_pool=true", "users", "candidates"), ("Hiring costs", "/r/recruitment-costs", "rupee", "recruitment-costs")]),
        ("Candidates", [("Pipeline", "/pipeline", "columns", "applications"), ("Candidates", "/r/candidates", "users", "candidates"), ("Compare candidates", "/compare", "columns", "applications"), ("Paused candidates", "/r/paused-candidates", "clock", "paused-candidates")]),
        ("Exams and interviews", [("Exams", "/r/exams", "check", "exams"), ("Exam results", "/r/exam-sittings", "file", "exam-sittings"), ("Interviews", "/r/interviews", "calendar", "interviews"), ("Scorecards", "/r/scorecards", "star", "scorecards"), ("Hand-recorded tests", "/r/candidate-assessments", "edit", "candidate-assessments")]),
        ("Checks and offers", [("Candidate documents", "/r/candidate-documents", "file", "candidate-documents"), ("Background checks", "/r/verifications", "shield", "verifications"), ("Offers", "/r/offers", "mail", "offers")]),
        ("Joining and onboarding", [("People about to join", "/r/employees?status=pre_joining", "user", all_of("employees", "checklists", one_of(("employees", "create"), "candidates"))), ("Before the first day", "/r/checklists?kind=pre_joining", "clock", all_of("checklists", one_of("offers", ("checklists", "create")))), ("Onboarding", "/r/checklists?kind=onboarding", "check", "checklists"), ("Onboarding steps", "/r/checklist-templates", "layers", ("checklist-templates", "update"))]),
        ("Probation and appointment", [("Probation and appointment letters", "/r/letters?template__stage=Joining", "mail", "letters"), ("Probation reviews", "/r/probation-reviews", "check", "probation-reviews")]),
    ]),
    ("People", "users", [
        ("Staff records", [("Employees", "/r/employees", "users", "employees"), ("Org chart", "/org-chart", "tree", None), ("Record corrections", "/r/corrections", "edit", "corrections")]),
        ("Contracts and job changes", [("Contracts", "/r/contracts", "file", "contracts"), ("Movements", "/r/movements", "move", "movements"), ("Job history", "/r/job-history", "book", "job-history")]),
        ("Documents and letters", [("Documents", "/r/employee-documents", "file", "employee-documents"), ("All letters", "/r/letters", "mail", "letters"), ("Letter templates", "/r/letter-templates", "layers", ("letter-templates", "update")), ("HR forms", "/r/forms", "edit", "forms"), ("Filled forms", "/r/form-submissions", "check", "form-submissions")]),
        ("Assets", [("Assets", "/r/assets", "laptop", "assets"), ("Given to people", "/r/asset-allocations", "shield", "asset-allocations")]),
        ("Insurance and benefits", [("Benefit schemes", "/r/benefit-schemes", "heart", "benefit-schemes"), ("Who is covered", "/r/benefit-enrolments", "users", "benefit-enrolments"), ("Medical claims", "/r/medical-claims", "receipt", "medical-claims")]),
        ("Leaving", [("Exits", "/r/exits", "exit", "exits"), ("Exit clearance", "/r/checklists?kind=exit_clearance", "check", all_of("checklists", "exits")), ("Final settlements", "/r/settlements", "rupee", "settlements"), ("Former employees", "/r/alumni", "users", "alumni")]),
    ]),
    ("Time and attendance", "clock", [
        ("Attendance", [("Attendance", "/r/attendance-days", "clock", "attendance-days"), ("Corrections", "/r/regularisations", "edit", "regularisations"), ("On duty, home, gate pass", "/r/outdoor-requests", "door", "outdoor-requests"), ("Punches", "/r/punches", "file", "punches"), ("Freeze attendance", "/r/attendance-periods", "lock", "attendance-periods")]),
        ("Shifts and roster", [("Roster", "/roster", "grid", "roster"), ("Overtime", "/r/overtime-requests", "plus", "overtime-requests"), ("Shift changes", "/r/shift-requests", "refresh", "shift-requests"), ("Usual shifts", "/r/shift-assignments", "user", ("shift-assignments", "update")), ("Rotation", "/r/rotation-plans", "refresh", ("rotation-plans", "update")), ("Shifts", "/r/shifts", "sun", all_of("attendance-days", ("shifts", "update")))]),
        ("Leave", [("Leave requests", "/r/leave-requests", "calendar", "leave-requests"), ("Team calendar", "/team-calendar", "calendar", "leave-requests"), ("Leave balances", "/r/leave-ledger", "book", "leave-ledger"), ("Leave paid out", "/r/leave-encashments", "rupee", "leave-encashments")]),
        ("Gate and devices", [("Shared phone", "/kiosk", "phone", all_of(("kiosk-devices", "update"), "attendance-days")), ("Registered phones", "/r/kiosk-devices", "phone", "kiosk-devices"), ("Cameras", "/cameras", "camera", "cameras"), ("Uncertain matches", "/r/kiosk-reviews", "user", "kiosk-reviews"), ("Registered faces", "/r/face-templates", "users", "face-templates")]),
        ("Rules", [("Attendance rules", "/r/attendance-policies", "shield", all_of("attendance-days", ("attendance-policies", "update"))), ("Leave types", "/r/leave-types", "layers", all_of("attendance-days", ("leave-types", "update"))), ("Leave policies", "/r/leave-policies", "shield", all_of("attendance-days", ("leave-policies", "update"))), ("Holidays", "/r/holidays", "calendar", all_of("attendance-days", ("holidays", "update")))]),
    ]),
    ("Pay and compliance", "rupee", [
        ("Payroll", [("Payroll runs", "/payroll", "rupee", "payroll-runs"), ("Exceptions", "/r/payroll-exceptions", "alert", "payroll-exceptions"), ("Payslips", "/r/payslips", "receipt", "payslips"), ("Payments", "/r/payments", "bank", "payments"), ("Accounting journals", "/r/journals", "book", "journals")]),
        ("Salaries", [("Salaries", "/r/salaries", "coins", "salaries"), ("Adjustments", "/r/adjustments", "edit", "adjustments")]),
        ("Claims and loans", [("Claims", "/r/claims", "receipt", "claims"), ("Travel", "/r/travel-requests", "map", "travel-requests"), ("Loans", "/r/loans", "coins", "loans")]),
        ("Tax and compliance", [("Compliance calendar", "/r/compliance-items", "calendar", "compliance-items"), ("Registers and returns", "/registers", "file", "payslips"), ("Tax declarations", "/r/tax-declarations", "file", "tax-declarations"), ("Investment proofs", "/r/tax-proofs", "check", "tax-proofs"),
                                ("Statutory rules", "/r/statutory-rules", "shield", ("statutory-rules", "update")), ("Minimum wages", "/r/minimum-wages", "coins", ("minimum-wages", "update"))]),
        ("Pay setup", [("Payment settings", "/payment-settings", "gear", ("statutory-rules", "create")), ("Salary structures", "/salary-structures", "layers", ("salary-structures", "update")), ("Components", "/r/salary-components", "layers", ("salary-components", "update")), ("Pay cycles", "/r/pay-cycles", "calendar", ("pay-cycles", "update")),
                       ("Loan types", "/r/loan-types", "coins", ("loan-types", "update")), ("Claim types", "/r/claim-types", "receipt", ("claim-types", "update"))]),
    ]),
    ("Performance and growth", "star", [
        ("Goals and reviews", [("Goals", "/r/goals", "target", "goals"), ("Appraisals", "/r/appraisals", "star", "appraisals"), ("Improvement plans", "/r/improvement-plans", "chart", "improvement-plans"), ("Review cycles", "/r/review-cycles", "calendar", ("review-cycles", "update"))]),
        ("Learning", [("Training", "/r/enrolments", "book", "enrolments"), ("Sessions", "/r/training-sessions", "calendar", all_of("training-sessions", ("enrolments", "create"))), ("Courses", "/r/courses", "layers", ("courses", "update"))]),
        ("Skills", [("Skill matrix", "/skill-matrix", "grid", "employee-skills"), ("Certificates", "/r/certifications", "award", "certifications")]),
        ("Careers and awards", [("Development plans", "/r/development-plans", "up", "development-plans"), ("Succession", "/r/successors", "tree", "successors"), ("Talent reviews", "/r/talent-reviews", "chart", "talent-reviews"), ("Awards", "/r/award-nominations", "award", "award-nominations")]),
    ]),
    ("Contract workers", "map", [
        ("Contractors", [("Contractors", "/r/contractors", "building", ("contractors", "update")), ("Work orders", "/r/work-orders", "file", "work-orders"), ("Contractor documents", "/r/contractor-documents", "shield", "contractor-documents")]),
        ("Workers and bills", [("Workers at sites", "/r/deployments", "map", "deployments"), ("Contractor bills", "/r/wage-statements", "receipt", "wage-statements")]),
    ]),
    ("Help and communication", "megaphone", [
        ("Helpdesk", [("Requests from people", "/helpdesk", "help", "tickets"), ("Help articles", "/r/articles", "book", ("articles", "update"))]),
        ("News and opinions", [("Announcements", "/r/announcements", "megaphone", ("announcements", "create")), ("Events", "/r/events", "calendar", ("events", "create")), ("Surveys", "/r/surveys", "chat", ("surveys", "create")), ("Suggestions", "/r/suggestions", "bulb", "suggestions")]),
        ("Policies", [("Policies", "/r/policies", "shield", ("policies", "create")), ("Who has read them", "/r/policy-acknowledgements", "check", "policy-acknowledgements")]),
        ("Confidential", [("Grievances and cases", "/cases", "lock", "cases"), ("Data protection requests", "/r/data-requests", "shield", "data-requests")]),
    ]),
    ("Administration", "gear", [
        ("Organisation", [("Companies and sites", "/setup", "building", ("sites", "update")), ("Import from Excel", "/import", "upload", one_of(("employees", "import"), ("candidates", "import"), ("salaries", "import"), ("sites", "import")))]),
        ("Users and access", [("Users", "/r/users", "users", "users"), ("Roles", "/r/roles", "key", ("roles", "update")), ("Permissions", "/permissions", "key", "permissions"), ("Audit log", "/r/audit", "book", "audit")]),
        ("Rules", [("Workflows", "/workflows", "flow", ("workflows", "update")), ("Automation rules", "/automation", "bolt", all_of("automation-rules", "settings")), ("Settings", "/r/settings", "gear", "settings"), ("How long records are kept", "/r/retention-rules", "clock", ("retention-rules", "update")), ("Help guides", "/r/guides", "help", ("guides", "update"))]),
        ("Connections", [("Integrations", "/integrations", "link", all_of("connectors", ("connectors", "update"))), ("Integration log", "/r/connector-logs", "file", "connector-logs"), ("AI settings", "/ai-settings", "spark", "ai-features")]),
    ]),
]

EMPLOYEE = [
    ("My day", "sun", [("Today", [("My day", "/", "sun", None), ("Tasks", "/tasks", "check", own("checklist-items")), ("Approvals", "/approvals", "inbox", None)])]),
    ("Time and attendance", "clock", [
        ("Attendance", [("My attendance", "/my-attendance", "clock", own("attendance-days")), ("On duty, home, gate pass", "/r/outdoor-requests", "door", own("outdoor-requests"))]),
        ("Shifts", [("Shift and roster", "/roster", "grid", own("roster")), ("Shift changes", "/r/shift-requests", "refresh", own("shift-requests")), ("Overtime", "/r/overtime-requests", "plus", own("overtime-requests"))]),
        ("Leave", [("Leave", "/leave", "calendar", own("leave-requests"))]),
    ]),
    ("Pay and benefits", "rupee", [
        ("Pay and tax", [("My pay", "/my-pay", "rupee", own("payslips")), ("Tax declaration", "/tax", "file", own("tax-declarations"))]),
        ("Claims and loans", [("Claims", "/r/claims", "receipt", own("claims")), ("Travel", "/r/travel-requests", "map", own("travel-requests")), ("Loans", "/r/loans", "coins", own("loans"))]),
        ("Insurance and benefits", [("My cover and benefits", "/r/benefit-enrolments", "heart", own("benefit-enrolments")), ("Medical claims", "/r/medical-claims", "receipt", own("medical-claims")), ("My family", "/r/family", "users", own("family"))]),
    ]),
    ("Work and growth", "target", [
        ("Goals and reviews", [("My goals", "/r/goals", "target", own("goals")), ("Appraisals", "/r/appraisals", "star", own("appraisals"))]),
        ("Learning and skills", [("Learning", "/learning", "book", own("enrolments")), ("My skills", "/r/employee-skills", "layers", own("employee-skills"))]),
        ("Jobs", [("Job board", "/job-board", "briefcase", own("jobs")), ("Interviews I am on", "/r/interviews", "users", own("interviews"))]),
    ]),
    ("Company", "building", [
        ("People and news", [("Directory", "/directory", "users", None), ("Announcements", "/announcements", "megaphone", own("announcements")), ("Events", "/r/events", "calendar", own("events")), ("Recognition", "/r/award-nominations", "award", own("award-nominations"))]),
        ("Rules and opinions", [("Policies", "/policies", "shield", own("policies")), ("Surveys", "/surveys", "chat", own("surveys")), ("Suggestions", "/r/suggestions", "bulb", own("suggestions"))]),
    ]),
    ("Help and my records", "help", [
        ("Help", [("Ask HR", "/helpdesk", "help", own("tickets")), ("Raise a concern", "/cases", "lock", own("cases"))]),
        ("My records", [("My profile", "/profile", "user", None), ("HR forms", "/forms", "file", own("forms")), ("My letters", "/r/letters", "mail", own("letters")), ("Resignation", "/r/exits", "exit", own("exits"))]),
    ]),
]
CANDIDATE = [("My application", "file", [("My application", [("My application", "/", "file", own("applications")), ("Offers", "/r/offers", "mail", own("offers")), ("Documents", "/r/candidate-documents", "upload", own("candidate-documents")), ("Joining tasks", "/tasks", "check", own("checklist-items")), ("Letters", "/r/letters", "mail", own("letters"))])])]

# The bar at the bottom of a phone: home and two more, in this order, as far as the person may open them.
QUICK = {"employee": ["/", "/leave", "/my-pay"], "candidate": ["/", "/r/offers", "/r/candidate-documents"], "team_lead": ["/", "/approvals", "/roster"], "manager": ["/", "/approvals", "/team-calendar"], "dept_head": ["/", "/approvals", "/r/employees"], "recruiter": ["/", "/pipeline", "/r/interviews"],
         "hr_admin": ["/", "/helpdesk", "/r/employees"], "hr_exec": ["/", "/approvals", "/r/employees"], "hr_head": ["/", "/approvals", "/dashboards"], "payroll": ["/", "/payroll", "/approvals"], "management": ["/", "/approvals", "/dashboards"], "chief": ["/", "/approvals", "/dashboards"],
         "site_supervisor": ["/", "/kiosk", "/roster"], "sysadmin": ["/", "/r/users", "/integrations"]}
# When somebody has several roles, the first of these is opened after sign-in.
ORDER = ["chief", "hr_head", "management", "payroll", "hr_exec", "hr_admin", "recruiter", "sysadmin", "dept_head", "site_supervisor", "manager", "team_lead", "employee", "candidate"]

# key, what to do, address, permission
SETUP = {
    "employee": [("tour", "Take the two-minute tour", "/?tour=1", None), ("profile", "Check your phone number and address", "/profile", None), ("emergency", "Add an emergency contact", "/r/emergency-contacts", own("emergency-contacts")), ("policies", "Read and accept the policies", "/policies", own("policies")), ("notify", "Choose how you are told about things", "/account", None)],
    "manager": [("tour", "Take the two-minute tour", "/?tour=1", None), ("team", "Check who reports to you", "/org-chart", None), ("delegate", "Choose who approves while you are away", "/r/delegations", own("delegations")), ("goals", "Set goals with your team", "/r/goals", own("goals"))],
    "recruiter": [("tour", "Take the two-minute tour", "/?tour=1", None), ("jd", "Add your common job descriptions", "/r/job-descriptions", own("job-descriptions")), ("boards", "See which job boards are connected", "/integrations", own("connectors")), ("open", "Open your first job", "/r/jobs", own("jobs"))],
    "hr_exec": [("tour", "Take the two-minute tour", "/?tour=1", None), ("holidays", "Check this year's holidays", "/r/holidays", own("holidays")), ("leave", "Check the leave policies", "/r/leave-policies", own("leave-policies")), ("employees", "Import or add employees", "/import", ("employees", "import")), ("helpdesk", "Look at the helpdesk queue", "/helpdesk", own("tickets"))],
    "payroll": [("tour", "Take the two-minute tour", "/?tour=1", None), ("rules", "Check the statutory rules and mark each one as verified", "/r/statutory-rules", own("statutory-rules")), ("cycles", "Set up the pay cycles", "/r/pay-cycles", own("pay-cycles")), ("structures", "Set up salary structures", "/salary-structures", own("salary-structures")), ("simulate", "Run payroll once in practice mode", "/payroll", own("payroll-runs"))],
    "hr_head": [("tour", "Take the two-minute tour", "/?tour=1", None), ("company", "Add companies and sites", "/setup", ("sites", "create")), ("import", "Import employees and opening balances", "/import", ("employees", "import")), ("workflows", "Check who approves what", "/workflows", own("workflows")), ("automation", "Check the automation rules", "/automation", own("automation-rules")), ("targets", "Set KPI targets and owners", "/monitoring", own("monitoring")), ("retention", "Choose how long records are kept", "/r/retention-rules", own("retention-rules"))],
    "team_lead": [("tour", "Take the two-minute tour", "/?tour=1", None), ("team", "Check who reports to you", "/org-chart", None), ("roster", "Look at this week's roster", "/roster", own("roster")), ("delegate", "Choose who approves while you are away", "/r/delegations", own("delegations"))],
    "dept_head": [("tour", "Take the two-minute tour", "/?tour=1", None), ("plan", "Check the manpower plan of your department", "/r/headcount-plans", "headcount-plans"), ("delegate", "Choose who approves while you are away", "/r/delegations", own("delegations")), ("goals", "Set goals for the department", "/r/goals", "goals")],
    "hr_admin": [("tour", "Take the two-minute tour", "/?tour=1", None), ("masters", "Check companies, sites, departments and grades", "/setup", ("sites", "update")), ("letters", "Put your own wording into the letters", "/r/letter-templates", ("letter-templates", "update")), ("holidays", "Enter this year's holidays", "/r/holidays", ("holidays", "update")), ("insurance", "Add the insurance policies", "/r/benefit-schemes", ("benefit-schemes", "create"))],
    "chief": [("tour", "Take the two-minute tour", "/?tour=1", None), ("kpis", "Look at the KPIs and targets", "/monitoring", "monitoring")],
    "management": [("tour", "Take the two-minute tour", "/?tour=1", None), ("dashboards", "Open the dashboards of your companies", "/dashboards", ANY_DASHBOARD)],
    "site_supervisor": [("tour", "Take the two-minute tour", "/?tour=1", None), ("phone", "Sign in the shared phone", "/kiosk", own("kiosk-devices")), ("faces", "Register your workers", "/kiosk", own("kiosk-devices")), ("roster", "Check this week's roster", "/roster", own("roster"))],
    "sysadmin": [("tour", "Take the two-minute tour", "/?tour=1", None), ("mfa", "Turn on two-step sign-in", "/account", None), ("users", "Create accounts", "/r/users", own("users")), ("company", "Add companies and sites", "/setup", ("sites", "create")), ("connect", "Connect other systems", "/integrations", own("connectors")), ("cameras", "Connect the gate cameras, if you use them", "/cameras", own("cameras")), ("ai", "Add an AI key, if you want AI features", "/ai-settings", own("ai-features"))],
    "candidate": [("tour", "See how this works", "/?tour=1", None), ("documents", "Upload your documents", "/r/candidate-documents", own("candidate-documents"))],
}


def granted(access, role=None):
    """What one role of this person may do. Another role of the same person does not add to its menu."""
    def can(key, action="view", mine=True):
        return any((role is None or a["key"] == role) and (mine or scope != "own") for scope, a in access.grants.get((key, action), []))
    return can


def by_default(role):
    """The same question, answered from the permissions a new system starts with. For the documents."""
    from .access import PSEUDO, parse
    from .resources import REGISTRY

    def can(key, action="view", mine=True):
        r = REGISTRY.get(key)
        text = (r.grants if r else PSEUDO.get(key, {}).get("grants", {})).get(role, "")
        return any(a == action and (mine or scope != "own") for a, scope in parse(text))
    return can


def allowed(access, need):
    return met(need, granted(access))


def tree(role, can, me=None):
    """Main groups with their subgroups and screens. `me` answers for the employee role and adds the person's own screens to a working role."""
    out = []

    def add(name, icon, groups, can):
        shown = [{"name": g, "items": [{"label": label or HOME.get(role, "Home"), "url": url, "icon": i} for label, url, i, need in items if met(need, can)]} for g, items in groups]
        if shown := [g for g in shown if g["items"]]:
            out.append({"section": name, "icon": icon, "groups": shown})

    for name, icon, groups in {"employee": EMPLOYEE, "candidate": CANDIDATE}.get(role, TREE):
        add(name, icon, groups, can)
    if me and role not in ("employee", "candidate"):
        # My day and the approvals are above already.
        add("My own", "user", [(name, [i for _, items in groups for i in items]) for name, _, groups in EMPLOYEE[1:]], me)
    return out


def menu(role, access):
    return tree(role, granted(access, role), granted(access, "employee") if "employee" in access.roles and access.employee_id else None)


def quick(role, menu):
    items = {i["url"]: i for s in menu for g in s["groups"] for i in g["items"]}
    wanted = [items[u] for u in QUICK.get(role, ["/", "/approvals"]) if u in items]
    return (wanted + [i for i in items.values() if i not in wanted])[:3]
