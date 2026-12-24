"""The four rounds before an offer, the watched exam, and the pause after a failed round or a declined offer."""
import base64
import datetime

import pytest
from django.utils import timezone

from core.dates import DAY, add_months
from core.errors import Problem
from core.models import AuditLog, Document, Notification, User
from talent import exams, rounds, screening
from talent.models import Application, ApplicationBlock, Candidate, Exam, ExamQuestion, ExamSitting, Interview, Job, Offer, Screening

from .test_ai import Fake, key  # noqa: F401
from .test_talent import apply, interviewed, job, offer_for, simple  # noqa: F401

pytestmark = [pytest.mark.django_db(databases=["default", "practice"]), pytest.mark.usefixtures("fresh")]


def shot(*who):
    return base64.b64encode(b"|".join(f"face:{x}".encode() for x in who) or b"wall").decode()


@pytest.fixture
def exam(w, job):  # noqa: F811
    e = Exam.objects.create(title="Fitting", asked=4, minutes=10, pass_percent=60, status="approved")
    for i in range(6):
        ExamQuestion.objects.create(exam=e, topic="Pipes" if i % 2 else "Safety", text=f"Question {i}", options=["right", "wrong a", "wrong b"], answer=1)
    job.exam = e
    job.save()
    return e


@pytest.fixture
def sitting(web, rec, job, exam):  # noqa: F811
    _, a = apply(rec, job, "Asha")
    rec.send("post", f"r/applications/{a['id']}/do/exam/", {"extra": 5})
    s = ExamSitting.objects.get(application=a["id"])
    s.cand = web(User.objects.get(candidate=s.application.candidate))
    return s


def do(s, what, want=200, **kw):
    r = s.cand.post(f"/api/exam/{s.pk}/", {"do": what, **kw}, content_type="application/json")
    assert r.status_code == want, r.content
    return r.json()


def fill(s, right):
    s.refresh_from_db()
    for i, q in enumerate(s.questions):
        do(s, "answer", number=i, choice=q["right"] if i < right else (q["right"] + 1) % 3)


def later(s, seconds):
    ExamSitting.objects.filter(pk=s.pk).update(last_picture=timezone.now() - datetime.timedelta(seconds=seconds))


def test_a_good_exam_moves_the_candidate_on(sitting, rec, mailoutbox):
    s = sitting
    assert Application.objects.get(pk=s.application_id).stage == "assessment"
    assert any("camera takes pictures" in m.body and "candidate-link" in m.body for m in mailoutbox)
    before = do(s, "start", 400, picture=shot("asha:live"))  # no agreement to the camera
    assert "camera" in before["detail"]
    do(s, "start", 400, agreed=True, picture=shot())  # nobody in front of the camera
    d = do(s, "start", agreed=True, picture=shot("asha:live"))
    assert len(d["questions"]) == 4 and 890 < d["left"] <= 900  # ten minutes and five more
    assert "right" not in str([list(q) for q in d["questions"]]) and set(d["questions"][0]) == {"text", "options"}
    fill(s, 3)
    out = do(s, "finish")
    assert out["status"] == "finished" and "score" not in out and "signs" not in out  # the candidate is not told the mark
    s.refresh_from_db()
    assert s.score == 75 and s.passed and s.review == "none" and not s.face
    assert Application.objects.get(pk=s.application_id).stage == "interview"
    r = rec.read(f"applications/{s.application_id}/rounds/")["rounds"]
    assert [x["state"] for x in r] == ["passed", "open", "later", "later"] and r[0]["exam"]["score"] == 75
    assert sum(t["of"] for t in r[0]["exam"]["topics"]) == 4
    s.cand.send("get", f"applications/{s.application_id}/rounds/", want=404)
    do(s, "answer", 409, number=0, choice=0)


def test_signs_go_to_a_person_and_never_decide(sitting, rec):
    s = sitting
    do(s, "start", agreed=True, picture=shot("asha:live"))
    fill(s, 4)
    for who, seconds in ((("asha:live", "ravi:live"), 30), (("ravi:live",), 30), ((), 30), (("asha:live:photo",), 30)):
        later(s, seconds)
        do(s, "watch", picture=shot(*who))
    do(s, "watch", sign="left_page")
    do(s, "watch", sign="invented")  # only known signs are kept
    do(s, "finish")
    s.refresh_from_db()
    kinds = [f["kind"] for f in s.flags]
    assert kinds[0] == "start" and {"several", "other_person", "no_face", "left_page"} <= set(kinds) and "invented" not in kinds
    assert s.passed and s.review == "to_review" and Application.objects.get(pk=s.application_id).stage == "assessment"
    pic = next(f["picture"] for f in s.flags if f["kind"] == "several")
    assert rec.get(f"/api/files/{pic}/").status_code == 200 and s.cand.get(f"/api/files/{pic}/").status_code == 404
    rec.send("post", f"r/exam-sittings/{s.pk}/do/accept/", {"note": "A child walked in"})
    assert Application.objects.get(pk=s.application_id).stage == "interview"


def test_a_failed_exam_waits_for_a_person_then_pauses(sitting, rec, job, web, client, mailoutbox):  # noqa: F811
    s = sitting
    do(s, "start", agreed=True, picture=shot("asha:live"))
    fill(s, 2)
    do(s, "finish")
    a = Application.objects.get(pk=s.application_id)
    assert a.stage == "assessment" and Notification.objects.filter(title__contains="online exam, 50%").exists()  # not turned down by the software
    rec.send("post", "r/interviews/", {"application": a.pk, "round": "technical", "starts_at": (timezone.now() + DAY).isoformat(), "minutes": 30, "mode": "video", "panel": []}, want=400)
    rec.send("post", f"r/applications/{a.pk}/do/reject/", {"reason": "failed_assessment", "note": ""})
    b = ApplicationBlock.objects.get(candidate=a.candidate)
    assert b.reason == "failed_round" and b.until == add_months(timezone.localdate(), 3)
    from talent.careers import intake

    other = Job.objects.create(title="Welder", slug="welder", company=job.company, site=job.site, department=job.department, body="Weld.", status="open")
    mailoutbox.clear()
    for data in ({"name": "Asha", "email": "ASHA@example.com", "phone": "9811111111"}, {"name": "A. New", "email": "new@example.com", "phone": "+91 90000 00001"}):  # same email, or same phone with a new email
        with pytest.raises(Problem, match="cannot take this application"):
            intake(other, data)
    b.refresh_from_db()
    assert b.refused == 2 and AuditLog.objects.filter(action="application refused").count() == 2 and not Application.objects.filter(job=other).exists()
    assert [m.to for m in mailoutbox] == [["asha@example.com"]] * 2 and "you can apply again from" in mailoutbox[0].body
    rec.send("post", "r/applications/", {"job": other.pk, "candidate": a.candidate_id}, want=409)
    rec.send("post", f"r/paused-candidates/{b.pk}/do/lift/", {"note": "x"}, want=404)
    ApplicationBlock.objects.filter(pk=b.pk).update(until=timezone.localdate())
    assert intake(other, {"name": "Asha", "email": "asha@example.com", "phone": "9000000001"}).stage == "applied"


def test_the_pause_can_be_lifted_and_survives_the_clean_up(web, w, rec, job, today):  # noqa: F811
    from core import privacy
    from core.models import RetentionRule

    _, a = apply(rec, job, "Asha")
    app = Application.objects.get(pk=a["id"])
    b = rounds.block(app, "failed_round")
    flows_move = f"r/applications/{a['id']}/do/reject/"
    rec.send("post", flows_move, {"reason": "skills", "note": ""})
    assert ApplicationBlock.objects.count() == 1  # turned down for another reason: no pause
    Candidate.objects.update(created_at=timezone.now() - 400 * DAY)
    rule = RetentionRule.objects.create(name="x", target="rejected_candidates", keep_months=12)
    assert not privacy.due(rule, today).exists()
    head = web(w.user(None, "hr_head"))
    head.send("post", f"r/paused-candidates/{b.pk}/do/lift/", {"note": "Our mistake"})
    b.refresh_from_db()
    assert b.lifted_by and not rounds.blocked("asha@example.com") and rec.read("r/paused-candidates/")["count"] == 1


def test_rounds_open_in_order(web, w, rec, job, simple, today):  # noqa: F811
    _, a = apply(rec, job, "Arun")
    interviewed(a, but=["technical", "onsite", "hr"])
    e = w.employee()
    panel = web(w.user(e, "employee"))
    at = (timezone.now() + DAY).isoformat()
    base = {"application": a["id"], "starts_at": at, "minutes": 30, "place": "Room 1", "panel": [e.pk]}
    rec.send("post", "r/interviews/", {**base, "round": "onsite", "mode": "in_person"}, want=409)
    rec.send("post", "r/interviews/", {**base, "round": "technical", "mode": "in_person"}, want=400)  # the first one is online
    rec.send("post", f"r/applications/{a['id']}/do/move/", {"stage": "hr_interview"}, want=409)
    i = rec.send("post", "r/interviews/", {**base, "round": "technical", "mode": "video"})
    rec.send("post", "r/interviews/", {**base, "round": "technical", "mode": "video"}, want=400)
    rec.send("post", f"r/interviews/{i['id']}/do/pass/", {}, want=400)  # needs words or a scorecard
    Interview.objects.filter(pk=i["id"]).update(starts_at=timezone.now() - DAY)
    panel.send("post", "r/scorecards/", {"interview": i["id"], "recommendation": "yes", "scores": {"Knowledge": 4}})
    app = Application.objects.get(pk=a["id"])
    assert app.stage == "onsite" and Interview.objects.get(pk=i["id"]).result == "passed"  # everybody on the panel said yes
    i = rec.send("post", "r/interviews/", {**base, "round": "onsite", "mode": "in_person"})
    Interview.objects.filter(pk=i["id"]).update(starts_at=timezone.now() - DAY)
    panel.send("post", "r/scorecards/", {"interview": i["id"], "recommendation": "no", "scores": {"Knowledge": 2}})
    assert Application.objects.get(pk=a["id"]).stage == "onsite"  # a no is decided by a person
    rec.send("post", f"r/interviews/{i['id']}/do/fail/", {})
    app.refresh_from_db()
    assert app.stage == "rejected" and app.rejection_reason == "failed_interview" and ApplicationBlock.objects.filter(candidate=app.candidate).exists()


def test_hr_round_by_phone_then_offer_and_a_declined_offer_pauses(web, w, rec, job, ok, simple, today):  # noqa: F811
    _, a = apply(rec, job, "Arun")
    interviewed(a, but=["hr"])
    i = rec.send("post", "r/interviews/", {"application": a["id"], "round": "hr", "starts_at": (timezone.now() + DAY).isoformat(), "minutes": 30, "mode": "phone", "place": "We call you", "panel": [w.employee().pk]})
    rec.send("post", f"r/interviews/{i['id']}/do/pass/", {"note": "Agrees with the pay"})
    assert Application.objects.get(pk=a["id"]).stage == "selected"
    o = offer_for(rec, w, a, today)
    ok("offers", o["id"])
    rec.send("post", f"r/offers/{o['id']}/do/send/")
    cand = web(User.objects.get(candidate=Offer.objects.get(pk=o["id"]).application.candidate))
    cand.send("post", f"r/offers/{o['id']}/do/decline/", {"note": "Better offer"})
    b = ApplicationBlock.objects.get()
    assert b.reason == "declined_offer" and "Better offer" in b.detail and AuditLog.objects.filter(model__icontains="applicationblock").exists()


def test_exam_clock_and_expiry(sitting, rec, monkeypatch):
    s = sitting
    do(s, "start", agreed=True, picture=shot("asha:live"))
    fill(s, 4)
    ExamSitting.objects.filter(pk=s.pk).update(ends_at=timezone.now() - datetime.timedelta(minutes=2))
    do(s, "answer", 409, number=0, choice=0)  # too late, and the exam is handed in
    s.refresh_from_db()
    assert s.status == "finished" and s.score == 100
    # The camera sent nothing for the last minutes, so that is noted.
    n = Document.objects.filter(owner_resource="exam-sittings").count()
    ExamSitting.objects.filter(pk=s.pk).update(finished_at=timezone.now() - 40 * DAY, review="none")
    exams.sweep()
    assert n and not Document.objects.filter(owner_resource="exam-sittings").exists()
    x = ExamSitting.objects.create(application=s.application, exam=s.exam, open_until=timezone.now() - DAY)
    exams.sweep()
    x.refresh_from_db()
    assert x.status == "expired" and rounds.exam_state(Application.objects.get(pk=s.application_id))[0] == "failed"


def test_exam_without_a_camera_and_for_others(web, w, rec, job, exam):  # noqa: F811
    _, a = apply(rec, job, "Bina")
    rec.send("post", f"r/applications/{a['id']}/do/exam/", {"no_camera": True})
    s = ExamSitting.objects.get()
    s.cand = web(User.objects.get(candidate=s.application.candidate))
    do(s, "start")
    assert rec.get(f"/api/exam/{s.pk}/").status_code == 404
    fill(s, 4)
    do(s, "finish")
    s.refresh_from_db()
    assert s.review == "none" and not s.flags


def test_a_good_resume_is_invited_without_a_click(rec, job, exam):  # noqa: F811
    _, a = apply(rec, job, "Asha")
    app = Application.objects.get(pk=a["id"])
    s = Screening.objects.filter(application=app).first() or screening.run(app, online=False)
    ExamSitting.objects.all().delete()
    s.advice, s.links = "look", []
    rounds.after_screening(app, s)
    assert not ExamSitting.objects.exists()
    s.advice = "strong"
    rounds.after_screening(app, s)
    assert ExamSitting.objects.get().application == app


def test_exam_questions_need_a_persons_approval(rec, head, job, key):  # noqa: F811
    key("exam")
    e = rec.send("post", "r/exams/", {"title": "Fitting", "asked": 2, "minutes": 10, "pass_percent": 60, "days_open": 3})
    good = {"topic": "Pipes", "question": "Which joint is welded?", "options": ["Butt", "Flanged", "Screwed", "Glued"], "right": 1}
    Fake.replies[:] = [{"questions": [good, {**good, "question": "Broken", "right": 9}]}]
    assert rec.send("post", "ai/draft-exam/", {"exam": e["id"], "count": 2}, want=200)["added"] == 1  # the unusable one is dropped
    q = ExamQuestion.objects.get()
    assert q.by_ai and q.answer == 1
    rec.send("post", f"r/exams/{e['id']}/do/approve/", want=409)  # asks two, has one
    rec.send("post", "r/exam-questions/", {"exam": e["id"], "text": "Second?", "options": ["a", "a"], "answer": 1}, want=400)
    rec.send("post", "r/exam-questions/", {"exam": e["id"], "text": "Second?", "options": ["a", "b"], "answer": 2})
    job.exam_id = e["id"]
    job.save()
    _, a = apply(rec, job, "Asha")
    rec.send("post", f"r/applications/{a['id']}/do/exam/", want=409)  # not approved yet
    rec.send("post", f"r/exams/{e['id']}/do/approve/")
    rec.send("patch", f"r/exam-questions/{q.pk}/", {"text": "Changed"}, want=409)
    assert rec.read(f"applications/{a['id']}/rounds/")["exam_ready"]
