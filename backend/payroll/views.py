"""Payroll workspace: variance, bank file, reconciliation, registers, payslip PDF, tax certificate."""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Sum
from django.http import Http404
from django.utils.dateparse import parse_date
from django.utils.html import escape
from rest_framework import serializers as s
from rest_framework.response import Response
from rest_framework.views import APIView

from core import audit, exports
from core.access import Access
from core.errors import Problem
from core.fields import mask
from core.resources import REGISTRY
from core.views_auth import docs

from . import process
from .models import PayrollRun, Payslip, PayslipLine, SalaryPayment

ZERO = Decimal(0)


def the_run(user, pk, action="view"):
    r = Access.of(user).filter(REGISTRY["payroll-runs"], action).filter(pk=pk).select_related("company", "pay_cycle").first()
    if not r:
        raise Http404
    return r


def previous_run(run):
    return PayrollRun.objects.filter(company=run.company, pay_cycle=run.pay_cycle, kind=run.kind, end__lt=run.start).order_by("-end").first()


class RunOverview(APIView):
    @docs("payroll_overview", "Everything about one run: steps, totals, exceptions and variance", tag="Payroll")
    def get(self, request, pk):
        run = the_run(request.user, pk)
        old = previous_run(run)
        from .models import PayrollException

        by_line = defaultdict(lambda: [ZERO, ZERO])
        names = {}
        for i, r in enumerate((run, old)):
            if r:
                for code, name, kind, total in PayslipLine.objects.filter(payslip__run=r).values_list("code", "name", "kind").annotate(t=Sum("amount")):
                    by_line[code][i] += total
                    names[code] = (name, kind)
        ex = dict(PayrollException.objects.filter(run=run, accepted_by__isnull=True).values_list("severity").annotate(n=Count("id")))
        pays = {k: {"count": n, "amount": a} for k, n, a in SalaryPayment.objects.filter(payslip__run=run).values_list("status").annotate(n=Count("id"), a=Sum("amount"))}
        u = request.user
        return Response({
            "id": run.pk, "company": str(run.company), "cycle": str(run.pay_cycle), "start": run.start, "end": run.end, "pay_date": run.pay_date, "status": run.status, "status_label": run.get_status_display(), "totals": run.totals, "seconds": run.seconds,
            "prepared_by": str(run.prepared_by or ""), "verified_by": str(run.verified_by or ""), "approved_by": str(run.approved_by or ""), "i_prepared": run.prepared_by_id == u.pk, "published_at": run.published_at, "locked_at": run.locked_at,
            "previous": {"id": old.pk, "totals": old.totals, "end": old.end} if old else None, "exceptions": ex, "payments": pays,
            "lines": [{"code": c, "name": names[c][0], "kind": names[c][1], "now": a, "before": b, "change": a - b} for c, (a, b) in by_line.items()]})


class Variance(APIView):
    @docs("payroll_variance", "People whose pay changed most since the last run", tag="Payroll")
    def get(self, request, pk):
        run = the_run(request.user, pk)
        old = previous_run(run)
        now = {x["employee"]: x for x in run.payslips.values("id", "employee", "employee__code", "employee__first_name", "employee__last_name", "gross", "net", "lop_days", "tds")}
        before = {x["employee"]: x for x in old.payslips.values("employee", "gross", "net", "lop_days", "tds", "employee__code", "employee__first_name", "employee__last_name")} if old else {}
        rows = []
        for k in now.keys() | before.keys():
            a, b = now.get(k), before.get(k)
            x = a or b
            change = (a["net"] if a else ZERO) - (b["net"] if b else ZERO)
            why = "New in this run" if not b else "Not in this run" if not a else None
            if why is None:
                parts = []
                if a["lop_days"] != b["lop_days"]:
                    parts.append(f"unpaid days {b['lop_days'].normalize():f} → {a['lop_days'].normalize():f}")
                if a["gross"] != b["gross"]:
                    parts.append(f"gross {a['gross'] - b['gross']:+,.0f}")
                if a["tds"] != b["tds"]:
                    parts.append(f"tax {a['tds'] - b['tds']:+,.0f}")
                why = ", ".join(parts) or ("Other deductions" if change else "No change")
            if change or not b or not a:
                rows.append({"payslip": a["id"] if a else None, "code": x["employee__code"], "name": f"{x['employee__first_name']} {x['employee__last_name']}".strip(), "before": b["net"] if b else None, "now": a["net"] if a else None, "change": change,
                             "percent": round(change / b["net"] * 100, 1) if b and b["net"] else None, "why": why})
        rows.sort(key=lambda r: -abs(r["change"]))
        return Response({"previous": old.end if old else None, "same": len(now) - sum(1 for r in rows if r["payslip"]), "rows": rows[:500]})


class BankFile(APIView):
    @docs("payroll_bank_file", "The salary payment file for the bank", {"layout": s.CharField(required=False), "format": s.ChoiceField(["xlsx", "csv"], required=False)}, tag="Payroll", responses=bytes)
    def post(self, request, pk):
        run = the_run(request.user, pk, "process")
        if not Access.of(request.user).sees("bank"):
            raise Problem("You do not have permission to see bank details.", code=403)
        title, heads, rows, missing = process.bank_file(run, request.data.get("layout") or "generic", request.user)
        r = exports.export("csv" if request.data.get("format") == "csv" else "xlsx", title, heads, rows)
        r["X-Missing-Accounts"] = ",".join(missing[:50])
        return r

    @docs("payroll_bank_layouts", "Bank file layouts", tag="Payroll")
    def get(self, request, pk):
        the_run(request.user, pk, "process")
        return Response([{"key": k, "name": v[0]} for k, v in process.BANK_FORMATS.items()])


class Reconcile(APIView):
    @docs("payroll_reconcile", "Upload the bank's response file", tag="Payroll", request={"multipart/form-data": {"type": "object", "properties": {"file": {"type": "string", "format": "binary"}}}})
    def post(self, request, pk):
        from core.imports import read

        run = the_run(request.user, pk, "process")
        if not request.FILES.get("file"):
            raise Problem("Choose the file from the bank.", "file")
        heads, rows = read(request.FILES["file"])
        keys = [h.strip().lower().replace(" ", "_") for h in heads]
        names = {"payment_reference": "reference", "our_reference": "reference", "code": "employee_code", "utr": "bank_reference", "bank_ref": "bank_reference", "remarks": "reason", "failure_reason": "reason"}
        got = [{names.get(k, k): v for k, v in zip(keys, r)} for r in rows]
        if not got or "status" not in got[0] or not {"reference", "employee_code"} & set(got[0]):
            raise Problem("The file needs the columns Reference (or Employee code) and Status. Bank reference and Reason are optional.", "file")
        return Response(process.reconcile(run, got, request.user))


REGISTERS = [("pf", "PF monthly return"), ("esi", "ESI contribution"), ("pt", "Professional tax"), ("lwf", "Labour welfare fund"), ("tds", "Income tax deducted"), ("wages", "Register of wages"), ("muster", "Muster roll"), ("overtime", "Register of overtime"), ("deductions", "Register of deductions"),
             ("bonus", "Statutory bonus register"), ("quarter", "Quarterly tax statement data")]


class Registers(APIView):
    @docs("registers", "Statutory registers and returns", tag="Statutory")
    def get(self, request):
        access = Access.of(request.user)
        if not access.can("payslips", "export"):
            raise Problem("You do not have permission to see statutory registers.", code=403)
        kind = request.GET.get("kind")
        companies = access.filter(REGISTRY["companies"])
        if not kind:
            return Response({"registers": [{"key": k, "name": n, "by": "year" if k == "bonus" else "quarter" if k == "quarter" else "month"} for k, n in REGISTERS], "companies": [{"id": c.pk, "name": c.name} for c in companies]})
        allowed = Payslip.objects.filter(access.q(REGISTRY["payslips"], "export")).values("company")
        company = companies.filter(pk=request.GET.get("company") if str(request.GET.get("company")).isdigit() else 0).first()
        if not company or not (access.has_role("hr_head") or type(company).objects.filter(pk=company.pk, pk__in=allowed).exists() or company.pk in [c for a in access.assignments if a["key"] == "payroll" for c in a["companies"]] or any(a["all"] for a in access.assignments if a["key"] == "payroll")):
            raise Problem("Choose one of your companies.", "company")
        if any(a["sites"] for a in access.assignments if a["key"] == "payroll") and not access.has_role("hr_head"):
            raise Problem("Registers cover a whole company. Your access is limited to some of its sites.", code=403)
        text = None
        if kind == "bonus":
            title, heads = f"Statutory bonus {request.GET.get('year')}", ["Code", "Name", "Days worked", "Wages", "Bonus", "How it was worked out"]
            rows = [r[:6] for r in process.bonus_register(company, tax_year_of(request))]
        elif kind == "quarter":
            if request.GET.get("quarter") not in ("1", "2", "3", "4"):
                raise Problem("Choose a quarter.", "quarter")
            title, heads, rows = process.quarter_return(company, tax_year_of(request), int(request.GET["quarter"]))
        else:
            month = parse_date(f"{request.GET.get('month', '')}-01")
            if not month:
                raise Problem("Choose a month.", "month")
            title, heads, rows, text = process.register(kind, company, month)
        fmt = request.GET.get("format_")
        if not fmt:
            hide = [i for i, h in enumerate(heads) if h in ("UAN", "PAN", "ESI number")]
            return Response({"title": title, "columns": heads, "rows": [[mask(str(v)) if i in hide and v else v for i, v in enumerate(r)] for r in rows[:300]], "count": len(rows), "text": bool(text)})
        audit.note("export", f"{title} as {fmt}", {"company": [None, str(company)]})
        if fmt == "txt" and text is not None:
            return exports.download(text.encode(), "text/plain; charset=utf-8", f"{title}.txt")
        return exports.export(fmt, f"{title} – {company.legal_name or company.name}", heads, rows)


def tax_year_of(request):
    import re

    y = request.GET.get("year", "")
    if not re.fullmatch(r"\d{4}-\d{2}", y):
        raise Problem("Choose a year, for example 2026-27.", "year")
    return y


def the_slip(user, pk):
    p = Access.of(user).filter(REGISTRY["payslips"]).filter(pk=pk).select_related("employee", "company", "site", "department", "run", "employee__designation").first()
    if not p:
        raise Http404
    return p


class PayslipView(APIView):
    @docs("payslip", "One payslip with how each line was worked out", tag="Payroll")
    def get(self, request, pk):
        p = the_slip(request.user, pk)
        return Response(slip_out(p))


def slip_out(p):
    return {"id": p.pk, "employee": {"id": p.employee_id, "code": p.employee.code, "name": p.employee.name, "designation": str(p.employee.designation or "")}, "company": p.company.legal_name or p.company.name, "site": str(p.site), "department": str(p.department or ""),
            "start": p.start, "end": p.end, "pay_date": p.run.pay_date, "status": p.run.status, "period_days": p.period_days, "payable_days": p.payable_days, "lop_days": p.lop_days, "overtime_hours": p.overtime_hours,
            "gross": p.gross, "deductions": p.deductions, "net": p.net, "employer_cost": p.employer_cost, "tax": p.data.get("tax"),
            "lines": [{"code": x.code, "name": x.name, "kind": x.kind, "amount": x.amount, "why": x.explanation} for x in p.lines.all()]}


class PayslipPdf(APIView):
    @docs("payslip_pdf", "A payslip as a PDF", tag="Payroll", responses=bytes)
    def get(self, request, pk):
        p = the_slip(request.user, pk)
        d = slip_out(p)
        paid = getattr(p, "payment", None)
        account = process.account_for(p.employee, p.run.pay_date)

        def rows(kind):
            return "".join(f"<tr><td>{escape(x['name'])}</td><td class='n'>{x['amount']:,.2f}</td></tr>" for x in d["lines"] if x["kind"] == kind and x["amount"])

        html = f"""<style>body{{font:10pt 'DejaVu Sans',sans-serif;color:#1d1b2e}}h1{{font-size:15pt;margin:0;color:#17382d}}table{{width:100%;border-collapse:collapse}}td,th{{padding:4px 6px;text-align:left;border-bottom:1px solid #ddd}}.n{{text-align:right}}.two>div{{display:inline-block;width:48%;vertical-align:top;margin-right:1.5%}}.net{{background:#efecfa;padding:10px;margin-top:14px;font-size:13pt}}small{{color:#555}}</style>
        <h1>{escape(d['company'])}</h1><p>Payslip for {d['start']:%d %b %Y} to {d['end']:%d %b %Y}{'' if d['status'] in ('locked', 'paid') else ' — DRAFT, NOT FINAL'}</p>
        <table><tr><td>Name<br><b>{escape(d['employee']['name'])}</b></td><td>Code<br><b>{escape(d['employee']['code'])}</b></td><td>Designation<br><b>{escape(d['employee']['designation'])}</b></td><td>Site<br><b>{escape(d['site'])}</b></td></tr>
        <tr><td>PAN<br>{mask(p.employee.pan or '')}</td><td>UAN<br>{mask(p.employee.uan or '')}</td><td>Bank account<br>{mask(account.account_number) if account else ''}</td><td>Days paid<br>{d['payable_days'].normalize():f} of {d['period_days']}</td></tr></table><br>
        <div class="two"><div><table><tr><th>Earnings</th><th class="n">₹</th></tr>{rows('earning')}<tr><th>Total</th><th class="n">{d['gross']:,.2f}</th></tr></table></div><div><table><tr><th>Deductions</th><th class="n">₹</th></tr>{rows('deduction')}<tr><th>Total</th><th class="n">{d['deductions']:,.2f}</th></tr></table></div></div>
        <div class="net">Net pay <b>₹ {d['net']:,.2f}</b>{f"<br><small>Paid on {paid.paid_on:%d %b %Y}, reference {escape(paid.reference)}</small>" if paid and paid.paid_on else ''}</div>
        <p><small>Your employer also paid: {', '.join(f"{escape(x['name'])} ₹{x['amount']:,.2f}" for x in d['lines'] if x['kind'] == 'employer' and x['amount']) or 'nothing further'}. Made by computer; no signature is needed.</small></p>"""
        return exports.download(exports.pdf_bytes(html), "application/pdf", f"Payslip-{p.employee.code}-{p.end:%Y-%m}.pdf")


class MyPay(APIView):
    @docs("my_pay", "My payslips, loans and tax so far", tag="Payroll")
    def get(self, request):
        from core.dates import tax_year

        from .models import EmployeeSalary, Loan, SalaryComponent

        access = Access.of(request.user)
        ids = access.own_ids
        if not ids:
            raise Problem("Your account is not linked to an employee record, so there is no pay to show.", code=403)
        slips = access.filter(REGISTRY["payslips"]).filter(employee__in=ids).select_related("run").order_by("-end")
        year = tax_year(datetime.date.today())
        sal = EmployeeSalary.objects.filter(employee__in=ids, start__lte=datetime.date.today()).order_by("-start", "-id").first()
        names = dict(SalaryComponent.objects.values_list("code", "name"))
        return Response({"payslips": [{"id": p.pk, "start": p.start, "end": p.end, "gross": p.gross, "deductions": p.deductions, "net": p.net} for p in slips[:36]], "year": year,
                         "salary": {"annual_ctc": sal.annual_ctc, "from": sal.start, "amounts": {names.get(k, k): v for k, v in sal.amounts.items()}} if sal else None,
                         "year_totals": slips.filter(end__gte=datetime.date(int(year[:4]), 4, 1)).order_by().aggregate(gross=Sum("gross"), tds=Sum("tds"), net=Sum("net")),
                         "loans": [{"id": x.pk, "type": str(x.type), "amount": x.amount, "left": process.outstanding(x)} for x in Loan.objects.filter(employee__in=ids, disbursed_on__isnull=False, closed_on__isnull=True).select_related("type")]})


class TaxCertificate(APIView):
    @docs("tax_certificate", "Yearly salary and tax statement", tag="Statutory", responses=bytes)
    def get(self, request):
        access = Access.of(request.user)
        want = request.GET.get("employee")
        e = access.employees("payslips").filter(pk=want).first() if want and want.isdigit() else request.user.employee
        if not e:
            raise Http404
        c = process.tax_certificate(e, tax_year_of(request))
        rows = "".join("<tr>" + "".join(f"<td>{v if isinstance(v, str) else f'{v:,.2f}'}</td>" for v in m) + "</tr>" for m in c["months"])
        steps = "".join(f"<tr><td>{escape(a)}</td><td>{Decimal(b):,.2f}</td></tr>" for a, b in [*c["last"].get("notes", []), *c["last"].get("steps", [])])
        html = f"""<style>body{{font:10pt 'DejaVu Sans',sans-serif}}h1{{font-size:14pt;color:#17382d}}table{{width:100%;border-collapse:collapse;margin:8px 0}}td,th{{border:1px solid #ccc;padding:4px 6px;text-align:left}}</style>
        <h1>Salary and tax statement, tax year {c['year']}</h1><p>{escape(e.company.legal_name or e.company.name)} · TAN {escape(e.company.tan or 'not entered')}<br>{escape(e.name)} ({escape(e.code)}) · PAN {mask(e.pan or '')}</p>
        <table><tr><th>Month</th><th>Gross</th><th>Taxable</th><th>PF</th><th>Professional tax</th><th>Tax deducted</th></tr>{rows}<tr><th>Total</th><th>{c['gross']:,.2f}</th><th>{c['taxable']:,.2f}</th><th></th><th></th><th>{c['tds']:,.2f}</th></tr></table>
        <h1>How the tax was worked out</h1><table>{steps}</table><p>This is the employer's working statement for {escape(c['form'])}. The signed {escape(c['form'])} itself is issued from the income tax department's portal.</p>"""
        return exports.download(exports.pdf_bytes(html), "application/pdf", f"Tax-{e.code}-{c['year']}.pdf")


class Breakup(APIView):
    @docs("salary_breakup", "What a yearly cost gives each month in a structure", {"structure": s.IntegerField(), "annual_ctc": s.DecimalField(14, 2)}, tag="Compensation")
    def post(self, request):
        from talent.flows import breakup_rows

        st = Access.of(request.user).filter(REGISTRY["salary-structures"]).filter(pk=request.data.get("structure") or 0).first()
        try:
            ctc = Decimal(str(request.data.get("annual_ctc")))
        except ArithmeticError:
            ctc = ZERO
        if not st:
            raise Problem("Choose a salary structure.", "structure")
        if not 0 < ctc < 10**9:
            raise Problem("Enter the yearly cost to the company.", "annual_ctc")
        return Response({"rows": breakup_rows(st, ctc)})


class SettlementView(APIView):
    @docs("settlement_statement", "A final settlement with how each line was worked out", tag="Settlement")
    def get(self, request, pk):
        x = Access.of(request.user).filter(REGISTRY["settlements"]).filter(pk=pk).select_related("employee", "exit").first()
        if not x:
            raise Http404
        return Response(REGISTRY["settlements"].out(x, Access.of(request.user)))

