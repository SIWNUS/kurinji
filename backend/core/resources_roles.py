"""What the team lead, department head, HR admin, CEO and COO may do, one line for each kind of record.

The older roles are named beside each resource. These four cut across every module, so they are easier to check here in one place.
`registered` adds them when a resource or a function permission is registered.
"""
MASTERS = ("groups", "companies", "regions", "sites", "business-units", "departments", "bands", "grades", "designations", "positions", "cost-centres", "profit-centres", "projects", "employee-categories", "document-types", "states")
TIME_MASTERS = ("shifts", "leave-types", "leave-policies", "holiday-calendars", "holidays", "attendance-policies")

# Only the people who report straight to them, and only what is needed to run the day.
TEAM_LEAD = {
    "employees": "direct:v", "emergency-contacts": "direct:v", "attendance-days": "direct:v", "punches": "direct:v", "regularisations": "direct:vc", "outdoor-requests": "direct:vc",
    "leave-requests": "direct:vc", "leave-ledger": "direct:v", "overtime-requests": "direct:vc", "shift-requests": "direct:vc", "roster": "direct:v", "shift-assignments": "direct:v", "rotation-plans": "direct:v",
    "goals": "direct:vcu", "appraisals": "direct:vup", "feedback": "direct:vcd", "probation-reviews": "direct:vcu", "employee-skills": "direct:vcup", "certifications": "direct:v", "skills": "direct:v", "competency-requirements": "direct:v",
    "enrolments": "direct:vc", "courses": "direct:v", "lessons": "direct:v", "training-sessions": "direct:v", "award-nominations": "direct:vc", "asset-allocations": "direct:v", "checklists": "direct:v", "checklist-items": "own:vp",
    "review-cycles": "direct:v", "kras": "direct:v", "kpis": "direct:v", **{k: "direct:v" for k in MASTERS + TIME_MASTERS},
}

# Everybody in the departments they head, except themselves and the people above them. No pay, bank or ID data.
DEPARTMENT_HEAD = {
    "employees": "department:v", "emergency-contacts": "department:v", "education": "department:v", "experience": "department:v", "job-history": "department:v", "contracts": "department:v",
    "attendance-days": "department:vx", "punches": "department:v", "regularisations": "department:v", "outdoor-requests": "department:v", "leave-requests": "department:v", "leave-ledger": "department:v", "leave-encashments": "department:v",
    "overtime-requests": "department:v", "shift-requests": "department:v", "roster": "department:v", "shift-assignments": "department:v", "rotation-plans": "department:v",
    "headcount-plans": "department:v", "requisitions": "department:vc", "job-descriptions": "department:v", "movements": "department:vc", "probation-reviews": "department:vcu", "exits": "department:v", "checklists": "department:v", "checklist-items": "own:vp",
    "goals": "department:vcux", "appraisals": "department:vup", "feedback": "department:vcd", "improvement-plans": "department:vcu", "development-plans": "department:vcux", "career-paths": "department:v",
    "employee-skills": "department:vcup", "certifications": "department:vcux", "skills": "department:v", "competency-requirements": "department:v", "enrolments": "department:vcp", "courses": "department:v", "lessons": "department:v", "training-sessions": "department:v", "trainers": "department:v",
    "award-nominations": "department:vc", "asset-allocations": "department:v", "claims": "department:v", "travel-requests": "department:v",
    "review-cycles": "department:v", "kras": "department:v", "kpis": "department:v", "reports": "own:vcudx", "report-schedules": "own:vcud", **{k: "department:v" for k in MASTERS + TIME_MASTERS},
    "dashboard.workforce": "department:v", "dashboard.attendance": "department:v", "dashboard.leave": "department:v", "dashboard.performance": "department:v",
}

# Keeps the records, papers, rules and services of HR in order for the companies given to them. No pay, bank data, cases, ratings or hiring decisions.
HR_ADMIN = {
    **{k: "scope:vcu" for k in MASTERS + TIME_MASTERS},
    "employees": "scope:vcuxi", "emergency-contacts": "scope:vcudxi", "family": "scope:vcudxi", "education": "scope:vcudxi", "experience": "scope:vcudxi", "nominees": "scope:vcudxi", "job-history": "scope:vx", "contracts": "scope:v",
    "probation-reviews": "scope:v", "movements": "scope:v", "exits": "scope:v", "alumni": "scope:vx", "corrections": "scope:v",
    "employee-documents": "scope:vcudxp", "letters": "scope:vp", "letter-templates": "scope:vcu", "policies": "scope:vcudx", "policy-acknowledgements": "scope:vx", "forms": "scope:vcu", "form-submissions": "scope:vx",
    "checklists": "scope:vcux", "checklist-items": "scope:vcup", "checklist-templates": "scope:vcu", "assets": "scope:vcuxi", "asset-allocations": "scope:vcuxp",
    "attendance-days": "scope:vx", "leave-requests": "scope:v", "leave-ledger": "scope:v", "roster": "scope:v", "kiosk-devices": "scope:vu", "cameras": "scope:vp",
    "benefit-schemes": "scope:vcuxi", "benefit-enrolments": "scope:vcuxi", "medical-claims": "scope:vcux",
    "tickets": "scope:vcxp", "ticket-messages": "scope:v", "ticket-categories": "all:vcu", "articles": "scope:vcu", "announcements": "scope:vcudx", "events": "scope:vcudx", "event-rsvps": "scope:vux", "acknowledgements": "scope:vx", "surveys": "scope:vcudx", "suggestions": "scope:vcux",
    "courses": "scope:v", "training-sessions": "scope:v", "enrolments": "scope:v", "contractors": "all:v", "contractor-documents": "all:vcux", "deployments": "scope:v", "work-orders": "scope:v",
    "reports": "own:vcudx", "report-schedules": "own:vcud", "dashboard.workforce": "scope:v", "dashboard.onboarding": "scope:v", "dashboard.engagement": "scope:v", "dashboard.helpdesk": "scope:v",
    "field.private": "scope:v", "field.identity": "scope:v", "field.medical": "scope:v",
}

# The whole group as totals. Records about a person stay with HR.
CHIEF = {"monitoring": "all:v", "reports": "own:v", "report-schedules": "own:v", "review-cycles": "all:v"}

GRANTS = {"team_lead": TEAM_LEAD, "dept_head": DEPARTMENT_HEAD, "hr_admin": HR_ADMIN, "chief": CHIEF}
used: set[str] = set()


def registered(key, grants):
    """The grants of one resource, with the four roles above added."""
    used.add(key)
    more = {role: table[key] for role, table in GRANTS.items() if key in table}
    if key.startswith("dashboard."):
        more["chief"] = "all:v"
    return {**grants, **more}
