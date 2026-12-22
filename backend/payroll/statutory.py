"""PF, ESI, professional tax, welfare fund, gratuity, bonus and income tax. Pure functions over rule values."""
import datetime
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from core.dates import tax_year, tax_year_bounds

D = Decimal
ZERO = D("0")


def rupee(x):
    return D(x).quantize(D("1"), ROUND_HALF_UP)


def paise(x):
    return D(x).quantize(D("0.01"), ROUND_HALF_UP)


def up(x):
    return D(x).quantize(D("1"), ROUND_CEILING)


def pct(amount, rate):
    return amount * D(str(rate)) / 100


# ---------------------------------------------------------------- wages


def code_wages(lines, flag, limit_percent):
    """Wages under the labour codes.

    `lines` are (component, amount) for earnings. If the exclusions are more than the limit (50% of all pay),
    the excess counts as wages.
    """
    base = sum((a for c, a in lines if getattr(c, flag)), ZERO)
    if limit_percent is None:
        return base
    total = sum((a for c, a in lines), ZERO)
    excluded = sum((a for c, a in lines if c.code_exclusion), ZERO)
    return base + max(excluded - pct(total, limit_percent), ZERO)


# ---------------------------------------------------------------- provident fund


def pf(wages, spans, rates, *, full_wages=False, eps=True, member=True):
    """`spans` is [(days, ceiling)]. A month in which the ceiling changes has two, and each part is capped separately.

    Hand check: wages 30,000 in September 2026 = 16 days at a ceiling of 15,000 and 14 days at 25,000.
    8,000.00 + 11,666.67 = 19,666.67, and 12% of that is 2,360.
    """
    if not member or wages <= 0:
        return None
    total_days = sum(d for d, _ in spans)
    capped = sum((min(wages, D(str(c))) * d / total_days for d, c in spans), ZERO)
    base = wages if full_wages else capped
    employee = rupee(pct(base, rates["employee"]))
    employer = rupee(pct(base, rates["employer"]))
    pension = rupee(pct(capped, rates["eps"])) if eps else ZERO
    return {"wage": paise(base), "eps_wage": paise(capped) if eps else ZERO, "edli_wage": paise(capped), "employee": employee, "eps": min(pension, employer), "epf_employer": employer - min(pension, employer),
            "edli": rupee(pct(capped, rates["edli"])), "admin": rupee(pct(base, rates["admin"])),
            "explain": " + ".join(f"min({wages:.2f}, {c}) × {d}/{total_days} days" for d, c in spans)}


# ---------------------------------------------------------------- ESI


def esi_period(day):
    """Contribution periods run April to September and October to March."""
    if 4 <= day.month <= 9:
        return datetime.date(day.year, 4, 1), datetime.date(day.year, 9, 30)
    y = day.year if day.month >= 10 else day.year - 1
    return datetime.date(y, 10, 1), datetime.date(y + 1, 3, 31)


def esi(wages, full_wages, days_paid, rule, *, disabled=False, already_covered=False):
    """Covered when the full monthly wage is within the ceiling, or was covered earlier in this contribution period."""
    ceiling = D(str(rule["ceiling_disability"] if disabled else rule["ceiling"]))
    if wages <= 0 or not (already_covered or full_wages <= ceiling):
        return None
    daily = wages / days_paid if days_paid else ZERO
    exempt = daily <= D(str(rule["exempt_daily_wage"]))
    return {"wage": paise(wages), "employee": ZERO if exempt else up(pct(wages, rule["employee"])), "employer": up(pct(wages, rule["employer"])),
            "explain": f"{wages:.2f} × {rule['employee']}%, rounded up" + (f". The average daily wage of {daily:.2f} is within the exemption, so the employee pays nothing" if exempt else "")
            + (". Covered until the contribution period ends, although pay is now above the limit" if already_covered and full_wages > ceiling else "")}


# ---------------------------------------------------------------- professional tax and welfare fund


def slab(amount, slabs):
    for limit, tax in slabs:
        if limit is None or amount <= D(str(limit)):
            return D(str(tax))
    return ZERO


def professional_tax(rule, month_gross, half_year_gross, month, gender):
    """Monthly states test the month's pay. Tamil Nadu tests half-yearly income and collects twice a year."""
    if not rule:
        return ZERO, ""
    if rule["basis"] == "half_yearly":
        if month not in rule["collect_months"]:
            return ZERO, ""
        return slab(half_year_gross, rule["slabs"]), f"Half-yearly income of {half_year_gross:.2f}"
    if gender == "female" and rule.get("female_exempt_upto") and month_gross <= D(str(rule["female_exempt_upto"])):
        return ZERO, ""
    tax = slab(month_gross, rule["slabs"])
    if month == 2 and tax and rule.get("february") and tax == D(str(rule["slabs"][-1][1])):
        tax = D(str(rule["february"]))
    return tax, f"Monthly income of {month_gross:.2f}"


# ---------------------------------------------------------------- gratuity and bonus


def service_years(joined, left):
    """Completed years; a last part-year of more than six months counts as a full year."""
    years = left.year - joined.year
    anniversary = _same_day(joined, joined.year + years)
    if anniversary > left:
        years -= 1
        anniversary = _same_day(joined, joined.year + years)
    six = _add_months(anniversary, 6)
    return years, years + (1 if left > six else 0)


def _same_day(d, year):
    try:
        return d.replace(year=year)
    except ValueError:
        return d.replace(year=year, day=28)


def _add_months(d, n):
    from core.dates import add_months

    return add_months(d, n)


def gratuity(wages, joined, left, rule, *, fixed_term=False, waive_minimum=False):
    complete, counted = service_years(joined, left)
    needed = rule["fixed_term_min_years"] if fixed_term else rule["min_years"]
    if complete < needed and not waive_minimum:
        return ZERO, f"{complete} completed years of service; {needed} are needed."
    if fixed_term:
        counted = max(counted, 1)
    amount = min(paise(wages * rule["days"] / rule["divisor"] * counted), D(str(rule["ceiling"])))
    return amount, f"{wages:.2f} × {rule['days']}/{rule['divisor']} × {counted} years"


def bonus(monthly_wages, months, rule, percent=None):
    if monthly_wages > D(str(rule["eligibility"])):
        return ZERO, "Wages are above the eligibility limit."
    base = min(monthly_wages, D(str(rule["calculation_ceiling"])))
    rate = D(str(percent or rule["min_percent"]))
    return rupee(base * D(str(months)) * rate / 100), f"{base:.2f} × {months} months × {rate}%"


# ---------------------------------------------------------------- income tax


def slab_tax(income, slabs):
    tax, floor = ZERO, ZERO
    for limit, rate in slabs:
        top = income if limit is None else min(income, D(str(limit)))
        if top > floor:
            tax += pct(top - floor, rate)
        if limit is None or income <= D(str(limit)):
            break
        floor = D(str(limit))
    return tax


def income_tax(income, rule, age=None):
    """Tax on taxable income (after deductions), with rebate, marginal relief, surcharge and cess."""
    income = max(D(income), ZERO).quantize(D("1"), ROUND_HALF_UP)
    income = (income / 10).quantize(D("1"), ROUND_HALF_UP) * 10
    slabs = rule["slabs"]
    if age is not None and rule.get("slabs_80") and age >= 80:
        slabs = rule["slabs_80"]
    elif age is not None and rule.get("slabs_60") and age >= 60:
        slabs = rule["slabs_60"]
    tax = slab_tax(income, slabs)
    steps = [("Tax on slabs", tax)]
    limit = D(str(rule["rebate_income"]))
    if income <= limit:
        cut = min(tax, D(str(rule["rebate_max"])))
        tax -= cut
        steps.append(("Rebate", -cut))
    elif rule.get("marginal_relief") and tax > income - limit:
        steps.append(("Marginal relief", income - limit - tax))
        tax = income - limit
    extra = _surcharge(income, tax, rule, slabs)
    if extra:
        steps.append(("Surcharge", extra))
    cess = pct(tax + extra, rule["cess"])
    steps.append((f"Cess {rule['cess']}%", cess))
    return rupee(tax + extra + cess), steps


def _surcharge(income, tax, rule, slabs):
    floor, rate, previous = ZERO, ZERO, ZERO
    lower = ZERO
    for limit, r in rule["surcharge"]:
        if limit is None or income <= D(str(limit)):
            rate, floor = D(str(r)), lower
            break
        previous, lower = D(str(r)), D(str(limit))
    if not rate:
        return ZERO
    extra = pct(tax, rate)
    # Extra tax for crossing a threshold cannot be more than the income above it.
    at_floor = slab_tax(floor, slabs)
    most = at_floor + pct(at_floor, previous) + (income - floor)
    return max(min(tax + extra, most) - tax, ZERO)


def taxable_income(gross, rule, decl, *, basic=ZERO, hra=ZERO, employee_pf=ZERO, pt=ZERO, proofs_only=False):
    """Salary for the year less what the chosen regime allows. `decl` is a dict of declared or accepted amounts."""
    income = gross - D(str(rule["standard_deduction"]))
    notes = [("Yearly salary", gross), ("Standard deduction", -D(str(rule["standard_deduction"])))]
    if rule.get("allows_deductions") and decl:
        limits = rule["limits"]
        rent = D(str(decl.get("rent_paid", 0)))
        exempt = min(hra, max(rent - pct(basic, 10), ZERO), pct(basic, 50 if decl.get("metro") else 40)) if hra and rent else ZERO
        saved = min(D(str(decl.get("section_80c", 0))) + employee_pf, D(str(limits["80c"])))
        items = [("House rent exemption", exempt), ("Investments and provident fund", saved), ("Health insurance", min(D(str(decl.get("section_80d", 0))), D(str(limits["80d"])))),
                 ("Home loan interest", min(D(str(decl.get("home_loan_interest", 0))), D(str(limits["home_loan"])))), ("Professional tax", pt), ("Other deductions", D(str(decl.get("other_deductions", 0))))]
        for name, amount in items:
            if amount:
                income -= amount
                notes.append((name, -amount))
    other = D(str((decl or {}).get("other_income", 0)))
    if other:
        income += other
        notes.append(("Other income", other))
    return max(income, ZERO), notes


def months_left(period_end, last_day=None):
    """Pay periods left in the tax year, including this one."""
    _, year_end = tax_year_bounds(tax_year(period_end))
    end = min(year_end, last_day) if last_day else year_end
    return max((end.year - period_end.year) * 12 + end.month - period_end.month, 0) + 1
