"""Forms that HR writes: which ones a joiner still owes, what is already known, and the signed print."""
import datetime

from django.utils import timezone
from django.utils.html import escape

from .conditions import match
from .models import CustomForm, FormSubmission

FILLS = {"employee_name", "employee_code", "designation", "department", "site", "joined_on", "birth_date", "parent_name", "aadhaar", "company", "gender", "marital_status", "address", "phone", "email", "date"}


def known(e):
    """Answers the company already has, so nobody types them again."""
    from .letters import context

    c = context(employee=e)
    c |= {"gender": e.get_gender_display() if e.gender != "not_stated" else "", "marital_status": e.get_marital_status_display() if e.marital_status != "not_stated" else "", "address": e.permanent_address, "phone": e.phone, "email": e.personal_email or e.work_email, "date": timezone.localdate()}
    return {k: (v.isoformat() if isinstance(v, datetime.date) else str(v or "")) for k, v in c.items()}


def owed(e):
    """The joining forms this person has not sent. A form counts for people who join on or after the day it was written."""
    if not e or e.status not in ("pre_joining", "active") or e.contractor_id:
        return []
    sent = set(FormSubmission.objects.filter(employee=e).exclude(status__in=["rejected", "withdrawn", "cancelled"]).values_list("form", flat=True))
    return [f for f in CustomForm.objects.filter(active=True, at_joining=True).exclude(pk__in=sent) if e.joined_on >= timezone.localdate(f.created_at) and match(e, f.applies_to)]


def waiting(form):
    """People who still owe this form."""
    from people.models import Employee

    if not form.active or not form.at_joining:
        return []
    sent = FormSubmission.objects.filter(form=form).exclude(status__in=["rejected", "withdrawn", "cancelled"]).values("employee")
    rows = Employee.objects.filter(status__in=["pre_joining", "active"], contractor__isnull=True, joined_on__gte=timezone.localdate(form.created_at)).exclude(pk__in=sent).select_related("company", "category", "grade", "department")[:500]
    return [e for e in rows if match(e, form.applies_to)]


def remind(today):
    from people.models import Employee

    from .notify import notify, users_of

    n = 0
    for e in Employee.objects.filter(status__in=["pre_joining", "active"], joined_on__in=[today - datetime.timedelta(days=d) for d in (-3, 1, 7, 14, 28)]):
        names = [f.name for f in owed(e)]
        if names:
            notify(users_of([e]), f"{len(names)} forms are waiting for you" if len(names) > 1 else f"Please fill in: {names[0]}", "; ".join(names), "/forms", "task")
            n += 1
    return n


def show(value, kind):
    if value in (None, ""):
        return ""
    if kind == "bool":
        return "Yes" if value else "No"
    if kind == "date":
        try:
            return f"{datetime.date.fromisoformat(str(value)):%d %B %Y}"
        except ValueError:
            return str(value)
    return "Attached" if kind == "file" else str(value)


def pdf(s):
    """The form as it was sent, ready to sign, attest and file."""
    from .exports import pdf_bytes

    e, rows = s.employee, ""
    for q in s.questions or s.form.fields:
        rows += f"<tr><td colspan=2><strong>{escape(q['label'])}</strong></td></tr>" if q["type"] == "note" else f"<tr><td style='width:42%'>{escape(q['label'])}</td><td>{escape(show(s.answers.get(q['key']), q['type'])).replace(chr(10), '<br>')}</td></tr>"
    signed = f"<p>Signed online by {escape(s.signed_name)} on {timezone.localtime(s.signed_at):%d %B %Y at %H:%M}.</p>" if s.signed_at else ""
    lines = "<table style='margin-top:26pt'><tr><td>Place and date</td><td>Signature of the employee</td><td>For the employer</td></tr><tr><td style='height:34pt'></td><td></td><td></td></tr></table>" if s.form.signature else ""
    return pdf_bytes(f"<h1>{escape(s.form.name)}</h1><p class=muted>{escape(s.form.basis)}</p><p>{escape(e.company.legal_name or e.company.name)}. {escape(e.name)}, {escape(e.code)}. Version {s.version} of the form.</p><table>{rows}</table>{signed}{lines}")
