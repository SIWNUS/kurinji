"""Letters from versioned templates, with a PDF and a tamper-evident signature record."""
import hashlib
import re
from html import unescape

from django.utils import timezone
from django.utils.html import escape

from .conditions import subject_of
from .db import atomic
from .errors import Problem
from .models import Letter, LetterTemplate

SAFE = {"p", "h1", "h2", "h3", "strong", "em", "b", "i", "u", "br", "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td", "div", "span", "hr"}
RAW = {"salary_table", "settlement_table"}
FONTS = {"noto": ("Noto Sans", "sans-serif"), "serif": ("Noto Serif", "serif"), "liberation": ("Liberation Sans", "Arial, sans-serif"), "times": ("Liberation Serif", "'Times New Roman', serif"), "mono": ("Liberation Mono", "monospace")}
FONT_NAMES = [("noto", "Noto Sans"), ("serif", "Noto Serif"), ("liberation", "Like Arial"), ("times", "Like Times New Roman"), ("mono", "Typewriter")]
CLASSES = {"center", "right", "justify", "indent"}


def clean_html(html):
    import nh3

    known = {c: CLASSES for c in ("p", "div", "h1", "h2", "h3", "td")}
    return nh3.clean(html, tags=SAFE, attributes={"td": {"colspan"}, "th": {"colspan"}}, allowed_classes=known)


def clean_look(look):
    """Only known fonts, sizes and colours reach the page."""
    look = look if isinstance(look, dict) else {}
    out = {"font": look.get("font") if look.get("font") in FONTS else "noto", "letterhead": look.get("letterhead") is not False}
    try:
        out["size"] = min(14, max(8, float(look.get("size") or 10)))
    except (TypeError, ValueError):
        out["size"] = 10
    for k, d in (("colour", "#1d1b2e"), ("heading", "#17382d")):
        out[k] = look[k].lower() if re.fullmatch(r"#[0-9a-fA-F]{6}", str(look.get(k) or "")) else d
    return out


def css(look, scale=1):
    x = clean_look(look)
    name, other = FONTS[x["font"]]
    return (f"body{{font-family:'{name}','Noto Sans Tamil','Noto Sans Devanagari',{other};font-size:{x['size'] * scale:g}pt;color:{x['colour']};line-height:1.5}}h1,h2,h3{{color:{x['heading']}}}"
            ".center{text-align:center}.right{text-align:right}.justify{text-align:justify}.indent{margin-left:18pt}")


def particulars(e):
    """What Rule 6 of the OSH&WC (Central) Rules, 2026 asks an appointment letter to state, as far as the records hold it."""
    from people.models import FamilyMember
    from talent.models import JobDescription

    parent = FamilyMember.objects.filter(employee=e, relation__in=["father", "mother"]).order_by("relation", "id").first()
    d = JobDescription.objects.filter(designation=e.designation).first() if e.designation_id else None
    c = e.company
    cover = [n for n, on in (("Employees' Provident Fund", c.pf_code), ("Employees' State Insurance", c.esi_code)) if on]
    return {"birth_date": e.birth_date or "", "parent_name": parent.name if parent else "", "aadhaar": f"XXXX XXXX {e.aadhaar_last4}" if e.aadhaar_last4 else "", "lin": c.lin, "uan": f"ending {e.uan[-4:]}" if e.uan else "", "esi_number": f"ending {e.esi_number[-4:]}" if e.esi_number else "",
            "employment_type": e.category.get_employment_type_display(), "skill": e.designation.get_skill_display() if e.designation else "", "duties": (d.responsibilities if d else "") or (f"The work of a {e.designation}" if e.designation else ""), "social_security": f"{' and '.join(cover)}, within the wage limits of the law" if cover else "As the law requires"}


def context(employee=None, candidate=None, company=None, extra=None):
    today = timezone.localdate()
    c = {"date": f"{today:%d %B %Y}"}
    if employee:
        company = company or employee.company
        c |= {"employee_name": employee.name, "employee_code": employee.code, "designation": employee.designation or "", "department": employee.department or "", "site": employee.site, "grade": employee.grade or "",
              "joined_on": employee.joined_on, "left_on": employee.left_on or "", "manager": employee.manager.name if employee.manager else "", "category": employee.category, "probation_end": employee.probation_end or "", **particulars(employee)}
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


def template_for(key, company=None):
    """The company's own template wins over the general one."""
    rows = LetterTemplate.objects.filter(key=key, active=True).order_by("-version")
    return (rows.filter(company=company).first() if company else None) or rows.filter(company__isnull=True).first()


def issue(key, *, employee=None, candidate=None, company=None, user=None, extra=None, draft=False, restricted=False, tell=None):
    t = template_for(key, company or (employee.company if employee else None))
    if not t:
        raise Problem(f"There is no active letter template called “{key}”. Add one under Letter templates.")
    ctx = context(employee, candidate, company, extra)
    html, _ = fill(clean_html(t.body), ctx)
    subject = unescape(fill(t.subject, ctx)[0])  # escaped again where it is shown
    with atomic():
        n = Letter.objects.create(template=t, employee=employee, candidate=candidate, number=f"TMP{timezone.now().timestamp()}", subject=subject, html=html, look=t.look, status="draft" if draft else "issued",
                                  issued_at=None if draft else timezone.now(), created_by=user, restricted=restricted)
        n.number = f"L{timezone.localdate():%y%m}-{n.pk:06d}"
        n.save()
    if not draft and employee and not restricted:
        from .notify import notify, users_of

        title, body = tell or (f"New letter: {subject}", "Open it to read or download it.")
        notify(users_of([employee]), title, body, f"/letter/{n.pk}", "letter")
    return n


def sign(letter, user, name):
    """Records who signed, when, and a hash of the text, so that a later change can be detected."""
    if letter.status != "issued":
        raise Problem("Only an issued letter can be signed.")
    letter.signed_by, letter.signature_name, letter.status = user, name, "signed"
    letter.signature_hash, letter.signed_at = digest(letter), timezone.now()
    letter.save()
    signed(letter)


def signed_on_paper(letter, doc, user):
    """The scan of the signed print-out completes the letter just as a signature online does."""
    if letter.status != "issued":
        raise Problem("Only an issued letter that is not signed yet can take a signed copy.", code=409)
    letter.signed_copy, letter.signed_by, letter.status, letter.signed_at = doc, user, "signed", timezone.now()
    letter.save()
    type(doc).objects.filter(pk=doc.pk).update(owner_resource="letters", owner_id=letter.pk, employee=letter.employee)
    signed(letter)


def signed(letter):
    """The signed appointment letter makes somebody a full member of staff."""
    from .access import users_with_role
    from .notify import notify, users_of

    e = letter.employee
    if not e or letter.template.key not in ("probation", "appointment"):
        return
    if letter.template.key == "appointment" and not e.appointed_on:
        e.appointed_on = timezone.localdate()
        e.save()
        notify(users_of([e, e.manager]), f"{e.name} is now a full member of staff", f"{e.designation or ''}, {e.site}", f"/r/employees/{e.pk}" if e.manager else "/", "letter")
    how = "On paper. Look at the scan once." if letter.signed_copy_id else "Signed online."
    # These letters show the salary, so only the HR head opens them; HR staff get the news with the person's record.
    notify(users_with_role("hr_head"), f"Signed: {letter.subject}, {e}", how, f"/letter/{letter.pk}", "letter")
    notify(users_with_role("hr_exec", e.company_id, e.site_id), f"Signed: {letter.subject}, {e}", "", f"/r/employees/{e.pk}", "letter")


def digest(letter):
    return hashlib.sha256(f"{letter.number}|{letter.subject}|{letter.html}|{letter.signature_name}".encode()).hexdigest()


def pdf(letter):
    from .exports import pdf_bytes

    subject = subject_of(letter)
    company = subject.company if subject else None
    head = f"<h1>{escape(company.legal_name or company.name)}</h1><p class=muted>{escape(company.address)}</p>" if company and clean_look(letter.look)["letterhead"] else ""
    sign_text = f"<p class=muted>Signed electronically by {escape(letter.signature_name)}. Check code {letter.signature_hash[:16]}.</p>" if letter.signature_hash else ""
    draft = "<p class=muted>DRAFT</p>" if letter.status == "draft" else ""
    return pdf_bytes(f"<style>{css(letter.look)}</style>{head}{draft}<p class=muted>{letter.number}</p><h2>{escape(letter.subject)}</h2>{letter.html}{sign_text}")


SAMPLE = {"employee_name": "Asha Example", "candidate_name": "Asha Example", "employee_code": "EX00001", "designation": "Site engineer", "department": "Projects", "site": "Example site", "grade": "S2", "manager": "Ravi Example", "category": "Staff", "joined_on": "1 January 2027", "joining_on": "1 January 2027", "expires_on": "20 December 2026", "probation_end": "30 June 2027",
          "confirmed_on": "1 July 2027", "left_on": "31 December 2027", "annual_ctc": "₹6,00,000", "birth_date": "5 May 1998", "parent_name": "Kumar Example", "aadhaar": "XXXX XXXX 1234", "uan": "ending 1234", "esi_number": "", "employment_type": "Permanent", "skill": "Skilled", "duties": "Plan and finish daily work safely", "social_security": "Employees' Provident Fund, within the wage limits of the law", "lin": "1-2345-6789-0",
          "salary_table": "<table><tr><th>Component</th><th>Monthly ₹</th><th>Yearly ₹</th></tr><tr><td>Basic</td><td>25,000</td><td>3,00,000</td></tr><tr><td>Other allowances</td><td>25,000</td><td>3,00,000</td></tr></table>"}


def sample_pdf(t, blank=False):
    """An invented person fills the template, or nobody: then the placeholders stay and the print can be corrected and scanned again."""
    from org.models import Company

    from .exports import pdf_bytes

    c = t.company or Company.objects.order_by("id").first()
    ctx = context(company=c) | SAMPLE
    body, subject = clean_html(t.body), escape(t.subject)
    if not blank:
        body = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: str(ctx.get(m.group(1), "")) if m.group(1) in RAW else escape(str(ctx.get(m.group(1), f"[{m.group(1).replace('_', ' ')}]"))), body)
        subject, _ = fill(t.subject, ctx)
    head = f"<h1>{escape(c.legal_name or c.name)}</h1><p class=muted>{escape(c.address)}</p>" if c and clean_look(t.look)["letterhead"] else ""
    return pdf_bytes(f"<style>{css(t.look)}</style>{head}<h2>{subject}</h2>{body}")


def reword(t, subject, body, user):
    """New words. Letters already issued keep the version they used."""
    body = clean_html(body)
    if len(re.sub(r"<[^>]+>|\s", "", body)) < 3 or not subject.strip():
        raise Problem("A letter needs a subject and a text.", "subject" if not subject.strip() else "body")
    with atomic():
        if Letter.objects.filter(template=t).exists():
            last = LetterTemplate.objects.filter(key=t.key).order_by("-version").first()
            new = LetterTemplate.objects.create(key=t.key, name=t.name, stage=t.stage, subject=subject.strip()[:200], body=body, look=t.look, company=t.company, version=last.version + 1, active=t.active, requires_signature=t.requires_signature, created_by=user)
            if t.active:
                t.active = False
                t.save()
            return new
        t.subject, t.body = subject.strip()[:200], body
        t.save()
    return t
