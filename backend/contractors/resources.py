from collections import defaultdict
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from core import workflow as wf
from core.automation import dates
from core.errors import Problem
from core.resources import Action, F, Resource, register, simple
from workforce.models import AttendanceDay

from . import models as m

G = {"hr_exec": "scope:vcuxi", "hr_head": "all:vcudxi", "payroll": "scope:v", "site_supervisor": "site:v"}


def strength(c):
    return m.Deployment.objects.filter(work_order__contractor=c, end__isnull=True, demobilised_on__isnull=True).count()


simple("contractors", m.Contractor, "contractors", {**G, "hr_exec": "all:vcuxi", "site_supervisor": "all:v", "payroll": "all:v"}, search=("code", "name"), natural_key=("code",), filters=("active",), computed={"strength": ("Workers deployed", "int", strength)}, list_fields=("code", "name", "contact", "licence_expiry", "strength", "active"),
       children=(("work-orders", "contractor"), ("contractor-documents", "contractor")))
simple("work-orders", m.WorkOrder, "contractors", G, company_path="company", site_path="site", search=("number", "contractor__name"), natural_key=("number",), filters=("contractor", "site", "status", "end"), date_field="end", list_fields=("number", "contractor", "site", "start", "end", "approved_manpower", "deployed", "status"),
       computed={"deployed": ("Deployed", "int", lambda w: w.deployments.filter(end__isnull=True, demobilised_on__isnull=True).count())}, children=(("deployments", "work_order"), ("wage-statements", "work_order")))


def induct(obj, user, data):
    obj.safety_inducted_on, obj.ppe_issued = data["date"], [x.strip() for x in data["ppe"].split(",") if x.strip()]
    obj.save()
    return "Safety induction and equipment recorded."


def demobilise(obj, user, data):
    obj.demobilised_on = obj.end = data["date"]
    obj.clearance = data["clearance"]
    obj.save()
    return "The worker was demobilised."


@register
class Deployments(Resource):
    key, module, model, emp_path = "deployments", "contractors", m.Deployment, "worker"
    label, label_plural = "Worker deployment", "Worker deployments"
    company_path, site_path = "work_order__company", "site"
    list_fields = ("worker", "work_order", "site", "shift", "start", "end", "safety_inducted_on")
    filters, search = ("work_order", "site", "worker", "work_order__contractor"), ("worker__search",)
    readonly = ("safety_inducted_on", "ppe_issued", "demobilised_on", "clearance")
    grants = {"employee": "own:v", "hr_exec": "scope:vcuxip", "hr_head": "all:vcuxip", "site_supervisor": "site:vcp", "payroll": "scope:v"}
    sensitive = {"daily_wage": "salary"}
    actions = [Action("induct", "Record safety induction", induct, "process", [F("date", "date", required=True), F("ppe", "text", "Equipment issued, separated by commas")], when=lambda d: not d.safety_inducted_on, primary=True),
               Action("demobilise", "Demobilise", demobilise, "process", [F("date", "date", required=True), F("clearance", "longtext", "Items returned and dues settled", True)], when=lambda d: not d.demobilised_on, danger=True)]

    def clean(self, obj, user, created):
        w = obj.work_order
        if obj.worker.contractor_id != w.contractor_id:
            raise Problem("This worker belongs to another contractor.", "worker")
        if obj.start < w.start or obj.start > w.end:
            raise Problem(f"The work order runs from {w.start:%d %b %Y} to {w.end:%d %b %Y}.", "start")
        if created and w.approved_manpower and w.deployments.filter(end__isnull=True).count() >= w.approved_manpower:
            raise Problem(f"The work order allows {w.approved_manpower} workers, and all are deployed.", "work_order")


simple("contractor-documents", m.ContractorDocument, "contractors", {"hr_exec": "all:vcux", "hr_head": "all:vcudx"}, filters=("contractor", "type", "status", "expires_on"), date_field="expires_on", list_fields=("contractor", "type", "period", "file", "expires_on", "status"))


def build(st):
    """Worker-days and wages from attendance, so the contractor's bill can be compared with what was worked."""
    w = st.work_order
    lines = []
    days, hours, wages = Decimal(0), Decimal(0), Decimal(0)
    totals = defaultdict(lambda: [Decimal(0), 0])
    deps = list(w.deployments.filter(start__lte=st.end).filter(Q(end__isnull=True) | Q(end__gte=st.start)).select_related("worker"))
    for e, date, payable, ot in AttendanceDay.objects.filter(employee__in=[d.worker_id for d in deps], date__range=(st.start, st.end)).values_list("employee", "date", "payable", "overtime_minutes"):
        d = next((d for d in deps if d.worker_id == e and d.start <= date and (d.end is None or date <= d.end)), None)
        if d:
            totals[d.pk][0] += payable
            totals[d.pk][1] += ot
    for d in deps:
        n, ot = totals[d.pk][0], Decimal(totals[d.pk][1]) / 60
        amount = (n * d.daily_wage + ot * d.daily_wage / 8 * 2).quantize(Decimal("0.01"))
        lines.append({"code": d.worker.code, "name": d.worker.name, "days": str(n), "overtime": f"{ot:.2f}", "rate": str(d.daily_wage), "wages": str(amount)})
        days, hours, wages = days + n, hours + ot, wages + amount
    st.lines, st.worker_days, st.overtime_hours, st.wages = lines, days, hours, wages
    st.verified_amount = (days * w.daily_rate * (1 + w.service_charge_percent / 100)).quantize(Decimal("0.01"))


def rebuild(obj, user, data):
    build(obj)
    obj.save()
    return "Recalculated from attendance."


def evidence(obj, user, data):
    obj.payment_evidence, obj.wages_paid_on = data["file"], data["paid_on"]
    obj.save()
    type(data["file"]).objects.filter(pk=data["file"].pk).update(owner_resource="wage-statements", owner_id=obj.pk)
    return "Payment evidence saved."


@register
class WageStatements(Resource):
    key, module, model, workflow = "wage-statements", "contractors", m.WageStatement, "wage-statement"
    label, label_plural = "Contractor wage statement", "Contractor wage statements"
    help = "Built from attendance. Compare it with the contractor's bill, approve it, then attach proof that wages were paid."
    company_path, site_path = "work_order__company", "work_order__site"
    list_fields = ("work_order", "start", "end", "worker_days", "verified_amount", "billed_amount", "difference", "status", "wages_paid_on")
    filters = ("work_order", "status")
    readonly = ("payment_evidence", "wages_paid_on")
    computed = {"difference": ("Billed above verified", "money", lambda s: s.billed_amount - s.verified_amount)}
    auto_submit = False
    grants = {"hr_exec": "scope:vcuxp", "hr_head": "all:vcuxp", "payroll": "scope:vcuxp"}
    actions = [Action("rebuild", "Recalculate", rebuild, "update", when=lambda s: s.status in ("draft", "returned")), Action("evidence", "Attach payment proof", evidence, "process", [F("file", "file", required=True), F("paid_on", "date", required=True)], when=lambda s: s.status == "approved" and not s.wages_paid_on, primary=True)]

    def clean(self, obj, user, created):
        if obj.end < obj.start:
            raise Problem("The end date is before the start date.", "end")
        build(obj)


wf.workflow("wage-statement", "Contractor bill", "wage-statements", lambda o: {"Worker-days": str(o.worker_days), "Verified amount": str(o.verified_amount), "Billed amount": str(o.billed_amount), "Difference": str(o.billed_amount - o.verified_amount)})


@dates("workorder.ending", "A contractor's work order is about to end", url="/r/work-orders/{id}")
def _orders(a, b):
    return [(w, w.end) for w in m.WorkOrder.objects.filter(end__range=(a, b), status="active").select_related("contractor", "company", "site")]


@dates("contractor.document.expiring", "A contractor document or licence is about to expire", url="/r/contractors/{id}")
def _docs(a, b):
    return [(d.contractor, d.expires_on) for d in m.ContractorDocument.objects.filter(expires_on__range=(a, b)).select_related("contractor")] + [(c, c.licence_expiry) for c in m.Contractor.objects.filter(licence_expiry__range=(a, b), active=True)]


TODAY = timezone.localdate
