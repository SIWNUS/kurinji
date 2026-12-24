from core.db import atomic
from core.errors import Problem
from core.resources import MASTER, Action, F, Resource, register, simple
from core.workflow import workflow

from . import models as m

M = dict(module="masters", search=("code", "name"), natural_key=("code",), lookup=True, filters=("active",))
simple("groups", m.Group, grants=MASTER, **M)
simple("companies", m.Company, grants=MASTER, company_path="id", list_fields=("code", "name", "state", "active"), readonly=("next_employee_number",), children=(("sites", "company"), ("business-units", "company")), **M)
simple("business-units", m.BusinessUnit, grants=MASTER, company_path="company", **M)
simple("states", m.State, grants=MASTER, **M)
simple("regions", m.Region, grants=MASTER, **M)
simple("sites", m.Site, grants=MASTER, company_path="company", site_path="id", list_fields=("code", "name", "company", "kind", "state", "local_body", "active"), **{**M, "filters": ("company", "kind", "state", "active")})
simple("departments", m.Department, grants=MASTER, list_fields=("code", "name", "parent", "division", "head", "active"), **M)
simple("bands", m.Band, grants=MASTER, **M)
simple("grades", m.Grade, grants=MASTER, **M)
simple("designations", m.Designation, grants=MASTER, **M)
simple("positions", m.Position, grants=MASTER, company_path="company", site_path="site", **{**M, "filters": ("company", "site", "department", "critical")})
simple("employee-categories", m.EmployeeCategory, grants=MASTER, **M)
simple("cost-centres", m.CostCentre, grants=MASTER, company_path="company", **M)
simple("profit-centres", m.ProfitCentre, grants=MASTER, company_path="company", **M)
simple("projects", m.Project, grants=MASTER, company_path="company", **M)
simple("document-types", m.DocumentType, grants=MASTER | {"candidate": "all:v"}, **M)
simple("holiday-calendars", m.HolidayCalendar, "leave", MASTER, search=("name", "code"), natural_key=("code",), lookup=True, company_path="company", shared_when_blank=True, children=(("holidays", "calendar"),))
simple("holidays", m.Holiday, "leave", MASTER, search=("name",), natural_key=("calendar", "date"), filters=("calendar", "date"), date_field="date", list_fields=("date", "name", "calendar", "optional"))


def variance(plan):
    return actual(plan) - plan.approved


def actual(plan):
    from people.models import Employee

    return Employee.objects.filter(site=plan.site_id, department=plan.department_id, designation=plan.designation_id, status__in=["active", "on_notice"]).count()


def open_requisitions(plan):
    from talent.models import Requisition

    return sum(Requisition.objects.filter(site=plan.site_id, department=plan.department_id, designation=plan.designation_id, status="approved", jobs__status__in=["draft", "open"]).distinct().values_list("openings", flat=True))


def copy_year(obj, user, data):
    """Starts next year's plan from this year's approved numbers."""
    from core.access import Access
    from core.resources import REGISTRY

    n = 0
    growth = data["growth"] or 0
    with atomic():
        for p in Access.of(user).filter(REGISTRY["headcount-plans"], "create").filter(year=data["from_year"], status="approved"):
            _, made = m.HeadcountPlan.objects.get_or_create(year=data["to_year"], site=p.site, department=p.department, designation=p.designation, defaults=dict(
                company=p.company, approved=round(p.approved * (1 + float(growth) / 100)), salary_budget=p.salary_budget * (1 + growth / 100), recruitment_budget=p.recruitment_budget, created_by=user))
            n += made
    return f"{n} plan lines were created as drafts."


@register
class HeadcountPlans(Resource):
    key, module, model = "headcount-plans", "planning", m.HeadcountPlan
    label, label_plural = "Manpower plan line", "Manpower plan"
    help = "Approved headcount and budget by site, department and designation. The difference from actual headcount shows vacancies and excess."
    company_path, site_path, department_path = "company", "site", "department"
    list_fields = ("year", "site", "department", "designation", "approved", "actual", "variance", "status")
    filters = ("year", "company", "site", "department", "status")
    search = ("site__name", "department__name", "designation__name")
    natural_key = ("year", "site", "department", "designation")
    sensitive = {"salary_budget": "salary"}
    workflow = "headcount-plan"
    auto_submit = False
    grants = {"hr_exec": "scope:vcuxi", "hr_head": "all:vcudxip", "payroll": "scope:v", "recruiter": "all:v"}
    computed = {"actual": ("Actual", "int", actual), "variance": ("Excess (+) or vacant (−)", "int", variance), "being_hired": ("Being hired", "int", open_requisitions)}
    actions = [Action("copy-year", "Copy a year", copy_year, "create", [F("from_year", label="From year", required=True), F("to_year", label="To year", required=True), F("growth", "number", "Change in %")], collection=True)]

    def clean(self, obj, user, created):
        if obj.site.company_id != obj.company_id:
            raise Problem("This site belongs to another company.", "site")


workflow("headcount-plan", "Manpower plan", "headcount-plans", lambda o: {"Approved headcount": o.approved, "Recruitment budget": str(o.recruitment_budget)})
