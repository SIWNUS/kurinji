"""Salary structures: turns a yearly CTC into monthly component amounts. Formulas run in a tiny safe evaluator."""
import ast
import operator
from decimal import Decimal, InvalidOperation

from core.errors import Problem

from .statutory import ZERO, paise

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
FUNCS = {"min": min, "max": max, "round": lambda x: x.quantize(Decimal("1"))}


def evaluate(text, names):
    """Arithmetic on component codes with min, max and round. Nothing else can run."""

    def walk(n):
        if isinstance(n, ast.Expression):
            return walk(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return Decimal(str(n.value))
        if isinstance(n, ast.Name):
            if n.id not in names:
                raise Problem(f"The formula uses {n.id}, which is not defined yet. Move that component above this one.", "formula")
            return names[n.id]
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](walk(n.left), walk(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -walk(n.operand)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS and n.args and not n.keywords:
            return FUNCS[n.func.id](*[walk(a) for a in n.args])
        raise Problem("Use only numbers, component codes, + - * / and min, max or round.", "formula")

    try:
        return walk(ast.parse(text, mode="eval"))
    except (SyntaxError, InvalidOperation, ZeroDivisionError, TypeError, RecursionError):
        raise Problem(f"The formula “{text}” cannot be calculated. Check brackets and division by zero.", "formula")


def default_structure(company, grade=None, category=None):
    """The structure used when somebody enters only the CTC: the company's own before a shared one, then the closest grade and category."""
    from django.db.models import Q

    from .models import SalaryStructure

    pk = lambda x: getattr(x, "pk", x)  # noqa: E731
    rows = [s for s in SalaryStructure.objects.filter(Q(company=pk(company)) | Q(company__isnull=True), active=True, is_default=True, lines__isnull=False).distinct() if s.grade_id in (None, pk(grade)) and s.category_id in (None, pk(category))]
    if not rows:
        raise Problem("No salary structure is set as the default for this company. Set it once under Payment settings, or choose a structure here.", "structure")
    return max(rows, key=lambda s: (bool(s.company_id), bool(s.grade_id), bool(s.category_id), s.pk))


def employer_share(amounts, company, when=None, member=True):
    """The employer's provident fund and ESI for a full month, by the rules of the company."""
    from django.utils import timezone

    from .models import SalaryComponent
    from .rules import Rules
    from .statutory import code_wages, esi, pf

    when, rules = when or timezone.localdate(), Rules(company)
    comps = {c.code: c for c in SalaryComponent.objects.filter(code__in=list(amounts))}
    lines = [(comps[k], Decimal(v)) for k, v in amounts.items() if k in comps and comps[k].kind == "earning"]
    limit = rules.find("wages.exclusion_limit", when) or {}

    def wages(flag, law):
        return code_wages(lines, flag, limit.get("percent") if law in limit.get("applies_to", []) else None)

    p = pf(wages("pf_wage", "pf"), [(1, rules.get("pf.ceiling", when)["amount"])], rules.get("pf.rates", when), member=member)
    w = wages("esi_wage", "esi")
    s = esi(w, w, 30, rules.get("esi", when))
    out = {"PF_ER": p["epf_employer"], "EPS_ER": p["eps"], "EDLI_ER": p["edli"], "PF_ADMIN": p["admin"]} if p else {}
    return {k: v for k, v in {**out, **({"ESI_ER": s["employer"]} if s else {})}.items() if v}


def breakup(structure, annual_ctc, company=None, when=None, member=True):
    """Monthly amounts by component code. A balance line takes whatever is left, so the parts add up to the CTC."""
    if not structure.employer_in_ctc:
        return parts(structure, annual_ctc)
    if not structure.lines.filter(calc="balance").exists():
        raise Problem("A structure whose CTC includes the employer's share needs a component that takes the balance.")
    cost, company = ZERO, company or structure.company
    for i in range(40):  # the employer's share depends on the pay, and the pay on the share: they settle in a few rounds
        out = parts(structure, annual_ctc, cost)
        new = sum(employer_share(out, company, when, member).values(), ZERO)
        if new == cost or (i > 20 and new < cost):
            break
        cost = new
    return out


def parts(structure, annual_ctc, reserve=ZERO):
    monthly = paise(Decimal(annual_ctc) / 12)
    names = {"CTC": monthly}
    out, balance, outside = {}, None, ZERO
    for line in structure.lines.select_related("component", "of_component").order_by("order", "id"):
        code = line.component.code
        if line.calc == "balance":
            balance = code
            out[code] = ZERO
            continue
        if line.calc == "fixed":
            v = line.amount
        elif line.calc == "percent_ctc":
            v = monthly * line.amount / 100
        elif line.calc == "percent_of":
            if not line.of_component or line.of_component.code not in names:
                raise Problem(f"{line.component.name} is a percentage of a component that comes after it. Reorder the structure.")
            v = names[line.of_component.code] * line.amount / 100
        else:
            v = evaluate(line.formula, names)
        names[code] = out[code] = paise(max(v, ZERO))
        if not line.component.in_ctc:
            outside += out[code]  # paid on top of the CTC
    if balance:
        left = monthly - reserve - sum(out.values()) + outside
        if left < 0:
            raise Problem(f"The components add up to more than the CTC by ₹{-left:,.2f} a month. Lower a component or raise the CTC.", "annual_ctc")
        out[balance] = left
    return {k: str(v) for k, v in out.items()}


def set_salary(employee, structure, annual_ctc, start, reason="joining", daily_rate=0, user=None, movement=None):
    """Opens a new salary record and closes the old one. If pay for those dates is already locked, the difference becomes an arrear."""
    import datetime

    from core.db import atomic

    from .arrears import salary_arrear
    from .models import EmployeeSalary

    daily_rate = Decimal(daily_rate or 0)
    amounts = {"BASIC": str(paise(daily_rate))} if daily_rate else breakup(structure, annual_ctc, employee.company, start, employee.pf_member)
    if start < employee.joined_on:
        raise Problem("Salary cannot start before the joining date.", "start")
    with atomic():
        old = EmployeeSalary.objects.filter(employee=employee, start__lte=start).order_by("-start", "-id").first()
        later = EmployeeSalary.objects.filter(employee=employee, start__gt=start).order_by("start").first()
        if old:
            old.end = start - datetime.timedelta(days=1)
            old.save()
        new = EmployeeSalary.objects.create(employee=employee, structure=structure, start=start, end=later.start - datetime.timedelta(days=1) if later else None, annual_ctc=annual_ctc or 0,
                                            daily_rate=daily_rate, amounts=amounts, reason=reason, created_by=user, movement=movement)
        if old:
            salary_arrear(employee, new, user)
    return new
