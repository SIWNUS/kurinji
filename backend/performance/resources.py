import datetime
from decimal import Decimal

from django.db.models import Avg, Q
from django.utils import timezone

from core import workflow as wf
from core.access import Access
from core.automation import action, dates, emit, event
from core.dates import DAY
from core.errors import Problem
from core.models import Notification
from core.notify import notify, users_of
from core.resources import HR_RECORD, MASTER, REGISTRY, Action, F, Resource, register, simple
from people.models import Employee

from . import learning
from . import models as m

LIB = {**MASTER, "employee": "own:v", "sysadmin": "", "payroll": "", "recruiter": ""}
LIB = {k: v for k, v in LIB.items() if v}
TEAM = {"employee": "own:vcu", "manager": "team:vcux", "hr_exec": "scope:vcudxi", "hr_head": "all:vcudxip"}

simple("kras", m.Kra, "performance", LIB, label="Key result area", label_plural="Key result areas", search=("name",), natural_key=("name",), lookup=True, children=(("kpis", "kra"),))
simple("kpis", m.Kpi, "performance", LIB, label="KPI", label_plural="KPI library", search=("name",), filters=("kra", "designation"), natural_key=("kra", "name"), lookup=True)

# ---------------------------------------------------------------- review cycles


def start_cycle(obj, user, data):
    obj.status = "active"
    obj.save()
    emit("cycle.started", obj)
    return f"The cycle has started. {obj.appraisals.count()} appraisals were assigned."


def assign_appraisals(cycle):
    people = Employee.objects.filter(status="active", joined_on__lt=cycle.end, contractor__isnull=True)
    if cycle.company_id:
        people = people.filter(company=cycle.company)
    have = set(cycle.appraisals.values_list("employee", flat=True))
    rows = [m.Appraisal(employee=e, cycle=cycle, reviewer_id=e.manager_id) for e in people if e.pk not in have]
    m.Appraisal.objects.bulk_create(rows, batch_size=1000)
    users = users_of([r.employee_id for r in rows])
    Notification.objects.bulk_create([Notification(user=u, title=f"{cycle.name}: write your self-assessment", body=f"Finish it by {cycle.self_due:%d %b %Y}.", url="/appraisals", category="task") for u in users], batch_size=1000)
    return len(rows)


def close_cycle(obj, user, data):
    left = obj.appraisals.exclude(stage="completed").count()
    if left and not data["force"]:
        raise Problem(f"{left} appraisals are not complete. Finish them, or tick “Close anyway”.", "force")
    obj.status = "closed"
    obj.save()
    return "The cycle is closed."


def calibration(obj, user, data):
    obj.status = "calibration"
    obj.save()
    return "Managers can no longer change ratings. HR can now calibrate."


simple("review-cycles", m.ReviewCycle, "performance", {**LIB, "management": "all:v"}, search=("name",), natural_key=("name",), company_path="company", shared_when_blank=True, lookup=True, readonly=("status",),
       actions=[Action("start", "Start the cycle", start_cycle, "update", when=lambda c: c.status == "planned", primary=True), Action("calibrate", "Move to calibration", calibration, "update", when=lambda c: c.status == "active"),
                Action("close", "Close", close_cycle, "update", [F("force", "bool", "Close anyway")], when=lambda c: c.status in ("active", "calibration"))],
       clean=lambda self, o, u, c: _cycle_dates(o))


def _cycle_dates(o):
    if not o.start < o.end or o.self_due > o.manager_due:
        raise Problem("Check the dates: the start must be before the end, and self-assessment must be due before the manager's review.", "end")


event("cycle.started", "An appraisal cycle starts", "/r/review-cycles/{id}")


@action("assign_appraisals", "Assign appraisals to everyone eligible")
def _assign(obj, rule, url, extra):
    return f"{assign_appraisals(obj)} appraisals"


def agree(obj, user, data):
    if obj.employee_id == user.employee_id:
        raise Problem("Your manager agrees your goals.", code=403)
    obj.status = "agreed"
    obj.save()
    notify(users_of([obj.employee]), f"Goal agreed: {obj.title}", "", "/goals", "performance")
    return "The goal is agreed."


@register
class Goals(Resource):
    key, module, model, emp_path = "goals", "performance", m.Goal, "employee"
    list_fields = ("employee", "title", "cycle", "target", "achieved", "score", "weight", "status")
    filters, search = ("employee", "cycle", "status", "level"), ("title", "employee__search")
    computed = {"score": ("Score %", "number", lambda g: g.score)}
    readonly = ("status",)
    grants = TEAM

    def own_q(self, access):
        """People also see the goals of the organisation and of their department, to link their own to them."""
        q, e = super().own_q(access), access.user.employee
        if e:
            q |= Q(level="organisation", employee__company=e.company_id) | Q(level="department", employee__department=e.department_id, employee__company=e.company_id)
        return q

    def restrict(self, qs, access, action):
        return qs if action == "view" or access.has_role("hr_exec", "hr_head") else qs.filter(employee__in=[*access.own_ids, *access.team_ids])

    actions = [Action("agree", "Agree this goal", agree, "update", when=lambda g: g.status == "proposed", primary=True)]

    def clean(self, obj, user, created):
        if obj.weight > 100:
            raise Problem("The weight cannot be more than 100.", "weight")
        total = sum(m.Goal.objects.filter(employee=obj.employee, cycle=obj.cycle).exclude(pk=obj.pk).exclude(status="dropped").values_list("weight", flat=True))
        if total + obj.weight > 100:
            raise Problem(f"The weights of all goals add up to {total + obj.weight}. They cannot pass 100.", "weight")
        if obj.cycle.status == "closed":
            raise Problem("This cycle is closed.", "cycle")
        if not created and obj.status == "agreed" and obj.employee_id == user.employee_id:
            old = m.Goal.objects.get(pk=obj.pk)
            if (old.title, old.target, old.weight, old.kpi_id) != (obj.title, obj.target, obj.weight, obj.kpi_id):
                raise Problem("This goal is agreed, so you can update only what you have achieved.", code=403)


# ---------------------------------------------------------------- appraisals


def goal_score(a):
    rows = [(g.score, g.weight) for g in m.Goal.objects.filter(employee=a.employee_id, cycle=a.cycle_id, status__in=["agreed", "completed"]).select_related("kpi")]
    w = sum(x[1] for x in rows)
    return round(Decimal(str(sum(s * x for s, x in rows) / w)), 2) if w else None


def rating(data, name="rating"):
    if data[name] is None or not 1 <= data[name] <= 5:
        raise Problem("Give a rating from 1 to 5.", name)
    return data[name]


def self_submit(obj, user, data):
    if obj.employee_id != user.employee_id:
        raise Problem("Only the employee can send the self-assessment.", code=403)
    obj.self_rating, obj.self_comment, obj.stage = rating(data), data["comment"], "manager"
    obj.goal_score = goal_score(obj)
    obj.save()
    notify(users_of([obj.reviewer]), f"Review {obj.employee.name}", f"The self-assessment is ready. Finish your review by {obj.cycle.manager_due:%d %b %Y}.", f"/appraisals/{obj.pk}", "task")
    return "Sent to your manager."


def manager_submit(obj, user, data):
    if obj.employee_id == user.employee_id:
        raise Problem("You cannot review yourself.", code=403)
    if obj.cycle.status not in ("active", "calibration"):
        raise Problem("This cycle is closed.", code=409)
    obj.manager_rating, obj.manager_comment, obj.recommended_increment, obj.promotion_recommended = rating(data), data["comment"], data["increment"], data["promotion"]
    obj.goal_score, obj.stage = goal_score(obj), "calibration"
    obj.save()
    return "Sent to HR for calibration."


def calibrate(obj, user, data):
    if obj.employee_id == user.employee_id:
        raise Problem("Someone else must calibrate your appraisal.", code=403)
    obj.final_rating, obj.calibration_note, obj.stage = rating(data), data["note"], "approval"
    guide, text = obj.cycle.increment_guide.get(str(int(obj.final_rating))), ""
    if obj.recommended_increment is None and guide is not None:
        obj.recommended_increment = Decimal(str(guide))
        text = f" The guide of this cycle suggests {guide}% for this rating."
    obj.save()
    return "Calibrated. The HR head can now approve it." + text


def approve_appraisal(obj, user, data):
    if obj.employee_id == user.employee_id:
        raise Problem("Someone else must approve your appraisal.", code=403)
    obj.stage, obj.completed_at = "completed", timezone.now()
    obj.save()
    notify(users_of([obj.employee]), "Your appraisal is complete", f"Final rating: {obj.final_rating}.", f"/appraisals/{obj.pk}", "performance")
    return "Approved."


def propose_increment(obj, user, data):
    """Turns the recommendation into a movement request, which people approve like any other."""
    from core import services

    s = obj.employee.salaries.filter(end__isnull=True).first()
    if not s or not s.annual_ctc:
        raise Problem("This person has no yearly CTC to increase.")
    ctc = (s.annual_ctc * (1 + data["percent"] / 100)).quantize(Decimal("1"))
    mv = services.save(REGISTRY["movements"], user, {"employee": obj.employee_id, "kind": "salary_revision", "effective_from": data["effective_from"].isoformat(), "new_ctc": str(ctc), "structure": s.structure_id, "reason": f"{obj.cycle.name}: {data['percent']}% on a rating of {obj.final_rating}"})
    return f"Sent for approval: ₹{s.annual_ctc:,.0f} to ₹{ctc:,.0f} (movement {mv.pk})."


@register
class Appraisals(Resource):
    key, module, model, emp_path = "appraisals", "performance", m.Appraisal, "employee"
    list_fields = ("employee", "cycle", "reviewer", "stage", "goal_score", "self_rating", "manager_rating", "final_rating")
    filters, search = ("cycle", "stage", "employee", "reviewer", "promotion_recommended"), ("employee__search",)
    creatable = editable = deletable = False
    grants = {"employee": "own:vc", "manager": "team:vup", "hr_exec": "scope:vxup", "hr_head": "all:vxupa"}
    children = (("feedback", "appraisal"),)
    actions = [Action("self", "Send self-assessment", self_submit, "create", [F("rating", "number", "Your rating, 1 to 5", True), F("comment", "longtext", "What went well, and what you need", True)], when=lambda a: a.stage == "self", primary=True),
               Action("midyear", "Add a mid-year note", lambda o, u, d: _mid(o, d), "update", [F("comment", "longtext", required=True)], when=lambda a: a.stage == "self"),
               Action("review", "Send manager review", manager_submit, "process", [F("rating", "number", "Rating, 1 to 5", True), F("comment", "longtext", required=True), F("increment", "number", "Recommended increment %"), F("promotion", "bool", "Recommend for promotion")], when=lambda a: a.stage == "manager", primary=True),
               Action("calibrate", "Calibrate", calibrate, "update", [F("rating", "number", "Final rating, 1 to 5", True), F("note", "longtext", "Reason for any change", True)], when=lambda a: a.stage in ("calibration", "approval"), primary=True),
               Action("approve", "Approve", approve_appraisal, "approve", when=lambda a: a.stage == "approval", primary=True), Action("increment", "Propose the increment", propose_increment, "approve", [F("percent", "number", required=True), F("effective_from", "date", required=True)], when=lambda a: a.stage == "completed")]

    def available_actions(self, obj, access):
        mine = obj.employee_id in access.own_ids
        hr = access.has_role("hr_exec", "hr_head")
        return [a for a in super().available_actions(obj, access) if (a.name == "self") == mine and (a.name != "calibrate" or hr)]

    def hidden_fields(self, access, obj=None):
        if obj is not None and obj.employee_id in access.own_ids and obj.stage != "completed":
            return {"manager_comment", "manager_rating", "final_rating", "calibration_note", "recommended_increment", "promotion_recommended", "goal_score"}
        return {"recommended_increment", "calibration_note"} if obj is not None and obj.employee_id in access.own_ids else set()


def _mid(o, d):
    o.midyear_comment = d["comment"]
    o.save()
    return "Saved."


def give(obj, user, data):
    if obj.giver_id != user.employee_id:
        raise Problem("Only the person asked can answer.", code=403)
    obj.rating, obj.strengths, obj.improvements, obj.submitted_at = rating(data), data["strengths"], data["improvements"], timezone.now()
    obj.save()
    return "Thank you. Your name is not shown to the person reviewed."


@register
class FeedbackResource(Resource):
    """The giver's name is visible to HR and the giver, never to the person being reviewed."""

    key, module, model, emp_path = "feedback", "performance", m.Feedback, "appraisal__employee"
    label, label_plural = "Feedback", "Feedback"
    list_fields = ("appraisal", "giver", "relation", "rating", "submitted_at")
    filters = ("appraisal", "submitted_at")
    readonly = ("rating", "strengths", "improvements")
    colleague_fields = ("giver",)
    editable = False
    grants = {"employee": "own:v", "manager": "team:vcd", "hr_exec": "scope:vcd", "hr_head": "all:vcd"}
    actions = [Action("give", "Give feedback", give, "view", [F("rating", "number", "Rating, 1 to 5", True), F("strengths", "longtext", required=True), F("improvements", "longtext", required=True)], when=lambda f: not f.submitted_at, primary=True)]

    def own_q(self, access):
        return Q(giver__in=access.own_ids) | Q(appraisal__employee__in=access.own_ids, appraisal__stage="completed", submitted_at__isnull=False)

    def restrict(self, qs, access, action):
        if access.has_role("hr_exec", "hr_head"):
            return qs
        return qs.filter(self.own_q(access) | Q(appraisal__employee__in=access.team_ids))

    def out(self, obj, access, names=None):
        d = super().out(obj, access, names)
        if obj.giver_id not in access.own_ids and not access.has_role("hr_exec", "hr_head"):
            d.pop("giver", None)
            d["giver__label"] = "Not shown"
        return d

    def saved(self, obj, user, created):
        if obj.giver_id == obj.appraisal.employee_id:
            raise Problem("Choose someone other than the person being reviewed.", "giver")
        notify(users_of([obj.giver]), f"Give feedback on {obj.appraisal.employee.name}", "", f"/r/feedback/{obj.pk}", "task")


simple("improvement-plans", m.ImprovementPlan, "performance", {**HR_RECORD, "manager": "team:vcu"}, emp_path="employee", label="Improvement plan", label_plural="Improvement plans", filters=("employee", "outcome", "end"), list_fields=("employee", "start", "end", "outcome"))

# ---------------------------------------------------------------- learning

L = {"employee": "own:v", "hr_exec": "scope:vcuxi", "hr_head": "all:vcudxi", "manager": "team:v", "site_supervisor": "site:v"}
simple("trainers", m.Trainer, "learning", {k: v for k, v in L.items() if k != "employee"}, search=("name", "expertise"), natural_key=("name",))
simple("courses", m.Course, "learning", L, search=("code", "name"), natural_key=("code",), lookup=True, filters=("kind", "category", "mandatory", "active"), list_fields=("code", "name", "category", "kind", "hours", "mandatory", "validity_months"), children=(("lessons", "course"), ("questions", "course"), ("training-sessions", "course")),
       actions=[Action("assign", "Assign to everyone it applies to", lambda o, u, d: f"{learning.assign_mandatory(Employee.objects.filter(status='active'))} enrolments were created.", "update", when=lambda c: c.mandatory)])
simple("lessons", m.Lesson, "learning", L, filters=("course",), list_fields=("course", "order", "title"), nav=False)
simple("questions", m.Question, "learning", {k: v for k, v in L.items() if k in ("hr_exec", "hr_head")}, filters=("course",), list_fields=("course", "text"), nav=False, clean=lambda self, o, u, c: _question(o))


def _question(o):
    if len(o.options) < 2 or o.answer >= len(o.options):
        raise Problem("Give at least two options, and the position of the right one starting at 0.", "answer")


def complete_session(obj, user, data):
    obj.actual_cost, obj.status = data["actual_cost"] or 0, "completed"
    obj.save()
    n = 0
    for e in obj.enrolments.filter(status="approved"):
        if e.attended and not e.completed_on and (e.post_score is None or e.post_score >= obj.course.pass_percent):
            learning.finish(e, obj.end)
            n += 1
    return f"{n} people received a certificate."


simple("training-sessions", m.TrainingSession, "learning", {**L, "site_supervisor": "all:v"}, company_path="company", site_path="site", shared_when_blank=True, label="Training session", filters=("course", "status", "start", "site"), date_field="start", list_fields=("course", "start", "end", "place", "trainer", "seats", "booked", "budget", "actual_cost", "status"), sensitive={}, children=(("enrolments", "session"),),
       computed={"booked": ("Booked", "int", lambda s: s.enrolments.filter(status__in=["approved", "pending"]).count())}, readonly=("status",), actions=[Action("complete", "Mark as held", complete_session, "update", [F("actual_cost", "money")], when=lambda s: s.status == "planned", primary=True)])


@register
class Enrolments(Resource):
    key, module, model, emp_path, workflow = "enrolments", "learning", m.Enrolment, "employee", "enrolment"
    label, label_plural = "Training enrolment", "Training enrolments"
    list_fields = ("employee", "course", "session", "due", "status", "completed_on", "expires_on", "post_score")
    filters, search, date_field = ("employee", "course", "session", "status", "completed_on", "expires_on", "due"), ("employee__search",), "due"
    staff_fields = ("attended", "pre_score", "post_score", "completed_on", "expires_on", "effectiveness")
    grants = {"employee": "own:vc", "manager": "team:vcp", "hr_exec": "scope:vcxip", "hr_head": "all:vcxip", "site_supervisor": "site:vcp"}
    actions = [Action("attendance", "Record attendance", lambda o, u, d: _attend(o, d), "process", [F("attended", "bool", "Attended"), F("score", "number", "Test score %")], when=lambda e: e.status == "approved" and not e.completed_on),
               Action("effectiveness", "Rate the effect on the job", lambda o, u, d: _effect(o, u, d), "process", [F("rating", "int", "1 to 5", True)], when=lambda e: e.completed_on), Action("feedback", "Give feedback", lambda o, u, d: _fb(o, u, d), "create", [F("rating", "int", "1 to 5", True), F("feedback", "longtext")], when=lambda e: e.completed_on and not e.feedback_rating, primary=True)]

    def clean(self, obj, user, created):
        if obj.session_id and obj.session.course_id != obj.course_id:
            raise Problem("This session is for another course.", "session")
        if created and obj.session_id and obj.session.enrolments.exclude(status__in=["rejected", "withdrawn"]).count() >= obj.session.seats:
            raise Problem("This session is full.", "session")
        if created and m.Enrolment.objects.filter(employee=obj.employee, course=obj.course, completed_on__isnull=True, status__in=["pending", "approved"]).exists():
            raise Problem("Already enrolled in this course.", "course")


def _attend(o, d):
    o.attended = d["attended"]
    if d["score"] is not None:
        o.post_score = d["score"]
    o.save()
    return "Saved."


def _effect(o, user, d):
    if o.employee_id == user.employee_id or not 1 <= d["rating"] <= 5:
        raise Problem("A manager gives this rating, from 1 to 5.", "rating")
    o.effectiveness = d["rating"]
    o.save()
    return "Saved."


def _fb(o, user, d):
    if o.employee_id != user.employee_id or not 1 <= d["rating"] <= 5:
        raise Problem("The learner gives this rating, from 1 to 5.", "rating")
    o.feedback_rating, o.feedback = d["rating"], d["feedback"]
    o.save()
    return "Thank you."


wf.workflow("enrolment", "Training", "enrolments", lambda o: {"Course": str(o.course), "Session": str(o.session or "Online"), "Hours": str(o.course.hours)})

# ---------------------------------------------------------------- skills, careers, succession

simple("skills", m.Skill, "skills", L, search=("name",), natural_key=("name",), lookup=True)
simple("competency-requirements", m.CompetencyRequirement, "skills", L, filters=("designation", "skill"), natural_key=("designation", "skill"), label="Competency requirement", list_fields=("designation", "skill", "level"))


def verify_skill(obj, user, data):
    if obj.employee_id == user.employee_id:
        raise Problem("Someone else must verify your skill.", code=403)
    obj.level, obj.verified, obj.assessed_on = data["level"], True, timezone.localdate()
    obj.save()
    return "Verified."


simple("employee-skills", m.EmployeeSkill, "skills", {**TEAM, "hr_exec": "scope:vcudxip", "manager": "team:vcup"}, emp_path="employee", label="Employee skill", filters=("employee", "skill", "level", "verified"), search=("employee__search", "skill__name"), natural_key=("employee", "skill"), readonly=("verified",), list_fields=("employee", "skill", "level", "verified", "assessed_on"),
       actions=[Action("verify", "Verify the level", verify_skill, "process", [F("level", "int", "1 to 5", True)], primary=True)])
simple("certifications", m.Certification, "skills", TEAM, emp_path="employee", filters=("employee", "expires_on"), search=("employee__search", "name"), date_field="expires_on", list_fields=("employee", "name", "issuer", "issued_on", "expires_on"))


def eligible(obj, user, data):
    """Compares service and the last completed appraisal with the path. HR and the approvers decide on every promotion."""
    q = Access.of(user).q(REGISTRY["employees"], "view")
    rows, today = [], timezone.localdate()
    last = {e: r for e, r in m.Appraisal.objects.filter(stage="completed", employee__designation=obj.from_designation).order_by("completed_at").values_list("employee", "final_rating")}
    for e in Employee.objects.filter(q, designation=obj.from_designation, status__in=["active", "notice"]).order_by("code"):
        months, score = (today.year - e.joined_on.year) * 12 + today.month - e.joined_on.month - (today.day < e.joined_on.day), last.get(e.pk)
        why = [t for t in (f"{obj.min_service_months - months} more months of service" if months < obj.min_service_months else "", "no completed appraisal" if score is None else f"rating below {obj.min_rating}" if score < obj.min_rating else "") if t]
        rows.append({"code": e.code, "name": e.name, "months_of_service": months, "last_rating": str(score or "–"), "eligible": "No: " + ", ".join(why) if why else "Yes"})
    rows.sort(key=lambda r: r["eligible"] != "Yes")
    n = sum(r["eligible"] == "Yes" for r in rows)
    return {"detail": f"{n} of {len(rows)} people can be considered for {obj.to_designation}." if rows else f"Nobody works as {obj.from_designation} now.", "rows": rows}


simple("career-paths", m.CareerPath, "careers", {k: v for k, v in L.items() if k != "site_supervisor"}, search=("name",), natural_key=("name",), list_fields=("name", "from_designation", "to_designation", "min_service_months", "min_rating"),
       actions=[Action("eligible", "See who is eligible", eligible, "update", primary=True)])
simple("development-plans", m.DevelopmentPlan, "careers", TEAM, emp_path="employee", filters=("employee", "status"), list_fields=("employee", "goal", "skill", "due", "status"))
simple("talent-reviews", m.TalentReview, "careers", {"hr_exec": "scope:vcux", "hr_head": "all:vcudx"}, emp_path="employee", label="Talent review", filters=("performance", "potential", "high_potential", "flight_risk"), search=("employee__search",), list_fields=("employee", "reviewed_on", "performance", "potential", "high_potential", "flight_risk"),
       clean=lambda self, o, u, c: _grid(o))


def _grid(o):
    if not (1 <= o.performance <= 3 and 1 <= o.potential <= 3):
        raise Problem("Use 1, 2 or 3 for performance and potential.", "performance")


simple("successors", m.Successor, "careers", {"hr_exec": "scope:vcux", "hr_head": "all:vcudx"}, company_path="position__company", label="Successor", filters=("position", "readiness"), list_fields=("position", "employee", "readiness", "rank"))

# ---------------------------------------------------------------- recognition

simple("award-categories", m.AwardCategory, "rewards", {"employee": "own:v", "hr_exec": "scope:v", "hr_head": "all:vcudxi"}, search=("name",), natural_key=("name",), lookup=True, clean=lambda self, o, u, c: _weights(o))


def _weights(o):
    if o.criteria and sum(int(c.get("weight", 0)) for c in o.criteria) != 100:
        raise Problem("The weights must add up to 100.", "criteria")


def score_award(obj, user, data):
    if obj.employee_id == user.employee_id:
        raise Problem("You cannot score your own nomination.", code=403)
    if not user.employee_id:
        raise Problem("Your account is not linked to an employee record, so you cannot be a judge.", code=409)
    scores = data["scores"] if isinstance(data["scores"], dict) else {}
    total = 0
    for c in obj.category.criteria:
        v = Decimal(str(scores.get(c["criterion"], 0) or 0))
        if not 0 <= v <= 10:
            raise Problem(f"Give {c['criterion']} a score from 0 to 10.", "scores")
        total += v * int(c["weight"]) / 10
    m.AwardScore.objects.update_or_create(nomination=obj, judge_id=user.employee_id, defaults={"scores": {**{k: float(v or 0) for k, v in scores.items()}, "total": float(total)}, "comment": data["comment"]})
    rows = [s.scores.get("total", 0) for s in obj.scores.all()]
    obj.score = round(sum(rows) / len(rows), 2)
    obj.save()
    return f"Your score is {total:.1f}. The average is {obj.score}."


def announce(obj, user, data):
    from core.letters import issue
    from engagement.models import Announcement

    obj.announced_at = timezone.now()
    obj.save()
    a = Announcement.objects.create(title=f"{obj.category.name}: {obj.employee.name}", kind="award", body=obj.reason, published=True, created_by=user)
    a.companies.add(obj.employee.company)
    issue("award", employee=obj.employee, user=user, extra={"award": obj.category.name, "period": obj.period, "reason": obj.reason})
    if obj.category.reward_amount:
        from payroll.models import PayAdjustment, SalaryComponent

        comp = SalaryComponent.objects.filter(code="INCENTIVE").first()
        if comp:
            PayAdjustment.objects.get_or_create(source_key=f"award:{obj.pk}", defaults=dict(employee=obj.employee, component=comp, amount=obj.category.reward_amount, pay_on=timezone.localdate(), reason=obj.category.name, source="award", status="approved", created_by=user))
    return "Announced, and the certificate was issued."


@register
class Nominations(Resource):
    key, module, model, emp_path, workflow = "award-nominations", "rewards", m.AwardNomination, "employee", "award"
    label, label_plural = "Award nomination", "Awards and nominations"
    list_fields = ("category", "employee", "period", "score", "status", "announced_at")
    filters, search = ("category", "period", "status", "employee"), ("employee__search",)
    grants = {"employee": "own:v", "manager": "team:vc", "hr_exec": "scope:vcxp", "hr_head": "all:vcxp", "site_supervisor": "site:vc"}
    actions = [Action("score", "Score", score_award, "process", [F("scores", "scores", "Scores by criterion", True), F("comment", "longtext")], when=lambda n: n.status in ("pending", "approved") and not n.announced_at), Action("announce", "Announce", announce, "process", when=lambda n: n.status == "approved" and not n.announced_at, primary=True)]

    def clean(self, obj, user, created):
        if obj.employee_id == user.employee_id:
            raise Problem("You cannot nominate yourself.", "employee")
        if created:
            obj.nominated_by_id = user.employee_id


wf.workflow("award", "Award", "award-nominations", lambda o: {"Award": str(o.category), "Period": o.period, "Score": str(o.score or "Not scored yet"), "Reason": o.reason})

# ---------------------------------------------------------------- triggers


@dates("certificate.expiring", "A training certificate is about to expire", url="/r/enrolments/{id}")
def _certs(a, b):
    return [(e, e.expires_on) for e in m.Enrolment.objects.filter(expires_on__range=(a, b), employee__status="active").select_related("employee__manager", "course")]


@action("renew_training", "Create a renewal enrolment and remind the employee")
def _renew(obj, rule, url, extra):
    if m.Enrolment.objects.filter(employee=obj.employee, course=obj.course, completed_on__isnull=True, status__in=["pending", "approved"]).exists():
        return "Already enrolled"
    m.Enrolment.objects.create(employee=obj.employee, course=obj.course, status="approved", due=obj.expires_on)
    notify(users_of([obj.employee, obj.employee.manager]), f"Renew {obj.course.name}", f"The certificate of {obj.employee.name} expires on {obj.expires_on:%d %b %Y}.", "/learning", "task")
    return "Enrolled"


@dates("training.overdue", "Mandatory training is overdue", url="/r/enrolments/{id}")
def _overdue(a, b):
    return [(e, e.due) for e in m.Enrolment.objects.filter(due__range=(a, min(b, timezone.localdate() - DAY)), completed_on__isnull=True, status="approved", course__mandatory=True, employee__status="active").select_related("employee__manager", "course")[:3000]]


def average_rating(cycle):
    return m.Appraisal.objects.filter(cycle=cycle, stage="completed").aggregate(a=Avg("final_rating"))["a"]


__all__ = ["Access", "datetime"]
