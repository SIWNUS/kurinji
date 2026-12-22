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


def breakup(structure, annual_ctc):
    """Monthly amounts by component code. A balance line takes whatever is left, so the parts add up to the CTC."""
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
        left = monthly - sum(out.values()) + outside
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
    amounts = {"BASIC": str(paise(daily_rate))} if daily_rate else breakup(structure, annual_ctc)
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
