"""Payment settings: rules for each company, one default structure, and pay worked out from the CTC alone."""
from decimal import Decimal

import pytest

from core.dates import DAY
from payroll.models import EmployeeSalary, SalaryStructure, StatutoryRule, StructureLine
from payroll.rules import Rules
from payroll.settings_view import rules_for, trial
from payroll.structure import breakup, default_structure, employer_share

pytestmark = [pytest.mark.django_db(databases=["default", "practice"]), pytest.mark.usefixtures("fresh")]


@pytest.fixture
def pay(web, w):
    return web(w.user(None, "payroll", everywhere=True))


@pytest.fixture(autouse=True)
def lines(w):
    from payroll.models import SalaryComponent

    comp = {c.code: c for c in SalaryComponent.objects.all()}
    for i, (code, calc, amount) in enumerate([("BASIC", "percent_ctc", 50), ("SPECIAL", "balance", 0)]):
        StructureLine.objects.create(structure=w.structure, component=comp[code], calc=calc, amount=amount, order=i)


def other(w):
    from org.models import Company

    return Company.objects.create(code="OTHER", name="Other Example", employee_code_prefix="OT")


def test_each_company_can_have_its_own_rule(pay, rec, hr, w, today):
    from core.models import AuditLog

    two = other(w)
    d = pay.read(f"payment-settings/?company={w.company.pk}")
    assert d["may"] and {x["id"] for x in d["companies"]} >= {two.pk, w.company.pk}
    pf = next(r for r in d["rules"] if r["key"] == "pf.rates")
    assert not pf["own"] and pf["name"].startswith("Provident fund")
    new = {**pf["value"], "employee": 10, "employer": 10}
    body = {"company": w.company.pk, "id": pf["id"], "value": new, "start": str(today), "source": "Decision of the board"}
    pay.send("post", "payment-settings/", {**body, "source": ""}, want=400)
    pay.send("post", "payment-settings/", {**body, "value": {**new, "employee": "ten"}}, want=400)
    pay.send("post", "payment-settings/", {**body, "value": {"employee": 10}}, want=400)
    rec.send("post", "payment-settings/", body, want=403)
    hr.send("post", "payment-settings/", body, want=403)
    pay.send("post", "payment-settings/", body, want=200)
    assert Rules(w.company).get("pf.rates", today)["employee"] == 10 and Rules(two).get("pf.rates", today)["employee"] == 12 and Rules().get("pf.rates", today)["employee"] == 12
    assert Rules(w.company).get("pf.rates", today - DAY)["employee"] == 12  # it starts on its day
    row = next(r for r in rules_for(w.company, today) if r["key"] == "pf.rates")
    assert row["own"] and row["law"]["employee"] == 12  # the law stays visible beside it
    a, b = trial(w.company, 480000), None
    from org.models import Site

    Site.objects.create(company=two, code="OS", name="Other site", state=w.site.state)
    b = trial(two, 480000)
    share = [next(x["amount"] for x in r["lines"] if x["code"] == "PF") for r in (a, b)]
    assert share[0] < share[1]
    assert AuditLog.objects.filter(model__iendswith="statutoryrule").exists()
    pay.send("delete", "payment-settings/", {"company": two.pk, "id": row["id"]}, want=404)
    pay.send("delete", "payment-settings/", {"company": w.company.pk, "id": row["id"]}, want=200)
    assert Rules(w.company).get("pf.rates", today)["employee"] == 12 and StatutoryRule.objects.filter(key="pf.rates", company=None).exists()


def test_a_payroll_run_uses_the_rules_of_its_company(w, today):
    from payroll.engine import Inputs

    law = StatutoryRule.objects.get(key="overtime.hourly")
    StatutoryRule.objects.create(key="overtime.hourly", company=w.company, start=law.start, value={"days": 30, "hours": 8}, source="Policy")
    e = w.employee()
    assert Inputs([e], today, today, w.cycle).ot["days"] == 30 and Inputs([], today, today, w.cycle, company=other(w)).ot["days"] == 26


def test_only_the_ctc_is_needed(pay, w, today):
    two = other(w)
    own = pay.send("post", "payment-settings/own-structure/", {"company": two.pk}, want=200)["id"]
    pay.send("post", "payment-settings/own-structure/", {"company": two.pk}, want=409)
    s = SalaryStructure.objects.get(pk=own)
    assert default_structure(two) == s and default_structure(w.company) == w.structure and s.lines.count() == w.structure.lines.count()
    e = w.employee()
    x = pay.send("post", "r/salaries/", {"employee": e.pk, "annual_ctc": "600000", "start": str(today), "reason": "increment"})
    row = EmployeeSalary.objects.filter(employee=e).latest("start")
    assert row.structure == w.structure and sum(Decimal(v) for v in row.amounts.values()) == Decimal(50000) and x
    # A second default for the same people replaces the first.
    pay.send("post", "r/salary-structures/", {"name": "New standard", "company": two.pk, "is_default": True}, want=400)  # it has no components yet
    n = pay.send("post", "r/salary-structures/", {"name": "New standard", "company": two.pk})
    StructureLine.objects.create(structure_id=n["id"], component=s.lines.first().component, calc="percent_ctc", amount=100)
    pay.send("patch", f"r/salary-structures/{n['id']}/", {"is_default": True})
    s.refresh_from_db()
    assert not s.is_default and default_structure(two).pk == n["id"]


def test_the_ctc_can_include_the_employers_share(w, today):
    from payroll.models import SalaryComponent

    s = SalaryStructure.objects.create(name="All in", company=w.company, is_default=True, employer_in_ctc=True)
    comp = {c.code: c for c in SalaryComponent.objects.all()}
    for i, (code, calc, amount) in enumerate([("BASIC", "percent_ctc", 50), ("SPECIAL", "balance", 0)]):
        StructureLine.objects.create(structure=s, component=comp[code], calc=calc, amount=amount, order=i)
    for ctc in (150000, 252000, 270000, 600000, 2400000):
        out = breakup(s, ctc, w.company)
        whole = sum(Decimal(v) for v in out.values()) + sum(employer_share(out, w.company).values())
        month = (Decimal(ctc) / 12).quantize(Decimal("0.01"))
        assert whole <= month and month - whole < (Decimal(1) if ctc != 270000 else Decimal(800)), ctc
    t = trial(w.company, 600000)
    assert t["includes_employer"] and abs(t["cost"] - t["employer"] - t["gross"]) == 0 and abs(sum(x["amount"] for x in t["lines"] if x["kind"] == "employer" and x["code"] != "LWF_ER") + t["gross"] - t["ctc_month"]) <= 1


def test_the_preview_is_the_payroll_engine(pay, w):
    from org.models import EmployeeCategory

    EmployeeCategory.objects.create(code="APPR", name="Apprentice", pay_basis="monthly", employment_type="apprentice")  # never the example person
    r = pay.send("post", "payment-settings/try/", {"company": w.company.pk, "annual_ctc": 2400000}, want=200)
    code = {x["code"]: Decimal(str(x["amount"])) for x in r["lines"]}
    assert Decimal(str(r["gross"])) == 200000 and code["PF"] == 3000 and code["TDS"] > 0 and "ESI" not in code
    assert Decimal(str(r["net"])) == Decimal(str(r["gross"])) - Decimal(str(r["deductions"]))
    pay.send("post", "payment-settings/try/", {"company": w.company.pk, "annual_ctc": "x"}, want=400)
    pay.send("post", "payment-settings/try/", {"company": w.company.pk, "annual_ctc": "NaN"}, want=400)
