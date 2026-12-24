"""From an accepted offer to a member of staff. The candidate gives the missing details once; nobody types them again."""
import datetime
import json
import re

from django.utils import timezone

from core.db import atomic
from core.errors import Problem
from core.fields import mask

from .models import Offer

SECRET = ("pan", "uan", "esi_number", "account_number")
C = {"gender": [["female", "Female"], ["male", "Male"], ["other", "Other"], ["not_stated", "I prefer not to say"]], "marital_status": [["single", "Single"], ["married", "Married"], ["other", "Other"], ["not_stated", "I prefer not to say"]], "parent": [["father", "Father"], ["mother", "Mother"]]}
# group, name, type, label, required, help
FIELDS = [
    ("About you", "birth_date", "date", "Date of birth", True, ""), ("About you", "gender", "choice", "Gender", True, ""), ("About you", "marital_status", "choice", "Marital status", True, ""), ("About you", "spouse_name", "text", "Husband's or wife's name", False, "Only if married."),
    ("About you", "parent_name", "text", "Father's or mother's name", True, "The law asks for it in the appointment letter."), ("About you", "parent", "choice", "This is my", True, ""), ("About you", "blood_group", "text", "Blood group", False, ""),
    ("Where you live", "permanent_address", "longtext", "Permanent address with PIN code", True, ""), ("Where you live", "current_address", "longtext", "Present address, if different", False, ""),
    ("In an emergency", "emergency_name", "text", "Whom should we call?", True, ""), ("In an emergency", "emergency_relation", "text", "Relation to you", True, ""), ("In an emergency", "emergency_phone", "text", "Their phone", True, ""),
    ("Numbers for pay and law", "pan", "text", "PAN", False, "Without it, more tax must be deducted."), ("Numbers for pay and law", "aadhaar_last4", "text", "Last four digits of your Aadhaar", False, "Never the whole number."), ("Numbers for pay and law", "uan", "text", "UAN of your provident fund", False, "12 digits, if you had one in an earlier job."), ("Numbers for pay and law", "esi_number", "text", "ESI insurance number", False, "If you have one."),
    ("Your salary account", "bank_name", "text", "Bank", True, ""), ("Your salary account", "account_holder", "text", "Name on the account", True, ""), ("Your salary account", "account_number", "text", "Account number", True, ""), ("Your salary account", "ifsc", "text", "IFSC", True, "On your cheque or passbook."),
]


def load(c):
    return json.loads(c.joining) if c.joining else {}


def open_offer(c):
    return Offer.objects.filter(application__candidate=c, response="accepted").exclude(application__stage__in=["hired", "rejected", "withdrawn"]).select_related("application__job__company", "application__candidate", "designation").order_by("-id").first()


def show(c):
    have = load(c)
    values = {k: mask(v) if k in SECRET else v for k, v in have.items()}
    return {"fields": [{"group": g, "name": n, "type": t, "label": label, "required": r, "help": h, "options": C.get(n, [])} for g, n, t, label, r, h in FIELDS], "values": values, "done": bool(have)}


def save(c, data):
    old, out = load(c), {}
    if not open_offer(c):
        raise Problem("There is no accepted offer.", code=409)
    for _, n, t, label, required, _ in FIELDS:
        v = str(data.get(n) or "").strip()[:500]
        if n in SECRET and "•" in v:
            v = old.get(n, "")  # shown masked and not changed
        if required and not v:
            raise Problem(f"{label} is required.", n)
        if t == "choice" and v and v not in [k for k, _ in C[n]]:
            raise Problem("Choose one of the answers.", n)
        out[n] = v
    for n in ("pan", "ifsc"):
        out[n] = out[n].upper().replace(" ", "")
    for n in ("uan", "esi_number", "account_number"):
        out[n] = re.sub(r"[\s-]", "", out[n])
    for n, pattern, say in (("pan", r"[A-Z]{5}\d{4}[A-Z]", "A PAN looks like ABCDE1234F."), ("uan", r"\d{12}", "A UAN has 12 digits."), ("aadhaar_last4", r"\d{4}", "Enter only the last four digits."), ("account_number", r"\d{6,18}", "An account number has 6 to 18 digits."), ("ifsc", r"[A-Z]{4}0[A-Z0-9]{6}", "An IFSC looks like ABCD0123456."),
                            ("emergency_phone", r"[+\d][\d\s-]{9,16}", "Enter a phone number with at least 10 digits."), ("esi_number", r"\d{10,17}", "An ESI number has 10 to 17 digits.")):
        if out[n] and not re.fullmatch(pattern, out[n]):
            raise Problem(say, n)
    try:
        born = datetime.date.fromisoformat(out["birth_date"])
    except ValueError:
        raise Problem("Enter your date of birth.", "birth_date") from None
    if not 14 <= (timezone.localdate() - born).days / 365.25 <= 90:
        raise Problem("Check your date of birth.", "birth_date")
    c.joining = json.dumps(out)
    c.save()
    return advance(c)


def papers(c):
    """The mandatory documents that this candidate still has to upload: type and what to do."""
    from org.models import DocumentType

    have = {d.type_id: d.status for d in c.documents.order_by("id")}
    return [{"id": t.pk, "name": t.name, "again": t.pk in have} for t in DocumentType.objects.filter(mandatory=True, active=True).exclude(category__in=["contractor", "medical"]) if have.get(t.pk) not in ("verified", "submitted")]


def missing(offer):
    """What still stands between the acceptance and the staff record, in the words of the screens."""
    from org.models import DocumentType

    app, c, out = offer.application, offer.application.candidate, []
    if not c.joining:
        out.append(["candidate", "Personal details from the candidate"])
    have = {d.type_id: d.status for d in c.documents.order_by("id")}
    for t in DocumentType.objects.filter(mandatory=True, active=True).exclude(category__in=["contractor", "medical"]):
        if have.get(t.pk) != "verified":
            out.append(["us" if have.get(t.pk) == "submitted" else "candidate", f"{t.name}: {'to be checked by us' if have.get(t.pk) == 'submitted' else 'to be uploaded again' if have.get(t.pk) == 'rejected' else 'to be uploaded'}"])
    out += [["us", f"Background check: {v.get_kind_display().lower()}"] for v in app.verifications.filter(status__in=["pending", "discrepancy"])]
    return out


def advance(c):
    """Creates the staff record by itself as soon as nothing is missing. Returns the new employee, if there is one."""
    from . import flows, rounds

    offer = open_offer(c)
    if not offer or not rounds.option("create_staff_by_itself", True) or missing(offer):
        return None
    return flows.convert(offer, None)


def run(today):
    """Once a day: anybody complete is created, and for joiners of the next three days the gaps are listed to the recruiter."""
    from core.access import users_with_role
    from core.notify import notify

    n = 0
    for o in Offer.objects.filter(response="accepted", application__stage="offered").select_related("application__candidate", "application__job__recruiter", "created_by"):
        if advance(o.application.candidate):
            n += 1
        elif (o.joining_on - today).days in (3, 0):
            who = [u for u in {o.application.job.recruiter, o.created_by} if u] or users_with_role("recruiter")
            notify(who, f"{o.application.candidate} joins on {o.joining_on:%d %b}, but something is missing", "; ".join(x for _, x in missing(o)), f"/r/offers/{o.pk}", "recruitment")
    return n


def apply(e, c):
    """Copies what the candidate gave to the staff record, and removes the copy that is no longer needed."""
    from people.models import BankAccount, EmergencyContact, FamilyMember

    d = load(c)
    if not d:
        return
    with atomic():
        for n in ("gender", "marital_status", "blood_group", "permanent_address", "pan", "uan", "esi_number", "aadhaar_last4"):
            setattr(e, n, d.get(n) or getattr(e, n))
        e.birth_date, e.current_address = datetime.date.fromisoformat(d["birth_date"]), d.get("current_address") or d["permanent_address"]
        e.save()
        FamilyMember.objects.create(employee=e, name=d["parent_name"][:120], relation=d["parent"], dependent=False)
        if d.get("spouse_name"):
            FamilyMember.objects.create(employee=e, name=d["spouse_name"][:120], relation="spouse")
        EmergencyContact.objects.create(employee=e, name=d["emergency_name"][:120], relation=d["emergency_relation"][:40], phone=d["emergency_phone"][:20])
        BankAccount.objects.create(employee=e, bank_name=d["bank_name"][:120], account_holder=d["account_holder"][:150], account_number=d["account_number"], ifsc=d["ifsc"], effective_from=e.joined_on)
        c.joining = ""
        c.save()
