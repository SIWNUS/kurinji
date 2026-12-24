"""Recruitment steps that touch more than one record."""
import datetime
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from core import workflow as wf
from core.automation import action, dates, emit, event
from core.db import atomic
from core.errors import Problem
from core.letters import issue
from core.models import Checklist, ChecklistItem, ChecklistTemplateItem, User
from core.notify import notify

from . import joining, rounds
from .models import STAGES, Application, Candidate, Interview, Job, Offer, RecruitmentCost, Requisition, StageChange

LABEL = dict(STAGES)


def move(app, stage, user, note=""):
    if stage == app.stage:
        return app
    if app.stage == "hired":
        raise Problem("This candidate has already been hired.")
    StageChange.objects.create(application=app, by=user, old=app.stage, new=stage, note=note)
    today = timezone.localdate()
    if stage == "shortlisted":
        app.shortlisted_on = today
    if stage == "selected":
        app.selected_on = today
    app.stage, app.stage_since = stage, timezone.now()
    app.save()
    emit("application.moved", app)
    return app


def plan_room(req):
    """Positions left in the approved manpower plan, or None when no plan covers this site, department and job."""
    from django.db.models import Sum

    from core.dates import tax_year
    from org.models import HeadcountPlan
    from people.models import Employee

    here = {"site": req.site_id, "department": req.department_id, "designation": req.designation_id}
    plan = HeadcountPlan.objects.filter(**here, year=tax_year(timezone.localdate()), status="approved").aggregate(n=Sum("approved"))["n"]
    if plan is None:
        return None
    people = Employee.objects.filter(**here, status__in=["pre_joining", "active", "on_notice"]).count()
    # A replacement fills a place that is already counted. Other requests hold their places until somebody joins.
    asked = Requisition.objects.filter(**here, status__in=["pending", "approved"]).exclude(reason="replacement").exclude(pk=req.pk).prefetch_related("jobs__applications")
    held = 0
    for q in asked:
        jobs = q.jobs.all()
        if q.status == "approved" and jobs and all(j.status in ("filled", "closed") for j in jobs):
            continue
        held += max(0, q.openings - sum(1 for j in jobs for a in j.applications.all() if a.stage == "hired"))
    return {"approved": plan, "people": people, "held": held, "left": plan - people - held}


def check_plan(req):
    if req.reason == "replacement":
        return
    room = plan_room(req)
    if room and req.openings > room["left"]:
        raise Problem(f"The approved plan has {room['approved']} positions here. {room['people']} are filled and {room['held']} are already asked for, so {max(0, room['left'])} are left. Ask for fewer, or have the manpower plan raised first.", "openings")


def plan_text(req):
    if req.reason == "replacement":
        return "Replacement, no extra position"
    room = plan_room(req)
    return f"{room['approved']} approved, {room['people']} filled, {room['held']} asked for" if room else "No approved plan covers this position"


def over_budget(app, ctc):
    budget = app.job.requisition.budget_ctc if app.job.requisition else 0
    return max(Decimal(0), Decimal(ctc) - budget) if budget else Decimal(0)


def open_position(req, user=None):
    """An approved requisition becomes a job, ready for the recruiter to publish."""
    job = req.jobs.first()
    if job:
        return job
    from .models import JobDescription

    d = JobDescription.objects.filter(designation=req.designation).first()
    parts = [d.summary, d.responsibilities, d.requirements] if d else [f"We are hiring a {req.designation} for {req.site}."]
    return Job.objects.create(requisition=req, description=d, title=req.title, company=req.company, site=req.site, department=req.department, openings=req.openings, body="\n\n".join(p for p in parts if p),
                              skills=d.skills if d else [], min_experience=d.min_experience if d else 0, created_by=user)


def requisition_approved(req, user):
    req.approved_on = timezone.localdate()
    req.save()


wf.workflow("requisition", "Manpower requisition", "requisitions", lambda o: {"Openings": o.openings, "Site": str(o.site), "Department": str(o.department), "Reason": o.get_reason_display(), "Needed by": str(o.needed_by or ""), "Manpower plan": plan_text(o), "Justification": o.justification}, approved=requisition_approved)
event("requisition.approved", "A manpower requisition is approved", "/r/requisitions/{id}")
event("application.moved", "A candidate moves to another stage", "/r/applications/{id}")
event("offer.accepted", "A candidate accepts an offer", "/r/offers/{id}")
event("applications.created", "A new application arrives", "/r/applications/{id}")


@action("create_position", "Create the recruitment position")
def _create_position(obj, rule, url, extra):
    job = open_position(obj)
    from core.access import users_with_role

    notify(users_with_role("recruiter"), f"New position to fill: {job}", f"{job.openings} openings at {job.site}.", f"/r/jobs/{job.pk}", "alert")
    return f"Job {job.pk}"


# ---------------------------------------------------------------- offers


def offer_approved(offer, user):
    move(offer.application, "offered", user)


def salary_table(rows):
    body = "".join(f"<tr><td>{r['name']}</td><td>{float(r['monthly']):,.0f}</td><td>{float(r['yearly']):,.0f}</td></tr>" for r in rows)
    return f"<table><tr><th>Component</th><th>Monthly ₹</th><th>Yearly ₹</th></tr>{body}</table>"


def breakup_rows(structure, ctc, company=None):
    from decimal import Decimal

    from payroll.models import SalaryComponent
    from payroll.structure import breakup, employer_share

    names = dict(SalaryComponent.objects.values_list("code", "name"))
    company = company or structure.company
    got = breakup(structure, ctc, company)
    if structure.employer_in_ctc:
        got = got | {k: str(v) for k, v in employer_share(got, company).items()}
    return [{"code": k, "name": names[k], "monthly": v, "yearly": str(Decimal(v) * 12)} for k, v in got.items()]


def send_offer(offer, user):
    if offer.status != "approved" or offer.response != "not_sent":
        raise Problem("Only an approved offer that has not been sent can be sent.")
    app = offer.application
    with atomic():
        offer.letter = issue("offer", candidate=app.candidate, company=app.job.company, user=user, extra={
            "designation": offer.designation, "annual_ctc": f"₹{offer.annual_ctc:,.0f}", "joining_on": offer.joining_on, "expires_on": offer.expires_on, "site": app.job.site, "salary_table": salary_table(offer.breakup)})
        offer.response, offer.sent_at = "sent", timezone.now()
        offer.save()
        user_ = candidate_user(app.candidate)
    email_candidate(app.candidate, f"Your offer from {app.job.company}", f"Dear {app.candidate.name},\n\nWe are pleased to offer you the position of {offer.designation}. Please read the offer and reply by {offer.expires_on:%d %B %Y}.\n\n{signin_link(user_)}")
    return offer


def respond(offer, accept, name, note="", ip=""):
    if offer.response != "sent":
        raise Problem("This offer is no longer open.", code=409)
    if timezone.localdate() > offer.expires_on:
        offer.response = "expired"
        offer.save()
        raise Problem(f"This offer expired on {offer.expires_on:%d %b %Y}. Please contact the recruiter.", code=409)
    if accept and len(name.strip()) < 3:
        raise Problem("Type your full name to accept.", "name")
    with atomic():
        offer.response = "accepted" if accept else "declined"
        offer.accepted_name, offer.response_note, offer.responded_at = name.strip() if accept else "", note, timezone.now()
        offer.save()
        if accept:
            emit("offer.accepted", offer)
        else:
            app = offer.application
            app.rejection_reason, app.rejection_note = "candidate_declined", note
            app.save()
            move(app, "withdrawn", None, "Offer declined")
            rounds.block(app, "declined_offer", f"Offer for {app.job} declined. {note}".strip())
    if offer.created_by:
        notify([offer.created_by], f"Offer {offer.response}: {offer.application.candidate}", note, f"/r/offers/{offer.pk}", "recruitment")


wf.workflow("offer", "Job offer", "offers", lambda o: {"Candidate": str(o.application.candidate), "Job": str(o.application.job), "Yearly CTC": f"₹{o.annual_ctc:,.0f}", "Budget": f"₹{o.application.job.requisition.budget_ctc:,.0f}" if o.application.job.requisition else "", "Above the budget": f"₹{o.over_budget:,.0f}" if o.over_budget else "", "Joining": o.joining_on.isoformat()}, approved=offer_approved)


# ---------------------------------------------------------------- candidate accounts


def candidate_user(candidate):
    from core.models import Role, UserRole

    u = User.objects.filter(candidate=candidate).first()
    if not u:
        name = candidate.email.lower()
        if User.objects.filter(username=name).exists():
            name = f"candidate-{candidate.pk}"
        u = User.objects.create_user(name, None, email=candidate.email, full_name=candidate.name, candidate=candidate)
        UserRole.objects.create(user=u, role=Role.objects.get(key="candidate"))
    return u


def signin_link(user):
    from django.conf import settings
    from django.core import signing

    token = signing.dumps({"u": user.pk, "p": user.password[-12:]}, salt="candidate-link")
    return f"{settings.SITE_URL}/candidate-link?token={token}"


def email_candidate(candidate, subject, body):
    from django.conf import settings
    from django.core.mail import send_mail

    from core.db import in_practice, on_commit
    from core.notify import inside_only

    if not in_practice() and not inside_only.get() and candidate.email:
        on_commit(lambda: send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [candidate.email], fail_silently=True))


def answer_interview(interview, reply, note=""):
    if interview.status != "scheduled":
        raise Problem("This interview is no longer planned.", code=409)
    if reply not in ("accepted", "declined", "other_time"):
        raise Problem("Choose an answer.", "reply")
    interview.reply, interview.reply_note, interview.replied_at = reply, note[:300], timezone.now()
    interview.save()
    said = {"accepted": "will come", "declined": "will not come", "other_time": "asks for another time"}[reply]
    people = {u.pk: u for u in (interview.created_by, interview.application.job.recruiter) if u}
    notify(list(people.values()), f"{interview.application.candidate} {said}: interview for {interview.application.job}", note[:300], f"/r/interviews/{interview.pk}", "recruitment")
    return interview


# ---------------------------------------------------------------- checklists


def make_checklist(kind, title, *, employee=None, candidate=None, start=None, user=None):
    """Creates the tasks for a joiner or leaver and gives each one to the right department."""
    from core.access import users_with_role
    from core.conditions import match

    if Checklist.objects.filter(kind=kind, employee=employee, candidate=candidate).exists() and kind != "other":
        return Checklist.objects.filter(kind=kind, employee=employee, candidate=candidate).first()
    start = start or timezone.localdate()
    c = Checklist.objects.create(kind=kind, title=title, employee=employee, candidate=candidate, created_by=user)
    roles = {"hr": "hr_exec", "it": "sysadmin", "admin": "hr_exec", "ehs": "site_supervisor", "finance": "payroll", "stores": "site_supervisor"}
    seen, last = {}, start
    for t in ChecklistTemplateItem.objects.filter(kind=kind, active=True):
        if employee and not match(employee, t.applies_to):
            continue
        who = None
        if t.department == "manager" and employee and employee.manager:
            who = User.objects.filter(employee=employee.manager, is_active=True).first()
        elif t.department == "employee" and employee:
            who = User.objects.filter(employee=employee, is_active=True).first()
        elif t.department == "candidate" and candidate:
            who = User.objects.filter(candidate=candidate).first()
        elif t.department in roles:
            who = users_with_role(roles[t.department], getattr(employee, "company_id", None), getattr(employee, "site_id", None)).first() or users_with_role("hr_head").first()
        due = start + datetime.timedelta(days=t.due_offset)
        last = max(last, due)
        ChecklistItem.objects.create(checklist=c, title=t.title, department=t.department, assignee=who, due=due, mandatory=t.mandatory, created_by=user)
        if who:
            seen.setdefault(who.pk, (who, []))[1].append(t.title)
    c.due = last
    c.save()
    for who, titles in seen.values():
        notify([who], title, "Your tasks: " + "; ".join(titles), "/tasks", "task")
    return c


@action("pre_joining_checklist", "Create the pre-joining checklist")
def _pre(obj, rule, url, extra):
    a = obj.application
    candidate_user(a.candidate)
    return str(make_checklist("pre_joining", f"Before {a.candidate} joins", candidate=a.candidate, start=timezone.localdate()))


@action("onboarding_checklist", "Create onboarding tasks for every department")
def _onboard(obj, rule, url, extra):
    c = make_checklist("onboarding", f"Onboarding {obj.name}", employee=obj, start=obj.joined_on)
    from performance.learning import assign_mandatory

    return f"{c}; {assign_mandatory([obj])} mandatory courses"


# ---------------------------------------------------------------- conversion


def convert(offer, user, code=None):
    """Accepted offer to employee. Copies what the candidate already gave, and opens their job, salary and account."""
    from core.models import Role, UserRole
    from payroll.models import PayCycle
    from payroll.structure import set_salary
    from people import services
    from people.models import Employee, EmployeeDocument

    app, c = offer.application, offer.application.candidate
    if offer.response != "accepted":
        raise Problem("The candidate has not accepted this offer.")
    if app.stage == "hired":
        raise Problem("This candidate is already an employee.", code=409)
    bad = app.verifications.filter(status__in=["pending", "discrepancy"])
    if bad.exists():
        raise Problem(f"Finish these checks first: {', '.join(v.get_kind_display().lower() for v in bad)}.")
    job = app.job
    first, _, last = c.name.partition(" ")
    with atomic():
        e = Employee(code=code or services.next_code(job.company), first_name=first, last_name=last, status="pre_joining" if offer.joining_on > timezone.localdate() else "active", personal_email=c.email, phone=c.phone,
                     joined_on=offer.joining_on, company=job.company, site=job.site, department=job.department, designation=offer.designation, grade=offer.grade, category=offer.category, manager=offer.manager,
                     pay_cycle=PayCycle.objects.filter(active=True).filter(company__in=[job.company]).first() or PayCycle.objects.filter(active=True, company__isnull=True).first(), created_by=user)
        e.probation_end = services.probation_end(e)
        e.save()
        services.open_job(e)
        joining.apply(e, c)
        set_salary(e, offer.structure, offer.annual_ctc, offer.joining_on, user=user)
        for d in c.documents.exclude(status="rejected"):
            row = EmployeeDocument.objects.create(employee=e, type=d.type, status=d.status, file=d.file, created_by=user)
            type(d.file).objects.filter(pk=d.file_id).update(employee=e, owner_resource="employee-documents", owner_id=row.pk)
        u = candidate_user(c)
        u.employee, u.candidate = e, c
        u.save()
        UserRole.objects.filter(user=u, role__key="candidate").delete()
        UserRole.objects.get_or_create(user=u, role=Role.objects.get(key="employee"))
        c.employee = e
        c.save()
        move(app, "hired", user)
        if c.source == "agency" and c.agency and c.agency.fee_percent:
            RecruitmentCost.objects.create(job=job, agency=c.agency, kind="agency_fee", amount=(offer.annual_ctc * c.agency.fee_percent / 100).quantize(Decimal("0.01")), date=offer.joining_on, created_by=user)
        if job.applications.filter(stage="hired").count() >= job.openings:
            job.status = "filled"
            job.save()
        pay = {"annual_ctc": f"₹{offer.annual_ctc:,.0f}", "salary_table": salary_table(offer.breakup), "confirmed_on": e.joined_on}
        how = f"Your staff code is {e.code}. To sign in, open {settings.SITE_URL}/forgot, enter {u.username} and choose a password."
        if e.probation_end:
            issue("probation", employee=e, user=user, extra=pay, tell=(f"You are selected, {e.first_name}. Welcome to {e.company}", f"{how} Your letter of selection and probation is ready to sign. The probation ends on {e.probation_end:%d %B %Y}. After that you get the appointment letter."))
        else:  # a job without probation starts with the appointment letter
            e.confirmed_on = e.joined_on
            e.save()
            issue("appointment", employee=e, user=user, extra=pay, tell=(f"Welcome to {e.company}, {e.first_name}", f"{how} Your appointment letter is ready to sign."))
        notify([x for x in {job.recruiter, offer.created_by} if x], f"{e.name} is now {e.code}", f"Staff record, salary, account and letter were made from the application. Joining on {e.joined_on:%d %b %Y}.", f"/r/employees/{e.pk}", "recruitment")
        if e.status == "active":
            emit("employee.joined", e)
    return e


@dates("interview.tomorrow", "An interview is coming up", window=0, url="/r/interviews/{id}")
def _interviews(a, b):
    return [(i, b) for i in Interview.objects.filter(starts_at__date=b, status="scheduled")]


def expire_offers(today):
    return Offer.objects.filter(response="sent", expires_on__lt=today).update(response="expired")


__all__ = ["Application", "Candidate", "Requisition"]
