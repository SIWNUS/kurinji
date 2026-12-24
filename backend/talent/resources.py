from django.utils import timezone

from core.errors import Problem
from core.models import Checklist, ChecklistItem, ChecklistTemplateItem, choices_of
from core.resources import Action, F, Resource, register, simple

from . import exams, flows, joining, links, rounds, screening
from . import models as m

REC = {"recruiter": "all:vcuxip", "hr_exec": "scope:vcux", "hr_head": "all:vcudxip"}


@register
class Requisitions(Resource):
    key, module, model, workflow = "requisitions", "planning", m.Requisition, "requisition"
    label, label_plural = "Manpower requisition", "Manpower requisitions"
    help = "Ask for a new or replacement position. When it is approved, a job is created for the recruiter."
    company_path, site_path, department_path, own_path = "company", "site", "department", "created_by"
    list_fields = ("title", "site", "department", "openings", "reason", "needed_by", "status")
    filters, search, date_field = ("company", "site", "department", "status", "reason"), ("title",), "needed_by"
    grants = {"manager": "own:vc", "recruiter": "all:v", "hr_exec": "scope:vcx", "hr_head": "all:vcx"}
    children = (("jobs", "requisition"),)

    def own_q(self, access):
        from django.db.models import Q

        return Q(created_by=access.user) | Q(requested_by__in=access.own_ids + access.team_ids)

    def clean(self, obj, user, created):
        if obj.site.company_id != obj.company_id:
            raise Problem("This site belongs to another company.", "site")
        if obj.reason == "replacement" and not obj.replaces_id:
            raise Problem("Choose the person being replaced.", "replaces")
        flows.check_plan(obj)
        obj.requested_by = obj.requested_by or user.employee


simple("job-descriptions", m.JobDescription, "recruitment", {**REC, "manager": "team:v"}, search=("title",), natural_key=("title",), list_fields=("title", "designation", "min_experience"))


def set_status(status):
    def run(obj, user, data):
        if status == "open" and obj.requisition and obj.requisition.status != "approved":
            raise Problem("The requisition is not approved yet.")
        obj.status = status
        obj.save()
        if status == "open":
            from core.connectors import publish_job

            return {"detail": "The job is open. " + publish_job(obj)}
        if status == "closed":
            from core.connectors import publish_job

            publish_job(obj, close=True)
        return "Saved."
    return run


def job_ageing(j):
    return (timezone.localdate() - j.posted_on).days if j.posted_on and j.status == "open" else None


@register
class Jobs(Resource):
    key, module, model = "jobs", "recruitment", m.Job
    help = "Open a job to show it on the careers site, the internal job board and connected job boards."
    company_path, site_path = "company", "site"
    list_fields = ("title", "site", "department", "openings", "applicants", "status", "posted_on", "age")
    filters, search = ("company", "site", "department", "status", "internal", "external"), ("title", "body")
    readonly = ("status", "posted_on")
    grants = {**REC, "employee": "own:v"}
    children = (("applications", "job"), ("recruitment-costs", "job"))
    computed = {"applicants": ("Applicants", "int", lambda j: j.applications.count()), "age": ("Days open", "int", job_ageing)}
    actions = [Action("open", "Open for applications", set_status("open"), "update", when=lambda j: j.status in ("draft", "on_hold", "closed"), primary=True), Action("hold", "Put on hold", set_status("on_hold"), "update", when=lambda j: j.status == "open"),
               Action("close", "Close", set_status("closed"), "update", when=lambda j: j.status in ("open", "on_hold"), danger=True)]

    def own_q(self, access):
        from django.db.models import Q

        return Q(status="open", internal=True)


simple("agencies", m.Agency, "recruitment", REC, search=("name",), natural_key=("name",), sensitive={})
simple("recruitment-costs", m.RecruitmentCost, "recruitment", {**REC, "payroll": "scope:v"}, company_path="job__company", site_path="job__site", filters=("job", "kind", "agency"))


@register
class Candidates(Resource):
    key, module, model = "candidates", "recruitment", m.Candidate
    candidate_path = "pk"
    list_fields = ("name", "location", "experience_years", "current_employer", "skills", "source", "talent_pool")
    filters, search = ("source", "talent_pool", "agency"), ("name", "email", "resume_text", "qualifications")
    natural_key = ("email",)
    readonly = ()
    sensitive = {"current_ctc": "candidate_pay", "expected_ctc": "candidate_pay"}
    grants = {"recruiter": "all:vcuxip", "hr_exec": "scope:vcu", "hr_head": "all:vcudxip", "candidate": "own:v"}
    children = (("applications", "candidate"), ("candidate-documents", "candidate"))
    computed = {"resume_words": ("Resume text read", "bool", lambda c: bool(c.resume_text))}

    def hidden_fields(self, access, obj=None):
        return set() if obj is not None and obj.pk == access.candidate_id else super().hidden_fields(access, obj)

    def saved(self, obj, user, created):
        if obj.resume_id and not obj.resume_text:
            from .resume import extract_text

            obj.resume_text = extract_text(obj.resume)
            obj.resume_links = links.in_resume(obj.resume, obj.resume_text)
            obj.save()
            for app in obj.applications.exclude(stage__in=screening.OVER):
                screening.queue(app)

    def clean(self, obj, user, created):
        if obj.pk and obj.resume_id != m.Candidate.objects.filter(pk=obj.pk).values_list("resume", flat=True).first():
            obj.resume_text, obj.resume_links = "", []  # a new file is read again


def move_action(obj, user, data):
    if data["stage"] in ("rejected", "hired", "offered"):
        raise Problem("Use the reject, offer or convert action for this step.", "stage")
    if data["stage"] == "selected":
        rounds.check_all(obj)
    if data["stage"] == "assessment":
        rounds.invite(obj, user)
        return "The candidate has the invitation to the exam."
    for key, _, stage in rounds.ROUNDS:
        if stage == data["stage"]:
            rounds.check_open(obj, key)
    flows.move(obj, data["stage"], user, data["note"])
    return f"Moved to {flows.LABEL[data['stage']].lower()}."


def reject(obj, user, data):
    """A person always decides this. The reason is recorded and the candidate is told politely."""
    obj.rejection_reason, obj.rejection_note = data["reason"], data["note"]
    obj.save()
    flows.move(obj, "rejected", user, data["note"])
    if data["reason"] in rounds.FAILED:
        rounds.block(obj, "failed_round", f"{obj.job}: {obj.get_rejection_reason_display().lower()}. {data['note'] or ''}".strip())
    if data["keep"]:
        obj.candidate.talent_pool, obj.candidate.pool_note = True, f"From {obj.job}"
        obj.candidate.save()
    if data["tell"]:
        flows.email_candidate(obj.candidate, f"Your application for {obj.job}", f"Dear {obj.candidate.name},\n\nThank you for your interest in the {obj.job} position. We will not be taking your application further this time. We wish you well.\n\n{obj.job.company}")
    return "Rejected."


def invite_exam(obj, user, data):
    rounds.invite(obj, user, not data["no_camera"], data["extra"])
    return "The candidate has the invitation by email."


def screen(obj, user, data):
    obj.eligible, obj.screening_note = data["eligible"], data["note"]
    obj.save()
    if obj.stage == "applied":
        flows.move(obj, "screening", user, data["note"])
    return "Screening saved."


@register
class Applications(Resource):
    key, module, model = "applications", "recruitment", m.Application
    company_path, site_path, candidate_path = "job__company", "job__site", "candidate"
    help = "One candidate for one job. Move it through the stages from the pipeline screen."
    list_fields = ("reference", "candidate", "job", "stage", "applied_on", "check", "score")
    filters, search, date_field = ("job", "stage", "candidate", "eligible", "candidate__source"), ("candidate__name", "reference", "job__title"), "applied_on"
    readonly = ("stage", "rejection_reason", "rejection_note", "eligible", "screening_note")
    deletable = False
    grants = {"recruiter": "all:vcuxp", "hr_exec": "scope:vcxp", "hr_head": "all:vcuxp", "candidate": "own:v"}
    children = (("interviews", "application"), ("scorecards", "interview__application"), ("exam-sittings", "application"), ("candidate-assessments", "application"), ("offers", "application"), ("verifications", "application"))
    computed = {"check": ("Resume check", "int", lambda a: a.screening.score if hasattr(a, "screening") else None), "score": ("Interview score", "number", lambda a: average(a))}
    actions = [Action("move", "Move to a stage", move_action, "process", [F("stage", "choice", options=[s for s in m.STAGES if s[0] not in ("rejected", "hired", "offered")], required=True), F("note", "longtext")], when=lambda a: a.stage not in ("hired", "rejected")),
               Action("exam", "Invite to the online exam", invite_exam, "process", [F("no_camera", "bool", "Without the camera", help="For somebody who cannot use one."), F("extra", "int", "More minutes", help="For example because of a disability.")], when=lambda a: a.job.process == "four_rounds" and a.stage in ("applied", "screening", "shortlisted", "assessment") and rounds.exam_state(a)[0] in ("open", "failed")),
               Action("screen", "Record screening", screen, "process", [F("eligible", "bool", "Meets the requirements"), F("note", "longtext", required=True)], when=lambda a: a.stage in ("applied", "screening")),
               Action("reject", "Reject", reject, "process", [F("reason", "choice", options=choices_of(m.Application, "rejection_reason"), required=True), F("note", "longtext"), F("keep", "bool", "Keep in the talent pool"), F("tell", "bool", "Email the candidate")], when=lambda a: a.stage not in ("hired", "rejected"), danger=True)]

    def prepare(self, qs):
        return qs.select_related("screening").prefetch_related("interviews__scorecards", "sittings")

    def clean(self, obj, user, created):
        if created and (row := rounds.blocked(obj.candidate.email, obj.candidate.phone)):
            rounds.refuse(row, obj.job, public=False)

    def saved(self, obj, user, created):
        if created:
            screening.queue(obj)

    def hidden_fields(self, access, obj=None):
        return set() if access.beyond_own(self, "view") else {"screening_note", "eligible", "rejection_note", "rejection_reason", "score", "check"}

    def out(self, obj, access, names=None):
        d = super().out(obj, access, names)
        for h in self.hidden_fields(access, obj):
            d.pop(h, None)
        return d


def average(app):
    vals = [s.average for i in app.interviews.all() for s in i.scorecards.all() if s.average is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def interview_done(status):
    def run(obj, user, data):
        obj.status = status
        obj.save()
        return "Saved."
    return run


def result(word):
    """The panel's result of a round. Passing opens the next one; failing closes the application and starts the pause."""
    def run(obj, user, data):
        note = (data["note"] or "").strip()
        if not note and not obj.scorecards.exists():
            raise Problem("Write what the panel said, or ask the panel for a scorecard first.", "note")
        obj.status, obj.result, obj.result_note = "completed", word, note
        obj.save()
        app = obj.application
        if word == "passed":
            rounds.passed(app, obj.round, user)
            return f"Passed. {app.candidate} is now at: {flows.LABEL[m.Application.objects.get(pk=app.pk).stage].lower()}."
        reject(app, user, {"reason": "failed_interview", "note": f"{obj.get_round_display()}. {note}".strip(), "keep": False, "tell": not data["quiet"]})
        return "Saved. The application is closed."
    return run


def one_of_four(i):
    return i.round in rounds.MODES


def record_answer(obj, user, data):
    flows.answer_interview(obj, data["reply"], data["note"] or "")
    return "Saved."


@register
class Interviews(Resource):
    key, module, model = "interviews", "recruitment", m.Interview
    company_path, site_path = "application__job__company", "application__job__site"
    list_fields = ("starts_at", "application", "round", "mode", "place", "panel", "status", "result", "reply")
    filters, search, date_field = ("application", "status", "round"), ("application__candidate__name",), "starts_at"
    readonly = ("status",)
    grants = {"recruiter": "all:vcuxp", "hr_exec": "scope:vcup", "hr_head": "all:vcup", "employee": "own:v"}
    children = (("scorecards", "interview"),)
    actions = [Action("pass", "Passed", result("passed"), "process", [F("note", "longtext", "What the panel said")], when=lambda i: i.status in ("scheduled", "completed") and one_of_four(i) and not i.result, primary=True, help="The candidate moves to the next round."),
               Action("fail", "Not passed", result("failed"), "process", [F("note", "longtext", "What the panel said"), F("quiet", "bool", "Do not email the candidate")], when=lambda i: i.status in ("scheduled", "completed") and one_of_four(i) and not i.result, danger=True, help="Closes the application. The candidate cannot apply again for a while."),
               Action("complete", "Mark as completed", interview_done("completed"), "process", when=lambda i: i.status == "scheduled" and not one_of_four(i), primary=True), Action("no-show", "Candidate did not come", interview_done("no_show"), "process", when=lambda i: i.status == "scheduled"),
               Action("answer", "Record the candidate's answer", record_answer, "process", [F("reply", "choice", "Answer", True, options=[x for x in choices_of(m.Interview, "reply") if x[0] != "waiting"]), F("note", "text")], when=lambda i: i.status == "scheduled"),
               Action("cancel", "Cancel", interview_done("cancelled"), "process", when=lambda i: i.status == "scheduled", danger=True)]

    def own_q(self, access):
        from django.db.models import Q

        return Q(pk__in=m.Interview.panel.through.objects.filter(employee__in=access.own_ids).values("interview"))

    def clean(self, obj, user, created):
        if one_of_four(obj):
            if created:
                rounds.check_open(obj.application, obj.round)
                if obj.application.interviews.filter(round=obj.round).exclude(status__in=["cancelled", "no_show"]).exists():
                    raise Problem("This round is already planned.", "round")
            if obj.mode not in rounds.MODES[obj.round]:
                raise Problem({"technical": "The first technical round is a video call.", "onsite": "This round takes place at the company, in person."}[obj.round], "mode")
        elif created and obj.application.stage in ("rejected", "withdrawn", "hired"):
            raise Problem("This application is closed.", "application")
        obj._was = None if created else m.Interview.objects.filter(pk=obj.pk).values_list("starts_at", flat=True).first()

    def saved(self, obj, user, created):
        import datetime

        from core.notify import notify, users_of

        end = obj.starts_at + datetime.timedelta(minutes=obj.minutes)
        for e in obj.panel.all():
            clash = [i for i in m.Interview.objects.filter(panel=e, status="scheduled", starts_at__lt=end, starts_at__gt=obj.starts_at - datetime.timedelta(hours=8)).exclude(pk=obj.pk) if i.starts_at + datetime.timedelta(minutes=i.minutes) > obj.starts_at]
            if clash:
                raise Problem(f"{e.name} already has an interview at that time.", "panel")
        when = timezone.localtime(obj.starts_at, timezone.get_fixed_timezone(330))
        moved = not created and obj.status == "scheduled" and getattr(obj, "_was", obj.starts_at) != obj.starts_at
        if created or moved:
            if one_of_four(obj) and obj.application.stage != rounds.STAGE[obj.round]:
                flows.move(obj.application, rounds.STAGE[obj.round], user)
            obj.reply, obj.reply_note, obj.replied_at = "waiting", "", None
            obj.save()
            answer = "" if obj.application.candidate.employee_id else f"\n\nPlease tell us if you can come:\n{flows.signin_link(flows.candidate_user(obj.application.candidate))}"
            notify(users_of(obj.panel.all()), f"{'New time for the interview' if moved else 'Interview'}: {obj.application}", f"{when:%d %b %Y %H:%M}, {obj.place}", f"/r/interviews/{obj.pk}", "recruitment")
            flows.email_candidate(obj.application.candidate, f"{'New time: interview' if moved else 'Interview'} for {obj.application.job}", f"Dear {obj.application.candidate.name},\n\nYour interview is on {when:%d %B %Y at %H:%M} (India time).\n{obj.get_mode_display()}: {obj.place}{answer}")


@register
class Scorecards(Resource):
    key, module, model = "scorecards", "recruitment", m.Scorecard
    company_path, site_path = "interview__application__job__company", "interview__application__job__site"
    list_fields = ("interview", "interviewer", "average", "recommendation")
    filters = ("interview", "interviewer", "interview__application")
    grants = {"recruiter": "all:v", "hr_exec": "scope:v", "hr_head": "all:v", "employee": "own:vcu"}
    readonly = ("interviewer",)
    computed = {"average": ("Average score", "number", lambda s: s.average)}

    def own_q(self, access):
        from django.db.models import Q

        return Q(interviewer__in=access.own_ids)

    def clean(self, obj, user, created):
        obj.interviewer = user.employee if created else obj.interviewer
        if not obj.interviewer or not obj.interview.panel.filter(pk=obj.interviewer.pk).exists():
            raise Problem("Only people on the interview panel can score it.", code=403)
        if not obj.scores or any(not str(v).replace(".", "", 1).isdigit() or not 1 <= float(v) <= 5 for v in obj.scores.values()):
            raise Problem("Score each criterion from 1 to 5.", "scores")

    def saved(self, obj, user, created):
        """When everybody on the panel has scored and all say yes, the round is passed. Any doubt goes to the recruiter."""
        from core.notify import notify

        i = obj.interview
        if i.result or i.status != "scheduled" or not one_of_four(i) or i.starts_at > timezone.now() or i.scorecards.count() < i.panel.count():
            return
        if all(s.recommendation in ("yes", "strong_yes") for s in i.scorecards.all()):
            i.status, i.result, i.result_note = "completed", "passed", "Everybody on the panel said yes."
            i.save()
            rounds.passed(i.application, i.round)
        else:
            notify([u for u in {i.application.job.recruiter, i.created_by} if u], f"{i.application.candidate}: the panel has scored", "Not everybody says yes. Record whether the round is passed.", f"/r/interviews/{i.pk}", "recruitment")


simple("candidate-assessments", m.CandidateAssessment, "recruitment", {"recruiter": "all:vcux", "hr_exec": "scope:vc", "hr_head": "all:vcud"}, company_path="application__job__company", site_path="application__job__site", filters=("application",), label="Technical assessment",
       computed={"passed": ("Passed", "bool", lambda a: a.score >= a.pass_score)}, list_fields=("application", "name", "taken_on", "score", "max_score", "passed"))

# ---------------------------------------------------------------- the online exam


def approve_exam(obj, user, data):
    rows = list(obj.questions.all())
    if len(rows) < obj.asked:
        raise Problem(f"The exam asks {obj.asked} questions but has {len(rows)}. Add more, or ask fewer.", code=409)
    obj.status, obj.approved_by = "approved", user
    obj.save()
    return "Approved. Candidates can be invited now."


def exam_status(status):
    def run(obj, user, data):
        obj.status = status
        obj.save()
        return "Saved."
    return run


EXAMS = {"recruiter": "all:vcudxi", "hr_exec": "all:v", "hr_head": "all:vcudxi"}


@register
class Exams(Resource):
    key, module, model = "exams", "recruitment", m.Exam
    help = "Questions on what a role must know. Each candidate gets a random choice of them. A person approves the questions before anyone is invited."
    list_fields = ("title", "designation", "questions", "asked", "minutes", "pass_percent", "status")
    filters, search, natural_key = ("status", "designation"), ("title",), ("title",)
    readonly = ("status",)
    grants = EXAMS
    children = (("exam-questions", "exam"), ("exam-sittings", "exam"))
    computed = {"questions": ("Questions", "int", lambda e: e.questions.count())}
    actions = [Action("approve", "Approve the questions", approve_exam, "update", when=lambda e: e.status == "draft", primary=True, help="Read every question and check the marked answer first."),
               Action("change", "Change the questions", exam_status("draft"), "update", when=lambda e: e.status == "approved", help="Nobody can be invited until it is approved again. Exams that have started are not affected."),
               Action("retire", "Stop using it", exam_status("retired"), "update", when=lambda e: e.status != "retired", danger=True)]

    def clean(self, obj, user, created):
        if not 1 <= obj.pass_percent <= 100:
            raise Problem("Enter a percentage from 1 to 100.", "pass_percent")
        if not 5 <= obj.minutes <= 240:
            raise Problem("Between 5 minutes and 4 hours.", "minutes")
        if obj.asked < 1 or obj.days_open < 1:
            raise Problem("Enter at least 1.", "asked" if obj.asked < 1 else "days_open")


@register
class ExamQuestions(Resource):
    key, module, model = "exam-questions", "recruitment", m.ExamQuestion
    list_fields = ("text", "topic", "options", "answer", "by_ai")
    filters, search = ("exam", "topic"), ("text",)
    grants = EXAMS

    def clean(self, obj, user, created):
        if obj.exam.status != "draft":
            raise Problem("This exam is approved. Press “Change the questions” first.", code=409)
        obj.options = [str(x).strip()[:300] for x in obj.options if str(x).strip()] if isinstance(obj.options, list) else []
        if not 2 <= len(obj.options) <= 6 or len(set(obj.options)) != len(obj.options):
            raise Problem("Give two to six different answers.", "options")
        if not 1 <= obj.answer <= len(obj.options):
            raise Problem("Enter the number of the right answer, counted from 1.", "answer")


def judge(ok):
    def run(obj, user, data):
        exams.judge(obj, ok, data["note"], user)
        return "Saved."
    return run


@register
class ExamSittings(Resource):
    key, module, model = "exam-sittings", "recruitment", m.ExamSitting
    label, label_plural = "Online exam", "Online exams"
    company_path, site_path = "application__job__company", "application__job__site"
    list_fields = ("application", "exam", "status", "score", "passed", "review", "finished_at")
    filters, search = ("application", "exam", "status", "review", "passed"), ("application__candidate__name",)
    creatable = editable = deletable = False
    grants = {"recruiter": "all:vxp", "hr_exec": "scope:vp", "hr_head": "all:vxp"}
    actions = [Action("accept", "Accept the exam", judge(True), "process", [F("note", "longtext", "Why the signs do not matter", True)], when=lambda s: s.review == "to_review", primary=True),
               Action("not-accept", "Do not accept it", judge(False), "process", [F("note", "longtext", "Reason", True)], when=lambda s: s.review == "to_review", danger=True),
               Action("cancel", "Cancel the invitation", lambda s, u, d: exams.cancel(s), "process", when=lambda s: s.status == "invited", danger=True)]


def lift(obj, user, data):
    obj.lifted_at, obj.lifted_by, obj.lifted_note = timezone.now(), user, data["note"][:250]
    obj.save()
    return f"{obj.candidate} can apply again."


@register
class Paused(Resource):
    key, module, model = "paused-candidates", "recruitment", m.ApplicationBlock
    label, label_plural = "Paused candidate", "Paused candidates"
    help = "People who turned our offer down or did not pass a round. They cannot apply for any job in the group until the date shown."
    list_fields = ("candidate", "reason", "detail", "start", "until", "refused", "lifted_at")
    filters, search, date_field = ("reason", "candidate"), ("candidate__name", "candidate__email", "candidate__phone"), "until"
    creatable = editable = deletable = False
    grants = {"recruiter": "all:vx", "hr_exec": "all:v", "hr_head": "all:vxp"}
    actions = [Action("lift", "Let them apply again", lift, "process", [F("note", "longtext", "Reason", True)], when=lambda b: not b.lifted_at and b.until > timezone.localdate())]


# ---------------------------------------------------------------- offers


def send(obj, user, data):
    flows.send_offer(obj, user)
    return "The offer was emailed to the candidate."


def revise(obj, user, data):
    if data["annual_ctc"] <= 0:
        raise Problem("Enter the new CTC.", "annual_ctc")
    obj.response = "superseded"
    obj.save()
    new = m.Offer.objects.create(application=obj.application, version=obj.version + 1, revises=obj, designation=obj.designation, grade=obj.grade, category=obj.category, manager=obj.manager, structure=obj.structure, annual_ctc=data["annual_ctc"], over_budget=flows.over_budget(obj.application, data["annual_ctc"]),
                                 breakup=flows.breakup_rows(obj.structure, data["annual_ctc"], obj.application.job.company), joining_on=data["joining_on"] or obj.joining_on, expires_on=data["expires_on"], created_by=user)
    flows.wf.submit("offer", new, user)
    return {"detail": f"Version {new.version} was sent for approval.", "go": f"/r/offers/{new.pk}"}


def withdraw_offer(obj, user, data):
    obj.response, obj.response_note = "withdrawn", data["reason"]
    obj.save()
    flows.email_candidate(obj.application.candidate, "Your offer has been withdrawn", f"Dear {obj.application.candidate.name},\n\nWe are sorry to tell you that our offer has been withdrawn.")
    return "The offer was withdrawn."


def confirm_joining(obj, user, data):
    obj.joining_on = data["joining_on"]
    obj.save()
    return "Joining date confirmed."


def convert(obj, user, data):
    e = flows.convert(obj, user)
    return {"detail": f"{e.name} is now {e.code}.", "go": f"/r/employees/{e.pk}"}


def accept_offer(obj, user, data):
    if user.candidate_id != obj.application.candidate_id:
        raise Problem("Only the candidate can answer an offer.", code=403)
    flows.respond(obj, True, data["name"], data["note"])
    return "Thank you. Your acceptance is recorded."


def decline_offer(obj, user, data):
    if user.candidate_id != obj.application.candidate_id:
        raise Problem("Only the candidate can answer an offer.", code=403)
    flows.respond(obj, False, "", data["note"])
    return "Your reply is recorded."


OPEN = ("not_sent", "sent", "accepted")


@register
class Offers(Resource):
    key, module, model, workflow = "offers", "offers", m.Offer, "offer"
    company_path, site_path, candidate_path = "application__job__company", "application__job__site", "application__candidate"
    help = "The pay breakup comes from the salary structure. After approval, send it to the candidate to accept online."
    list_fields = ("application", "version", "designation", "annual_ctc", "joining_on", "status", "response")
    filters, search, date_field = ("application", "status", "response"), ("application__candidate__name",), "joining_on"
    grants = {"recruiter": "all:vcuxp", "hr_exec": "scope:vp", "hr_head": "all:vcuxp", "payroll": "scope:v", "candidate": "own:v"}
    actions = [Action("send", "Send to candidate", send, "process", when=lambda o: o.status == "approved" and o.response == "not_sent", primary=True),
               Action("accept", "Accept this offer", accept_offer, "view", [F("name", "text", "Type your full name to accept", True), F("note", "longtext")], when=lambda o: o.response == "sent", primary=True),
               Action("decline", "Decline", decline_offer, "view", [F("note", "longtext", "Reason")], when=lambda o: o.response == "sent", danger=True),
               Action("revise", "Revise", revise, "process", [F("annual_ctc", "money", "New yearly CTC", True), F("joining_on", "date"), F("expires_on", "date", required=True)], when=lambda o: o.status == "approved" and o.response in ("not_sent", "sent", "declined", "expired")),
               Action("confirm-date", "Confirm joining date", confirm_joining, "process", [F("joining_on", "date", required=True)], when=lambda o: o.response == "accepted" and o.application.stage != "hired"),
               Action("convert", "Create the employee", convert, "process", when=lambda o: o.response == "accepted" and o.application.stage != "hired", primary=True, help="This happens by itself when all documents and checks are clear. Press it only to do it earlier."),
               Action("withdraw-offer", "Withdraw the offer", withdraw_offer, "process", [F("reason", "longtext", required=True)], when=lambda o: o.status == "approved" and o.response in OPEN and o.application.stage != "hired", danger=True)]

    def restrict(self, qs, access, action):
        return qs if access.beyond_own(self, "view") else qs.exclude(response="not_sent")

    def available_actions(self, obj, access):
        mine = access.candidate_id is not None and access.candidate_id == obj.application.candidate_id
        return [a for a in super().available_actions(obj, access) if (a.name in ("accept", "decline")) == mine]

    def clean(self, obj, user, created):
        if obj.application.stage in ("rejected", "withdrawn", "hired"):
            raise Problem("This application is closed.", "application")
        if created and obj.application.stage not in ("selected", "offered"):
            raise Problem("Move the candidate to “Selected” first. All rounds must be passed for that.", "application")
        if created and m.Offer.objects.filter(application=obj.application, response__in=OPEN).exclude(status__in=["rejected", "withdrawn"]).exists():
            raise Problem("An offer already exists for this application. Revise that one.", "application")
        if obj.expires_on >= obj.joining_on:
            raise Problem("The offer must expire before the joining date.", "expires_on")
        if not obj.structure_id:
            from payroll.structure import default_structure

            obj.structure = default_structure(obj.application.job.company, obj.grade, obj.category)
        obj.breakup = flows.breakup_rows(obj.structure, obj.annual_ctc, obj.application.job.company)
        obj.over_budget = flows.over_budget(obj.application, obj.annual_ctc)


def moved_on(candidate):
    """The last cleared check or document creates the staff record."""
    e = joining.advance(candidate)
    return f"Saved. Nothing is missing any more, so {e.name} is now {e.code}." if e else "Saved."


def check_done(status):
    def run(obj, user, data):
        obj.status, obj.findings, obj.completed_on = status, data["findings"] or obj.findings, timezone.localdate()
        obj.save()
        return moved_on(obj.application.candidate)
    return run


simple("verifications", m.Verification, "offers", {"recruiter": "all:vcuxp", "hr_exec": "scope:vcup", "hr_head": "all:vcup"}, company_path="application__job__company", site_path="application__job__site", filters=("application", "kind", "status"), label="Background check", readonly=("status", "completed_on"),
       list_fields=("application", "kind", "contact", "status", "completed_on"), actions=[Action("clear", "Mark as clear", check_done("clear"), "process", [F("findings", "longtext")], when=lambda v: v.status != "clear", primary=True),
                                                                                          Action("discrepancy", "Record a discrepancy", check_done("discrepancy"), "process", [F("findings", "longtext", required=True)], danger=True, when=lambda v: v.status != "discrepancy"),
                                                                                          Action("not-needed", "Not needed", check_done("not_applicable"), "process", [F("findings", "longtext", "Reason", True)], when=lambda v: v.status == "pending")])


def verify_document(status):
    def run(obj, user, data):
        obj.status, obj.remarks = status, data.get("remarks") or ""
        obj.save()
        return moved_on(obj.candidate)
    return run


@register
class CandidateDocuments(Resource):
    key, module, model, candidate_path = "candidate-documents", "offers", m.CandidateDocument, "candidate"
    readonly = ("status",)
    filters = ("candidate", "status", "type")
    list_fields = ("candidate", "type", "file", "status")
    grants = {"recruiter": "all:vcup", "hr_exec": "scope:vcp", "hr_head": "all:vcp", "candidate": "own:vc"}
    actions = [Action("verify", "Verify", verify_document("verified"), "process", when=lambda d: d.status != "verified", primary=True), Action("reject", "Reject", verify_document("rejected"), "process", [F("remarks", required=True)], when=lambda d: d.status != "rejected", danger=True)]

    def clean(self, obj, user, created):
        if user.candidate_id and not user.employee_id:
            obj.candidate_id = user.candidate_id

    def defaults(self, user):
        return {"candidate": user.candidate_id} if user.candidate_id else {}


# ---------------------------------------------------------------- checklists


def finish_item(status):
    def run(obj, user, data):
        from core.access import Access

        if obj.assignee_id != user.pk and not Access.of(user).beyond_own("checklist-items", "process"):
            raise Problem("This task is assigned to someone else.", code=403)
        obj.status, obj.remarks, obj.done_by, obj.done_at = status, data.get("remarks") or obj.remarks, user, timezone.now()
        if data.get("recovery_amount") is not None:
            obj.recovery_amount = data["recovery_amount"]
        obj.save()
        c = obj.checklist
        if not c.items.filter(mandatory=True, status="open").exists():
            Checklist.objects.filter(pk=c.pk, completed_at__isnull=True).update(completed_at=timezone.now())
            from core.automation import emit

            c.refresh_from_db()
            emit("checklist.completed", c)
        return "Task closed."
    return run


simple("checklists", Checklist, "onboarding", {"employee": "own:v", "manager": "team:v", "recruiter": "all:v", "hr_exec": "scope:vcux", "hr_head": "all:vcudx", "payroll": "scope:v", "site_supervisor": "site:v", "candidate": "own:v"}, emp_path="employee", candidate_path="candidate", list_fields=("title", "kind", "employee", "progress", "due", "completed_at"),
       filters=("kind", "employee", "completed_at"), search=("title",), children=(("checklist-items", "checklist"),), computed={"progress": ("Done %", "int", lambda c: c.progress)}, readonly=("completed_at",), prepare=lambda self, qs: qs.prefetch_related("items"))


@register
class ChecklistItems(Resource):
    key, module, model, own_path = "checklist-items", "onboarding", ChecklistItem, "assignee"
    label, label_plural = "Task", "Tasks"
    emp_path = "checklist__employee"
    list_fields = ("title", "checklist", "department", "assignee", "due", "status")
    filters, search, date_field = ("checklist", "status", "department", "assignee"), ("title", "checklist__title"), "due"
    readonly = ("status",)
    grants = {"employee": "own:vp", "manager": "own:vp", "recruiter": "own:vp", "hr_exec": "scope:vcup", "hr_head": "all:vcudp", "payroll": "scope:vp", "site_supervisor": "own:vp", "sysadmin": "own:vp", "candidate": "own:vp"}
    actions = [Action("done", "Mark as done", finish_item("done"), "process", [F("remarks", "longtext"), F("recovery_amount", "money", "Dues to recover")], when=lambda i: i.status == "open", primary=True),
               Action("skip", "Not applicable", finish_item("not_applicable"), "process", [F("remarks", "longtext", "Reason", True)], when=lambda i: i.status == "open")]

    def own_q(self, access):
        from django.db.models import Q

        return Q(assignee=access.user) | (Q(checklist__candidate=access.candidate_id) if access.candidate_id else Q(pk__in=[]))


simple("checklist-templates", ChecklistTemplateItem, "onboarding", {"hr_exec": "scope:v", "hr_head": "all:vcudi"}, label="Checklist template task", list_fields=("kind", "order", "title", "department", "due_offset", "mandatory", "active"), filters=("kind", "department"), search=("title",))
flows.event("checklist.completed", "Every task on a checklist is done", "/r/checklists/{id}")
