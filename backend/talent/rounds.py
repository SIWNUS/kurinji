"""The four rounds before an offer: online exam, online technical, technical at the office, HR. Each opens when the one before is passed.

Also the pause after a failed round or a declined offer, during which the same person cannot apply again.
"""
import re

from django.db.models import F
from django.utils import timezone

from core.dates import add_months
from core.errors import Problem
from core.models import Setting

from .models import Application, ApplicationBlock, Exam, ExamSitting

# key, label, the stage it belongs to
ROUNDS = [("exam", "Online exam", "assessment"), ("technical", "Technical interview, online", "interview"), ("onsite", "Technical interview, at the office", "onsite"), ("hr", "HR interview", "hr_interview")]
NAMES = {k: n for k, n, _ in ROUNDS}
STAGE = {k: s for k, _, s in ROUNDS}
MODES = {"technical": ("video",), "onsite": ("in_person",), "hr": ("video", "in_person", "phone")}
FAILED = ("failed_assessment", "failed_interview")


def option(name, default):
    s = Setting.objects.filter(key="hiring").first()
    return (s.value if s else {}).get(name, default)


def needed(app):
    return [k for k, *_ in ROUNDS if k != "exam" or app.job.process == "four_rounds"]


def exam_state(app):
    s = next(iter(sorted((x for x in app.sittings.all() if x.status != "cancelled"), key=lambda x: -x.pk)), None)
    if not s:
        return "open", None
    if s.status in ("invited", "started"):
        return "planned", s
    if s.status == "expired" or s.review == "not_accepted" or s.passed is False:
        return "failed", s
    return ("review" if s.review == "to_review" else "passed"), s


def state(app):
    """Where each round stands: later, open, planned, review, passed or failed."""
    out, before = [], True
    for key in needed(app):
        if key == "exam":
            st, item = exam_state(app)
        else:
            mine = sorted((i for i in app.interviews.all() if i.round == key and i.status != "cancelled"), key=lambda i: -i.pk)
            item = next((i for i in mine if i.result == "passed"), None) or (mine[0] if mine else None)
            st = "open" if item is None or item.status == "no_show" else item.result or "planned"
        if st == "open" and not before:
            st = "later"
        out.append({"key": key, "label": NAMES[key], "state": st, "item": item})
        before = st == "passed"
    return out


def check_open(app, key):
    """A round can be planned only when every round before it is passed."""
    for r in state(app):
        if r["key"] == key:
            return
        if r["state"] != "passed":
            raise Problem(f"The round before is not passed yet: {r['label'].lower()}.", "round", code=409)


def check_all(app):
    left = [r["label"].lower() for r in state(app) if r["state"] != "passed"]
    if left:
        raise Problem(f"Every round must be passed before the candidate is selected. Still open: {', '.join(left)}.", "stage", code=409)


def passed(app, key, user=None):
    """Moves the candidate on, and tells the recruiter what to arrange next."""
    from core.notify import notify

    from .flows import move

    if app.stage in ("selected", "offered", "hired", "rejected", "withdrawn"):
        return
    app = Application.objects.select_related("job__recruiter", "candidate").get(pk=app.pk)
    later = [r for r in state(app) if r["state"] != "passed"]
    move(app, STAGE[later[0]["key"]] if later else "selected", user, f"Passed: {NAMES[key]}")
    who = [u for u in {app.job.recruiter, user} if u]
    url = f"/r/interviews?new=1&application={app.pk}&round={later[0]['key']}" if later else f"/r/offers?new=1&application={app.pk}"
    notify(who, f"{app.candidate} passed: {NAMES[key]}", f"Next: {later[0]['label'].lower()}. Arrange it now." if later else "Every round is passed. Prepare the offer.", url, "recruitment")


# ---------------------------------------------------------------- the pause


def block(app, reason, detail=""):
    months = int(option("pause_months", 3))
    if months <= 0:
        return None
    today = timezone.localdate()
    return ApplicationBlock.objects.create(candidate=app.candidate, application=app, reason=reason, detail=detail[:250], start=today, until=add_months(today, months))


def digits(phone):
    return re.sub(r"\D", "", str(phone or ""))[-10:]


def blocked(email="", phone=""):
    """The pause that covers this email address or phone number, if there is one."""
    from django.db.models import Q

    rows = ApplicationBlock.objects.filter(until__gt=timezone.localdate(), lifted_at__isnull=True)
    who = Q(candidate__email__iexact=email) if email else Q(pk__in=[])
    if len(digits(phone)) == 10:
        who |= Q(candidate__phone__endswith=digits(phone))
    return rows.filter(who).select_related("candidate").order_by("-until").first()


def refuse(row, job, public=True):
    """The person is told by email. On screen a stranger only learns that the application was not taken."""
    from core.audit import note

    from .flows import email_candidate

    ApplicationBlock.objects.filter(pk=row.pk).update(refused=F("refused") + 1)
    c = row.candidate
    note("application refused", str(c), {"job": ["", job.title], "until": ["", row.until.isoformat()]}, "talent.ApplicationBlock", row.pk)
    if public:
        if row.refused < 3:  # nobody can fill somebody's inbox by sending the form again and again
            email_candidate(c, f"Your application for {job.title}", f"Dear {c.name},\n\nWe could not take your application for {job.title}. After an earlier application you can apply again from {row.until:%d %B %Y}, for any job with us.")
        raise Problem("We cannot take this application now. We have sent the reason to the email address on our records.", "email", code=409)
    raise Problem(f"{c.name} cannot apply until {row.until:%d %b %Y}: {row.get_reason_display().lower()}. The HR head can lift this under “Paused candidates”.", "candidate", code=409)


# ---------------------------------------------------------------- the exam


def exam_for(job):
    if job.exam_id:
        return job.exam if job.exam.status == "approved" else None
    d = job.description.designation_id if job.description else job.requisition.designation_id if job.requisition else None
    return Exam.objects.filter(status="approved", designation=d).order_by("-id").first() if d else None


def invite(app, user=None, camera=True, extra=0):
    import datetime

    from core.notify import notify, users_of

    from .flows import candidate_user, email_candidate, move, signin_link

    if app.stage in ("selected", "offered", "hired", "rejected", "withdrawn"):
        raise Problem("This application is past the exam.", code=409)
    exam = exam_for(app.job)
    if not exam:
        raise Problem("There is no approved exam for this job. Write one under Exams, approve it, and choose it on the job.", code=409)
    if exam_state(app)[0] in ("planned", "review", "passed"):
        raise Problem("This candidate already has an exam.", code=409)
    s = ExamSitting.objects.create(application=app, exam=exam, camera=camera, extra_minutes=extra or 0, open_until=timezone.now() + datetime.timedelta(days=exam.days_open), created_by=user)
    if app.stage != "assessment":
        move(app, "assessment", user, "Invited to the online exam")
    until = timezone.localtime(s.open_until, timezone.get_fixed_timezone(330))
    watch = "\n\nThe exam is watched: your camera takes pictures, and leaving the page is recorded. Use a computer with a camera in a quiet, well-lit room, and be alone. If you cannot use a camera or need more time, reply to the recruiter before you start." if camera else ""
    text = f"The next step is an online exam: {min(exam.asked, exam.questions.count())} questions, {exam.minutes + s.extra_minutes} minutes. Take it before {until:%d %B %Y, %H:%M} (India time).{watch}"
    if app.candidate.employee_id:
        notify(users_of([app.candidate.employee]), f"Online exam for {app.job.title}", text, f"/exam/{s.pk}", "recruitment")
    else:
        email_candidate(app.candidate, f"Online exam for {app.job.title}", f"Dear {app.candidate.name},\n\n{text}\n\n{signin_link(candidate_user(app.candidate))}")
    return s


def after_screening(app, s):
    """A resume with a good score goes straight to the exam. Anything doubtful waits for a person."""
    if not option("exam_by_itself", True) or app.job.process != "four_rounds" or app.stage not in ("applied", "screening", "shortlisted"):
        return
    if s.advice not in ("strong", "possible") or any(x.get("checks") and x["checks"][-1]["result"] == "gone" for x in s.links) or app.sittings.exists() or not exam_for(app.job):
        return
    invite(app)


