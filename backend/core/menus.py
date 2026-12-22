"""What each role sees first: its own menu, home and set-up checklist. Every entry is dropped if the person lacks the permission behind it."""

# label, address, icon, permission (resource or (resource, action)); None means every signed-in member of staff
EMPLOYEE = [
    ("My day", [("My day", "/", "sun", None), ("Tasks", "/tasks", "check", "checklist-items"), ("Approvals", "/approvals", "inbox", None)]),
    ("Time", [("My attendance", "/my-attendance", "clock", "attendance-days"), ("Leave", "/leave", "calendar", "leave-requests"), ("Shift and roster", "/roster", "grid", "roster"), ("On duty, home, gate pass", "/r/outdoor-requests", "door", "outdoor-requests"), ("Overtime", "/r/overtime-requests", "clock", "overtime-requests")]),
    ("Money", [("My pay", "/my-pay", "rupee", "payslips"), ("Claims", "/r/claims", "receipt", "claims"), ("Travel", "/r/travel-requests", "map", "travel-requests"), ("Loans", "/r/loans", "coins", "loans"), ("Tax declaration", "/tax", "file", "tax-declarations"), ("Benefits", "/r/benefit-enrolments", "heart", "benefit-enrolments")]),
    ("Work and growth", [("My goals", "/r/goals", "target", "goals"), ("Appraisals", "/r/appraisals", "star", "appraisals"), ("Learning", "/learning", "book", "enrolments"), ("My skills", "/r/employee-skills", "layers", "employee-skills"), ("Job board", "/job-board", "briefcase", "jobs"), ("Interviews I am on", "/r/interviews", "users", "interviews")]),
    ("Company", [("Directory", "/directory", "users", None), ("Announcements", "/announcements", "megaphone", "announcements"), ("Policies", "/policies", "shield", "policies"), ("Surveys", "/surveys", "chat", "surveys"), ("Suggestions", "/r/suggestions", "bulb", "suggestions"), ("Events", "/r/events", "calendar", "events"), ("Recognition", "/r/award-nominations", "award", "award-nominations")]),
    ("Help", [("Ask HR", "/helpdesk", "help", "tickets"), ("Raise a concern", "/cases", "lock", "cases"), ("HR forms", "/forms", "file", "forms"), ("Resignation", "/r/exits", "exit", "exits"), ("My profile", "/profile", "user", None)]),
]
MANAGER = [
    ("My team", [("Team today", "/", "users", None), ("Approvals", "/approvals", "inbox", None), ("Team calendar", "/team-calendar", "calendar", "leave-requests"), ("Team members", "/r/employees", "users", "employees"), ("Org chart", "/org-chart", "tree", None)]),
    ("Time", [("Team attendance", "/r/attendance-days", "clock", "attendance-days"), ("Roster", "/roster", "grid", "roster"), ("Leave requests", "/r/leave-requests", "calendar", "leave-requests"), ("Overtime", "/r/overtime-requests", "clock", "overtime-requests")]),
    ("Performance", [("Team goals", "/r/goals", "target", "goals"), ("Appraisals", "/r/appraisals", "star", "appraisals"), ("Probation reviews", "/r/probation-reviews", "check", "probation-reviews"), ("Improvement plans", "/r/improvement-plans", "chart", "improvement-plans"), ("Training", "/r/enrolments", "book", "enrolments"), ("Skill matrix", "/skill-matrix", "layers", "employee-skills"), ("Nominate for an award", "/r/award-nominations", "award", "award-nominations")]),
    ("Staffing", [("Ask for a new position", "/r/requisitions", "briefcase", "requisitions"), ("Movements", "/r/movements", "move", "movements"), ("Exits", "/r/exits", "exit", "exits"), ("Reports", "/reports", "chart", "reports")]),
]
RECRUITER = [
    ("Hiring", [("Pipeline", "/", "columns", "applications"), ("Jobs", "/r/jobs", "briefcase", "jobs"), ("Requisitions", "/r/requisitions", "file", "requisitions"), ("Candidates", "/r/candidates", "users", "candidates"), ("Compare candidates", "/compare", "columns", "applications"), ("Interviews", "/r/interviews", "calendar", "interviews"), ("Scorecards", "/r/scorecards", "star", "scorecards")]),
    ("Offers", [("Offers", "/r/offers", "file", "offers"), ("Background checks", "/r/verifications", "shield", "verifications"), ("Candidate documents", "/r/candidate-documents", "file", "candidate-documents"), ("Joining checklists", "/r/checklists", "check", "checklists")]),
    ("Sources", [("Talent pool", "/r/candidates?talent_pool=true", "users", "candidates"), ("Agencies", "/r/agencies", "briefcase", "agencies"), ("Hiring costs", "/r/recruitment-costs", "rupee", "recruitment-costs"), ("Job descriptions", "/r/job-descriptions", "file", "job-descriptions"), ("Job boards", "/integrations", "link", "connectors")]),
    ("Insight", [("Dashboards", "/dashboards", "chart", "dashboard.recruitment"), ("Reports", "/reports", "chart", "reports"), ("Approvals", "/approvals", "inbox", None), ("Import", "/import", "upload", ("candidates", "import"))]),
]
HR = [
    ("Today", [("HR operations", "/", "home", None), ("Approvals", "/approvals", "inbox", None), ("Tasks", "/tasks", "check", "checklist-items"), ("Dashboards", "/dashboards", "chart", "dashboard.workforce")]),
    ("People", [("Employees", "/r/employees", "users", "employees"), ("Org chart", "/org-chart", "tree", None), ("Onboarding", "/r/checklists?kind=onboarding", "check", "checklists"), ("Probation", "/r/probation-reviews", "check", "probation-reviews"), ("Contracts", "/r/contracts", "file", "contracts"), ("Movements", "/r/movements", "move", "movements"), ("Documents", "/r/employee-documents", "file", "employee-documents"), ("Letters", "/r/letters", "mail", "letters"), ("Assets", "/r/assets", "laptop", "assets"), ("Exits", "/r/exits", "exit", "exits"), ("Final settlements", "/r/settlements", "rupee", "settlements"), ("Former employees", "/r/alumni", "users", "alumni")]),
    ("Time and leave", [("Attendance", "/r/attendance-days", "clock", "attendance-days"), ("Corrections", "/r/regularisations", "edit", "regularisations"), ("Roster", "/roster", "grid", "roster"), ("Leave requests", "/r/leave-requests", "calendar", "leave-requests"), ("Leave balances", "/r/leave-ledger", "book", "leave-ledger"), ("Overtime", "/r/overtime-requests", "clock", "overtime-requests"), ("Freeze attendance", "/r/attendance-periods", "lock", "attendance-periods"), ("Shared phones", "/r/kiosk-devices", "phone", "kiosk-devices"), ("Uncertain matches", "/r/kiosk-reviews", "user", "kiosk-reviews")]),
    ("Contract workers", [("Contractors", "/r/contractors", "briefcase", "contractors"), ("Work orders", "/r/work-orders", "file", "work-orders"), ("Deployments", "/r/deployments", "map", "deployments"), ("Contractor bills", "/r/wage-statements", "receipt", "wage-statements"), ("Contractor documents", "/r/contractor-documents", "shield", "contractor-documents")]),
    ("Staffing", [("Manpower plan", "/r/headcount-plans", "chart", "headcount-plans"), ("Requisitions", "/r/requisitions", "file", "requisitions"), ("Jobs", "/r/jobs", "briefcase", "jobs"), ("Pipeline", "/pipeline", "columns", "applications"), ("Offers", "/r/offers", "file", "offers")]),
    ("Growth", [("Review cycles", "/r/review-cycles", "star", "review-cycles"), ("Appraisals", "/r/appraisals", "star", "appraisals"), ("Goals", "/r/goals", "target", "goals"), ("Courses", "/r/courses", "book", "courses"), ("Training", "/r/enrolments", "book", "enrolments"), ("Skill matrix", "/skill-matrix", "layers", "employee-skills"), ("Succession", "/r/successors", "tree", "successors"), ("Talent reviews", "/r/talent-reviews", "chart", "talent-reviews"), ("Awards", "/r/award-nominations", "award", "award-nominations")]),
    ("Communication", [("Helpdesk", "/helpdesk", "help", "tickets"), ("Announcements", "/r/announcements", "megaphone", "announcements"), ("Surveys", "/r/surveys", "chat", "surveys"), ("Suggestions", "/r/suggestions", "bulb", "suggestions"), ("Events", "/r/events", "calendar", "events"), ("Policies", "/r/policies", "shield", "policies"), ("Help articles", "/r/articles", "book", "articles"), ("Benefits", "/r/benefit-schemes", "heart", "benefit-schemes"), ("HR forms", "/r/forms", "file", "forms")]),
    ("Setup", [("Organisation", "/setup", "building", ("sites", "update")), ("Import from Excel", "/import", "upload", ("employees", "import")), ("Reports", "/reports", "chart", "reports")]),
]
HR_HEAD = [
    ("Command centre", [("HR Command Centre", "/", "home", None), ("Dashboards", "/dashboards", "chart", "dashboard.workforce"), ("Monitoring", "/monitoring", "target", "monitoring"), ("Approvals", "/approvals", "inbox", None), ("Data checks", "/checks", "shield", ("payroll-runs", "view")), ("Reports", "/reports", "chart", "reports")]),
    *[(a, b) for a, b in HR if a in ("People", "Time and leave", "Contract workers", "Staffing", "Growth", "Communication")],
    ("Confidential", [("Grievances and cases", "/cases", "lock", "cases"), ("Data protection requests", "/r/data-requests", "shield", "data-requests")]),
    ("Payroll", [("Payroll runs", "/payroll", "rupee", "payroll-runs"), ("Salaries", "/r/salaries", "coins", "salaries"), ("Settlements", "/r/settlements", "rupee", "settlements"), ("Compliance calendar", "/r/compliance-items", "calendar", "compliance-items"), ("Statutory rules", "/r/statutory-rules", "shield", "statutory-rules")]),
    ("Rules", [("Organisation", "/setup", "building", ("sites", "update")), ("Workflows", "/workflows", "flow", "workflows"), ("Automation rules", "/automation", "bolt", "automation-rules"), ("Permissions", "/permissions", "key", "permissions"), ("Letter templates", "/r/letter-templates", "mail", "letter-templates"), ("Forms", "/r/forms", "file", "forms"), ("Help guides", "/r/guides", "help", ("guides", "update")), ("Import from Excel", "/import", "upload", ("employees", "import")), ("AI settings", "/ai-settings", "spark", "ai-features"), ("Audit log", "/r/audit", "book", "audit")]),
]
PAYROLL = [
    ("Payroll", [("Payroll status", "/", "rupee", "payroll-runs"), ("Runs", "/payroll", "file", "payroll-runs"), ("Exceptions", "/r/payroll-exceptions", "alert", "payroll-exceptions"), ("Payslips", "/r/payslips", "receipt", "payslips"), ("Payments", "/r/payments", "bank", "payments"), ("Accounting journals", "/r/journals", "book", "journals")]),
    ("Inputs", [("Salaries", "/r/salaries", "coins", "salaries"), ("Adjustments", "/r/adjustments", "edit", "adjustments"), ("Loans", "/r/loans", "coins", "loans"), ("Claims", "/r/claims", "receipt", "claims"), ("Travel", "/r/travel-requests", "map", "travel-requests"), ("Attendance periods", "/r/attendance-periods", "lock", "attendance-periods"), ("Employees", "/r/employees", "users", "employees")]),
    ("Statutory", [("Compliance calendar", "/r/compliance-items", "calendar", "compliance-items"), ("Registers and returns", "/registers", "file", "payslips"), ("Tax declarations", "/r/tax-declarations", "file", "tax-declarations"), ("Investment proofs", "/r/tax-proofs", "check", "tax-proofs"), ("Statutory rules", "/r/statutory-rules", "shield", "statutory-rules"), ("Minimum wages", "/r/minimum-wages", "coins", "minimum-wages")]),
    ("Leavers", [("Final settlements", "/r/settlements", "exit", "settlements"), ("Contractor bills", "/r/wage-statements", "receipt", "wage-statements")]),
    ("Setup", [("Salary structures", "/salary-structures", "layers", "salary-structures"), ("Components", "/r/salary-components", "layers", "salary-components"), ("Pay cycles", "/r/pay-cycles", "calendar", "pay-cycles"), ("Loan types", "/r/loan-types", "coins", "loan-types"), ("Claim types", "/r/claim-types", "receipt", "claim-types"), ("Import from Excel", "/import", "upload", ("salaries", "import"))]),
    ("Insight", [("Dashboards", "/dashboards", "chart", "dashboard.payroll"), ("Data checks", "/checks", "shield", ("payroll-runs", "view")), ("Reports", "/reports", "chart", "reports"), ("Approvals", "/approvals", "inbox", None), ("Helpdesk", "/helpdesk", "help", "tickets")]),
]
MANAGEMENT = [("Overview", [("Group overview", "/", "home", None), ("Dashboards", "/dashboards", "chart", "dashboard.executive"), ("KPIs and targets", "/monitoring", "target", "monitoring"), ("Approvals", "/approvals", "inbox", None)])]
SITE = [
    ("My site", [("Site today", "/", "home", None), ("Shared phone", "/kiosk", "phone", "kiosk-devices"), ("Uncertain matches", "/r/kiosk-reviews", "user", "kiosk-reviews"), ("Roster", "/roster", "grid", "roster"), ("Approvals", "/approvals", "inbox", None)]),
    ("Workers", [("Workers", "/r/employees", "users", "employees"), ("Attendance", "/r/attendance-days", "clock", "attendance-days"), ("Fix a missed punch", "/r/regularisations", "edit", "regularisations"), ("Leave", "/r/leave-requests", "calendar", "leave-requests"), ("Overtime", "/r/overtime-requests", "clock", "overtime-requests"), ("Contract workers", "/r/deployments", "map", "deployments"), ("Safety equipment and assets", "/r/asset-allocations", "shield", "asset-allocations"), ("Safety training", "/r/enrolments", "book", "enrolments")]),
    ("Insight", [("Dashboards", "/dashboards", "chart", "dashboard.attendance"), ("Reports", "/reports", "chart", "reports"), ("Tasks", "/tasks", "check", "checklist-items")]),
]
ADMIN = [
    ("System", [("System status", "/", "home", None), ("Users", "/r/users", "users", "users"), ("Permissions", "/permissions", "key", "permissions"), ("Roles", "/r/roles", "key", "roles"), ("Audit log", "/r/audit", "book", "audit")]),
    ("Settings", [("Organisation", "/setup", "building", ("sites", "update")), ("Workflows", "/workflows", "flow", "workflows"), ("Automation rules", "/automation", "bolt", "automation-rules"), ("Settings", "/r/settings", "gear", "settings"), ("Help guides", "/r/guides", "help", ("guides", "update")), ("Import from Excel", "/import", "upload", ("sites", "import"))]),
    ("Connections", [("Integrations", "/integrations", "link", "connectors"), ("Integration log", "/r/connector-logs", "file", "connector-logs"), ("AI settings", "/ai-settings", "spark", "ai-features"), ("Shared phones", "/r/kiosk-devices", "phone", "kiosk-devices"), ("Tasks", "/tasks", "check", "checklist-items")]),
]
CANDIDATE = [("My application", [("My application", "/", "file", "applications"), ("Offers", "/r/offers", "mail", "offers"), ("Documents", "/r/candidate-documents", "upload", "candidate-documents"), ("Joining tasks", "/tasks", "check", "checklist-items"), ("Letters", "/r/letters", "mail", "letters")])]
MENUS = {"employee": EMPLOYEE, "manager": MANAGER, "recruiter": RECRUITER, "hr_exec": HR, "payroll": PAYROLL, "hr_head": HR_HEAD, "management": MANAGEMENT, "site_supervisor": SITE, "sysadmin": ADMIN, "candidate": CANDIDATE}
# When somebody has several roles, the first of these is opened after sign-in.
ORDER = ["hr_head", "management", "payroll", "hr_exec", "recruiter", "sysadmin", "site_supervisor", "manager", "employee", "candidate"]

# key, what to do, address, permission
SETUP = {
    "employee": [("tour", "Take the two-minute tour", "/?tour=1", None), ("profile", "Check your phone number and address", "/profile", None), ("emergency", "Add an emergency contact", "/r/emergency-contacts", "emergency-contacts"), ("policies", "Read and accept the policies", "/policies", "policies"), ("notify", "Choose how you are told about things", "/account", None)],
    "manager": [("tour", "Take the two-minute tour", "/?tour=1", None), ("team", "Check who reports to you", "/org-chart", None), ("delegate", "Choose who approves while you are away", "/r/delegations", "delegations"), ("goals", "Set goals with your team", "/r/goals", "goals")],
    "recruiter": [("tour", "Take the two-minute tour", "/?tour=1", None), ("jd", "Add your common job descriptions", "/r/job-descriptions", "job-descriptions"), ("boards", "See which job boards are connected", "/integrations", "connectors"), ("open", "Open your first job", "/r/jobs", "jobs")],
    "hr_exec": [("tour", "Take the two-minute tour", "/?tour=1", None), ("holidays", "Check this year's holidays", "/r/holidays", "holidays"), ("leave", "Check the leave policies", "/r/leave-policies", "leave-policies"), ("employees", "Import or add employees", "/import", ("employees", "import")), ("helpdesk", "Look at the helpdesk queue", "/helpdesk", "tickets")],
    "payroll": [("tour", "Take the two-minute tour", "/?tour=1", None), ("rules", "Check the statutory rules and mark each one as verified", "/r/statutory-rules", "statutory-rules"), ("cycles", "Set up the pay cycles", "/r/pay-cycles", "pay-cycles"), ("structures", "Set up salary structures", "/salary-structures", "salary-structures"), ("simulate", "Run payroll once in practice mode", "/payroll", "payroll-runs")],
    "hr_head": [("tour", "Take the two-minute tour", "/?tour=1", None), ("company", "Add companies and sites", "/setup", ("sites", "create")), ("import", "Import employees and opening balances", "/import", ("employees", "import")), ("workflows", "Check who approves what", "/workflows", "workflows"), ("automation", "Check the automation rules", "/automation", "automation-rules"), ("targets", "Set KPI targets and owners", "/monitoring", "monitoring"), ("retention", "Choose how long records are kept", "/r/retention-rules", "retention-rules")],
    "management": [("tour", "Take the two-minute tour", "/?tour=1", None), ("kpis", "Look at the KPIs and targets", "/monitoring", "monitoring")],
    "site_supervisor": [("tour", "Take the two-minute tour", "/?tour=1", None), ("phone", "Sign in the shared phone", "/kiosk", "kiosk-devices"), ("faces", "Register your workers", "/kiosk", "kiosk-devices"), ("roster", "Check this week's roster", "/roster", "roster")],
    "sysadmin": [("tour", "Take the two-minute tour", "/?tour=1", None), ("mfa", "Turn on two-step sign-in", "/account", None), ("users", "Create accounts", "/r/users", "users"), ("company", "Add companies and sites", "/setup", ("sites", "create")), ("connect", "Connect other systems", "/integrations", "connectors"), ("ai", "Add an AI key, if you want AI features", "/ai-settings", "ai-features")],
    "candidate": [("tour", "See how this works", "/?tour=1", None), ("documents", "Upload your documents", "/r/candidate-documents", "candidate-documents")],
}


def allowed(access, need):
    if need is None:
        return True
    return access.can(*need) if isinstance(need, tuple) else access.can(need)


def menu(role, access):
    out = []
    for section, items in MENUS.get(role, EMPLOYEE):
        shown = [{"label": label, "url": url, "icon": icon} for label, url, icon, need in items if allowed(access, need)]
        if shown:
            out.append({"section": section, "items": shown})
    return out
