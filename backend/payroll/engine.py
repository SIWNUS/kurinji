"""The payroll run.

Loads every input in a fixed number of queries, works out each payslip in memory, then replaces the run's
payslips in one transaction. Nothing outside the run changes until it is locked, so it can be repeated freely.
"""
import datetime
import time
from collections import defaultdict
from decimal import Decimal

from django.db.models import Max, Q, Sum
from django.utils import timezone

from core.dates import DAY, days, period_for, tax_year, tax_year_bounds
from core.db import atomic
from core.errors import Problem
from people.models import BankAccount, Employee, JobRecord
from workforce.models import AttendanceDay, AttendancePolicy, LeaveEncashment, OvertimeRequest, Shift

from .models import BenefitEnrolment, Claim, EmployeeSalary, Loan, LoanEntry, MinimumWage, PayAdjustment, PayrollException, PayrollRun, Payslip, PayslipLine, SalaryComponent, StatutoryRule, TaxDeclaration
from .rules import Rules, places
from .statutory import ZERO, code_wages, esi, esi_period, income_tax, months_left, paise, pf, professional_tax, taxable_income

ONE = Decimal("1")
LOCKED = ("locked", "paid")
LOOK_BACK = datetime.timedelta(days=62)


def component_amount(comp, segments, basis, unpaid, daily):
    """Amount of one structured component for the period.

    `segments` is [(salary, {date: payable fraction})]. Pay is reduced once, by unpaid days over the basis, and only
    if the component is set to prorate. With no unpaid days and one salary, the full monthly amount is paid.
    Returns (amount, full amount, explanation).
    """
    last = Decimal(str(segments[-1][0].amounts.get(comp.code, 0)))
    if daily:
        total = sum((Decimal(str(s.amounts.get(comp.code, 0))) * sum(part.values(), ZERO) for s, part in segments), ZERO)
        paid = sum((sum(p.values(), ZERO) for _, p in segments), ZERO)
        return paise(total), last, f"{last:.2f} a day × {paid.normalize():f} days"
    if not comp.prorate:
        return paise(last), last, "Fixed monthly amount, not reduced for unpaid days"
    if len(segments) == 1 and unpaid == 0:
        return paise(last), last, "Full monthly amount"
    paid = sum((sum(p.values(), ZERO) for _, p in segments), ZERO)
    if paid <= 0:
        return ZERO, last, "No payable days"
    fraction = max(basis - unpaid, ZERO) / basis
    if fraction < Decimal("0.5"):
        fraction = min(paid / basis, ONE)
    total, notes = ZERO, []
    for s, part in segments:
        n = sum(part.values(), ZERO)
        if not n:
            continue
        full = Decimal(str(s.amounts.get(comp.code, 0)))
        total += full * fraction * n / paid
        notes.append(f"{full:.2f} for {n.normalize():f} days" if len(segments) > 1 else f"{full:.2f}")
    text = " + ".join(notes)
    if unpaid or basis != paid:
        text += f" × {(fraction * basis).quantize(Decimal('0.01')).normalize():f} payable of {basis.normalize():f} days"
    return paise(total), last, text


class Inputs:
    """Everything a batch needs. One instance serves the whole run."""

    def __init__(self, employees, start, end, cycle, final=False, company=None):
        ids = [e.pk for e in employees]
        self.start, self.end, self.cycle, self.final = start, end, cycle, final
        self.rules = Rules(company or (employees[0].company_id if employees else None))
        self.components = {c.code: c for c in SalaryComponent.objects.all()}
        self.jobs, self.salaries, self.days = defaultdict(list), defaultdict(list), defaultdict(dict)
        for j in JobRecord.objects.filter(employee__in=ids, start__lte=end).filter(Q(end__isnull=True) | Q(end__gte=start)).select_related("site__state", "category", "company").order_by("start", "id"):
            if j.end is None or j.end >= j.start:
                self.jobs[j.employee_id].append(j)
        reach = start - LOOK_BACK
        for s in EmployeeSalary.objects.filter(employee__in=ids, start__lte=end).filter(Q(end__isnull=True) | Q(end__gte=reach)).order_by("start", "id"):
            self.salaries[s.employee_id].append(s)
        for row in AttendanceDay.objects.filter(employee__in=ids, date__range=(reach, end)).values_list("employee", "date", "payable", "lop", "status", "overtime_minutes", "shift", "exception"):
            self.days[row[0]][row[1]] = row[2:]
        self.adjustments, self.overtime, self.encash, self.claims, self.loans, self.benefits = (defaultdict(list) for _ in range(6))
        for a in PayAdjustment.objects.filter(employee__in=ids, status="approved", paid_in__isnull=True, pay_on__lte=end if not final else datetime.date(9999, 1, 1)).select_related("component"):
            self.adjustments[a.employee_id].append(a)
        for o in OvertimeRequest.objects.filter(employee__in=ids, status="approved", treat_as="pay", paid_in__isnull=True, date__lte=end):
            self.overtime[o.employee_id].append(o)
        for x in LeaveEncashment.objects.filter(employee__in=ids, status="approved", paid_in__isnull=True).select_related("leave_type"):
            self.encash[x.employee_id].append(x)
        for c in Claim.objects.filter(employee__in=ids, status="approved", pay_with="payroll", paid_on__isnull=True, travel__isnull=True).select_related("type"):
            self.claims[c.employee_id].append(c)
        owed = dict(LoanEntry.objects.filter(loan__employee__in=ids).values_list("loan").annotate(t=Sum("amount")))
        got = dict(LoanEntry.objects.filter(loan__employee__in=ids, kind__in=["recovery", "settlement"]).values_list("loan").annotate(t=Sum("amount")))
        for x in Loan.objects.filter(employee__in=ids, status="approved", disbursed_on__isnull=False, closed_on__isnull=True).select_related("type").order_by("start_recovery", "id"):
            x.owed, x.recovered = owed.get(x.pk, ZERO), -got.get(x.pk, ZERO)
            if x.owed > 0:
                self.loans[x.employee_id].append(x)
        for b in BenefitEnrolment.objects.filter(employee__in=ids, start__lte=end, scheme__employee_cost__gt=0).filter(Q(end__isnull=True) | Q(end__gte=start)).select_related("scheme"):
            self.benefits[b.employee_id].append(b)
        self.year = tax_year(end)
        y0, y1 = tax_year_bounds(self.year)
        self.decl = {d.employee_id: d for d in TaxDeclaration.objects.filter(employee__in=ids, year=self.year, status="approved").prefetch_related("proofs")}
        self.ytd = defaultdict(lambda: defaultdict(lambda: ZERO))
        past = Payslip.objects.filter(employee__in=ids, run__status__in=LOCKED, end__lt=end)
        for e, taxable, tds in past.filter(end__range=(y0, y1)).values_list("employee").annotate(a=Sum("taxable"), b=Sum("tds")):
            self.ytd[e]["taxable"], self.ytd[e]["tds"] = taxable, tds
        for e, code, amount in PayslipLine.objects.filter(payslip__employee__in=ids, payslip__run__status__in=LOCKED, payslip__end__range=(y0, end - datetime.timedelta(days=1)), code__in=["PF", "PT", "BASIC", "HRA"]).values_list("payslip__employee", "code").annotate(a=Sum("amount")):
            self.ytd[e][code] = amount
        p0, _ = esi_period(end)
        self.esi_before = set(past.filter(end__gte=p0, esi_wage__gt=0).values_list("employee", flat=True))
        half0 = datetime.date(end.year, 4, 1) if 4 <= end.month <= 9 else datetime.date(end.year if end.month >= 10 else end.year - 1, 10, 1)
        self.half_gross = dict(past.filter(end__gte=half0).values_list("employee").annotate(a=Sum("gross")))
        self.pt_done = set(PayslipLine.objects.filter(payslip__in=past.filter(end__gte=half0), code="PT", amount__gt=0).values_list("payslip__employee", flat=True))
        self.previous = {}
        for p in past.order_by("employee_id", "-end").distinct("employee_id").select_related("run__pay_cycle"):
            self.previous[p.employee_id] = p
        # The newest locked day per person. It can fall inside this period when someone has moved between pay cycles.
        self.paid_until = dict(Payslip.objects.filter(employee__in=ids, run__status__in=LOCKED).exclude(start__gt=end).values_list("employee").annotate(m=Max("end")))
        self.prior_run = PayrollRun.objects.filter(pay_cycle=cycle, end=start - DAY, kind="regular", status__in=LOCKED).order_by("id").first()
        self.banked = set(BankAccount.objects.filter(employee__in=ids).values_list("employee", flat=True))
        self.shifts = {s.pk: s for s in Shift.objects.all()}
        self.policies = list(AttendancePolicy.objects.all())
        self.minimum = list(MinimumWage.objects.select_related("state").filter(start__lte=end).filter(Q(end__isnull=True) | Q(end__gte=start)))
        self.pf_spans = [((min(b, end) - a).days + 1, v["amount"]) for a, b, v in self.rules.spans("pf.ceiling", start, end)]
        self.pf_rates = self.rules.get("pf.rates", end)
        self.pf_ceiling = Decimal(str(self.rules.get("pf.ceiling", end)["amount"]))
        self.esi_rule = self.rules.get("esi", end)
        self.wage_rule = self.rules.find("wages.exclusion_limit", end) or {}
        self.limit = Decimal(str(self.rules.get("deductions.limit", end)["percent"]))
        self.ot = self.rules.get("overtime.hourly", end)


class Slip:
    """One payslip being worked out."""

    def __init__(self, emp, inp):
        self.emp, self.inp = emp, inp
        self.lines, self.problems, self.data = [], [], {}
        self.used = {"adjustments": [], "overtime": [], "encash": [], "claims": [], "loans": []}
        self.order = 0

    def add(self, code, amount, full=None, why="", name=None, kind=None):
        c = self.inp.components.get(code)
        if c is None:
            raise Problem(f"Salary component {code} is missing. Add it under Salary components.")
        amount = paise(amount)
        self.order += 1
        self.lines.append({"code": code, "name": name or c.name, "kind": kind or c.kind, "amount": amount, "full_amount": paise(full if full is not None else amount), "explanation": why, "order": c.order * 100 + self.order, "component": c})
        return amount

    def flag(self, severity, code, message):
        self.problems.append((severity, code, message))

    def total(self, kind):
        return sum((x["amount"] for x in self.lines if x["kind"] == kind), ZERO)

    # -------------------------------------------------------- steps

    def payable_days(self):
        e, inp = self.emp, self.inp
        have = inp.days.get(e.pk, {})
        last_attended = min(inp.end, timezone.localdate())
        out, lop, absent_employment, missing, statuses = {}, ZERO, 0, 0, defaultdict(int)
        shift_allowance, not_punched = ZERO, 0
        paid_until = inp.paid_until.get(e.pk)
        already = 0
        for d in days(inp.start, inp.end):
            if d < e.joined_on or (e.left_on and d > e.left_on):
                absent_employment += 1
                continue
            if paid_until and d <= paid_until:
                absent_employment += 1
                already += 1
                continue
            row = have.get(d)
            if row is None:
                if d <= last_attended:
                    missing += 1
                    lop += ONE
                    out[d] = ZERO
                else:
                    out[d] = ONE  # the period is not over, so later days count as worked and are corrected as arrears
                continue
            payable, n, status, _, shift, exception = row
            out[d] = payable
            lop += n
            statuses[status] += 1
            not_punched += exception in ("missing_in", "missing_out")
            if status in ("present", "half_day") and shift in inp.shifts:
                shift_allowance += inp.shifts[shift].allowance * payable
        if already:
            self.flag("info", "already_paid", f"{already} days of this period were paid in another run, so they are left out.")
        if missing:
            self.flag("blocker" if missing == len(out) else "warning", "no_attendance", f"No attendance was calculated for {missing} days, so they are unpaid.")
        if not_punched:
            self.flag("warning", "missed_punch", f"{not_punched} days have a missing punch.")
        self.fractions, self.lop, self.outside, self.statuses, self.shift_allowance = out, lop, Decimal(absent_employment), dict(statuses), shift_allowance

    def earnings(self):
        e, inp = self.emp, self.inp
        self.job = (inp.jobs.get(e.pk) or [e])[-1]
        self.daily = self.job.category.pay_basis == "daily"
        segments, covered = [], set()
        for s in inp.salaries.get(e.pk, []):
            part = {d: f for d, f in self.fractions.items() if s.start <= d and (s.end is None or d <= s.end)}
            if part:
                segments.append((s, part))
                covered |= set(part)
        if not segments:
            self.flag("blocker", "no_salary", "No salary is set for this period.")
            return False
        gap = [d for d in self.fractions if d not in covered]
        if gap:
            self.flag("warning", "salary_gap", f"No salary is set for {len(gap)} days, starting {min(gap):%d %b}.")
        period = Decimal((inp.end - inp.start).days + 1)
        self.basis = {"calendar": period, "fixed_26": Decimal(26), "fixed_30": Decimal(30)}[inp.cycle.day_basis]
        self.unpaid = self.lop + self.outside + sum((ONE for _ in gap), ZERO)
        codes = list(dict.fromkeys(c for s, _ in segments for c in s.amounts))
        self.full = {}
        for code in codes:
            c = inp.components.get(code)
            if not c or c.kind != "earning":
                continue
            amount, full, why = component_amount(c, segments, self.basis, self.unpaid, self.daily)
            self.full[code] = full
            if full or amount:
                self.add(code, amount, full, why)
        self.data.update(structured=[x["code"] for x in self.lines], days={d.isoformat(): float(f) for d, f in self.fractions.items()}, basis=float(self.basis), unpaid=float(self.unpaid), daily=self.daily, statuses=self.statuses)
        self.earlier_days()
        if self.shift_allowance:
            self.add("SHIFT", self.shift_allowance, why="Allowance for each day worked on the shift")
        self.do_overtime()
        for a in inp.adjustments.get(e.pk, []):
            if a.component.kind == "earning":
                self.add(a.component.code, a.amount, why=a.reason, name=a.component.name)
                self.used["adjustments"].append(a.pk)
        for x in inp.encash.get(e.pk, []):
            rate = self.daily_wage()
            self.add("LEAVE_ENC", rate * x.days, why=f"{x.days.normalize():f} days of {x.leave_type.name} × {rate:.2f}")
            self.used["encash"].append(x.pk)
        for c in inp.claims.get(e.pk, []):
            self.add("REIMB_TAX" if c.type.taxable else "REIMB", c.approved_amount or c.amount, why=f"{c.type.name} claim of {c.expense_date:%d %b %Y}", name=f"{c.type.name} claim")
            self.used["claims"].append(c.pk)
        return True

    def earlier_days(self):
        """Days before this period that no run has paid: a move between pay cycles, or a joiner entered after the last run was locked."""
        e, inp = self.emp, self.inp
        prev = inp.previous.get(e.pk)
        cycle, before = inp.cycle, inp.start - DAY
        if prev:
            first = max(prev.end + DAY, e.joined_on)
            if first > before:
                return
            if prev.run.pay_cycle_id == cycle.pk:
                self.flag("warning", "unpaid_gap", f"No run has paid {first:%d %b} to {before:%d %b}. Lock the earlier run first, or add an adjustment.")
                return
            cycle, why = prev.run.pay_cycle, "Moved to another pay cycle"
        elif inp.prior_run and e.joined_on <= before:
            first, why = max(e.joined_on, inp.prior_run.start), "Joined after the last run was locked"
        else:
            return
        have, pf, other, count = inp.days.get(e.pk, {}), ZERO, ZERO, ZERO
        for d in days(max(first, inp.start - LOOK_BACK), before):
            row = have.get(d)
            s = next((x for x in inp.salaries.get(e.pk, []) if x.start <= d and (x.end is None or d <= x.end)), None)
            if not row or not s:
                self.flag("warning", "earlier_day_missing", f"{d:%d %b} has no attendance or salary, so it was not paid.")
                continue
            a, b = period_for(cycle, d)
            basis = ONE if self.daily else {"calendar": Decimal((b - a).days + 1), "fixed_26": Decimal(26), "fixed_30": Decimal(30)}[cycle.day_basis]
            count += row[0]
            for code, v in s.amounts.items():
                c = inp.components.get(code)
                if c and c.kind == "earning" and (c.prorate or self.daily):
                    part = Decimal(str(v)) * row[0] / basis
                    pf, other = (pf + part, other) if c.pf_wage else (pf, other + part)
        text = f"{why}: {count.normalize():f} payable days from {first:%d %b} to {before:%d %b}"
        for code, amount in (("ARREAR", pf), ("ARREAR_OTH", other)):
            if paise(amount):
                self.add(code, amount, why=text)
        self.flag("info", "earlier_days", text)

    def wage_base(self, flag="gratuity_wage"):
        return sum((v for k, v in self.full.items() if getattr(self.inp.components[k], flag)), ZERO) or sum(self.full.values(), ZERO)

    def daily_wage(self):
        base = self.wage_base()
        return paise(base if self.daily else base / 26)

    def do_overtime(self):
        inp, e = self.inp, self.emp
        policy = next((p for p in sorted(inp.policies, key=lambda p: -(4 * bool(p.site_id) + 2 * bool(p.category_id) + bool(p.company_id)))
                       if p.site_id in (None, self.job.site_id) and p.company_id in (None, self.job.company_id) and p.category_id in (None, self.job.category_id)), None) or AttendancePolicy()
        items = []
        if policy.overtime_needs_approval:
            for o in inp.overtime.get(e.pk, []):
                worked = inp.days.get(e.pk, {}).get(o.date)
                hours = o.approved_hours if o.approved_hours is not None else o.hours
                if worked is not None:
                    hours = min(hours, Decimal(worked[3]) / 60)
                elif o.worked_hours is not None:
                    hours = min(hours, o.worked_hours)
                items.append((o.date, hours))
                self.used["overtime"].append(o.pk)
        else:
            items = [(d, Decimal(r[3]) / 60) for d, r in inp.days.get(e.pk, {}).items() if r[3]]
        self.hours = sum((h for _, h in items), ZERO)
        if not self.hours:
            return
        base = self.wage_base()
        hourly = base / Decimal(str(inp.ot["hours"])) if self.daily else base / Decimal(str(inp.ot["days"])) / Decimal(str(inp.ot["hours"]))
        status = {d: r[2] for d, r in inp.days.get(e.pk, {}).items()}
        pay = ZERO
        for d, h in items:
            rate = policy.holiday_overtime_rate if status.get(d) in ("holiday", "week_off") else policy.overtime_rate
            pay += h * hourly * rate
        self.add("OT", pay, why=f"{self.hours.quantize(Decimal('0.01'))} hours × {hourly:.2f} an hour × {policy.overtime_rate.normalize():f}")

    def statutory(self):
        e, inp, end = self.emp, self.inp, self.inp.end
        earned = [(x["component"], x["amount"]) for x in self.lines if x["kind"] == "earning" and x["component"].code not in ("REIMB", "REIMB_TAX")]
        fullpay = [(inp.components[k], v) for k, v in self.full.items()]
        applies, share = inp.wage_rule.get("applies_to", []), inp.wage_rule.get("percent")
        self.gross = sum((a for _, a in earned), ZERO)
        contract = self.job.category.employment_type == "apprentice"

        # provident fund
        self.pf = None
        wages = code_wages(earned, "pf_wage", share if "pf" in applies else None)
        full_wages = code_wages(fullpay, "pf_wage", share if "pf" in applies else None) * (26 if self.daily else 1)
        member = e.pf_member and not contract
        if not member and not contract and full_wages <= inp.pf_ceiling:
            member = True
            self.flag("warning", "pf_now_covered", f"Not a provident fund member, but PF wages of {full_wages:.0f} are within the limit of {inp.pf_ceiling:.0f}. Contributions were added. Enrol this person.")
        if member:
            eps = e.eps_member and not (e.birth_date and _age(e.birth_date, end) >= inp.pf_rates["eps_max_age"])
            self.pf = pf(wages, inp.pf_spans, inp.pf_rates, full_wages=e.pf_on_full_wages, eps=eps)
            if not e.uan:
                self.flag("warning", "no_uan", "The UAN is missing.")
            if not e.eps_member and full_wages <= inp.pf_ceiling and not (e.birth_date and _age(e.birth_date, end) >= inp.pf_rates["eps_max_age"]):
                self.flag("info", "eps_check", "Not in the pension scheme although wages are within the limit. Check eligibility.")
        if self.pf:
            self.data["edli_wage"] = str(self.pf["edli_wage"])
            self.add("PF", self.pf["employee"], why=f"{inp.pf_rates['employee']}% of {self.pf['wage']}: {self.pf['explain']}")
            self.add("PF_ER", self.pf["epf_employer"], why="Employer's share less the pension part")
            if self.pf["eps"]:
                self.add("EPS_ER", self.pf["eps"], why=f"{inp.pf_rates['eps']}% of {self.pf['eps_wage']}")
            self.add("EDLI_ER", self.pf["edli"], why=f"{inp.pf_rates['edli']}% of {self.pf['edli_wage']}")
            self.add("PF_ADMIN", self.pf["admin"], why=f"{inp.pf_rates['admin']}% of {self.pf['wage']}")

        # ESI
        wages = code_wages(earned, "esi_wage", share if "esi" in applies else None)
        full_wages = code_wages(fullpay, "esi_wage", share if "esi" in applies else None) * (26 if self.daily else 1)
        paid_days = sum((1 for f in self.fractions.values() if f > 0), 0)
        self.esi = None if contract else esi(wages, full_wages, paid_days, inp.esi_rule, disabled=e.disability, already_covered=e.pk in inp.esi_before)
        if self.esi:
            self.add("ESI", self.esi["employee"], why=self.esi["explain"])
            self.add("ESI_ER", self.esi["employer"], why=f"{self.esi['wage']} × {inp.esi_rule['employer']}%, rounded up")
            if not e.esi_number:
                self.flag("warning", "no_esi_number", "The ESI number is missing.")

        # professional tax and welfare fund
        rule = inp.rules.find("pt", end, places(self.job.site))
        half = inp.half_gross.get(e.pk, ZERO) + self.gross
        month = end.month
        if rule and rule["basis"] == "half_yearly" and inp.final and e.pk not in inp.pt_done and month not in rule["collect_months"]:
            month = rule["collect_months"][0]
        tax, why = professional_tax(rule, self.gross, half, month, e.gender)
        self.pt = self.add("PT", tax, why=why) if tax and self.gross else ZERO
        lwf = inp.rules.find("lwf", end, places(self.job.site))
        if lwf and end.month in lwf["months"] and self.gross:
            self.add("LWF", lwf["employee"], why="Set by the state")
            self.add("LWF_ER", lwf["employer"], why="Set by the state")

    def tax(self):
        e, inp, end = self.emp, self.inp, self.inp.end
        taxable = sum((x["amount"] for x in self.lines if x["kind"] == "earning" and x["component"].taxable), ZERO)
        self.taxable = taxable
        d = inp.decl.get(e.pk)
        regime = d.regime if d else e.tax_regime
        rule = inp.rules.get(f"tax.{regime}", end)
        ytd = inp.ytd[e.pk]
        left = 1 if inp.final else months_left(end, e.left_on)
        monthly = sum((v for k, v in self.full.items() if inp.components[k].taxable), ZERO) * (26 if self.daily else 1)
        year = ytd["taxable"] + taxable + monthly * (left - 1)
        amounts = {}
        if d:
            amounts = {f: getattr(d, f) for f in ("rent_paid", "section_80c", "section_80d", "home_loan_interest", "other_deductions", "other_income")}
            amounts["metro"] = d.metro
            year += d.previous_income
            # From the last quarter only accepted proofs count.
            if end.month in (1, 2, 3):
                proofs = defaultdict(lambda: ZERO)
                for p in d.proofs.all():
                    if p.status == "accepted":
                        proofs[p.section] += p.accepted_amount if p.accepted_amount is not None else p.amount
                for f in ("rent_paid", "section_80c", "section_80d", "home_loan_interest", "other_deductions"):
                    amounts[f] = min(amounts[f], proofs[f])
        month_pf = self.pf["employee"] if self.pf else ZERO
        got = {x["code"]: x["amount"] for x in self.lines}
        income, notes = taxable_income(
            year, rule, amounts, basic=ytd["BASIC"] + got.get("BASIC", ZERO) + self.full.get("BASIC", ZERO) * (left - 1), hra=ytd["HRA"] + got.get("HRA", ZERO) + self.full.get("HRA", ZERO) * (left - 1),
            employee_pf=ytd["PF"] + month_pf * left + (d.previous_pf if d else ZERO), pt=ytd["PT"] + self.pt)
        due, steps = income_tax(income, rule, _age(e.birth_date, tax_year_bounds(inp.year)[1]) if e.birth_date else None)
        before = ytd["tds"] + (d.previous_tds if d else ZERO)
        this = max((due - before) / left, ZERO).quantize(ONE)
        if due and not e.pan:
            nopan = Decimal(str(rule["no_pan_percent"]))
            this = max(this, (taxable * nopan / 100).quantize(ONE))
            self.flag("warning", "no_pan", f"The PAN is missing, so tax was taken at {nopan.normalize():f}% or the normal rate, whichever is higher.")
        self.tds = this
        self.data["tax"] = {"regime": regime, "year": inp.year, "income": str(income), "due": str(due), "before": str(before), "months_left": left, "notes": [[a, str(b)] for a, b in notes], "steps": [[a, str(paise(b))] for a, b in steps]}
        if this:
            self.add("TDS", this, why=f"Tax for {inp.year} on {income:.0f} is {due}; {before} already deducted; the rest over {left} month{'s' if left > 1 else ''} ({regime} regime)")

    def deductions(self):
        """Statutory amounts first, then agreed deductions, then loans, within the legal limit and never below zero."""
        e, inp = self.emp, self.inp
        gross = self.total("earning")
        room = gross - self.total("deduction")
        if room < 0:
            self.flag("blocker", "negative_net", "Statutory deductions are more than the pay for this period.")
        cap = max(min(room, gross * inp.limit / 100 - self.total("deduction")), ZERO) if not inp.final else max(room, ZERO)
        for a in inp.adjustments.get(e.pk, []):
            if a.component.kind == "deduction":
                if a.amount <= cap:
                    self.add(a.component.code, a.amount, why=a.reason)
                    self.used["adjustments"].append(a.pk)
                    cap -= a.amount
                else:
                    self.flag("warning", "deduction_deferred", f"{a.component.name} of {a.amount} was left for the next run, because deductions would pass {inp.limit.normalize():f}% of pay.")
        for b in inp.benefits.get(e.pk, []):
            if b.scheme.employee_cost <= cap:
                self.add("BENEFIT", b.scheme.employee_cost, why=f"Employee's share of {b.scheme.name}", name=b.scheme.name)
                cap -= b.scheme.employee_cost
            else:
                self.flag("warning", "deduction_deferred", f"{b.scheme.name} could not be deducted from this pay.")
        if inp.final:
            return  # the settlement recovers loans in full
        for loan in inp.loans.get(e.pk, []):
            due = sum((Decimal(str(i["amount"])) for i in loan.schedule if datetime.date.fromisoformat(i["due"]) <= inp.end), ZERO) - loan.recovered
            due = min(max(due, ZERO), loan.owed)
            if not due:
                continue
            take = min(due, cap)
            if take:
                self.add("LOAN", take, full=due, why=f"Instalment due {due:.2f}; {loan.owed - take:.2f} still owed" + ("" if take == due else f". Only {take:.2f} was taken, to stay within the limit on deductions"), name=f"{loan.type.name} recovery")
                self.used["loans"].append((loan.pk, str(take)))
                cap -= take
            if take < due:
                self.flag("warning", "loan_short", f"{loan.type.name}: {due - take:.2f} could not be recovered and carries over to the next run.")

    def checks(self):
        e, inp = self.emp, self.inp
        if e.pk not in inp.banked:
            self.flag("warning", "no_bank", "No bank account is recorded, so payment cannot be sent.")
        prev = inp.previous.get(e.pk)
        self.net = self.total("earning") - self.total("deduction")
        if prev and prev.net > 0 and self.net and abs(self.net - prev.net) / prev.net > Decimal("0.25"):
            self.flag("warning", "variance", f"Net pay changed from {prev.net} to {self.net}.")
        if self.net == 0:
            self.flag("info", "zero_pay", "Net pay is zero.")
        for m in inp.minimum:
            if m.state_id == self.job.site.state_id and m.category_id in (None, self.job.category_id) and m.skill == "unskilled":
                day = self.wage_base() if self.daily else self.wage_base() / 26
                if day < m.daily_amount and self.job.category.employment_type not in ("apprentice", "trainee"):
                    self.flag("warning", "minimum_wage", f"The daily wage of {day:.2f} is below the minimum of {m.daily_amount} for {m.state}.")
                    break
        if e.pay_hold:
            self.flag("info", "on_hold", "Payment is on hold.")

    def run(self):
        self.payable_days()
        if not self.fractions:
            return None
        if not self.earnings():
            self.gross = self.net = self.taxable = self.tds = ZERO
            self.pf = self.esi = None
            self.hours = ZERO
            return self
        self.statutory()
        self.tax()
        self.deductions()
        self.checks()
        return self

    def payslip(self, run):
        j = self.job if hasattr(self, "job") else self.emp
        self.data["used"] = self.used
        return Payslip(run=run, employee=self.emp, company_id=j.company_id, site_id=j.site_id, department_id=j.department_id, cost_centre_id=j.cost_centre_id, start=self.inp.start, end=self.inp.end,
                       period_days=(self.inp.end - self.inp.start).days + 1, payable_days=sum(self.fractions.values(), ZERO), lop_days=self.lop, overtime_hours=getattr(self, "hours", ZERO).quantize(Decimal("0.01")),
                       gross=self.total("earning"), deductions=self.total("deduction"), net=self.net, employer_cost=self.total("employer"), pf_wage=self.pf["wage"] if self.pf else 0,
                       eps_wage=self.pf["eps_wage"] if self.pf else 0, esi_wage=self.esi["wage"] if self.esi else 0, taxable=self.taxable, tds=self.tds, held=self.emp.pay_hold, data=self.data)


def _age(born, on):
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def eligible(run):
    """People on this cycle and company at the end of the period (or when they left). Leavers in settlement are paid there."""
    q = Q(end__isnull=True) | Q(end__gte=run.start)
    ids = JobRecord.objects.filter(q, company=run.company, pay_cycle=run.pay_cycle, start__lte=run.end).values_list("employee", flat=True)
    out, leavers = [], []
    jobs = {}
    for j in JobRecord.objects.filter(q, employee__in=ids, start__lte=run.end).order_by("start", "id"):
        if j.end is None or j.end >= j.start:
            jobs[j.employee_id] = j
    from separation.models import ExitCase

    exits = set(ExitCase.objects.filter(status="approved", last_day__lte=run.end, last_day__isnull=False).values_list("employee", flat=True))
    for e in Employee.objects.filter(pk__in=set(ids), joined_on__lte=run.end).filter(Q(left_on__isnull=True) | Q(left_on__gte=run.start)).exclude(status="pre_joining").select_related("category", "site__state", "company").order_by("pk"):
        j = jobs.get(e.pk)
        if not j or j.company_id != run.company_id or j.pay_cycle_id != run.pay_cycle_id:
            continue
        if e.contractor_id:
            continue  # paid by the contractor; see wage statements
        (leavers if e.pk in exits else out).append(e)
    return out, leavers


def calculate(run, user=None):
    if run.status not in ("draft", "simulated"):
        raise Problem("This run has been verified, so it can no longer be recalculated. Send it back first.", code=409)
    began = time.monotonic()
    people, leavers = eligible(run)
    slips, errors = [], []
    for i in range(0, len(people), 500):
        part = people[i:i + 500]
        inp = Inputs(part, run.start, run.end, run.pay_cycle, company=run.company)
        for e in part:
            try:
                s = Slip(e, inp).run()
            except Problem as p:
                errors.append((e, "blocker", "error", p.message))
                continue
            if s:
                slips.append(s)
    with atomic():
        run = PayrollRun.objects.select_for_update().get(pk=run.pk)
        if run.status not in ("draft", "simulated"):
            raise Problem("Someone has just verified this run.", code=409)
        PayslipLine.objects.filter(payslip__run=run)._raw_delete("practice" if run._state.db == "practice" else "default")
        run.payslips.all().delete()
        run.exceptions.all().delete()
        rows = Payslip.objects.bulk_create([s.payslip(run) for s in slips], batch_size=500)
        PayslipLine.objects.bulk_create([PayslipLine(payslip=p, **{k: v for k, v in x.items() if k != "component"}) for p, s in zip(rows, slips) for x in s.lines], batch_size=3000)
        exc = [PayrollException(run=run, employee=s.emp, severity=a, code=b, message=c[:300]) for s in slips for a, b, c in s.problems]
        exc += [PayrollException(run=run, employee=e, severity=a, code=b, message=c[:300]) for e, a, b, c in errors]
        exc += [PayrollException(run=run, employee=e, severity="info", code="in_settlement", message="Leaving in this period. Pay is in the final settlement.") for e in leavers]
        if not StatutoryRule.objects.exclude(verified_by="").exists():
            exc.append(PayrollException(run=run, severity="info", code="rules_unverified", message="No statutory rule has been verified by a payroll professional yet."))
        PayrollException.objects.bulk_create(exc, batch_size=1000)
        run.totals = totals(run)
        run.status, run.prepared_by, run.calculated_at = "simulated", user, timezone.now()
        run.seconds = Decimal(str(round(time.monotonic() - began, 2)))
        run.save()
    return run


def totals(run):
    t = run.payslips.aggregate(gross=Sum("gross"), deductions=Sum("deductions"), net=Sum("net"), employer=Sum("employer_cost"), tds=Sum("tds"), overtime=Sum("overtime_hours"))
    lines = {c: str(a) for c, a in PayslipLine.objects.filter(payslip__run=run).values_list("code").annotate(a=Sum("amount"))}
    prev = PayrollRun.objects.filter(pay_cycle=run.pay_cycle, company=run.company, end__lt=run.start, kind="regular", status__in=LOCKED).order_by("-end").first()
    return {**{k: str(v or 0) for k, v in t.items()}, "employees": run.payslips.count(), "components": lines, "previous": {k: v for k, v in (prev.totals if prev else {}).items() if k != "previous"} or None}
