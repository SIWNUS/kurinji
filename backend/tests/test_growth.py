"""Blueprint sections 20 to 28: performance, learning, skills, careers, rewards, engagement, helpdesk, cases and exit."""
import datetime

import pytest
from django.utils import timezone

from core.dates import DAY
from core.models import Letter, Notification

from .conftest import png

pytestmark = [pytest.mark.django_db(databases=["default", "practice"]), pytest.mark.usefixtures("fresh")]


@pytest.fixture
def team(web, w):
    class T:
        pass

    t = T()
    t.boss = w.employee()
    t.e = w.employee(manager=t.boss, amounts={"BASIC": "26000"})
    t.peer = w.employee(manager=t.boss)
    t.lead, t.user, t.other = w.user(t.boss, "manager", "employee"), w.user(t.e, "employee"), w.user(t.peer, "employee")
    t.m, t.me, t.p = web(t.lead), web(t.user), web(t.other)
    return t


def do(c, resource, pk, name, want=None, **data):
    return c.send("post", f"r/{resource}/{pk}/do/{name}/", data, want=want)


def test_a_review_from_goals_to_increment(web, w, head, hr, team, today):
    from payroll.models import EmployeeSalary
    from performance.models import Appraisal, Feedback

    EmployeeSalary.objects.filter(employee=team.e).update(annual_ctc=600000)
    kra = hr.send("post", "r/kras/", {"name": "Safe work"})
    kpi = hr.send("post", "r/kpis/", {"kra": kra["id"], "name": "Accidents", "unit": "count", "higher_is_better": False})
    dates = {"start": str(today - 90 * DAY), "end": str(today + 90 * DAY), "self_due": str(today + 10 * DAY), "manager_due": str(today + 20 * DAY)}
    hr.send("post", "r/review-cycles/", {"name": "Wrong", **dates, "end": str(today - 100 * DAY)}, want=400)
    cy = hr.send("post", "r/review-cycles/", {"name": "Annual review", "kind": "annual", **dates})
    org = hr.send("post", "r/goals/", {"employee": team.boss.pk, "title": "Grow by 10%", "level": "organisation", "cycle": cy["id"], "target": 10, "weight": 100})
    g1 = team.me.send("post", "r/goals/", {"employee": team.e.pk, "title": "Finish 20 reports", "cycle": cy["id"], "parent": org["id"], "target": 20, "weight": 60})
    g2 = team.me.send("post", "r/goals/", {"employee": team.e.pk, "title": "At most 4 accidents", "cycle": cy["id"], "kpi": kpi["id"], "target": 4, "weight": 40})
    team.me.send("post", "r/goals/", {"employee": team.e.pk, "title": "One too many", "cycle": cy["id"], "target": 4, "weight": 10}, want=400)  # over 100%
    do(team.me, "goals", g1["id"], "agree", want=403)
    for g in (g1, g2):
        do(team.m, "goals", g["id"], "agree")
    team.me.send("patch", f"r/goals/{g1['id']}/", {"target": 5}, want=403)  # agreed goals keep their target
    team.me.send("patch", f"r/goals/{g1['id']}/", {"achieved": 18})
    team.me.send("patch", f"r/goals/{g2['id']}/", {"achieved": 5})
    do(hr, "review-cycles", cy["id"], "start")
    a = Appraisal.objects.get(employee=team.e, cycle=cy["id"])  # assigned by the automation rule
    do(team.m, "appraisals", a.pk, "midyear", comment="On track")
    do(team.me, "appraisals", a.pk, "self", rating=4, comment="A good year")
    f = team.m.send("post", "r/feedback/", {"appraisal": a.pk, "giver": team.peer.pk, "relation": "peer"})
    do(team.p, "feedback", f["id"], "give", rating=5, strengths="Helpful", improvements="Delegate more")
    do(team.m, "appraisals", a.pk, "review", rating=4, comment="Strong", increment=8, promotion=True)
    a.refresh_from_db()
    # reports 18 of 20 is 90%; accidents 4 of 5 is 80%. 90 x 60% + 80 x 40% = 86
    assert a.goal_score == 86 and a.stage == "calibration"
    assert not team.me.read(f"r/appraisals/{a.pk}/").get("manager_rating")  # not before it is finished
    do(hr, "review-cycles", cy["id"], "calibrate")
    do(hr, "appraisals", a.pk, "calibrate", rating=4, note="In line with others")
    do(head, "appraisals", a.pk, "approve")
    mine = team.me.read(f"r/appraisals/{a.pk}/")
    assert mine["final_rating"] and not mine.get("recommended_increment")
    seen = team.me.read(f"r/feedback/{f['id']}/")
    assert seen["strengths"] == "Helpful" and not seen.get("giver") and seen["giver__label"] == "Not shown"
    assert Feedback.objects.get(pk=f["id"]).giver == team.peer
    do(head, "appraisals", a.pk, "increment", percent=8, effective_from=str(today))
    from people.models import Movement

    assert Movement.objects.get(employee=team.e).new_ctc == 648000 and Movement.objects.get(employee=team.e).status == "pending"
    do(hr, "review-cycles", cy["id"], "close", want=400)
    do(hr, "review-cycles", cy["id"], "close", force=True)
    x = hr.send("post", "r/improvement-plans/", {"employee": team.peer.pk, "start": str(today), "end": str(today + 60 * DAY), "goals": "Fewer errors"})
    team.m.send("patch", f"r/improvement-plans/{x['id']}/", {"review_notes": "Better", "outcome": "improved"})


def test_an_online_course_from_enrolment_to_certificate(web, w, hr, team, today):
    from performance.models import EmployeeSkill, Enrolment

    s = hr.send("post", "r/skills/", {"name": "Working at height"})
    c = hr.send("post", "r/courses/", {"code": "SAFE1", "name": "Safety basics", "kind": "online", "category": "safety", "mandatory": True, "validity_months": 12, "skill": s["id"], "applies_to": [{"field": "grade.code", "op": "eq", "value": "G1"}]})
    lessons = [hr.send("post", "r/lessons/", {"course": c["id"], "order": i, "title": f"Part {i}", "body": "Read this"})["id"] for i in (1, 2)]
    hr.send("post", "r/questions/", {"course": c["id"], "text": "Bad", "options": ["One"], "answer": 0}, want=400)
    q = hr.send("post", "r/questions/", {"course": c["id"], "text": "Wear a harness?", "options": ["No", "Yes"], "answer": 1})
    do(hr, "courses", c["id"], "assign")
    n = Enrolment.objects.get(employee=team.e, course=c["id"])
    page = team.me.read(f"learn/{n.pk}/")
    assert "answer" not in page["questions"][0]  # the right answer never leaves the server
    team.me.send("post", f"learn/{n.pk}/", {"answers": {q["id"]: 0}, "pre": True})
    team.me.send("post", f"learn/{n.pk}/", {"answers": {q["id"]: 1}}, want=400)  # lessons first
    team.me.read(f"learn/{n.pk}/certificate/", want=409)
    for i in lessons:
        team.me.send("post", f"learn/{n.pk}/", {"lesson": i})
    assert team.me.send("post", f"learn/{n.pk}/", {"answers": {q["id"]: 0}})["passed"] is False
    assert team.me.send("post", f"learn/{n.pk}/", {"answers": {q["id"]: 1}})["passed"] is True
    n.refresh_from_db()
    assert n.pre_score == 0 and n.post_score == 100 and n.expires_on and EmployeeSkill.objects.get(employee=team.e).level == 2
    assert team.me.read(f"learn/{n.pk}/certificate/")[:4] == b"%PDF"


def test_classroom_training_from_request_to_effect(web, w, hr, team, ok, today):
    from performance.models import Enrolment

    c = hr.send("post", "r/courses/", {"code": "WELD", "name": "Welding", "kind": "classroom"})
    t = hr.send("post", "r/trainers/", {"name": "A trainer", "vendor": "A school", "expertise": "Welding"})
    s = hr.send("post", "r/training-sessions/", {"course": c["id"], "trainer": t["id"], "site": w.site.pk, "company": w.company.pk, "start": str(today), "end": str(today), "seats": 1, "budget": 5000})
    n = team.me.send("post", "r/enrolments/", {"employee": team.e.pk, "course": c["id"], "session": s["id"]})
    ok("enrolments", n["id"], team.lead)
    do(hr, "enrolments", n["id"], "attendance", attended=True, pre=40, post=80)
    do(hr, "training-sessions", s["id"], "complete", actual_cost=4500)
    do(team.me, "enrolments", n["id"], "feedback", rating=5, comment="Useful")
    do(team.m, "enrolments", n["id"], "effectiveness", rating=4)
    x = Enrolment.objects.get(pk=n["id"])
    assert (x.completed_on, x.feedback_rating, x.effectiveness) == (today, 5, 4) and x.certificate_number
    assert team.p.send("post", "r/enrolments/", {"employee": team.peer.pk, "course": c["id"], "session": s["id"]}, want=400)


def test_skills_gaps_careers_and_succession(web, w, hr, head, team, today):
    from org.models import Designation

    s = hr.send("post", "r/skills/", {"name": "Concrete testing"})
    hr.send("post", "r/competency-requirements/", {"designation": w.designation.pk, "skill": s["id"], "level": 4})
    k = team.me.send("post", "r/employee-skills/", {"employee": team.e.pk, "skill": s["id"], "level": 2})
    do(team.m, "employee-skills", k["id"], "verify", level=2)
    grid = team.m.read("skill-matrix/")
    row = next(r for r in grid["rows"] if r["code"] == team.e.code)
    assert grid["skills"][0]["name"] == "Concrete testing" and "4" in str(row) and "2" in str(row)
    hr.send("post", "r/certifications/", {"employee": team.e.pk, "name": "First aid", "issued_on": str(today), "expires_on": str(today + 300 * DAY)})
    d2 = Designation.objects.create(name="Senior engineer")
    hr.send("post", "r/career-paths/", {"name": "Engineer to senior", "from_designation": w.designation.pk, "to_designation": d2.pk})
    p = team.m.send("post", "r/development-plans/", {"employee": team.e.pk, "goal": "Lead a site", "skill": s["id"], "actions": "Shadow the site head"})
    assert team.me.read(f"r/development-plans/{p['id']}/")["goal"] == "Lead a site"
    head.send("post", "r/talent-reviews/", {"employee": team.e.pk, "performance": 3, "potential": 3, "high_potential": True, "flight_risk": "high", "retention_action": "Offer a new role"})
    assert team.me.get("/api/r/talent-reviews/").status_code == 403 or team.me.read("r/talent-reviews/")["count"] == 0
    pos = head.send("post", "r/positions/", {"code": "P1", "name": "Site head", "company": w.company.pk, "site": w.site.pk, "department": w.department.pk, "designation": d2.pk, "critical": True})
    head.send("post", "r/successors/", {"position": pos["id"], "employee": team.e.pk, "readiness": "1_year", "gaps": "Budgeting"})
    assert team.me.get("/api/r/successors/").status_code == 403


def test_awards_from_nomination_to_announcement(web, w, hr, head, team, ok):
    from engagement.models import Announcement
    from performance.models import AwardNomination

    c = head.send("post", "r/award-categories/", {"name": "Star of the month", "criteria": [{"criterion": "Quality", "weight": 60}, {"criterion": "Teamwork", "weight": 40}], "reward_amount": 2000})
    n = team.m.send("post", "r/award-nominations/", {"category": c["id"], "employee": team.e.pk, "period": "November 2026", "reason": "Finished early"})
    ok("award-nominations", n["id"])
    do(head, "award-nominations", n["id"], "score", want=409, scores={})  # judges are employees
    do(web(w.user(w.employee(), "hr_head", "employee")), "award-nominations", n["id"], "score", scores={"Quality": 5, "Teamwork": 4}, comment="Great")
    x = AwardNomination.objects.get(pk=n["id"])
    assert x.score
    do(head, "award-nominations", n["id"], "announce")
    x.refresh_from_db()
    assert x.announced_at and Announcement.objects.filter(kind="award").exists()
    assert Letter.objects.filter(employee=team.e).exists()


def test_announcements_reach_only_their_audience(web, w, hr, team, today):
    from org.models import Site

    far = Site.objects.create(company=w.company, code="FAR", name="Far site", state=w.tn)
    a = hr.send("post", "r/announcements/", {"title": "Water shutdown", "body": "On Sunday", "kind": "circular", "sites": [far.pk], "needs_acknowledgement": True})
    b = hr.send("post", "r/announcements/", {"title": "Safety week", "body": "Join us", "needs_acknowledgement": True})
    assert team.me.read("r/announcements/")["count"] == 0  # drafts stay hidden
    for x in (a, b):
        do(hr, "announcements", x["id"], "publish")
    assert [x["title"] for x in team.me.read("r/announcements/")["results"]] == ["Safety week"]
    do(team.me, "announcements", b["id"], "acknowledge")
    assert hr.read(f"r/announcements/{b['id']}/")["acknowledged"] == 1
    assert Notification.objects.filter(user=team.user, title="Safety week").exists() and not Notification.objects.filter(user=team.user, title="Water shutdown").exists()


def test_an_anonymous_survey_stays_anonymous(web, w, hr, team, today):
    from engagement.models import SurveyResponse

    qs = [{"key": "a", "text": "Do you feel safe?", "type": "scale"}, {"key": "b", "text": "Why?", "type": "text", "required": False}]
    s = hr.send("post", "r/surveys/", {"title": "Pulse", "kind": "pulse", "questions": qs, "anonymous": True, "opens_on": str(today), "closes_on": str(today + 5 * DAY)})
    do(hr, "surveys", s["id"], "open")
    team.me.send("post", f"surveys/{s['id']}/", {"answers": {"a": 9}}, want=400)
    team.me.send("post", f"surveys/{s['id']}/", {"answers": {"a": 4, "b": "Good helmets"}})
    team.me.send("post", f"surveys/{s['id']}/", {"answers": {"a": 1}}, want=409)
    assert SurveyResponse.objects.get().employee is None
    assert "Good helmets" not in str(hr.read(f"surveys/{s['id']}/"))  # held back until five people have answered
    for _ in range(4):
        web(w.user(w.employee(), "employee")).send("post", f"surveys/{s['id']}/", {"answers": {"a": 5}})
    assert "Good helmets" in str(hr.read(f"surveys/{s['id']}/"))
    hr.send("patch", f"r/surveys/{s['id']}/", {"questions": qs[:1]}, want=400)
    do(hr, "surveys", s["id"], "close")


def test_suggestions_events_and_articles(web, w, hr, team, today):
    s = team.me.send("post", "r/suggestions/", {"employee": team.e.pk, "title": "Shade at the gate", "body": "It is hot", "category": "safety"})
    assert team.p.read("r/suggestions/")["count"] == 0
    hr.send("patch", f"r/suggestions/{s['id']}/", {"status": "accepted", "reply": "We will build it"})
    assert team.me.read(f"r/suggestions/{s['id']}/")["reply"] == "We will build it"
    ev = hr.send("post", "r/events/", {"title": "Family day", "starts_at": (timezone.now() + datetime.timedelta(days=3)).isoformat(), "capacity": 1})
    do(team.me, "events", ev["id"], "rsvp", going=True)
    do(team.p, "events", ev["id"], "rsvp", want=400, going=True)
    a = hr.send("post", "r/articles/", {"title": "How to read a payslip", "body": "Earnings are on the left", "published": False})
    assert team.me.read("r/articles/")["count"] == 0
    hr.send("patch", f"r/articles/{a['id']}/", {"published": True})
    assert team.me.read("r/articles/?q=payslip")["count"] == 1


def test_a_request_from_question_to_rating(web, w, hr, head, team):
    from relations.models import Ticket
    from relations.resources import escalate_tickets

    c = head.send("post", "r/ticket-categories/", {"name": "Payslip question", "area": "payroll", "respond_hours": 4, "resolve_hours": 24})
    t = team.me.send("post", "r/tickets/", {"employee": team.e.pk, "category": c["id"], "subject": "Wrong tax", "description": "Please check"})
    x = Ticket.objects.get(pk=t["id"])
    assert x.assignee and x.resolve_by > x.respond_by
    do(hr, "tickets", x.pk, "reply", body="Do not show this", internal=True)
    do(hr, "tickets", x.pk, "reply", body="Which month?", wait=True)
    seen = str(team.me.read(f"tickets/{x.pk}/"))
    assert "Which month?" in seen and "Do not show this" not in seen
    do(team.me, "tickets", x.pk, "reply", body="November")
    team.p.read(f"r/tickets/{x.pk}/", want=404)
    Ticket.objects.filter(pk=x.pk).update(resolve_by=timezone.now() - datetime.timedelta(hours=1))
    assert escalate_tickets() == 1 and escalate_tickets() == 0
    assert Notification.objects.filter(user=w.approver, title__startswith="Overdue HR request").exists()
    do(hr, "tickets", x.pk, "resolve", answer="Corrected")
    do(team.me, "tickets", x.pk, "rate", rating=5)
    x.refresh_from_db()
    assert x.status == "closed" and x.rating == 5 and x.first_response_at


def test_a_grievance_and_a_disciplinary_case(web, w, hr, head, team, today):
    from relations.models import Case

    inv = w.user(w.employee(), "hr_exec", "employee")
    i = web(inv)
    c = team.me.send("post", "r/cases/", {"kind": "grievance", "title": "Unfair roster", "description": "Always nights", "about": team.boss.pk})
    for x in (hr, team.m, team.p, i):
        assert x.get(f"/api/r/cases/{c['id']}/").status_code in (403, 404)
    do(head, "cases", c["id"], "assign", want=400, investigator=team.lead.pk, due=str(today + 7 * DAY))  # part of the case
    do(head, "cases", c["id"], "assign", investigator=inv.pk, due=str(today + 7 * DAY))
    f = team.me.post("/api/files/", {"file": png("roster.png")}).json()
    do(team.me, "cases", c["id"], "entry", kind="evidence", body="The roster", file=f["id"])
    do(i, "cases", c["id"], "entry", kind="finding", body="Eight nights in a row")
    assert team.m.get(f"/api/files/{f['id']}/").status_code in (403, 404)
    do(head, "cases", c["id"], "decide", decision="Upheld", action="none", message="")
    do(team.me, "cases", c["id"], "appeal", reason="I want a change now")
    do(head, "cases", c["id"], "close", outcome="Roster changed")
    assert Case.objects.get(pk=c["id"]).status == "closed"
    team.me.send("post", "r/cases/", {"kind": "disciplinary", "title": "x", "description": "x"}, want=403)
    d = head.send("post", "r/cases/", {"kind": "disciplinary", "title": "Absence", "description": "Ten days", "about": team.peer.pk})
    do(head, "cases", d["id"], "notice", kind="show_cause", body="Explain your absence", respond_by=str(today + 3 * DAY))
    n = team.p.read("r/case-notices/")["results"][0]
    do(team.p, "case-notices", n["id"], "answer", response="I was ill")
    team.p.read(f"r/cases/{d['id']}/", want=404)
    do(head, "cases", d["id"], "assign", investigator=inv.pk, due=str(today + 7 * DAY))
    do(head, "cases", d["id"], "decide", decision="First time", action="warning", message="Tell us next time")
    assert team.p.read("r/case-notices/")["count"] == 2
    assert Letter.objects.filter(employee=team.peer, restricted=True).exists() and hr.read(f"r/letters/?employee={team.peer.pk}")["count"] == 0


def test_exit_withdrawal_replacement_clearance_and_former_employees(web, w, hr, head, team, ok, today):
    from core.models import Checklist
    from people.models import Asset, AssetAllocation, Employee
    from separation.models import ExitCase

    AssetAllocation.objects.create(asset=Asset.objects.create(tag="LAP1", name="Laptop"), employee=team.e, issued_on=today)
    x = team.me.send("post", "r/exits/", {"employee": team.e.pk, "kind": "resignation", "reason": "relocation"})
    ok("exits", x["id"], team.lead)
    do(hr, "exits", x["id"], "retention", offer="A new role", outcome="retained")
    do(team.me, "exits", x["id"], "ask-withdraw", reason="I will stay")
    do(hr, "exits", x["id"], "cancel", reason="Staying")
    assert Employee.objects.get(pk=team.e.pk).status == "active" and not Checklist.objects.filter(employee=team.e, kind="exit_clearance").exists()
    y = team.me.send("post", "r/exits/", {"employee": team.e.pk, "kind": "resignation", "reason": "relocation", "requested_last_day": str(today)})
    ok("exits", y["id"], team.lead)
    do(hr, "exits", y["id"], "last-day", last_day=str(today), waive=True)
    do(hr, "exits", y["id"], "replace", justification="The work remains")
    do(hr, "exits", y["id"], "interview", liked="The team", improve="Roster", score=4)
    c = Checklist.objects.get(employee=team.e, kind="exit_clearance")
    assert c.items.filter(title__contains="LAP1").exists() or c.items.filter(title__contains="Laptop").exists()
    do(hr, "exits", y["id"], "finish")
    assert team.me.get("/api/me/").status_code in (401, 403)
    do(hr, "exits", y["id"], "letters", want=400)
    for i in c.items.all():
        do(head, "checklist-items", i.pk, "done")
    do(hr, "exits", y["id"], "letters")
    assert Letter.objects.filter(employee=team.e).count() >= 4
    do(hr, "exits", y["id"], "eligibility", eligible=True, note="Good")
    assert hr.read(f"r/alumni/?q={team.e.code}")["count"] == 1
    assert ExitCase.objects.get(pk=y["id"]).completed_on
