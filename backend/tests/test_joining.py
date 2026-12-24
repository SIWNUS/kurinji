"""From the accepted offer to a full member of staff, the letters that go with it, templates read from scans, and forms HR writes."""

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

from core import letter_import as li
from core.dates import DAY
from core.models import CustomForm, Document, Letter, LetterTemplate, Notification, User
from people import services
from people.models import BankAccount, EmergencyContact, Employee, FamilyMember
from talent import joining
from talent.models import Application, Candidate, Offer

from .conftest import png
from .test_talent import apply, interviewed, job, offer_for, simple  # noqa: F401

pytestmark = [pytest.mark.django_db(databases=["default", "practice"]), pytest.mark.usefixtures("fresh")]
DETAILS = {"birth_date": "1998-05-05", "gender": "female", "marital_status": "single", "parent_name": "Kumar Example", "parent": "father", "permanent_address": "1 Lake Road, Chennai 600001", "emergency_name": "Kumar Example", "emergency_relation": "Father", "emergency_phone": "9000000011", "pan": "abcde1234f", "aadhaar_last4": "1234",
           "uan": "1000 0000 1234", "bank_name": "Example Bank", "account_holder": "Asha Example", "account_number": "123456789012", "ifsc": "EXAM0001234"}


@pytest.fixture
def accepted(web, w, rec, job, ok, simple, today):  # noqa: F811
    _, a = apply(rec, job, "Asha")
    interviewed(a)
    rec.send("post", f"r/applications/{a['id']}/do/move/", {"stage": "selected"})
    o = offer_for(rec, w, a, today)
    ok("offers", o["id"])
    rec.send("post", f"r/offers/{o['id']}/do/send/")
    o = Offer.objects.get(pk=o["id"])
    o.cand = web(User.objects.get(candidate=o.application.candidate))
    o.cand.send("post", f"r/offers/{o.pk}/do/accept/", {"name": "Asha"})
    return o


def papers(o, rec):
    from org.models import DocumentType

    for t in DocumentType.objects.filter(mandatory=True).exclude(category__in=["contractor", "medical"]):
        f = o.cand.post("/api/files/", {"file": png("x.png")}).json()
        d = o.cand.send("post", "r/candidate-documents/", {"candidate": o.application.candidate_id, "type": t.pk, "file": f["id"]})
        last = rec.send("post", f"r/candidate-documents/{d['id']}/do/verify/")
    return last


def test_a_candidate_uploads_a_paper_without_naming_anybody(web, w):
    from core.models import Role
    from org.models import DocumentType
    from talent import flows, joining
    from talent.models import Candidate

    t = DocumentType.objects.create(code="ZR", name="School certificate", mandatory=True)
    c = Candidate.objects.create(name="Asha", email="paper@example.com")
    me = web(flows.candidate_user(c))
    assert Role.objects.filter(key="candidate").exists()
    assert me.get("/api/r/candidate-documents/meta/").json()["emp_field"] == "candidate"
    assert any(x["id"] == t.pk for x in me.get("/api/r/document-types/options/").json())
    f = me.post("/api/files/", {"file": scan()}).json()
    d = me.send("post", "r/candidate-documents/", {"type": t.pk, "file": f["id"]})
    assert c.documents.get().pk == d["id"] and t.pk not in [x["id"] for x in joining.papers(c)]
    c.documents.update(status="rejected")
    assert (t.pk, True) in [(x["id"], x["again"]) for x in joining.papers(c)]


def test_the_staff_record_makes_itself(accepted, web, rec, w, today, mailoutbox):
    o = accepted
    assert o.cand.read("home/candidate/")["joining"] is True
    v = rec.send("post", "r/verifications/", {"application": o.application_id, "kind": "employment", "contact": "Old employer"})
    left = rec.read(f"offers/{o.pk}/missing/")
    assert left["waiting"] and len(left["missing"]) == 5 and {x["who"] for x in left["missing"]} == {"us", "candidate"}  # details, three papers, one check
    o.cand.send("post", "joining/", {**DETAILS, "account_number": "12"}, want=400)
    o.cand.send("post", "joining/", {**DETAILS, "birth_date": ""}, want=400)
    assert o.cand.send("post", "joining/", DETAILS, want=200)["code"] == ""
    c = Candidate.objects.get(pk=o.application.candidate_id)
    shown = o.cand.read("joining/")["values"]
    assert shown["account_number"].endswith("9012") and "•" in shown["account_number"] and shown["pan"].endswith("234F") and "1234567" not in str(shown)
    o.cand.send("post", "joining/", {**shown, "blood_group": "O+"}, want=200)  # masked values come back unchanged
    assert joining.load(c)["account_number"] == "123456789012" and joining.load(c)["blood_group"] == ""
    from django.db import connection

    with connection.cursor() as q:
        q.execute("select joining from talent_candidate where id=%s", [c.pk])
        assert "123456789012" not in q.fetchone()[0]
    rec.send("get", "joining/", want=404)
    papers(o, rec)
    assert not Employee.objects.filter(first_name="Asha").exists()
    mailoutbox.clear()
    said = rec.send("post", f"r/verifications/{v['id']}/do/clear/", {"findings": "Fine"})
    e = Employee.objects.get(first_name="Asha")
    assert e.code in said["detail"] and e.status == "pre_joining" and e.pan == "ABCDE1234F" and e.uan == "100000001234" and e.blood_group == "O+" and e.probation_end
    assert BankAccount.objects.get(employee=e).account_number == "123456789012" and FamilyMember.objects.get(employee=e).relation == "father" and EmergencyContact.objects.filter(employee=e).count() == 1
    assert Application.objects.get(pk=o.application_id).stage == "hired" and not Candidate.objects.get(pk=c.pk).joining
    n = Letter.objects.get(employee=e)
    assert n.template.key == "probation" and n.status == "issued" and "Kumar Example" in n.html and "XXXX XXXX 1234" in n.html and "Category of skill" in n.html and "100000001234" not in n.html
    mail = next(m for m in mailoutbox if "You are selected" in m.subject)
    assert e.code in mail.body and "/forgot" in mail.body and f"/letter/{n.pk}" in mail.body
    # The new colleague signs in and signs.
    me = web(User.objects.get(employee=e))
    names = [a["name"] for a in me.read(f"r/letters/{n.pk}/")["_actions"]]
    assert {"sign", "upload-signed"} <= set(names)
    me.send("post", f"r/letters/{n.pk}/do/sign/", {"name": "Asha Example"})
    n.refresh_from_db()
    e.refresh_from_db()
    assert n.status == "signed" and n.signed_at and not e.appointed_on  # selected, not yet appointed


def test_probation_ends_in_an_appointment_letter_signed_on_paper(web, w, hr, head, today, mailoutbox, simple):  # noqa: F811
    boss = w.employee()
    e = w.employee(manager=boss, joined=today - 180 * DAY, probation_end=today - DAY, status="active", confirmed_on=None, work_email="e@example.com")
    slow, going, old, soon = (w.employee(joined=today - 200 * DAY, probation_end=end, status="active", confirmed_on=None) for end in (today - DAY, today - DAY, today - 60 * DAY, today))
    from people.models import ProbationReview
    from separation.models import ExitCase

    ProbationReview.objects.create(employee=slow, due=today, decision="extend", extend_to=today + 60 * DAY, status="pending")
    ExitCase.objects.create(employee=going, status="pending")
    u = w.user(e, "employee")
    User.objects.filter(pk=u.pk).update(email="e@example.com")
    me = web(u)
    w.user(boss, "manager", "employee")
    mailoutbox.clear()
    assert services.confirm_due(today) == 1 and services.confirm_due(today) == 0
    e.refresh_from_db()
    assert e.confirmed_on == today and not any(Employee.objects.get(pk=x.pk).confirmed_on for x in (slow, going, old, soon))
    n = Letter.objects.get(employee=e)
    assert n.template.key == "appointment" and "full member of staff" in n.html
    assert any("You are accepted" in m.subject and f"/letter/{n.pk}" in m.body for m in mailoutbox)
    assert Notification.objects.filter(title__startswith="Not confirmed").exists()
    f = me.post("/api/files/", {"file": png("signed.png")}).json()
    me.send("post", f"r/letters/{n.pk}/do/upload-signed/", {"file": f["id"]})
    n.refresh_from_db()
    e.refresh_from_db()
    assert n.status == "signed" and n.signed_copy_id == f["id"] and e.appointed_on == timezone.localdate()
    assert head.get(f"/api/files/{f['id']}/").status_code == 200 and hr.get(f"/api/files/{f['id']}/").status_code == 404 and web(w.user(slow, "employee")).get(f"/api/files/{f['id']}/").status_code == 404
    assert Notification.objects.filter(title__contains="is now a full member of staff").count() == 2


def test_unsigned_letters_are_asked_for_again(w, today):
    from core.letters import issue

    e = w.employee(status="active")
    w.user(e, "employee")
    n = issue("probation", employee=e)
    Letter.objects.filter(pk=n.pk).update(issued_at=timezone.now() - 7 * DAY)
    Notification.objects.all().delete()
    assert services.remind_unsigned(timezone.localdate()) == 1 and Notification.objects.get().title.startswith("Please sign")


# ---------------------------------------------------------------- templates from existing letters

TEXT = ["Vanam Example Limited", "", "Date: 12 March 2026", "Dear Ms. Asha Kumar,", "We are pleased to appoint you as Site Engineer in our company with", "effect from 1 April 2026. Your cost to company is Rs. 6,00,000 per", "annum. You will be on probation until 30 September 2026.",
        "Asha Kumar will report to the head of the department.", "For Vanam Example Limited"]


def scan():
    im = Image.new("RGB", (1240, 1000), "white")
    d, y = ImageDraw.Draw(im), 60
    font = ImageFont.truetype("LiberationSans-Regular.ttf", 28)
    for i, line in enumerate(TEXT):
        x = 620 - d.textlength(line, font=font) / 2 if i == 0 else 100
        d.text((x, y), line, fill="black", font=font)
        y += 38 if i in (4, 5) else 80
    b = io.BytesIO()
    im.save(b, "PNG")
    return SimpleUploadedFile("old-letter.png", b.getvalue(), "image/png")


def test_a_scanned_letter_becomes_a_template(web, w, rec, head, today):
    rec.send("post", "letter-import/", {"file": 1}, want=403)
    assert ["probation", "Selection and probation letter"] in head.get("/api/letter-import/").json()["kinds"]
    f = head.post("/api/files/", {"file": scan()}).json()
    r = head.send("post", "letter-import/", {"file": f["id"]}, want=200)
    words = {x["words"]: x["place"] for x in r["found"]}
    assert words["Asha Kumar"] == "employee_name" and words["Site Engineer"] == "designation" and words["Vanam Example Limited"] == "company"
    assert words["12 March 2026"] == "date" and words["1 April 2026"] == "joined_on" and words["30 September 2026"] == "probation_end" and words["Rs. 6,00,000"] == "annual_ctc"
    assert 'class="center"' in r["html"] and "company with effect from" in r["html"] and "sure" in r["note"]  # the wrapped lines are one paragraph again
    head.send("put", "letter-import/", {"file": f["id"], "html": r["html"], "swaps": [{"words": "x", "place": "nonsense"}], "name": "Plant letter"}, want=400)
    old = LetterTemplate.objects.get(key="appointment", active=True)
    out = head.send("put", "letter-import/", {"file": f["id"], "html": r["html"], "swaps": r["found"], "key": "appointment", "company": w.company.pk, "look": {"font": "times", "colour": "#102030", "letterhead": False}}, want=200)
    t = LetterTemplate.objects.get(pk=out["id"])
    assert "Asha" not in t.body and t.body.count("{{ employee_name }}") == 2 and "{{ joined_on }}" in t.body and t.version == 2 and t.active and not Document.objects.filter(pk=f["id"]).exists()
    old.refresh_from_db()
    assert old.active  # other companies keep the general one
    from core.letters import issue, template_for

    e = w.employee()
    n = issue("appointment", employee=e, extra={"annual_ctc": "₹5,00,000"})
    assert n.template == t and e.name in n.html and n.look["font"] == "times" and template_for("appointment") == old
    assert head.read(f"letters/{n.pk}/pdf/")[:4] == b"%PDF" and head.read(f"letter-templates/{t.pk}/")[:4] == b"%PDF" and head.read(f"letter-templates/{t.pk}/?blank")[:4] == b"%PDF"
    # Font and colour change without a new version; words make one.
    head.send("patch", f"r/letter-templates/{t.pk}/", {"look": {"font": "serif", "colour": "#ff0000;}body{display:none", "size": 99}})
    t.refresh_from_db()
    n.refresh_from_db()
    assert t.look["font"] == "serif" and t.look["colour"] == "#1d1b2e" and t.look["size"] == 14 and n.look["font"] == "times"
    x = head.send("post", f"letter-templates/{t.pk}/", {"subject": "Appointment", "body": "<p onclick='x'>Welcome {{ employee_name }}</p><script>1</script>"}, want=200)
    new = LetterTemplate.objects.get(pk=x["id"])
    t.refresh_from_db()
    assert new.version == 3 and new.active and not t.active and new.body == "<p>Welcome {{ employee_name }}</p>" and new.company == w.company


def test_word_pdf_and_reprinted_templates_are_read(w, head):
    from docx import Document as Word
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    from core.exports import pdf_bytes

    d, b = Word(), io.BytesIO()
    d.add_heading("Letter of transfer", 1)
    p = d.add_paragraph("Dear ")
    p.add_run("Mr. Ravi Shankar").bold = True
    d.add_paragraph("Employee Code: VEL00012").alignment = WD_ALIGN_PARAGRAPH.RIGHT
    d.add_paragraph("First point", style="List Bullet")
    d.add_paragraph("Second point", style="List Bullet")
    t = d.add_table(1, 2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Basic", "25000"
    d.save(b)
    f = head.post("/api/files/", {"file": SimpleUploadedFile("x.docx", b.getvalue())}).json()
    r = head.send("post", "letter-import/", {"file": f["id"]}, want=200)
    assert "<h2>Letter of transfer</h2>" in r["html"] and "<strong>Mr. Ravi Shankar</strong>" in r["html"] and r["html"].count("<li>") == 2 and "<td>Basic</td>" in r["html"] and 'class="right"' in r["html"]
    assert {"words": "Ravi Shankar", "place": "employee_name"} in r["found"] and {"words": "VEL00012", "place": "employee_code"} in r["found"]
    body = pdf_bytes("<h1>Notice</h1><p>Dear {{ employee_name }}, your last day is {{ left_on }}. Please hand over your work and your tools before you go, and sign the list.</p>")
    f = head.post("/api/files/", {"file": SimpleUploadedFile("x.pdf", body)}).json()
    r = head.send("post", "letter-import/", {"file": f["id"]}, want=200)
    assert "{{ employee_name }}" in r["html"] and "{{ left_on }}" in r["html"]
    assert li.tidy_marks("{{employee name}} and {{ joined_0n }} and {{ whatever else }}") == "{{ employee_name }} and {{ joined_on }} and {{ whatever else }}"
    assert li.put("<p>Asha &amp; Co, Asharam, <strong>Asha</strong></p>", [{"words": "Asha", "place": "employee_name"}]) == "<p>{{ employee_name }} &amp; Co, Asharam, <strong>{{ employee_name }}</strong></p>"


# ---------------------------------------------------------------- forms


def test_hr_writes_changes_and_collects_joining_forms(web, w, hr, head, today):
    CustomForm.objects.update(active=False)
    f = head.send("post", "r/forms/", {"name": "Locker", "at_joining": True, "signature": True, "basis": "Site rule 4", "fields": [{"key": "n", "label": "Name", "type": "text", "required": True, "fill": "employee_name"}, {"key": "i", "label": "Read this", "type": "note"}, {"key": "p", "label": "Photo", "type": "file"}, {"key": "k", "label": "Kind", "type": "choice", "options": ["A", "B"]}]})
    head.send("post", "r/forms/", {"name": "Bad", "fields": [{"key": "n", "label": "x", "type": "text", "fill": "password"}]}, want=400)
    old = w.employee(joined=today - 30 * DAY)
    e = w.employee(joined=timezone.localdate(), status="active")
    me = web(w.user(e, "employee"))
    mine = me.read("forms/owed/")
    assert [x["name"] for x in mine["owed"]] == ["Locker"] and mine["known"]["employee_name"] == e.name and not web(w.user(old, "employee")).read("forms/owed/")["owed"]
    assert head.read(f"r/forms/{f['id']}/")["waiting"] == 1
    doc = me.post("/api/files/", {"file": png("p.png")}).json()
    send = {"form": f["id"], "employee": e.pk, "answers": {"n": e.name, "k": "A", "p": doc["id"]}}
    me.send("post", "r/form-submissions/", send, want=400)  # not signed
    s = me.send("post", "r/form-submissions/", {**send, "signed_name": e.name})
    assert not me.read("forms/owed/")["owed"] and hr.get(f"/api/files/{doc['id']}/").status_code == 200
    head.send("patch", f"r/forms/{f['id']}/", {"fields": [{"key": "n", "label": "Name in capitals", "type": "text"}]})
    assert CustomForm.objects.get(pk=f["id"]).version == 2
    row = hr.read(f"r/form-submissions/{s['id']}/")
    assert row["version"] == 1 and row["questions"][0]["label"] == "Name"  # the old answer keeps the old questions
    assert me.read(f"form-submissions/{s['id']}/pdf/")[:4] == b"%PDF"


def test_the_official_starting_forms_are_there(w, today):
    from core import forms

    e = w.employee(joined=timezone.localdate(), status="active")
    names = [f.name for f in forms.owed(e)]
    assert len(names) == 3 and any("Form III" in n for n in names)
    g = CustomForm.objects.get(name__contains="Form III")
    assert "rule 32" in g.basis and {q["key"] for q in g.fields} >= {"name", "parent", "born", "religion", "retires", "n1_share", "witness"}

