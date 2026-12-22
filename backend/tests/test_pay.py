"""Blueprint sections 14 to 19: salary structures, payroll, loans, claims, statutory work and benefits."""
import datetime
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from conftest import lines
from core.dates import DAY

from .conftest import png

pytestmark = [pytest.mark.django_db(databases=["default", "practice"]), pytest.mark.usefixtures("fresh")]
D = datetime.date
N = Decimal
NOV = D(2026, 11, 1), D(2026, 11, 30)
OCT = D(2026, 10, 1), D(2026, 10, 31)


@pytest.fixture
def pay(web, w):
    return web(w.preparer)


@pytest.fixture
def me(web, w):
    boss = w.employee()
    e = w.employee(manager=boss, amounts={"BASIC": "26000"})
    c = web(w.user(e, "employee"))
    w.attend(boss, *NOV)
    w.attend(boss, *OCT)
    c.e, c.boss = e, w.user(boss, "manager", "employee")
    return c


def test_structures_split_a_yearly_cost_with_fixed_percent_formula_and_balance(w, head, pay):
    comps = {c["code"]: c["id"] for c in head.read("r/salary-components/?page_size=100")["results"]}
    s = head.send("post", "r/salary-structures/", {"name": "Staff", "grade": w.grade.pk, "category": w.monthly.pk})
    for i, (code, x) in enumerate({"BASIC": {"calc": "percent_ctc", "amount": 50}, "HRA": {"calc": "percent_of", "amount": 40, "of_component": comps["BASIC"]}, "CONV": {"calc": "fixed", "amount": 1600}, "SPECIAL": {"calc": "balance"}}.items()):
        if code not in comps:
            comps[code] = head.send("post", "r/salary-components/", {"code": code, "name": "Travel allowance", "kind": "earning"})["id"]
        head.send("post", "r/structure-lines/", {"structure": s["id"], "component": comps[code], "order": i, **x})
    comps["BONUS2"] = head.send("post", "r/salary-components/", {"code": "SKILL", "name": "Skill allowance", "kind": "earning", "variable": False})["id"]
    head.send("post", "r/structure-lines/", {"structure": s["id"], "component": comps["BONUS2"], "order": 2, "calc": "formula", "formula": "BASIC * 0.05"})
    p = head.send("post", f"r/salary-structures/{s['id']}/do/preview/", {"annual_ctc": 600000})
    text = str(p).replace(",", "")
    # 6,00,000 a year is 50,000 a month: basic 25,000, house rent 40% of it is 10,000, travel 1,600, skill 5% of basic is 1,250. The balance is what is left after the employer's own costs.
    for v in ("25000", "10000", "1600", "1250"):
        assert v in text, (v, p)
    e = w.employee(amounts={})
    r = pay.send("post", "r/salaries/", {"employee": e.pk, "structure": s["id"], "start": "2026-04-01", "annual_ctc": 600000, "reason": "joining"})
    pay.send("post", "r/salaries/", {"employee": e.pk, "structure": s["id"], "start": "2026-10-01", "annual_ctc": 660000, "reason": "increment"})
    hist = sorted((x["start"], x.get("end")) for x in pay.read(f"r/salaries/?employee={e.pk}")["results"])
    assert hist == [("2026-04-01", "2026-09-30"), ("2026-10-01", None)] and r["id"]


def test_minimum_wage_is_checked(w, head):
    from payroll.models import MinimumWage

    head.send("post", "r/minimum-wages/", {"state": w.tn.pk, "skill": "unskilled", "daily_amount": 2000, "start": "2026-01-01", "source": "A test figure"})
    assert MinimumWage.objects.get(daily_amount=2000)
    e = w.employee(amounts={"BASIC": "9000"})
    run = w.pay(e, *NOV)
    assert run.exceptions.filter(employee=e, code__contains="wage").exists(), list(run.exceptions.values_list("code", flat=True))


def test_the_whole_run_from_simulation_to_reconciliation(web, w, pay, head, me):
    from payroll.models import Journal, SalaryPayment

    w.lock(w.pay(me.e, *OCT))
    others = [w.employee(amounts={"BASIC": "30000"}, joined=D(2026, 11, 1)) for _ in range(3)]
    w.attend(me.e, *NOV, absent=(D(2026, 11, 5),))
    for o in others:
        w.attend(o, *NOV)
    r = pay.send("post", "r/payroll-runs/", {"pay_cycle": w.cycle.pk, "company": w.company.pk, "start": "2026-11-01", "end": "2026-11-30", "pay_date": "2026-11-30"})
    do = lambda c, n, want=None, **d: c.send("post", f"r/payroll-runs/{r['id']}/do/{n}/", d, want=want)  # noqa: E731
    do(pay, "calculate")
    first = pay.read(f"payroll/{r['id']}/")
    do(pay, "calculate")  # a repeat gives the same result
    assert pay.read(f"payroll/{r['id']}/")["totals"] == first["totals"]
    v = pay.read(f"payroll/{r['id']}/variance/")
    assert me.e.code in str(v)
    assert pay.read(f"r/payroll-exceptions/?run={r['id']}")["count"] >= 1
    do(pay, "verify")
    do(head, "send-back", reason="Check the overtime")
    do(pay, "calculate")
    do(pay, "verify")
    do(pay, "approve", 403)
    do(head, "approve")
    do(pay, "calculate", 409)
    hold = SalaryPayment.objects.get(payslip__run=r["id"], employee=others[2])
    pay.send("post", f"r/payments/{hold.pk}/do/hold/", {"reason": "Bank details in doubt"})
    f = pay.post(f"/api/payroll/{r['id']}/bank-file/", {"layout": "generic", "format": "csv"}, content_type="application/json").content.decode()
    assert "123456789012" in f and others[2].code not in f
    pay.send("post", f"r/payments/{hold.pk}/do/release/")
    rows = SalaryPayment.objects.filter(payslip__run=r["id"]).exclude(pk=hold.pk).select_related("employee")
    text = "Employee code,Status,Reference,Reason\n" + "\n".join(f"{x.employee.code},{'failed' if i == 0 else 'paid'},UTR{i},{'Wrong account' if i == 0 else ''}" for i, x in enumerate(rows))
    ans = pay.post(f"/api/payroll/{r['id']}/reconcile/", {"file": SimpleUploadedFile("bank.csv", text.encode())})
    assert ans.status_code == 200, ans.content
    assert SalaryPayment.objects.filter(payslip__run=r["id"], status="failed").count() == 1 and SalaryPayment.objects.filter(payslip__run=r["id"], status="paid").count() == len(rows) - 1
    j = Journal.objects.get(run=r["id"])
    debit, credit = (sum(N(str(x.get(k) or 0)) for x in j.lines) for k in ("debit", "credit"))
    assert debit == credit > 0 and any("cost" in str(x).lower() for x in j.lines)
    pay.send("post", f"r/journals/{j.pk}/do/post/", {"reference": "JV-9"})
    j.refresh_from_db()
    assert j.posted_at and j.reference == "JV-9"


def test_extra_earnings_and_deductions(w, pay, ok):
    from payroll.models import SalaryComponent

    e = w.employee(amounts={"BASIC": "26000"})
    earn, ded = (SalaryComponent.objects.get(code=c) for c in ("INCENTIVE", "OTHER_DED"))
    for c, amount in ((earn, 2500), (ded, 700)):
        a = pay.send("post", "r/adjustments/", {"employee": e.pk, "component": c.pk, "amount": amount, "pay_on": "2026-11-15", "reason": "Test"})
        ok("adjustments", a["id"])
    got = lines(w.pay(e, *NOV), e)
    assert got["INCENTIVE"] == 2500 and got["OTHER_DED"] == 700


def test_loans_from_request_to_closure(web, w, me, pay, ok):
    from payroll import process
    from payroll.models import Loan, LoanEntry, LoanType
    from people.models import Employee

    t = LoanType.objects.create(name="Personal", interest_percent=0, max_months_pay=2, max_instalments=10)
    me.send("post", "r/loans/", {"employee": me.e.pk, "type": t.pk, "amount": 90000, "instalments": 5, "start_recovery": "2026-11-30"}, want=400)  # above two months of pay
    x = me.send("post", "r/loans/", {"employee": me.e.pk, "type": t.pk, "amount": 10000, "instalments": 5, "start_recovery": "2026-11-30", "purpose": "Fees"})
    assert [N(r["amount"]) for r in Loan.objects.get(pk=x["id"]).schedule] == [2000] * 5
    ok("loans", x["id"], me.boss)
    pay.send("post", f"r/loans/{x['id']}/do/disburse/", {"paid_on": "2026-11-02", "reference": "UTR"})
    for x_ in Employee.objects.exclude(pk=me.e.pk):
        w.attend(x_, *NOV)
    assert lines(w.lock(w.pay(me.e, *NOV)), me.e)["LOAN"] == 2000
    loan = Loan.objects.get(pk=x["id"])
    assert process.outstanding(loan) == 8000
    pay.send("post", f"r/loans/{loan.pk}/do/reschedule/", {"instalments": 2, "start": "2026-12-31"})
    pay.send("post", f"r/loans/{loan.pk}/do/adjust/", {"kind": "waiver", "amount": -8000, "note": "Approved by the board"})
    loan.refresh_from_db()
    assert loan.closed_on and process.outstanding(loan) == 0
    assert {e.kind for e in LoanEntry.objects.filter(loan=loan)} >= {"disbursed", "recovery", "waiver"}


def test_claims_limits_bills_duplicates_and_payment(web, w, me, pay, ok, today):
    from payroll.models import Claim

    head = web(w.approver)
    t = head.send("post", "r/claim-types/", {"name": "Food for travel", "needs_bill": True})
    head.send("post", "r/claim-limits/", {"claim_type": t["id"], "grade": w.grade.pk, "per_claim": 500})
    base = {"employee": me.e.pk, "type": t["id"], "expense_date": "2026-11-10", "amount": 650, "vendor": "Cafe", "invoice_number": "77"}
    me.send("post", "r/claims/", base, want=400)
    f = me.post("/api/files/", {"file": png("bill.png")}).json()
    x = me.send("post", "r/claims/", {**base, "bill": f["id"]})
    assert Claim.objects.get(pk=x["id"]).over_limit
    me.send("post", "r/claims/", {**base, "bill": f["id"]}, want=400)
    inbox = web(me.boss).read("approvals/")["results"]
    web(me.boss).send("post", f"approvals/{inbox[0]['id']}/", {"decision": "approved", "values": {"approved_amount": 500}})
    ok("claims", x["id"])
    assert Claim.objects.get(pk=x["id"]).approved_amount == 500
    assert pay.read("r/claims/?status=approved")["results"][0]["age"] >= 0
    got = lines(w.pay(me.e, *NOV), me.e)
    assert got["REIMB"] == 500
    y = me.send("post", "r/claims/", {**base, "invoice_number": "78", "amount": 100, "pay_with": "separate", "bill": me.post("/api/files/", {"file": SimpleUploadedFile("b.pdf", b"%PDF-1.4 other", "application/pdf")}).json()["id"]})
    ok("claims", y["id"], me.boss)
    pay.send("post", f"r/claims/{y['id']}/do/pay/", {"paid_on": str(today), "reference": "UTR2"})
    assert Claim.objects.get(pk=y["id"]).paid_on == today


def test_travel_advance_is_settled_against_real_expenses(web, w, me, pay, ok, today):
    from payroll.models import ClaimType, PayAdjustment

    t = ClaimType.objects.create(name="Taxi", needs_bill=False)
    x = me.send("post", "r/travel-requests/", {"employee": me.e.pk, "purpose": "Audit", "destination": "Chennai", "start": str(today), "end": str(today + 2 * DAY), "estimated_cost": 5000, "advance_requested": 3000})
    ok("travel-requests", x["id"], me.boss)
    pay.send("post", f"r/travel-requests/{x['id']}/do/advance/", {"amount": 3000, "paid_on": str(today)})
    c = me.send("post", "r/claims/", {"employee": me.e.pk, "type": t.pk, "travel": x["id"], "expense_date": str(today), "amount": 2200})
    ok("claims", c["id"], me.boss)
    pay.send("post", f"r/travel-requests/{x['id']}/do/settle/")
    a = PayAdjustment.objects.get(employee=me.e)
    assert a.component.code == "TRAVEL_REC" and a.amount == 800


def test_tax_regimes_proofs_and_certificate(web, w, me, pay, ok):
    from payroll.models import TaxDeclaration, TaxProof
    from people.models import Employee

    d = me.send("post", "r/tax-declarations/", {"employee": me.e.pk, "year": "2026-27", "regime": "old", "section_80c": 150000, "rent_paid": 120000})
    ok("tax-declarations", d["id"])
    f = me.post("/api/files/", {"file": png("ppf.png")}).json()
    p = me.send("post", "r/tax-proofs/", {"declaration": d["id"], "section": "section_80c", "amount": 150000, "file": f["id"]})
    pay.send("post", f"r/tax-proofs/{p['id']}/do/accept/", {"amount": 160000}, want=400)
    pay.send("post", f"r/tax-proofs/{p['id']}/do/accept/", {"amount": 120000, "remarks": "One bill missing"})
    assert TaxProof.objects.get(pk=p["id"]).accepted_amount == 120000 and TaxDeclaration.objects.get(pk=d["id"]).regime == "old"
    high = w.employee(amounts={"BASIC": "400000"})
    w.attend(high, *NOV)
    for x in Employee.objects.exclude(pk__in=[me.e.pk, high.pk]):
        w.attend(x, *NOV)
    run = w.pay(me.e, *NOV)
    assert lines(run, high)["TDS"] > 0
    w.lock(run)
    q = pay.read(f"registers/?kind=quarter&company={w.company.pk}&year=2026-27&quarter=3")
    assert high.code in str(q) and "ABCDE1234F" not in str(q)
    cert = pay.get(f"/api/tax-certificate/?employee={high.pk}&year=2026-27")
    assert cert.status_code == 200 and (cert.content[:4] == b"%PDF" or b"tax" in cert.content.lower())


@pytest.mark.parametrize("kind", ["pf", "esi", "pt", "lwf", "tds", "wages", "muster", "overtime", "deductions"])
def test_monthly_registers_open_and_export(w, pay, kind):
    e = w.employee(amounts={"BASIC": "18000"})
    w.lock(w.pay(e, *NOV))
    r = pay.read(f"registers/?kind={kind}&company={w.company.pk}&month=2026-11")
    assert r["columns"] and (r["count"] or kind in ("pt", "lwf", "tds", "overtime", "deductions")), r
    x = pay.get(f"/api/registers/?kind={kind}&company={w.company.pk}&month=2026-11&format_=xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    if kind == "pf":
        t = pay.get(f"/api/registers/?kind=pf&company={w.company.pk}&month=2026-11&format_=txt").content.decode()
        assert t.count("#~#") >= 10


def test_bonus_and_gratuity_follow_the_rules(w, pay):
    from payroll import process

    e = w.employee(amounts={"BASIC": "15000"})
    w.lock(w.pay(e, *OCT))
    w.lock(w.pay(e, *NOV))
    rows = process.bonus_register(w.company, "2026-27")
    assert any(e.code in map(str, r) for r in rows)
    r = pay.read(f"registers/?kind=bonus&company={w.company.pk}&year=2026-27")
    assert r["count"] == 1


def test_compliance_calendar_from_liability_to_proof(w, pay, head, today):
    from payroll.models import ComplianceItem

    e = w.employee(amounts={"BASIC": "20000"})
    w.lock(w.pay(e, *NOV))
    made = ComplianceItem.objects.filter(company=w.company, law="pf")
    assert made.exists() and made.first().liability > 0  # the run fills the amount due
    x = pay.send("post", "r/compliance-items/", {"name": "Factory licence", "law": "labour", "company": w.company.pk, "due": str(today + 5 * DAY), "owner": w.preparer.pk})
    f = pay.post("/api/files/", {"file": png("challan.png")}).json()
    pay.send("post", f"r/compliance-items/{x['id']}/do/file/", {"filed_on": str(today), "challan": "CH1", "paid_on": str(today), "paid_amount": 100, "evidence": f["id"]})
    i = ComplianceItem.objects.get(pk=x["id"])
    assert i.status == "filed" and i.evidence_id and i.challan_number == "CH1"
    assert pay.read("dashboards/compliance/")["cards"]


def test_a_used_statutory_rule_is_closed_and_never_edited(w, pay, head):
    from payroll.models import StatutoryRule

    e = w.employee(amounts={"BASIC": "18000"})
    w.lock(w.pay(e, *NOV))
    rule = StatutoryRule.objects.filter(key__startswith="pf", start__lte=NOV[0]).order_by("-start").first()
    v = rule.value | {"employee": 13} if isinstance(rule.value, dict) else rule.value
    r = pay.patch(f"/api/r/statutory-rules/{rule.pk}/", {"value": v if v != rule.value else {"x": 1}}, content_type="application/json")
    assert r.status_code == 409, r.content
    n = pay.send("post", "r/statutory-rules/", {"key": rule.key, "jurisdiction": rule.jurisdiction, "start": "2027-04-01", "value": rule.value, "source": "Gazette"})
    assert n["id"] and pay.read(f"r/statutory-rules/{rule.pk}/")["source"]


def test_benefits_from_scheme_to_salary_and_claim(web, w, hr, me, today):
    from org.models import Grade

    g = Grade.objects.create(code="G9", name="Grade 9")
    s = hr.send("post", "r/benefit-schemes/", {"name": "Group medical", "kind": "medical_insurance", "provider": "An insurer", "policy_number": "P1", "start": "2026-04-01", "renews_on": str(today + 20 * DAY), "cover_amount": 300000, "employer_cost": 400, "employee_cost": 150, "covers_dependants": True, "eligibility": [{"field": "grade.code", "op": "eq", "value": "G1"}]})
    child = hr.send("post", "r/family/", {"employee": me.e.pk, "name": "Child", "relation": "child", "dependent": True})
    en = hr.send("post", "r/benefit-enrolments/", {"employee": me.e.pk, "scheme": s["id"], "start": "2026-04-01", "member_number": "M1", "dependants": [child["id"]]})
    hr.send("post", "r/benefit-enrolments/", {"employee": w.employee(grade=g).pk, "scheme": s["id"], "start": "2026-04-01"}, want=400)
    assert any(v == 150 for v in lines(w.pay(me.e, *NOV), me.e).values())
    c = me.send("post", "r/medical-claims/", {"enrolment": en["id"], "employee": me.e.pk, "patient": "Child", "treated_on": "2026-11-01", "amount": 9000})
    hr.send("patch", f"r/medical-claims/{c['id']}/", {"status": "settled", "settled_amount": 8000})
    assert me.read(f"r/medical-claims/{c['id']}/")["status"] == "settled"
    bus = hr.send("post", "r/benefit-schemes/", {"name": "Bus route 1", "kind": "transport", "capacity": 1, "start": "2026-04-01"})
    hr.send("post", "r/benefit-enrolments/", {"employee": me.e.pk, "scheme": bus["id"], "start": "2026-04-01", "detail": "Stop 4"})
    hr.send("post", "r/benefit-enrolments/", {"employee": me.boss.employee_id, "scheme": bus["id"], "start": "2026-04-01"}, want=400)  # one seat only
    from core.automation import scan
    from core.models import Notification

    scan(today)
    assert Notification.objects.filter(title__icontains="renewal").exists()


def test_the_settlement_takes_every_open_item(web, w, pay, today):
    """Worked out by hand: basic 26,000 for a whole month of notice, so there is no shortfall."""
    from core.models import Checklist, ChecklistItem
    from payroll.models import Claim, ClaimType, PayAdjustment, SalaryComponent, Settlement, TravelRequest
    from payroll.process import calculate_settlement
    from people.models import Asset, AssetAllocation
    from separation.models import ExitCase
    from workforce.models import LeaveLedger, LeavePolicy

    e = w.employee(joined=D(2026, 1, 1), amounts={"BASIC": "26000"}, pf_member=False)
    w.lock(w.pay(e, *OCT))
    w.attend(e, *NOV)
    LeavePolicy.objects.filter(leave_type=w.leave).update(encash_max=5)
    LeaveLedger.objects.create(employee=e, leave_type=w.leave, date=D(2026, 11, 1), days=3, kind="opening")
    PayAdjustment.objects.create(employee=e, component=SalaryComponent.objects.get(code="INCENTIVE"), amount=1500, pay_on=D(2026, 11, 10), reason="Target met", status="approved")
    t = ClaimType.objects.create(name="Taxi", needs_bill=False)
    Claim.objects.create(employee=e, type=t, expense_date=D(2026, 11, 3), amount=700, pay_with="separate", status="approved")
    TravelRequest.objects.create(employee=e, purpose="Audit", destination="Chennai", start=D(2026, 11, 3), end=D(2026, 11, 4), estimated_cost=2000, advance_paid=1000, status="approved")
    AssetAllocation.objects.create(asset=Asset.objects.create(tag="L1", name="Laptop"), employee=e, issued_on=D(2026, 1, 1), returned_on=D(2026, 11, 30), condition="Broken screen", recovery_amount=2500, remarks="Agreed in writing")
    c = Checklist.objects.create(title="Exit", employee=e, kind="exit_clearance")
    ChecklistItem.objects.create(checklist=c, title="Return tools", department="stores", recovery_amount=300, status="done")
    x = ExitCase.objects.create(employee=e, kind="resignation", status="approved", notice_given_on=D(2026, 11, 1), notice_days=30, last_day=D(2026, 11, 30))
    s = calculate_settlement(Settlement.objects.create(exit=x, employee=e, due=D(2026, 12, 2)), w.preparer)
    got = {}
    for i in s.lines:
        got[i["code"]] = got.get(i["code"], N(0)) + N(i["amount"])
    # 3 days of leave: 26,000 / 26 x 3 = 3,000. No gratuity before five years.
    assert (got["BASIC"], got["INCENTIVE"], got["LEAVE_ENC"], got["REIMB"]) == (26000, 1500, 3000, 700)
    assert (got["TRAVEL_REC"], got["ASSET_REC"], got["CLEAR_REC"]) == (-1000, -2500, -300)
    assert "GRATUITY" not in got and "NOTICE_REC" not in got and all(i["explanation"] for i in s.lines)
    assert s.net == s.payable - s.recoverable
