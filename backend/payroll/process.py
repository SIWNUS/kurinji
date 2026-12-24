"""What happens around the calculation: verify, approve, lock, pay, publish, post to accounts, settle."""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from core import audit
from core.automation import emit
from core.dates import DAY, add_months, period_for
from core.db import atomic
from core.errors import Problem
from core.fields import mask
from people.models import AssetAllocation, BankAccount

from . import engine
from .models import Claim, ComplianceItem, Journal, Loan, LoanEntry, PayAdjustment, PayrollRun, Payslip, PayslipLine, SalaryPayment, TravelRequest
from .rules import Rules
from .statutory import ZERO, bonus, gratuity, paise

LOCKED = ("locked", "paid")


def lock_row(run):
    return PayrollRun.objects.select_for_update().get(pk=run.pk)


def verify(run, user):
    run = lock_row(run)
    if run.status != "simulated":
        raise Problem("Calculate the run first.", code=409)
    blockers = run.exceptions.filter(severity="blocker", accepted_by__isnull=True).count()
    if blockers:
        raise Problem(("One blocking exception is" if blockers == 1 else f"{blockers} blocking exceptions are") + " open. Fix and recalculate, or accept with a reason.")
    run.status, run.verified_by = "verified", user
    run.save()


def send_back(run, user, reason):
    run = lock_row(run)
    if run.status not in ("verified", "approved"):
        raise Problem("Only a verified or approved run can be sent back.", code=409)
    run.status, run.verified_by, run.approved_by = "simulated", None, None
    run.save()
    audit.record(run, "sent back", {"reason": [None, reason]})


def approve(run, user):
    run = lock_row(run)
    if run.status != "verified":
        raise Problem("The run must be verified before it is approved.", code=409)
    if user.pk == run.prepared_by_id:
        raise Problem("You prepared this run, so someone else must approve it.", code=403)
    run.status, run.approved_by = "approved", user
    run.save()
    emit("payroll.approved", run)


def lock(run, user=None):
    """Makes the run final and posts its effects: loans recovered, claims and adjustments paid, attendance frozen."""
    from workforce.models import AttendanceDay, AttendancePeriod, LeaveEncashment, LeaveLedger, OvertimeRequest

    with atomic():
        run = lock_row(run)
        if run.status in LOCKED:
            return run
        if run.status != "approved":
            raise Problem("Only an approved run can be locked.", code=409)
        used = defaultdict(list)
        ids = []
        for slip in run.payslips.only("id", "employee_id", "data", "net", "held"):
            ids.append(slip.employee_id)
            for k, v in slip.data.get("used", {}).items():
                used[k] += v
        # A payslip lists what it paid. If any of it was paid elsewhere since the calculation, the run is out of date.
        if PayAdjustment.objects.filter(pk__in=used["adjustments"], paid_in__isnull=False).exists() or Claim.objects.filter(pk__in=used["claims"], paid_on__isnull=False).exists():
            raise Problem("Something in this run was paid elsewhere after it was calculated. Send it back and recalculate.", code=409)
        today = timezone.localdate()
        PayAdjustment.objects.filter(pk__in=used["adjustments"]).update(paid_in=run)
        Claim.objects.filter(pk__in=used["claims"]).update(paid_on=run.pay_date, paid_in=run)
        OvertimeRequest.objects.filter(pk__in=used["overtime"]).update(paid_in=run)
        for x in LeaveEncashment.objects.filter(pk__in=used["encash"]):
            LeaveEncashment.objects.filter(pk=x.pk).update(paid_in=run)
            LeaveLedger.objects.get_or_create(reference=f"encash:{x.pk}", defaults=dict(employee_id=x.employee_id, leave_type_id=x.leave_type_id, date=min(run.end, today), kind="encashed", days=-x.days, created_by=user))
        LoanEntry.objects.bulk_create([LoanEntry(loan_id=pk, date=run.end, kind="recovery", amount=-Decimal(a), run=run, note=f"Salary {run.end:%b %Y}") for pk, a in used["loans"]])
        close_paid_loans([pk for pk, _ in used["loans"]], run.end)
        AttendanceDay.objects.filter(employee__in=ids, date__range=(run.start, run.end)).update(frozen=True)
        if run.kind == "regular":
            AttendancePeriod.objects.update_or_create(pay_cycle=run.pay_cycle, company=run.company, start=run.start, defaults=dict(end=run.end, frozen=True, frozen_at=timezone.now()))
            SalaryPayment.objects.bulk_create([SalaryPayment(payslip=s, employee_id=s.employee_id, amount=s.net, status="held" if s.held else "pending", hold_reason="Payment on hold" if s.held else "") for s in run.payslips.filter(net__gt=0)], batch_size=1000)
        run.status, run.locked_at = "locked", timezone.now()
        run.save()
        make_journal(run)
        compliance_liability(run)
    emit("payroll.locked", run)
    return run


def close_paid_loans(ids, day):
    for loan in Loan.objects.filter(pk__in=ids, closed_on__isnull=True):
        if outstanding(loan) <= 0:
            loan.closed_on = day
            loan.save()


def make_journal(run):
    """Salary journal by ledger and cost centre. Debits always equal credits."""
    rows = defaultdict(lambda: [ZERO, ZERO])
    names = {}
    comps = {c.code: c for c in engine.SalaryComponent.objects.all()}
    for code, name, kind, cc, amount in PayslipLine.objects.filter(payslip__run=run).values_list("code", "name", "kind", "payslip__cost_centre__code").annotate(a=Sum("amount")).order_by():
        c = comps.get(code)
        account = (c.ledger_code if c else "") or code
        names[account] = c.name if c else name
        if kind == "earning":
            rows[(account, cc or "")][0] += amount
        elif kind == "deduction":
            rows[(account, "")][1] += amount
        else:
            rows[(account, cc or "")][0] += amount
            rows[(f"{account}-PAYABLE", "")][1] += amount
            names[f"{account}-PAYABLE"] = f"{names[account]} payable"
    net = run.payslips.aggregate(n=Sum("net"))["n"] or ZERO
    names["SALARY-PAYABLE"] = "Net salary payable"
    rows[("SALARY-PAYABLE", "")][1 if net >= 0 else 0] += abs(net)
    lines = [{"account": a, "name": names.get(a, a), "cost_centre": cc, "debit": str(d), "credit": str(c)} for (a, cc), (d, c) in sorted(rows.items()) if d or c]
    debit, credit = sum((Decimal(x["debit"]) for x in lines), ZERO), sum((Decimal(x["credit"]) for x in lines), ZERO)
    if debit != credit:
        raise Problem(f"The journal does not balance: debits {debit}, credits {credit}.")
    return Journal.objects.create(run=run, company=run.company, date=run.end, lines=lines, total=debit)


def compliance_liability(run):
    """Adds this run's PF, ESI, tax and other amounts to the compliance calendar for the month."""
    groups = {"pf": ("Provident fund return and payment", ["PF", "PF_ER", "EPS_ER", "EDLI_ER", "PF_ADMIN"], 15), "esi": ("ESI contribution", ["ESI", "ESI_ER"], 15),
              "tds": ("Tax deducted from salaries", ["TDS"], 7), "pt": ("Professional tax", ["PT"], 20), "lwf": ("Labour welfare fund", ["LWF", "LWF_ER"], 15)}
    sums = dict(PayslipLine.objects.filter(payslip__run=run).values_list("code").annotate(a=Sum("amount")))
    due_rule = Rules(run.company).find("due.days", run.end) or {}
    month = add_months(run.end.replace(day=1), 1)
    for law, (name, codes, day) in groups.items():
        amount = sum((sums.get(c) or ZERO for c in codes), ZERO)
        if amount:
            item, _ = ComplianceItem.objects.get_or_create(law=law, company=run.company, period=f"{run.end:%b %Y}", defaults=dict(name=name, due=month.replace(day=int(due_rule.get(law, day)))))
            item.liability += amount
            item.save()


def publish(run, user=None):
    from core.models import User
    from core.notify import notify

    if run.status not in LOCKED:
        raise Problem("Payslips can be published after the run is locked.", code=409)
    if not run.published_at:
        run.published_at = timezone.now()
        run.save()
        notify(User.objects.filter(employee__payslips__run=run, is_active=True), f"Your payslip for {run.end:%B %Y} is ready", "", "/my-pay", "pay")


# ---------------------------------------------------------------- payments

BANK_FORMATS = {
    "generic": ("Generic NEFT", ["Payment type", "Beneficiary", "Account number", "IFSC", "Amount", "Reference", "Remarks"], lambda p, b, r: ["NEFT", b.account_holder, b.account_number, b.ifsc, p.amount, f"SAL{p.pk}", f"Salary {r.end:%b %Y}"]),
    "simple": ("Account, IFSC, amount", ["Account number", "IFSC", "Name", "Amount"], lambda p, b, r: [b.account_number, b.ifsc, b.account_holder, p.amount]),
    "nach": ("Bulk credit with serial number", ["Sr", "Employee code", "Beneficiary", "IFSC", "Account number", "Amount", "Narration"], lambda p, b, r: [p.pk, p.employee.code, b.account_holder, b.ifsc, b.account_number, p.amount, f"SAL {r.end:%m%Y}"]),
}


def account_for(employee, day):
    return BankAccount.objects.filter(employee=employee, effective_from__lte=day).order_by("-verified", "-effective_from", "-id").first()


def bank_file(run, layout, user):
    """The only place a full account number leaves the system. Every download is written to the audit log."""
    if run.status not in LOCKED:
        raise Problem("Lock the run before you create the bank file.", code=409)
    title, headers, make = BANK_FORMATS.get(layout) or BANK_FORMATS["generic"]
    accounts = {}
    pays = list(SalaryPayment.objects.filter(payslip__run=run, status__in=["pending", "sent", "failed"], amount__gt=0).select_related("employee"))
    for b in BankAccount.objects.filter(employee__in=[p.employee_id for p in pays], effective_from__lte=max(run.pay_date, timezone.localdate())).order_by("verified", "effective_from", "id"):
        accounts[b.employee_id] = b
    rows, missing = [], []
    for p in pays:
        b = accounts.get(p.employee_id)
        if b:
            rows.append(make(p, b, run))
        else:
            missing.append(p.employee.code)
    SalaryPayment.objects.filter(pk__in=[p.pk for p in pays if p.employee_id in accounts], status__in=["pending", "failed"]).update(status="sent")
    audit.note("export", f"Bank file for {run}", {"payments": [None, len(rows)], "total": [None, str(sum((p.amount for p in pays if p.employee_id in accounts), ZERO))], "no account": [None, missing[:50]]}, model="payroll.PayrollRun", object_id=run.pk)
    return title, headers, rows, missing


def reconcile(run, rows, user):
    """`rows` are dicts with reference (SAL123) or employee code, status, bank reference and reason."""
    ok = failed = 0
    unknown = []
    for r in rows:
        key = str(r.get("reference", "")).upper().removeprefix("SAL").strip()
        qs = SalaryPayment.objects.filter(payslip__run=run)
        p = (qs.filter(pk=int(key)).first() if key.isdigit() else None) or qs.filter(employee__code=str(r.get("employee_code", "")).strip()).first()
        if not p or p.status == "held":
            unknown.append(r.get("reference") or r.get("employee_code"))
            continue
        good = str(r.get("status", "")).strip().lower() in ("paid", "success", "successful", "processed", "ok")
        p.status, p.reference = ("paid", str(r.get("bank_reference", ""))[:80]) if good else ("failed", p.reference)
        p.paid_on = timezone.localdate() if good else None
        p.failure = "" if good else str(r.get("reason") or "The bank rejected the payment")[:250]
        p.save()
        ok, failed = ok + good, failed + (not good)
    finish_payment(run)
    return {"paid": ok, "failed": failed, "unknown": unknown}


def finish_payment(run):
    left = SalaryPayment.objects.filter(payslip__run=run).exclude(status__in=["paid", "held"]).exists()
    if not left and run.status == "locked" and SalaryPayment.objects.filter(payslip__run=run, status="paid").exists():
        PayrollRun.objects.filter(pk=run.pk).update(status="paid")
        run.refresh_from_db()
        emit("salary.paid", run)


# ---------------------------------------------------------------- loans


def outstanding(loan):
    return loan.entries.aggregate(t=Sum("amount"))["t"] or ZERO


def schedule(amount, months, rate, start):
    """Equal instalments on a reducing balance. The last instalment absorbs rounding."""
    amount, monthly = Decimal(amount), Decimal(rate) / 1200
    emi = paise(amount * monthly * (1 + monthly) ** months / ((1 + monthly) ** months - 1)) if monthly else paise(amount / months)
    rows, left = [], amount
    for i in range(months):
        interest = paise(left * monthly)
        pay = paise(left + interest) if i == months - 1 else min(emi, left + interest)
        left = left + interest - pay
        rows.append({"due": add_months(start, i).isoformat(), "amount": str(pay), "interest": str(interest), "balance": str(left)})
    return emi, rows


def loan_limits(loan):
    from core.dates import months_between

    e, t = loan.employee, loan.type
    if months_between(e.joined_on, timezone.localdate()) < t.min_service_months:
        raise Problem(f"{t.name} is available after {t.min_service_months} months of service.", "type")
    if loan.instalments < 1 or loan.instalments > t.max_instalments:
        raise Problem(f"Choose between 1 and {t.max_instalments} instalments.", "instalments")
    if loan.amount <= 0:
        raise Problem("Enter an amount above zero.", "amount")
    s = e.salaries.order_by("-start").first()
    if s:
        month = sum((Decimal(v) for v in s.amounts.values()), ZERO) * (26 if s.daily_rate else 1)
        if loan.amount > month * t.max_months_pay:
            raise Problem(f"The limit is {t.max_months_pay.normalize():f} months of pay, which is ₹{month * t.max_months_pay:,.0f}.", "amount")
    running = [x for x in Loan.objects.filter(employee=e, type=t, status__in=["pending", "approved"], closed_on__isnull=True).exclude(pk=loan.pk)]
    if running:
        raise Problem(f"You already have a {t.name.lower()} in progress.", "type")


def disburse(loan, day, reference, user):
    with atomic():
        LoanEntry.objects.create(loan=loan, date=day, kind="disbursed", amount=loan.amount, note=reference, created_by=user)
        interest = sum((Decimal(r["interest"]) for r in loan.schedule), ZERO)
        if interest:
            LoanEntry.objects.create(loan=loan, date=day, kind="interest", amount=interest, note="Interest for the full term", created_by=user)
        loan.disbursed_on, loan.disbursement_reference = day, reference
        loan.save()


# ---------------------------------------------------------------- final settlement


def pending_periods(employee, last_day):
    """Pay periods that no locked payslip covers, up to the last working day."""
    from people.services import job_on

    last = Payslip.objects.filter(employee=employee, run__status__in=LOCKED).order_by("-end").values_list("end", flat=True).first()
    start = max(last + DAY, employee.joined_on) if last else employee.joined_on
    out = []
    while start <= last_day and len(out) < 24:
        cycle = (job_on(employee, start) or employee).pay_cycle
        if not cycle:
            raise Problem(f"{employee} has no pay cycle. Set one on the job record first.")
        a, b = period_for(cycle, start)
        # The engine works out the rest of the period from the leaving date, so it needs the whole period.
        out.append((cycle, a, b))
        start = b + DAY
    return out


def settlement_slips(employee, last_day):
    from people.models import Employee

    slips = []
    emp = Employee.objects.select_related("category", "site__state", "company").get(pk=employee.pk)
    emp.left_on = last_day
    periods = pending_periods(emp, last_day)
    for i, (cycle, a, b) in enumerate(periods):
        final = i == len(periods) - 1
        s = engine.Slip(emp, engine.Inputs([emp], a, b, cycle, final=final))
        if i and not final:
            for k in ("adjustments", "claims", "encash"):  # taken once, in the first period
                getattr(s.inp, k).clear()
        if len(periods) > 1 and final:
            seen = {x for p in slips for x in p.used["adjustments"]}
            s.inp.adjustments[emp.pk] = [x for x in s.inp.adjustments[emp.pk] if x.pk not in seen]
            for k in ("claims", "encash", "overtime"):
                done = {x for p in slips for x in p.used[k]}
                getattr(s.inp, k)[emp.pk] = [x for x in getattr(s.inp, k)[emp.pk] if x.pk not in done]
            for p in slips:
                s.inp.ytd[emp.pk]["taxable"] += p.taxable
                s.inp.ytd[emp.pk]["tds"] += p.tds
        if s.run():
            s.period = (cycle, a, b)
            slips.append(s)
    return slips


def calculate_settlement(settlement, user=None):
    from workforce.engine import calculate as attendance
    from workforce.leave import balance, policy_for
    from workforce.models import LeaveType

    if settlement.status != "draft":
        raise Problem("This settlement has been verified. Send it back before recalculating.", code=409)
    case, e = settlement.exit, settlement.employee
    if not case.last_day:
        raise Problem("Confirm the last working day first.", "last_day")
    last = case.last_day
    rules = Rules(e.company)
    lines = []

    def add(code, name, amount, why, ref=None):
        amount = paise(amount)
        if amount:
            lines.append({"code": code, "name": name, "amount": str(amount), "explanation": why, "ref": ref})

    periods = pending_periods(e, last)
    if periods:
        attendance([e.pk], max(periods[0][1], e.joined_on), min(last, timezone.localdate()))
    slips = settlement_slips(e, last)
    for s in slips:
        for x in s.lines:
            if x["kind"] != "employer":
                sign = 1 if x["kind"] == "earning" else -1
                add(x["code"], f"{x['name']} ({s.inp.end:%b %Y})", sign * x["amount"], x["explanation"])
    salary = e.salaries.filter(start__lte=last).order_by("-start").first()
    if not salary:
        raise Problem("No salary is recorded for this person, so the settlement cannot be calculated.")
    comps = {c.code: c for c in engine.SalaryComponent.objects.all()}
    times = 26 if salary.daily_rate else 1
    earn = {k: Decimal(v) * times for k, v in salary.amounts.items() if comps.get(k) and comps[k].kind == "earning"}
    gross = sum(earn.values(), ZERO)
    base = sum((v for k, v in earn.items() if comps[k].gratuity_wage), ZERO) or gross
    wage_rule = rules.find("wages.exclusion_limit", last) or {}
    if "gratuity" in wage_rule.get("applies_to", []):
        excluded = sum((v for k, v in earn.items() if comps[k].code_exclusion), ZERO)
        base += max(excluded - gross * Decimal(str(wage_rule["percent"])) / 100, ZERO)

    # leave encashment
    for t in LeaveType.objects.filter(active=True, paid=True, kind="regular"):
        p = policy_for(e, t)
        if p and p.encash_max:
            n = min(max(balance(e, t), ZERO), p.encash_max)
            add("LEAVE_ENC", f"{t.name} encashment", n * base / 26, f"{n.normalize():f} days × {base:.2f} ÷ 26", {"leave_type": t.pk, "days": str(n)})

    # notice
    served = max((last - case.notice_given_on).days + 1, 0)
    short = case.notice_days - served
    if short > 0:
        amount = gross / 30 * short
        if case.kind in ("resignation", "abandonment"):
            if not case.waive_shortfall:
                add("NOTICE_REC", "Notice not served", -amount, f"{short} days short of {case.notice_days} × {gross:.2f} ÷ 30")
        elif case.kind in ("termination", "redundancy"):
            add("NOTICE_PAY", "Pay in place of notice", amount, f"{short} days × {gross:.2f} ÷ 30")

    amount, why = gratuity(base, e.group_joined_on or e.joined_on, last, rules.get("gratuity", last), fixed_term=e.category.employment_type == "fixed_term", waive_minimum=case.kind == "death")
    if e.category.employment_type != "apprentice":
        add("GRATUITY", "Gratuity", amount, why)
    else:
        why = "Apprentices are not covered."
    note = [] if amount else [{"name": "Gratuity", "text": why}]

    # claims that go with travel, and claims set to be paid separately
    for c in Claim.objects.filter(employee=e, status="approved", paid_on__isnull=True).filter(Q(pay_with="separate") | Q(travel__isnull=False)).select_related("type"):
        add("REIMB", f"{c.type.name} claim", c.approved_amount or c.amount, f"Claim of {c.expense_date:%d %b %Y}", {"claim": c.pk})
    for t in TravelRequest.objects.filter(employee=e, advance_paid__gt=0, settled=False):
        add("TRAVEL_REC", "Travel advance", -t.advance_paid, f"Trip to {t.destination}", {"travel": t.pk})
    for loan in Loan.objects.filter(employee=e, disbursed_on__isnull=False, closed_on__isnull=True).select_related("type"):
        add("LOAN", f"{loan.type.name} balance", -outstanding(loan), "The whole outstanding amount", {"loan": loan.pk})
    for a in AssetAllocation.objects.filter(employee=e, recovery_amount__gt=0).select_related("asset"):
        add("ASSET_REC", f"{a.asset.name} ({a.condition})", -a.recovery_amount, a.remarks or "Agreed recovery")
    from core.models import ChecklistItem

    for i in ChecklistItem.objects.filter(checklist__employee=e, checklist__kind="exit_clearance", recovery_amount__gt=0):
        add("CLEAR_REC", f"{i.get_department_display()} dues", -i.recovery_amount, i.remarks or i.title)

    settlement.lines = lines + [{"code": "NOTE", "name": n["name"], "amount": "0", "explanation": n["text"], "ref": None} for n in note]
    amounts = [Decimal(x["amount"]) for x in lines]
    settlement.payable = sum((a for a in amounts if a > 0), ZERO)
    settlement.recoverable = -sum((a for a in amounts if a < 0), ZERO)
    settlement.net = settlement.payable - settlement.recoverable
    settlement.prepared_by = user or settlement.prepared_by
    settlement.save()
    return settlement


def approve_settlement(settlement, user):
    """Finance approval. Salary for the last days is stored as a locked payslip, so statutory returns include it."""
    from workforce.models import AttendanceDay, LeaveLedger, LeaveType, OvertimeRequest

    if user.pk == settlement.prepared_by_id:
        raise Problem("You prepared this settlement, so someone else must approve it.", code=403)
    e, last = settlement.employee, settlement.exit.last_day
    before = settlement.net
    settlement.status = "draft"
    calculate_settlement(settlement)
    if settlement.net != before:
        settlement.save()
        raise Problem(f"Something changed since HR verified this: the net is now {settlement.net}, not {before}. It has been set back to draft for HR to verify again.", code=409)
    for s in settlement_slips(e, last):
        cycle, a, b = s.period
        run = PayrollRun.objects.create(pay_cycle=cycle, company_id=s.job.company_id if hasattr(s, "job") else e.company_id, start=a, end=b, pay_date=timezone.localdate(), kind="settlement", status="simulated",
                                        prepared_by=settlement.prepared_by, verified_by=settlement.verified_by, approved_by=user, calculated_at=timezone.now())
        p = s.payslip(run)
        p.save()
        PayslipLine.objects.bulk_create([PayslipLine(payslip=p, **{k: v for k, v in x.items() if k != "component"}) for x in s.lines])
        run.totals, run.status = engine.totals(run), "approved"
        run.save()
        lock(run, user)
        settlement.runs.add(run)
    AttendanceDay.objects.filter(employee=e, date__lte=last).update(frozen=True)
    OvertimeRequest.objects.filter(employee=e, status="pending").update(status="cancelled")
    for x in settlement.lines:
        ref = x.get("ref") or {}
        if "loan" in ref:
            LoanEntry.objects.create(loan_id=ref["loan"], date=last, kind="settlement", amount=Decimal(x["amount"]), note="Recovered in the final settlement", created_by=user)
            close_paid_loans([ref["loan"]], last)
        elif "claim" in ref:
            Claim.objects.filter(pk=ref["claim"]).update(paid_on=timezone.localdate(), payment_reference=f"Settlement {settlement.pk}")
        elif "travel" in ref:
            TravelRequest.objects.filter(pk=ref["travel"]).update(settled=True)
        elif "leave_type" in ref:
            LeaveLedger.objects.create(employee=e, leave_type=LeaveType.objects.get(pk=ref["leave_type"]), date=last, kind="encashed", days=-Decimal(ref["days"]), reference=f"settlement:{settlement.pk}", created_by=user)
    settlement.status, settlement.approved_by = "approved", user
    settlement.save()


# ---------------------------------------------------------------- statutory output


def month_slips(company, month):
    last = add_months(month.replace(day=1), 1) - DAY
    return Payslip.objects.filter(company=company, end__range=(month.replace(day=1), last), run__status__in=LOCKED).select_related("employee", "site", "department").prefetch_related("lines").order_by("employee__code")


def by_code(slip):
    out = defaultdict(lambda: ZERO)
    for x in slip.lines.all():
        out[x.code] += x.amount
    return out


def register(kind, company, month):
    """Rows for a statutory return or register. Returns (title, headers, rows, plain text or None)."""
    slips = list(month_slips(company, month))
    label = f"{month:%b %Y}"
    if kind == "pf":
        heads = ["UAN", "Member name", "Gross wages", "EPF wages", "EPS wages", "EDLI wages", "EPF share", "EPS share", "EPF employer difference", "Unpaid days", "Refund of advances"]
        rows = []
        for s in slips:
            c = by_code(s)
            if c["PF"]:
                rows.append([s.employee.uan or "", s.employee.name.upper(), round(s.gross), round(s.pf_wage), round(s.eps_wage), round(Decimal(str(s.data.get('edli_wage') or 0))), c["PF"], c["EPS_ER"], c["PF_ER"], round(s.lop_days), 0])
        text = "\n".join("#~#".join(str(int(v)) if isinstance(v, Decimal) else str(v) for v in r) for r in rows)
        return f"PF return {label}", heads, rows, text
    if kind == "esi":
        rows = [[s.employee.esi_number, s.employee.name, s.payable_days, s.esi_wage, by_code(s)["ESI"], by_code(s)["ESI_ER"], "" if not s.employee.left_on else s.employee.left_on] for s in slips if s.esi_wage]
        return f"ESI contribution {label}", ["ESI number", "Name", "Days paid", "Wages", "Employee", "Employer", "Last working day"], rows, None
    if kind == "pt":
        rows = [[s.employee.code, s.employee.name, str(s.site), s.gross, by_code(s)["PT"]] for s in slips if by_code(s)["PT"]]
        return f"Professional tax {label}", ["Code", "Name", "Site", "Gross", "Tax"], rows, None
    if kind == "lwf":
        rows = [[s.employee.code, s.employee.name, str(s.site), by_code(s)["LWF"], by_code(s)["LWF_ER"]] for s in slips if by_code(s)["LWF_ER"]]
        return f"Labour welfare fund {label}", ["Code", "Name", "Site", "Employee", "Employer"], rows, None
    if kind == "tds":
        rows = [[s.employee.code, s.employee.name, mask(s.employee.pan), s.taxable, s.tds] for s in slips if s.tds]
        return f"Tax deducted {label}", ["Code", "Name", "PAN", "Taxable pay", "Tax deducted"], rows, None
    if kind == "wages":
        codes = list(dict.fromkeys(x.code for s in slips for x in s.lines.all() if x.kind != "employer"))
        rows = [[s.employee.code, s.employee.name, str(s.department or ""), s.period_days, s.payable_days, s.lop_days, s.overtime_hours, *[by_code(s)[c] for c in codes], s.gross, s.deductions, s.net] for s in slips]
        return f"Register of wages {label}", ["Code", "Name", "Department", "Days in period", "Days paid", "Unpaid days", "Overtime hours", *codes, "Gross", "Deductions", "Net"], rows, None
    if kind == "muster":
        return muster(company, month)
    if kind == "overtime":
        rows = [[s.employee.code, s.employee.name, s.overtime_hours, by_code(s)["OT"]] for s in slips if s.overtime_hours]
        return f"Register of overtime {label}", ["Code", "Name", "Hours", "Amount"], rows, None
    if kind == "deductions":
        rows = [[s.employee.code, s.employee.name, x.name, x.amount, x.explanation] for s in slips for x in s.lines.all() if x.kind == "deduction" and x.code not in ("PF", "ESI", "PT", "TDS", "LWF")]
        return f"Register of deductions {label}", ["Code", "Name", "Deduction", "Amount", "Reason"], rows, None
    raise Problem("Choose a register from the list.")


MARKS = {"present": "P", "half_day": "½", "absent": "A", "leave": "L", "half_leave": "½L", "holiday": "H", "week_off": "W", "on_duty": "OD", "wfh": "WH", "not_employed": ""}


def muster(company, month, qs=None):
    from core.dates import days
    from workforce.models import AttendanceDay

    first = month.replace(day=1)
    last = add_months(first, 1) - DAY
    grid, info = defaultdict(dict), {}
    rows = (qs if qs is not None else AttendanceDay.objects.filter(employee__company=company)).filter(date__range=(first, last)).values_list("employee", "employee__code", "employee__first_name", "employee__last_name", "date", "status", "payable")
    paid = defaultdict(lambda: ZERO)
    for pk, code, a, b, day, status, payable in rows:
        info[pk] = (code, f"{a} {b}".strip())
        grid[pk][day] = MARKS[status]
        paid[pk] += payable
    span = list(days(first, last))
    return f"Muster roll {month:%b %Y}", ["Code", "Name", *[str(d.day) for d in span], "Payable"], [[*info[pk], *[grid[pk].get(d, "") for d in span], paid[pk]] for pk in sorted(info, key=lambda k: info[k][0])], None


def bonus_register(company, year, percent=None):
    """Statutory bonus for a tax year, worked out from locked payslips."""
    from core.dates import tax_year_bounds

    a, b = tax_year_bounds(year)
    rule = Rules(company).get("bonus", min(b, timezone.localdate()))
    flags = set(engine.SalaryComponent.objects.filter(bonus_wage=True).values_list("code", flat=True))
    people = defaultdict(lambda: [ZERO, ZERO, ZERO, None])
    for s in Payslip.objects.filter(company=company, end__range=(a, b), run__status__in=LOCKED).select_related("employee").prefetch_related("lines"):
        p = people[s.employee_id]
        p[0] += sum((x.amount for x in s.lines.all() if x.code in flags), ZERO)
        p[1] += s.payable_days
        p[2] += s.payable_days / s.period_days if s.period_days else ZERO
        p[3] = s.employee
    rows = []
    for wages, worked, months, e in people.values():
        if worked < rule["min_days"] or not months:
            continue
        amount, why = bonus(paise(wages / months), months.quantize(Decimal("0.01")), rule, percent)
        if amount:
            rows.append([e.code, e.name, worked, paise(wages), amount, why, e.pk])
    return rows


def tax_certificate(employee, year):
    """Figures for the yearly certificate (Form 130 from tax year 2026-27, Form 16 before that)."""
    from core.dates import tax_year_bounds

    a, b = tax_year_bounds(year)
    slips = list(Payslip.objects.filter(employee=employee, end__range=(a, b), run__status__in=LOCKED).prefetch_related("lines").order_by("end"))
    if not slips:
        raise Problem(f"There is no locked payslip for {year}.")
    form = (Rules(employee.company).find("forms", b) or {}).get("certificate", "Form 16")
    months = [[f"{s.end:%b %Y}", s.gross, s.taxable, by_code(s)["PF"], by_code(s)["PT"], s.tds] for s in slips]
    return {"form": form, "year": year, "months": months, "gross": sum(s.gross for s in slips), "taxable": sum(s.taxable for s in slips), "tds": sum(s.tds for s in slips), "last": slips[-1].data.get("tax", {})}


def quarter_return(company, year, quarter):
    """Data for the quarterly salary TDS statement (Form 138, earlier Form 24Q), for upload to the filing utility."""
    y = int(year[:4])
    a = datetime.date(y + (quarter == 4), {1: 4, 2: 7, 3: 10, 4: 1}[quarter], 1)
    b = add_months(a, 3) - DAY
    rows = [[s.employee.code, s.employee.pan or "PANNOTAVBL", s.employee.name, f"{s.end:%b %Y}", s.run.pay_date, s.taxable, s.tds] for s in
            Payslip.objects.filter(company=company, end__range=(a, b), run__status__in=LOCKED, tds__gt=0).select_related("employee", "run").order_by("end", "employee__code")]
    form = (Rules(company).find("forms", b) or {}).get("quarterly", "Form 24Q")
    return f"{form} data {year} Q{quarter}", ["Code", "PAN", "Name", "Month", "Paid on", "Amount paid", "Tax deducted"], rows
