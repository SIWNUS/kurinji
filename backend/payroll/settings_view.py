"""Payment settings: everything that turns a CTC into pay, for one company, on one screen."""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.response import Response
from rest_framework.views import APIView

from core.access import Access
from core.dates import add_months
from core.db import atomic
from core.errors import Problem
from core.resources import REGISTRY
from core.services import save
from core.views_auth import docs
from org.models import Site

from .models import PayCycle, PayrollRun, SalaryComponent, SalaryStructure, StatutoryRule, StructureLine
from .rules import NAMES, places
from .statutory import professional_tax
from .structure import default_structure

ZERO, DAY = Decimal(0), datetime.timedelta(days=1)


def now(rows, t):
    return [r for r in rows if r.start <= t and (r.end is None or r.end >= t)]


def rules_for(company, t):
    """The rule of today for every key and place: the company's own if it has one, with the law beside it."""
    sites = {p for x in Site.objects.filter(company=company).select_related("state") for p in places(x)}
    groups = defaultdict(list)
    for r in StatutoryRule.objects.filter(Q(company=company) | Q(company__isnull=True)).order_by("-start", "-id"):
        if not r.jurisdiction or r.jurisdiction in sites:
            groups[(r.key, r.jurisdiction)].append(r)
    out = []
    for (key, place), rows in groups.items():
        law, own = [r for r in rows if not r.company_id], [r for r in rows if r.company_id]
        use = next(iter(now(own, t)), None) or next(iter(now(law, t)), None)
        if use:
            base = next(iter(now(law, t)), None)
            nxt = min((r for r in rows if r.start > t), key=lambda r: r.start, default=None)
            name, group = NAMES.get(key, (key.replace(".", " ").replace("_", " ").capitalize(), "Other"))
            out.append({"id": use.pk, "key": key, "place": place, "name": name, "group": group, "value": use.value, "start": use.start, "source": use.source, "url": use.source_url, "note": use.note, "checked": use.verified_by, "own": bool(use.company_id), "law": base.value if use.company_id and base else None,
                        "next": {"start": nxt.start, "value": nxt.value, "own": bool(nxt.company_id), "id": nxt.pk} if nxt else None})
    order = list(NAMES)
    return sorted(out, key=lambda r: (order.index(r["key"]) if r["key"] in order else 99, r["place"]))


def trial(company, annual_ctc, structure=None, site=None, regime="new"):
    """One ordinary full month for an invented person, calculated by the payroll engine itself."""
    from org.models import EmployeeCategory
    from people.models import Employee

    from .engine import Inputs, Slip
    from .models import EmployeeSalary
    from .structure import breakup

    structure = structure or default_structure(company)
    site = site or Site.objects.filter(company=company).select_related("state").order_by("id").first()
    category = (cats := EmployeeCategory.objects.filter(pay_basis="monthly").exclude(employment_type="apprentice").order_by("id")).filter(employment_type="permanent").first() or cats.first()  # apprentices have no provident fund
    if not site or not category:
        raise Problem("Add a site and an employee category with monthly pay first.")
    t = timezone.localdate()
    a = t.replace(day=1)
    b = add_months(a, 1) - DAY
    e = Employee(code="TRIAL", first_name="Example", company=company, site=site, category=category, joined_on=a, pan="AAAAA0000A", uan="1", esi_number="1", tax_regime=regime, pf_member=True, eps_member=True, birth_date=t.replace(year=t.year - 30, day=1))
    cycle = PayCycle.objects.filter(Q(company=company) | Q(company__isnull=True), active=True).order_by("company_id", "id").first() or PayCycle(start_day=1, day_basis="calendar")
    inp = Inputs([], a, b, cycle if cycle.pk else None, company=company)
    inp.cycle = PayCycle(start_day=1, day_basis="calendar")
    inp.salaries[None] = [EmployeeSalary(employee=e, structure=structure, start=a, annual_ctc=annual_ctc, amounts=breakup(structure, annual_ctc, company))]
    inp.days[None] = {a + DAY * i: (Decimal(1), ZERO, "present", 0, None, "") for i in range((b - a).days + 1)}
    inp.banked, inp.prior_run = {None}, None

    def once():
        x = Slip(e, inp)
        x.run()
        return x

    x = once()
    left = x.data["tax"]["months_left"]
    if left < 12:  # as if the person had been here since April
        inp.ytd[None]["taxable"] = x.taxable * (12 - left)
        x = once()
        inp.ytd[None]["tds"] = Decimal(x.data["tax"]["due"]) * (12 - left) / 12
        x = once()
    lines = [{"code": r["code"], "name": r["name"], "kind": r["kind"], "amount": r["amount"], "why": r["explanation"]} for r in x.lines if r["code"] not in ("PT", "LWF", "LWF_ER")]
    for key in ("pt", "lwf"):  # collected once or twice a year in some states, so shown as a monthly part
        rule = inp.rules.find(key, b, places(site))
        if key == "pt" and rule:
            half = rule["basis"] == "half_yearly"
            tax, _ = professional_tax(rule, x.gross, x.gross * 6, rule["collect_months"][0] if half else b.month, "male")
            parts = [("PT", "deduction", tax / 6 if half else tax, "Collected twice a year; one sixth is shown" if half else "Set by the state")]
        elif rule:
            n = Decimal(len(rule["months"])) / 12
            parts = [("LWF", "deduction", Decimal(str(rule["employee"])) * n, "Set by the state, shown for one month"), ("LWF_ER", "employer", Decimal(str(rule["employer"])) * n, "Set by the state, shown for one month")]
        else:
            parts = []
        lines += [{"code": c, "name": inp.components[c].name, "kind": k, "amount": v.quantize(Decimal("0.01")), "why": why} for c, k, v, why in parts if v]
    total = {k: sum((r["amount"] for r in lines if r["kind"] == k), ZERO) for k in ("earning", "deduction", "employer")}
    return {"structure": structure.name, "site": str(site), "month": f"{a:%B %Y}", "lines": lines, "gross": total["earning"], "deductions": total["deduction"], "net": total["earning"] - total["deduction"], "employer": total["employer"], "cost": total["earning"] + total["employer"], "ctc_month": (Decimal(annual_ctc) / 12).quantize(Decimal("0.01")), "includes_employer": structure.employer_in_ctc}


def own_structure(company, user):
    """A copy of the shared structure that only this company uses, and that can be changed without touching the others."""
    try:
        base = default_structure(company)
    except Problem:
        base = SalaryStructure.objects.filter(company__isnull=True, active=True).order_by("id").first()
    if base and base.company_id == company.pk:
        raise Problem("This company already has a structure of its own.", code=409)
    with atomic():
        new = save(REGISTRY["salary-structures"], user, {"name": f"{company.name} standard"[:100], "company": company.pk, "employer_in_ctc": base.employer_in_ctc if base else False, "active": True})
        for x in base.lines.all() if base else []:
            StructureLine.objects.create(structure=new, component=x.component, calc=x.calc, amount=x.amount, of_component=x.of_component, formula=x.formula, order=x.order, created_by=user)
        if not new.lines.exists():  # a usual split to start from
            comp = {c.code: c for c in SalaryComponent.objects.filter(code__in=["BASIC", "HRA", "SPECIAL"])}
            for i, (code, calc, amount, of) in enumerate([("BASIC", "percent_ctc", 50, None), ("HRA", "percent_of", 40, "BASIC"), ("SPECIAL", "balance", 0, None)], 1):
                StructureLine.objects.create(structure=new, component=comp[code], calc=calc, amount=amount, of_component=comp.get(of), order=i * 10, created_by=user)
        return save(REGISTRY["salary-structures"], user, {"is_default": True}, new)


class PaymentSettings(APIView):
    def company(self, request, data, write=False):
        access = Access.of(request.user)
        if not access.can("statutory-rules", "create" if write else "view") or not access.can("salary-structures", "update" if write else "view"):
            raise Problem("You do not have permission for the payment settings.", code=403)
        rows = access.filter(REGISTRY["companies"]).filter(active=True).order_by("name")
        pk = data.get("company")
        c = rows.filter(pk=pk).first() if str(pk or "").isdigit() else rows.first()
        if not c:
            raise Problem("Choose a company.", "company", 404 if pk else 400)
        return access, rows, c

    @docs("payment_settings", "The structure, rules and pay days of one company", tag="Compensation")
    def get(self, request):
        access, rows, c = self.company(request, request.query_params)
        t = timezone.localdate()
        try:
            d = default_structure(c)
        except Problem:
            d = None
        others = SalaryStructure.objects.filter(Q(company=c) | Q(company__isnull=True), active=True).select_related("grade", "category").order_by("name")
        return Response({"companies": [{"id": x.pk, "name": x.name} for x in rows], "company": {"id": c.pk, "name": c.name}, "may": access.can("statutory-rules", "create") and access.can("salary-structures", "update"),
                         "structure": {"id": d.pk, "name": d.name, "own": bool(d.company_id), "employer_in_ctc": d.employer_in_ctc} if d else None,
                         "structures": [{"id": x.pk, "name": x.name, "own": bool(x.company_id), "is_default": x.is_default, "for": ", ".join(str(v) for v in (x.grade, x.category) if v)} for x in others],
                         "sites": [{"id": x.pk, "name": x.name} for x in Site.objects.filter(company=c).order_by("name")], "rules": rules_for(c, t),
                         "cycles": [{"id": p.pk, "name": p.name, "start_day": p.start_day, "pay_day": p.pay_day, "day_basis": p.get_day_basis_display(), "own": bool(p.company_id)} for p in PayCycle.objects.filter(Q(company=c) | Q(company__isnull=True), active=True).order_by("name")]})

    @docs("payment_rule_save", "A rule for one company, or for all, from a date on", {"company": s.IntegerField(), "id": s.IntegerField(), "value": s.JSONField(), "start": s.DateField(), "source": s.CharField(), "everyone": s.BooleanField(required=False)}, tag="Compensation")
    def post(self, request):
        _, _, c = self.company(request, request.data, True)
        old = StatutoryRule.objects.filter(Q(company=c) | Q(company__isnull=True)).filter(pk=request.data.get("id") or 0).first()
        value = request.data.get("value")
        if not old:
            raise Problem("Choose a rule.", "id")
        if not isinstance(value, dict) or set(value) != set(old.value) or not same_shape(value, old.value):
            raise Problem("Fill in every value of the rule. Use numbers where numbers were.", "value")
        if not str(request.data.get("source") or "").strip():
            raise Problem("Say where this comes from: a notification, or the company's decision.", "source")
        same = StatutoryRule.objects.filter(key=old.key, jurisdiction=old.jurisdiction, company=None if request.data.get("everyone") else c, start=request.data.get("start") or None).first()
        data = {"value": value, "source": str(request.data["source"])[:300], "source_url": "", "verified_by": "", "verified_on": None}
        r = REGISTRY["statutory-rules"]
        save(r, request.user, data if same else {**data, "key": old.key, "jurisdiction": old.jurisdiction, "company": None if request.data.get("everyone") else c.pk, "start": request.data.get("start")}, same)
        return Response({"detail": "Saved. Payroll uses it from that day."})

    @docs("payment_rule_stop", "Go back from a company's own rule to the rule of the law", {"company": s.IntegerField(), "id": s.IntegerField()}, tag="Compensation")
    def delete(self, request):
        from core import audit

        _, _, c = self.company(request, request.data, True)
        rule = StatutoryRule.objects.filter(company=c, pk=request.data.get("id") or 0).first()
        if not rule:
            raise Problem("This company has no rule of its own here.", code=404)
        last = PayrollRun.objects.filter(company=c, status__in=["locked", "paid"], end__gte=rule.start).order_by("-end").values_list("end", flat=True).first()
        if last:
            rule.end = last  # months that were paid keep the rule they were paid with
            rule.save()
        else:
            audit.note("delete", f"Company rule {rule}", {"value": [rule.value, None]}, model="payroll.statutoryrule", object_id=rule.pk)
            rule.delete()
        return Response({"detail": f"From {last + DAY:%d %b %Y} the general rule applies again." if last else "The general rule applies again."})


def same_shape(new, old):
    """Numbers stay numbers, lists stay lists. An empty limit in a slab means no limit."""
    if isinstance(old, dict):
        return isinstance(new, dict) and all(same_shape(new.get(k), v) for k, v in old.items())
    if isinstance(old, list):
        return isinstance(new, list) and (not old or all(any(same_shape(n, o) for o in old) for n in new))
    if isinstance(old, bool):
        return isinstance(new, bool)
    if old is None:
        return new is None or number(new)
    if number(old):
        return number(new) and Decimal(str(new)) >= 0
    return isinstance(new, str) and bool(new.strip())


def number(v):
    try:
        return not isinstance(v, bool) and v is not None and not isinstance(v, (list, dict)) and Decimal(str(v)).is_finite()
    except ArithmeticError:
        return False


class PaymentTrial(APIView):
    @docs("payment_trial", "What a CTC becomes: pay, deductions, take-home and the employer's cost", {"company": s.IntegerField(), "annual_ctc": s.DecimalField(14, 2), "structure": s.IntegerField(required=False), "site": s.IntegerField(required=False)}, tag="Compensation")
    def post(self, request):
        access, _, c = PaymentSettings().company(request, request.data)
        d = request.data
        try:
            ctc = Decimal(str(d.get("annual_ctc")))
        except ArithmeticError:
            ctc = ZERO
        if not (ctc.is_finite() and 0 < ctc < 10**9):
            raise Problem("Enter the yearly CTC.", "annual_ctc")
        structure = access.filter(REGISTRY["salary-structures"]).filter(Q(company=c) | Q(company__isnull=True), pk=d["structure"]).first() if str(d.get("structure") or "").isdigit() else None
        site = Site.objects.filter(company=c, pk=d["site"]).select_related("state").first() if str(d.get("site") or "").isdigit() else None
        return Response(trial(c, ctc, structure, site))


class OwnStructure(APIView):
    @docs("payment_own_structure", "Give a company its own copy of the shared salary structure", {"company": s.IntegerField()}, tag="Compensation")
    def post(self, request):
        _, _, c = PaymentSettings().company(request, request.data, True)
        return Response({"detail": "This company has its own structure now.", "id": own_structure(c, request.user).pk})
