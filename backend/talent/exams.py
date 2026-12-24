"""The watched online exam. The clock, the questions and the answer key stay on the server.

Watching notes signs; it never decides. A pass without signs moves on by itself. Signs, and a mark below the limit, go to a person.
"""
import datetime
import json
import random

from django.core.files.base import ContentFile
from django.utils import timezone

from core.db import atomic
from core.errors import Problem

from . import rounds
from .models import ExamSitting

GRACE = datetime.timedelta(seconds=30)
SIGNS = {"no_face": "No face seen from the front", "several": "More than one person in the picture", "other_person": "Somebody else than at the start", "photo": "Perhaps a photograph held up to the camera", "left_page": "Left the page of the exam", "left_full": "Left the full screen",
         "copied": "Copied or pasted text", "camera_off": "No picture from the camera for more than a minute"}
SERIOUS = ("several", "other_person", "photo")
FROM_PAGE = ("left_page", "left_full", "copied", "camera_off")


def lock(s):
    return ExamSitting.objects.select_for_update(of=("self",)).select_related("exam", "application__candidate", "application__job").get(pk=s.pk)


def flag(s, kind, picture=None):
    """The same sign again within a minute is counted, not listed again."""
    now = timezone.now()
    for f in reversed(s.flags):
        if f["kind"] == kind and now - datetime.datetime.fromisoformat(f["last"]) < datetime.timedelta(minutes=1):
            f["times"], f["last"] = f["times"] + 1, now.isoformat()
            return
    if len(s.flags) < 60:
        s.flags.append({"kind": kind, "at": now.isoformat(), "last": now.isoformat(), "times": 1, "picture": keep(s, picture) if picture else None})


def keep(s, data):
    from core.models import Document

    d = Document(name=f"exam-{s.pk}.jpg", content_type="image/jpeg", size=len(data), sha256="", owner_resource="exam-sittings", owner_id=s.pk)
    d.file.save(f"exam-{s.pk}.jpg", ContentFile(data), save=True)
    return d.pk


def bytes_of(b64):
    from workforce.faces import decode

    if not b64 or len(str(b64)) > 3_000_000:
        raise Problem("The camera did not send a picture. Allow the camera and try again.", "picture")
    try:
        return decode(str(b64))
    except ValueError:
        raise Problem("The picture could not be read. Try again.", "picture") from None


def start(s, agreed, picture):
    from workforce import faces

    now = timezone.now()
    with atomic():
        s = lock(s)
        if s.status == "started":
            return s
        if s.status != "invited" or now > s.open_until:
            raise Problem("This exam is no longer open. Ask the recruiter.", code=409)
        if s.camera:
            if not agreed:
                raise Problem("Tick the box to agree to the camera, or ask the recruiter for an exam without it.", "agreed")
            data = bytes_of(picture)
            try:
                s.face = json.dumps(faces.adapter().embed(faces.picture(data)))
            except faces.FaceProblem as e:
                raise Problem(f"{e} Sit in front of the camera, alone and in good light.", "picture") from None
            s.flags = [{"kind": "start", "at": now.isoformat(), "last": now.isoformat(), "times": 1, "picture": keep(s, data)}]
        pick = list(s.exam.questions.all())
        if not pick:
            raise Problem("This exam has no questions. Tell the recruiter.", code=409)
        random.shuffle(pick)
        s.questions = []
        for q in pick[: s.exam.asked]:
            order = list(range(len(q.options)))
            random.shuffle(order)
            s.questions.append({"text": q.text, "topic": q.topic, "options": [q.options[i] for i in order], "right": order.index(q.answer - 1)})
        s.status, s.started_at, s.last_picture = "started", now, now
        s.ends_at = now + datetime.timedelta(minutes=s.exam.minutes + s.extra_minutes)
        s.save()
    return s


def running(s):
    if s.status != "started":
        raise Problem("This exam is not running.", code=409)
    if timezone.now() > s.ends_at + GRACE:
        finish(s)
        raise Problem("The time is over. Your answers were sent.", code=409)


def answer(s, number, choice):
    running(s)
    with atomic():
        s = lock(s)
        if not isinstance(number, int) or not 0 <= number < len(s.questions) or not isinstance(choice, int) or not 0 <= choice < len(s.questions[number]["options"]):
            raise Problem("Choose one of the answers.", "choice")
        s.answers[str(number)] = choice
        s.save()
    return s


def watch(s, picture=None, sign=""):
    """A picture every twenty seconds, and what the page itself notices."""
    from workforce import faces

    running(s)
    found, data = sign if sign in FROM_PAGE else "", None
    if picture and s.camera:
        if s.last_picture and timezone.now() - s.last_picture < datetime.timedelta(seconds=5):
            return s
        data = bytes_of(picture)
        a = faces.adapter()
        try:
            seen = a.everyone(faces.picture(data), 40)
        except faces.FaceProblem:
            seen = []
        if not seen:
            found = "no_face"
        elif len(seen) > 1:
            found = "several"
        elif s.face and a.compare(json.loads(s.face), seen[0][1]) < faces.SAME:
            found = "other_person"
        elif seen[0][2] is not None and seen[0][2] < 0.3:
            found = "photo"
    with atomic():
        s = lock(s)
        if data:
            if s.last_picture and timezone.now() - s.last_picture > datetime.timedelta(seconds=75):
                flag(s, "camera_off")
            s.last_picture = timezone.now()
        if found:
            flag(s, found, data)
        s.save()
    return s


def signs(s):
    return [f for f in s.flags if f["kind"] != "start"]


def finish(s):
    from core.notify import notify

    with atomic():
        s = lock(s)
        if s.status != "started":
            return s
        now = timezone.now()
        if s.camera and s.last_picture and min(now, s.ends_at) - s.last_picture > datetime.timedelta(seconds=75):
            flag(s, "camera_off")
        right = sum(1 for i, q in enumerate(s.questions) if s.answers.get(str(i)) == q["right"])
        s.score = right * 100 // len(s.questions)  # rounded down, so 59.9 is not 60
        s.passed = right * 100 >= s.exam.pass_percent * len(s.questions)
        s.status, s.finished_at, s.face = "finished", min(now, s.ends_at), ""
        seen = signs(s)
        s.review = "to_review" if any(f["kind"] in SERIOUS for f in seen) or sum(f["times"] for f in seen) >= 3 else "none"
        s.save()
        app = s.application
        if s.passed and s.review == "none":
            rounds.passed(app, "exam")
        else:
            who = [u for u in {app.job.recruiter, s.created_by} if u]
            notify(who, f"{app.candidate}: online exam, {s.score}%", "Look at the signs that were noted during the exam." if s.review == "to_review" else "Below the limit. Decide whether to turn the candidate down.", f"/r/applications/{app.pk}", "recruitment")
    return s


def judge(s, ok, note, user):
    if s.review != "to_review":
        raise Problem("There is nothing to decide here.", code=409)
    s.review, s.review_note = "accepted" if ok else "not_accepted", note
    s.save()
    if ok and s.passed:
        rounds.passed(s.application, "exam", user)


def sweep():
    """Closes exams whose time is over, and forgets the pictures after a while."""
    from core.models import Document

    now = timezone.now()
    n = 0
    for s in ExamSitting.objects.filter(status="started", ends_at__lt=now - GRACE):
        finish(s)
        n += 1
    for s in ExamSitting.objects.filter(status="invited", open_until__lt=now).select_related("application__job__recruiter", "application__candidate"):
        s.status = "expired"
        s.save()
        n += 1
    old = now - datetime.timedelta(days=int(rounds.option("exam_picture_days", 30)))
    done = list(ExamSitting.objects.filter(finished_at__lt=old).exclude(review="to_review").values_list("pk", flat=True))
    for d in Document.objects.filter(owner_resource="exam-sittings").exclude(owner_id__in=ExamSitting.objects.values("pk")) | Document.objects.filter(owner_resource="exam-sittings", owner_id__in=done):
        d.file.delete(save=False)
        d.delete()
    return n


def for_candidate(s):
    """What the candidate may see: never the right answers, the mark or the signs."""
    e = s.exam
    out = {"id": s.pk, "title": s.application.job.title, "company": s.application.job.company.name, "status": s.status, "open_until": s.open_until, "minutes": e.minutes + s.extra_minutes, "count": len(s.questions) or min(e.asked, e.questions.count()), "camera": s.camera}
    if s.status == "started":
        out |= {"left": max(0, int((s.ends_at - timezone.now()).total_seconds())), "questions": [{"text": q["text"], "options": q["options"]} for q in s.questions], "answers": s.answers}
    return out


def for_recruiter(s):
    topics = {}
    for i, q in enumerate(s.questions):
        t = topics.setdefault(q["topic"] or "General", [0, 0])
        t[0] += s.answers.get(str(i)) == q["right"]
        t[1] += 1
    return {"id": s.pk, "title": s.exam.title, "status": s.status, "status_label": s.get_status_display(), "score": s.score, "limit": s.exam.pass_percent, "passed": s.passed, "open_until": s.open_until, "finished_at": s.finished_at, "answered": len(s.answers), "count": len(s.questions), "camera": s.camera,
            "review": s.review, "review_label": s.get_review_display(), "review_note": s.review_note, "topics": [{"name": k, "right": a, "of": b} for k, (a, b) in topics.items()],
            "signs": [{**f, "label": SIGNS.get(f["kind"], "Picture at the start")} for f in s.flags]}


def cancel(s):
    s.status = "cancelled"
    s.save()
    return "Cancelled."
