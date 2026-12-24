"""Blueprint sections 1 to 6: manpower, recruitment, offers, onboarding, probation and contracts, through the screens' endpoints."""
import datetime

import pytest
from django.core.cache import cache
from django.utils import timezone

from core.dates import DAY

from .conftest import place, png

pytestmark = [pytest.mark.django_db(databases=["default", "practice"]), pytest.mark.usefixtures("fresh")]
D = datetime.date


def test_manpower_plan_vacancies_and_forecast(web, w, hr, head, today):
    from core.dates import tax_year

    year = tax_year(today)
    for _ in range(3):
        w.employee()
    p = head.send("post", "r/headcount-plans/", {"year": year, **place(w), "approved": 5, "salary_budget": 1800000, "recruitment_budget": 50000, "overtime_budget_hours": 40, "training_budget": 20000})
    from org.models import Position

    k = {x["key"]: x for x in head.read("kpis/")["kpis"]} if isinstance(head.read("kpis/"), dict) else {x["key"]: x for x in head.read("kpis/")}
    from org.models import HeadcountPlan

    HeadcountPlan.objects.filter(pk=p["id"]).update(status="approved")
    cache.clear()
    d = head.read(f"dashboards/manpower/?company={w.company.pk}")
    cards = {c["label"]: c["value"] for c in d["cards"]}
    assert 5 in [int(v) for v in cards.values() if isinstance(v, int | float)] and 2 in [int(v) for v in cards.values() if isinstance(v, int | float)], cards  # 5 approved, 3 at work, 2 open
    assert any("site" in c["title"].lower() for c in d["charts"]), [c["title"] for c in d["charts"]]
    assert "manpower_utilization" in k
    f = head.read("forecast/")
    assert f and "reorder" not in str(f)
    n = head.send("post", "r/headcount-plans/do/copy-year/", {"from_year": year, "to_year": "2031-32", "growth": 20})
    assert n and HeadcountPlan.objects.get(year="2031-32").approved == 6
    assert Position.objects.count() >= 0


def test_requisition_opens_a_position_and_a_replacement(web, w, hr, ok, today):
    from talent.models import Job, Requisition

    boss = w.employee()
    m = web(w.user(boss, "manager", "employee"))
    leaver = w.employee(manager=boss)
    a = m.send("post", "r/requisitions/", {"title": "Extra fitter", **place(w), "openings": 2, "reason": "additional", "justification": "New line"})
    b = m.send("post", "r/requisitions/", {"title": "Fitter", **place(w), "openings": 1, "reason": "replacement", "replaces": leaver.pk, "justification": "Left"})
    steps = m.read(f"r/requisitions/{a['id']}/")["_workflow"]
    assert [s["name"] for s in steps[0]["steps"]] == ["Department head", "HR", "Finance", "Management"]
    ok("requisitions", a["id"])
    ok("requisitions", b["id"])
    assert Job.objects.filter(requisition=a["id"]).get().openings == 2
    assert Requisition.objects.get(pk=b["id"]).replaces == leaver


@pytest.fixture
def job(w):
    from talent.models import Job

    return Job.objects.create(title="Fitter", slug="fitter", company=w.company, site=w.site, department=w.department, body="Fit pipes.", status="open", external=True, internal=True, openings=1, skills=["welding", "piping"], min_experience=2)


def apply(rec, job, name, **kw):
    c = rec.send("post", "r/candidates/", {"name": name, "email": f"{name.lower()}@example.com", "phone": "9000000001", "source": "direct", "skills": ["welding"], "experience_years": 3, **kw})
    return c, rec.send("post", "r/applications/", {"job": job.pk, "candidate": c["id"]})


def interviewed(app, but=()):
    """All four rounds passed, which “Selected” needs."""
    from talent.models import Exam, ExamSitting, Interview

    now, key = timezone.now(), app["id"]
    if "exam" not in but:
        exam, _ = Exam.objects.get_or_create(title="Theory", status="approved")
        ExamSitting.objects.create(application_id=key, exam=exam, status="finished", open_until=now, finished_at=now, score=80, passed=True)
    for r in ("technical", "onsite", "hr"):
        if r not in but:
            Interview.objects.create(application_id=key, round=r, starts_at=now - DAY, status="completed", result="passed")


def test_recruitment_from_screening_to_selection(web, w, rec, job, today, mailoutbox):
    from talent.models import Application

    jd = rec.send("post", "r/job-descriptions/", {"title": "Fitter", "summary": "Fits pipes", "responsibilities": "Fit", "requirements": "ITI", "skills": ["welding"], "min_experience": 2})
    assert rec.read(f"r/job-descriptions/{jd['id']}/")["requirements"] == "ITI"
    agency = rec.send("post", "r/agencies/", {"name": "Good Hands", "fee_percent": 8})
    _, a = apply(rec, job, "Arun", source="agency", agency=agency["id"])
    _, b = apply(rec, job, "Bina")
    rec.send("post", f"r/applications/{a['id']}/do/screen/", {"eligible": True, "note": "Has the certificate"})
    assert Application.objects.get(pk=a["id"]).stage == "screening"
    rec.send("post", f"r/applications/{a['id']}/do/move/", {"stage": "shortlisted"})
    interviewed(a, but=["hr"])
    panel = w.employee()
    interviewer = web(w.user(panel, "employee"))
    iv = rec.send("post", "r/interviews/", {"application": a["id"], "round": "hr", "starts_at": (timezone.now() + DAY).isoformat(), "minutes": 30, "mode": "in_person", "place": "Office", "panel": [panel.pk]})
    assert interviewer.read(f"r/interviews/{iv['id']}/")["place"] == "Office"  # the panel member sees it
    s = interviewer.send("post", "r/scorecards/", {"interview": iv["id"], "recommendation": "strong_yes", "scores": {"Knowledge": 5, "Safety": 4}, "salary_discussion": "Asks 4 lakh"})
    assert float(rec.read(f"r/scorecards/{s['id']}/")["average"]) == 4.5
    t = rec.send("post", "r/candidate-assessments/", {"application": a["id"], "name": "Welding test", "taken_on": str(today), "score": 80, "max_score": 100, "pass_score": 60})
    assert t["id"]
    rec.send("post", f"r/applications/{b['id']}/do/move/", {"stage": "shortlisted"})
    both = rec.read(f"compare/?ids={a['id']},{b['id']}")
    assert {x["name"] for x in both} == {"Arun", "Bina"} and both[0]["skills_match"] == ["welding"] and both[0]["skills_missing"] == ["piping"]
    rec.send("post", f"r/interviews/{iv['id']}/do/pass/")
    assert Application.objects.get(pk=a["id"]).stage == "selected"  # the last round moves the candidate by itself
    mailoutbox.clear()
    rec.send("post", f"r/applications/{b['id']}/do/reject/", {"reason": "experience", "note": "Try next year", "keep": True, "tell": True})
    x = Application.objects.get(pk=b["id"])
    assert x.stage == "rejected" and x.rejection_reason == "experience" and x.candidate.talent_pool and any("bina@example.com" in m.to for m in mailoutbox)
    rec.send("post", f"r/applications/{b['id']}/do/reject/", {"reason": "skills"}, want=409)  # it is finished
    assert [c["name"] for c in rec.read("r/candidates/?talent_pool=true")["results"]] == ["Bina"]
    assert rec.read("r/candidates/?q=Arun")["count"] == 1
    lanes = {x["key"]: x["count"] for x in rec.read(f"pipeline/?job={job.pk}")}
    assert lanes["selected"] == 1 and lanes["rejected"] == 1
    cost = rec.send("post", "r/recruitment-costs/", {"job": job.pk, "agency": agency["id"], "kind": "agency_fee", "amount": 24000, "date": str(today), "invoice_number": "GH-1"})
    assert cost["id"]
    d = rec.read("dashboards/recruitment/")
    assert d["cards"] and len(d["charts"]) >= 2


def test_internal_jobs_and_referrals(web, w, job):
    from talent.models import Application

    e = w.employee(work_email="person@example.com")
    me = web(w.user(e, "employee"))
    board = me.read("job-board/")
    rows = board["jobs"] if isinstance(board, dict) else board
    assert [j["title"] for j in rows] == ["Fitter"]
    me.send("post", "job-board/", {"job": job.pk})
    me.send("post", "job-board/", {"job": job.pk, "refer": {"name": "Friend", "email": "friend@example.com", "phone": "9000000009", "agreed": True}, "name": "Friend", "email": "friend@example.com", "phone": "9000000009", "agreed": True})
    got = {a.candidate.source for a in Application.objects.filter(job=job)}
    assert got == {"internal", "referral"}
    assert Application.objects.get(candidate__source="referral").candidate.referred_by == e


def offer_for(rec, w, app, today, **kw):
    return rec.send("post", "r/offers/", {"application": app["id"], "designation": w.designation.pk, "grade": w.grade.pk, "category": w.monthly.pk, "structure": w.structure.pk, "annual_ctc": 480000, "joining_on": str(today + 10 * DAY), "expires_on": str(today + 5 * DAY), **kw})


@pytest.fixture
def simple(w):
    from payroll.models import SalaryComponent, StructureLine

    for i, (code, calc, amount) in enumerate((("BASIC", "percent_ctc", 50), ("SPECIAL", "balance", 0))):
        StructureLine.objects.create(structure=w.structure, component=SalaryComponent.objects.get(code=code), calc=calc, amount=amount, order=i)


def test_offer_revision_acceptance_and_checks(web, w, rec, hr, job, ok, simple, today):
    from core.models import Checklist, User
    from org.models import DocumentType
    from talent.models import Offer

    _, a = apply(rec, job, "Arun")
    interviewed(a)
    for s in ("shortlisted", "onsite", "selected"):
        rec.send("post", f"r/applications/{a['id']}/do/move/", {"stage": s})
    o = offer_for(rec, w, a, today)
    assert rec.read(f"r/offers/{o['id']}/")["breakup"]  # the salary proposal shows each component
    ok("offers", o["id"])
    rec.send("post", f"r/offers/{o['id']}/do/revise/", {"annual_ctc": 500000, "expires_on": str(today + 6 * DAY)})
    new = Offer.objects.get(application=a["id"], version=2)
    assert new.revises_id == o["id"] and new.annual_ctc == 500000
    ok("offers", new.pk)
    rec.send("post", f"r/offers/{new.pk}/do/send/")
    new.refresh_from_db()
    assert new.letter_id and rec.read(f"letters/{new.letter_id}/pdf/")[:4] == b"%PDF"
    cand = web(User.objects.get(candidate=new.application.candidate))
    cand.send("post", f"r/offers/{new.pk}/do/accept/", {"name": "Arun"})
    new.refresh_from_db()
    assert new.response == "accepted" and new.accepted_name == "Arun" and new.responded_at
    assert Checklist.objects.filter(candidate=new.application.candidate, kind="pre_joining").exists()
    rec.send("post", f"r/offers/{new.pk}/do/confirm-date/", {"joining_on": str(today + 12 * DAY)})
    new.refresh_from_db()
    assert new.joining_on == today + 12 * DAY
    for kind in ("employment", "reference", "medical", "identity"):
        v = rec.send("post", "r/verifications/", {"application": a["id"], "kind": kind, "contact": "Old employer"})
        rec.send("post", f"r/verifications/{v['id']}/do/{'discrepancy' if kind == 'reference' else 'clear'}/", {"findings": "Dates checked"})
    f = cand.post("/api/files/", {"file": png("id.png")}).json()
    d = cand.send("post", "r/candidate-documents/", {"candidate": new.application.candidate_id, "type": DocumentType.objects.filter(category="identity").first().pk, "file": f["id"]})
    rec.send("post", f"r/candidate-documents/{d['id']}/do/verify/")
    assert cand.read(f"r/candidate-documents/{d['id']}/")["status"] == "verified"


def test_an_offer_can_be_withdrawn_or_declined(web, w, rec, job, ok, simple, today):
    from core.models import User
    from talent.models import Offer

    for name, how in (("Arun", "withdraw"), ("Bina", "decline")):
        _, a = apply(rec, job, name)
        interviewed(a)
        rec.send("post", f"r/applications/{a['id']}/do/move/", {"stage": "selected"})
        o = offer_for(rec, w, a, today)
        ok("offers", o["id"])
        rec.send("post", f"r/offers/{o['id']}/do/send/")
        if how == "withdraw":
            rec.send("post", f"r/offers/{o['id']}/do/withdraw-offer/", {"reason": "Position closed"})
        else:
            web(User.objects.get(candidate=Offer.objects.get(pk=o["id"]).application.candidate)).send("post", f"r/offers/{o['id']}/do/decline/", {"note": "Better offer"})
        assert Offer.objects.get(pk=o["id"]).response == {"withdraw": "withdrawn", "decline": "declined"}[how]


def test_onboarding_tasks_assets_and_policies(web, w, hr, head, today):
    from core.models import ChecklistItem, Letter, LetterTemplate
    from people.models import Employee

    boss = w.employee()
    e = w.employee(manager=boss, joined=today, status="pre_joining")
    hr.send("post", f"r/employees/{e.pk}/do/joined/")
    e = Employee.objects.get(pk=e.pk)
    assert e.status == "active"
    items = ChecklistItem.objects.filter(checklist__employee=e, checklist__kind="onboarding")
    titles = " ".join(items.values_list("title", flat=True)).lower()
    for word in ("induction", "safety", "email", "buddy", "bank"):
        assert word in titles, (word, titles)
    assert {"hr", "it", "ehs"} <= set(items.values_list("department", flat=True))
    asset = hr.send("post", "r/assets/", {"tag": "LAP-1", "name": "Laptop", "kind": "laptop", "company": w.company.pk, "value": 60000})
    al = hr.send("post", "r/asset-allocations/", {"employee": e.pk, "asset": asset["id"], "issued_on": str(today)})
    me = web(w.user(e, "employee"))
    me.send("post", f"r/asset-allocations/{al['id']}/do/acknowledge/")
    hr.send("post", "r/asset-allocations/", {"employee": boss.pk, "asset": asset["id"], "issued_on": str(today)}, want=400)  # it is with somebody
    t = LetterTemplate.objects.filter(key="appointment", active=True).get()
    hr.send("post", "r/letters/do/issue/", {"employee": e.pk, "template": t.pk})
    letter = Letter.objects.filter(employee=e, template=t).get()
    assert me.read(f"letters/{letter.pk}/pdf/")[:4] == b"%PDF"
    first = items.filter(status="open").first()
    head.send("post", f"r/checklist-items/{first.pk}/do/done/", {"remarks": "Done"})
    first.refresh_from_db()
    assert first.status == "done"
    d = hr.read("dashboards/onboarding/")
    assert d["cards"]


def test_bank_and_statutory_details_are_kept_encrypted_and_masked(w, hr):
    from django.db import connection

    from people.models import BankAccount

    e = w.employee(bank=False)
    b = hr.send("post", "r/bank-accounts/", {"employee": e.pk, "bank_name": "Test Bank", "account_holder": e.name, "account_number": "998877665544", "ifsc": "TEST0000002", "effective_from": "2026-01-01"})
    assert "998877665544" not in str(hr.read(f"r/bank-accounts/{b['id']}/")) and "5544" in str(hr.read(f"r/bank-accounts/{b['id']}/"))
    with connection.cursor() as c:
        c.execute(f"select account_number from {BankAccount._meta.db_table} where id=%s", [b["id"]])  # noqa: S608
        assert "998877665544" not in str(c.fetchone())
    r = hr.read(f"r/employees/{e.pk}/")
    assert "ABCDE1234F" not in str(r) and r["pan"].endswith("234F")


def test_probation_is_confirmed_extended_and_remembered(web, w, hr, ok, today):
    from core.models import Letter
    from people.models import Employee

    boss = w.employee()
    m = w.user(boss, "manager", "employee")
    a, b = (w.employee(manager=boss, joined=today - 170 * DAY, probation_end=today + 10 * DAY, status="active") for _ in range(2))
    x = web(m).send("post", "r/probation-reviews/", {"employee": a.pk, "due": str(today), "performance": 4, "conduct": 5, "attendance_rating": 4, "feedback": "Good", "decision": "confirm"})
    y = web(m).send("post", "r/probation-reviews/", {"employee": b.pk, "due": str(today), "performance": 2, "conduct": 3, "attendance_rating": 3, "feedback": "Needs time", "decision": "extend", "extend_to": str(today + 90 * DAY)})
    for r in (x, y):
        if web(m).read(f"r/probation-reviews/{r['id']}/")["status"] == "draft":
            web(m).send("post", f"r/probation-reviews/{r['id']}/do/submit/")
    ok("probation-reviews", x["id"], m)
    ok("probation-reviews", y["id"], m)
    a, b = Employee.objects.get(pk=a.pk), Employee.objects.get(pk=b.pk)
    assert a.confirmed_on and b.probation_end == today + 90 * DAY and not b.confirmed_on
    kinds = set(Letter.objects.filter(employee__in=[a, b]).values_list("template__key", flat=True))
    assert "appointment" in kinds and any("exten" in k for k in kinds), kinds
    assert hr.read(f"r/probation-reviews/?employee={b.pk}")["count"] == 1
    assert w.grade.probation_months == 6


def test_contracts_renewal_apprentices_and_nda(web, w, hr, ok, today):
    from core.models import LetterTemplate
    from people.models import Contract

    e = w.employee()
    c = hr.send("post", "r/contracts/", {"employee": e.pk, "kind": "fixed_term", "number": "FT-1", "start": str(today - 300 * DAY), "end": str(today + 20 * DAY), "terms": "Site work"})
    if Contract.objects.get(pk=c["id"]).status != "approved":
        ok("contracts", c["id"])
    hr.send("post", f"r/contracts/{c['id']}/do/renew/", {"start": str(today + 21 * DAY), "end": str(today + 386 * DAY), "terms": "One more year"})
    r = Contract.objects.get(renewal_of=c["id"])
    assert r.start == today + 21 * DAY
    if r.status != "approved":
        ok("contracts", r.pk)
    t = LetterTemplate.objects.filter(key__icontains="nda", active=True).first()
    n = hr.send("post", "r/contracts/", {"employee": e.pk, "kind": "nda", "start": str(today), **({"template": t.pk} if t else {})})
    if Contract.objects.get(pk=n["id"]).status != "approved":
        ok("contracts", n["id"])
    hr.send("post", f"r/contracts/{n['id']}/do/document/")
    a = hr.send("post", "r/contracts/", {"employee": e.pk, "kind": "apprenticeship", "start": str(today - 365 * DAY), "end": str(today), "trade": "Fitter", "registration_number": "AP-7"})
    if Contract.objects.get(pk=a["id"]).status != "approved":
        ok("contracts", a["id"])
    hr.send("post", f"r/contracts/{a['id']}/do/complete/", {"completed_on": str(today)})
    assert Contract.objects.get(pk=a["id"]).completed_on == today
