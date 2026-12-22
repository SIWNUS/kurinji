import csv
import datetime
import io
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone
from django.utils.html import escape

from .errors import Problem

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def cell(v):
    """Values a spreadsheet can hold. Text that looks like a formula is quoted so it cannot run."""
    if isinstance(v, datetime.datetime):
        return timezone.localtime(v, timezone.get_fixed_timezone(330)).replace(tzinfo=None) if timezone.is_aware(v) else v
    if v is None or isinstance(v, (int, float, Decimal, datetime.date, datetime.time)):
        return v
    s = str(v)
    return "'" + s if s[:1] in "=+-@\t\r" else s


def xlsx_bytes(title, headers, rows, sheets=None):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook(write_only=True)
    for name, heads, data in sheets or [(title, headers, rows)]:
        ws = wb.create_sheet("".join(c for c in name if c not in "[]:*?/\\")[:31] or "Sheet")
        ws.freeze_panes = "A2"
        for i, h in enumerate(heads, 1):
            ws.column_dimensions[get_column_letter(i)].width = max(12, min(len(str(h)) + 4, 40))
        from openpyxl.cell import WriteOnlyCell

        top = []
        for h in heads:
            c = WriteOnlyCell(ws, value=str(h))
            c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E8E6F7")
            top.append(c)
        ws.append(top)
        for r in data:
            ws.append([cell(v) for v in r])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def csv_bytes(headers, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers)
    for r in rows:
        w.writerow([cell(v) for v in r])
    return ("\ufeff" + buf.getvalue()).encode()


CSS = """@page{size:A4 %s;margin:14mm 12mm;@bottom-right{content:counter(page) ' / ' counter(pages);font-size:8pt;color:#666}}
body{font-family:'Noto Sans','Noto Sans Tamil','Noto Sans Devanagari',sans-serif;font-size:9pt;color:#1d1b2e;line-height:1.45}
h1{font-size:15pt;margin:0 0 4pt}h2{font-size:11pt;margin:12pt 0 4pt}table{width:100%%;border-collapse:collapse;margin:6pt 0}
th{text-align:left;border-bottom:1pt solid #4b3f8f;padding:3pt 5pt}td{padding:3pt 5pt;border-bottom:.4pt solid #ccc;vertical-align:top}.n{text-align:right}
.muted{color:#666}.total td{font-weight:bold;border-top:1pt solid #4b3f8f}"""


def no_fetch(url, *a, **k):
    raise ValueError("External content is blocked in PDFs")


def pdf_bytes(html, landscape=False):
    from weasyprint import HTML

    return HTML(string=f"<style>{CSS % ('landscape' if landscape else 'portrait')}</style>{html}", url_fetcher=no_fetch).write_pdf()


def table_html(title, headers, rows, note=""):
    body = "".join("<tr>" + "".join(f"<td{' class=n' if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) else ''}>{escape('' if v is None else str(v))}</td>" for v in r) + "</tr>" for r in rows)
    return f"<h1>{escape(title)}</h1><p class=muted>{escape(note)} {timezone.localtime(timezone.now(), timezone.get_fixed_timezone(330)):%d %b %Y %H:%M}</p><table><thead><tr>{''.join(f'<th>{escape(h)}</th>' for h in headers)}</tr></thead><tbody>{body}</tbody></table>"


def make(fmt, title, headers, rows, note=""):
    if fmt == "csv":
        return csv_bytes(headers, rows), "text/csv; charset=utf-8", "csv"
    if fmt == "pdf":
        rows = [[cell(v) for v in r] for _, r in zip(range(3001), rows)]
        if len(rows) > 3000:
            raise Problem("A PDF can hold 3,000 rows. Add a filter, or export to Excel.")
        return pdf_bytes(table_html(title, headers, rows, note), landscape=len(headers) > 6), "application/pdf", "pdf"
    return xlsx_bytes(title, headers, rows), XLSX, "xlsx"


def download(content, content_type, filename):
    r = HttpResponse(content, content_type=content_type)
    r["Content-Disposition"] = f'attachment; filename="{filename}"'
    return r


def export(fmt, title, headers, rows, note=""):
    data, kind, ext = make(fmt, title, headers, rows, note)
    return download(data, kind, f"{title.lower().replace(' ', '-')}-{datetime.date.today():%Y%m%d}.{ext}")
