"""Letters from versioned templates, with a PDF and a tamper-evident signature record."""
import hashlib
import re

from django.utils import timezone
from django.utils.html import escape

from .conditions import subject_of
from .db import atomic
from .errors import Problem
from .models import Letter, LetterTemplate

SAFE = {"p", "h1", "h2", "h3", "strong", "em", "b", "i", "u", "br", "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td", "div", "span", "hr"}
RAW = {"salary_table", "settlement_table"}


def clean_html(html):
    import nh3

    return nh3.clean(html, tags=SAFE, attributes={"td": {"colspan"}, "th": {"colspan"}, "p": {"class"}, "div": {"class"}, "td ": set()})


def context(employee=None, candidate=None, company=None, extra=None):
    today = timezone.localdate()
    c = {"date": f"{today:%d %B %Y}"}
    if employee:
        company = company or employee.company
        c |= {"employee_name": employee.name, "employee_code": employee.code, "designation": employee.designation or "", "department": employee.department or "", "site": employee.site, "grade": employee.grade or "",
              "joined_on": employee.joined_on, "left_on": employee.left_on or "", "manager": employee.manager.name if employee.manager else "", "category": employee.category, "probation_end": employee.probation_end or ""}
    if candidate:
        c |= {"candidate_name": candidate.name, "employee_name": c.get("employee_name", candidate.name)}
    if company:
        c |= {"company": company.legal_name or company.name, "company_address": company.address, "signatory_name": company.signatory_name, "signatory_title": company.signatory_title}
    return c | (extra or {})


def fill(body, ctx):
    missing = set()

    def sub(m):
        k = m.group(1)
        if k not in ctx:
            missing.add(k)
            return ""
        v = ctx[k]
        if hasattr(v, "strftime"):
            v = f"{v:%d %B %Y}"
        return str(v) if k in RAW else escape("" if v is None else str(v))

    return re.sub(r"\{\{\s*(\w+)\s*\}\}", sub, body), missing


def issue(key, *, employee=None, candidate=None, company=None, user=None, extra=None, draft=False, restricted=False):
    t = LetterTemplate.objects.filter(key=key, active=True).order_by("-version").first()
    if not t:
        raise Problem(f"There is no active letter template called “{key}”. Add one under Letter templates.")
    ctx = context(employee, candidate, company, extra)
    html, _ = fill(clean_html(t.body), ctx)
    subject, _ = fill(t.subject, ctx)
    with atomic():
        n = Letter.objects.create(template=t, employee=employee, candidate=candidate, number=f"TMP{timezone.now().timestamp()}", subject=subject, html=html, status="draft" if draft else "issued",
                                  issued_at=None if draft else timezone.now(), created_by=user, restricted=restricted)
        n.number = f"L{timezone.localdate():%y%m}-{n.pk:06d}"
        n.save()
    if not draft and employee and not restricted:
        from .notify import notify, users_of

        notify(users_of([employee]), f"New letter: {subject}", "Open it to read or download it.", f"/letter/{n.pk}", "letter")
    return n


def sign(letter, user, name):
    """Records who signed, when, and a hash of the text, so that a later change can be detected."""
    if letter.status != "issued":
        raise Problem("Only an issued letter can be signed.")
    letter.signed_by, letter.signature_name, letter.status = user, name, "signed"
    letter.signature_hash = digest(letter)
    letter.save()


def digest(letter):
    return hashlib.sha256(f"{letter.number}|{letter.subject}|{letter.html}|{letter.signature_name}".encode()).hexdigest()


def pdf(letter):
    from .exports import pdf_bytes

    subject = subject_of(letter)
    company = subject.company if subject else None
    head = f"<h1>{escape(company.legal_name or company.name)}</h1><p class=muted>{escape(company.address)}</p>" if company else ""
    sign_text = f"<p class=muted>Signed electronically by {escape(letter.signature_name)}. Check code {letter.signature_hash[:16]}.</p>" if letter.signature_hash else ""
    draft = "<p class=muted>DRAFT</p>" if letter.status == "draft" else ""
    return pdf_bytes(f"{head}{draft}<p class=muted>{letter.number}</p><h2>{escape(letter.subject)}</h2>{letter.html}{sign_text}")
