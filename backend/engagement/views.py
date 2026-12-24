"""Surveys, lessons and tests, the skill matrix, candidate comparison, one-person summary."""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, F, OuterRef, Q, Subquery
from django.http import Http404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.response import Response
from rest_framework.views import APIView

from core.access import Access
from core.errors import Problem
from core.resources import REGISTRY
from core.views_auth import docs


def one(user, key, pk, action="view"):
    o = Access.of(user).filter(REGISTRY[key], action).filter(pk=pk).first()
    if not o:
        raise Http404
    return o


class SurveyView(APIView):
    @docs("survey_read", "A survey to answer, or its results", tag="Engagement")
    def get(self, request, pk):
        from .models import SurveyParticipation
        from .resources import results

        o, access = one(request.user, "surveys", pk), Access.of(request.user)
        e = request.user.employee
        out = {"id": o.pk, "title": o.title, "kind": o.get_kind_display(), "anonymous": o.anonymous, "status": o.status, "closes_on": o.closes_on, "questions": o.questions, "answered": bool(e and SurveyParticipation.objects.filter(survey=o, employee=e).exists())}
        if access.beyond_own("surveys", "view"):
            out["results"] = results(o)
        return Response(out)

    @docs("survey_answer", "Answer a survey once", {"answers": s.DictField()}, tag="Engagement")
    def post(self, request, pk):
        from .resources import respond

        o, e, answers = one(request.user, "surveys", pk), request.user.employee, request.data.get("answers")
        if not e:
            raise Problem("Your account is not linked to an employee record.", code=409)
        if not isinstance(answers, dict):
            raise Problem("Please answer the questions.", "answers")
        respond(o, e, answers)
        return Response({"detail": "Thank you. Your answers are saved" + (", without your name." if o.anonymous else ".")}, status=201)


class Learn(APIView):
    @docs("learn_read", "Lessons and test for one enrolment", tag="Learning")
    def get(self, request, pk):
        n = one(request.user, "enrolments", pk)
        mine = n.employee_id in Access.of(request.user).own_ids
        done = set(n.lessons_done)
        return Response({"id": n.pk, "course": {"id": n.course_id, "name": n.course.name, "description": n.course.description, "pass_percent": n.course.pass_percent, "kind": n.course.kind}, "status": n.status, "due": n.due, "completed_on": n.completed_on, "expires_on": n.expires_on, "certificate_number": n.certificate_number,
                         "pre_score": n.pre_score, "post_score": n.post_score, "mine": mine, "feedback_rating": n.feedback_rating, "session": str(n.session) if n.session else None,
                         "lessons": [{"id": x.pk, "title": x.title, "body": x.body, "video_url": x.video_url, "file": x.file_id, "done": x.pk in done} for x in n.course.lessons.order_by("order", "id")],
                         "questions": [{"id": q.pk, "text": q.text, "options": q.options} for q in n.course.questions.order_by("id")]})

    @docs("learn_progress", "Finish a lesson, or send test answers", {"lesson": s.IntegerField(required=False), "answers": s.DictField(required=False), "pre": s.BooleanField(required=False)}, tag="Learning")
    def post(self, request, pk):
        from performance.learning import finish, quiz

        n = one(request.user, "enrolments", pk)
        if n.employee_id not in Access.of(request.user).own_ids:
            raise Problem("Only the learner can do this.", code=403)
        if request.data.get("lesson"):
            lesson = n.course.lessons.filter(pk=request.data["lesson"]).first()
            if not lesson or n.status != "approved":
                raise Problem("This lesson is not open for you.", code=409)
            n.lessons_done = sorted({*n.lessons_done, lesson.pk})
            n.save()
            if not n.course.questions.exists() and set(n.course.lessons.values_list("pk", flat=True)) <= set(n.lessons_done) and not n.completed_on and n.course.kind == "online":
                finish(n)
            return Response({"done": n.lessons_done, "completed_on": n.completed_on})
        if not isinstance(request.data.get("answers"), dict):
            raise Problem("Answer the questions first.", "answers")
        return Response(quiz(n, request.data["answers"], bool(request.data.get("pre"))))


class Certificate(APIView):
    @docs("learn_certificate", "Training certificate", tag="Learning", responses=bytes)
    def get(self, request, pk):
        from django.utils.html import escape

        from core import exports

        n = one(request.user, "enrolments", pk)
        if not n.completed_on:
            raise Problem("The certificate is ready once the course is complete.", code=409)
        html = f"""<style>@page{{size:A4 landscape;margin:18mm}}body{{font-family:'DejaVu Sans',sans-serif;text-align:center;color:#1d1b2e;border:3px solid #17382d;padding:30mm 10mm}}h1{{color:#17382d;font-size:28pt}}p{{font-size:14pt}}</style><h1>Certificate of training</h1><p>{escape(n.employee.company.legal_name or n.employee.company.name)} certifies that</p><p style="font-size:22pt"><b>{escape(n.employee.name)}</b> ({escape(n.employee.code)})</p><p>completed <b>{escape(n.course.name)}</b> on {n.completed_on:%d %B %Y}{f' with {n.post_score:.0f}%' if n.post_score is not None else ''}.</p><p>{f'Valid until {n.expires_on:%d %B %Y}. ' if n.expires_on else ''}Certificate {escape(n.certificate_number)}</p>"""
        return exports.download(exports.pdf_bytes(html, True), "application/pdf", f"Certificate-{n.employee.code}-{n.course.code}.pdf")


class SkillMatrix(APIView):
    @docs("skill_matrix", "Skills held against skills needed", tag="Skills")
    def get(self, request):
        from performance.models import CompetencyRequirement, EmployeeSkill

        access = Access.of(request.user)
        people = access.employees("employee-skills").filter(status__in=["active", "on_notice"]).select_related("designation")
        for k in ("site", "department", "designation"):
            if request.GET.get(k, "").isdigit():
                people = people.filter(**{k: request.GET[k]})
        n = people.count()
        people = list(people.order_by("code")[:100])
        need = defaultdict(dict)
        for r in CompetencyRequirement.objects.filter(designation__in={p.designation_id for p in people}).select_related("skill"):
            need[r.designation_id][r.skill_id] = r.level
        have = defaultdict(dict)
        names = dict(CompetencyRequirement.objects.filter(designation__in=list(need)).values_list("skill", "skill__name"))
        for x in EmployeeSkill.objects.filter(employee__in=people).select_related("skill"):
            have[x.employee_id][x.skill_id] = (x.level, x.verified)
            names[x.skill_id] = x.skill.name
        cols = sorted(names, key=lambda k: names[k])[:40]
        return Response({"count": n, "skills": [{"id": k, "name": names[k]} for k in cols], "rows": [{"id": p.pk, "code": p.code, "name": p.name, "designation": str(p.designation or ""), "cells": [{"level": have[p.pk].get(k, (None, False))[0], "verified": have[p.pk].get(k, (None, False))[1], "need": need[p.designation_id].get(k)} for k in cols]} for p in people]})


def checked(a):
    s = getattr(a, "screening", None)
    return {"score": s.score, "advice": s.advice, "advice_label": s.get_advice_display(), "checking": s.status == "checking"} if s else {"score": None, "advice": "", "advice_label": "", "checking": False}


class Boards(APIView):
    @docs("job_boards", "Where a job is listed, and who came from there", tag="Recruitment")
    def get(self, request, pk):
        from core.connectors import boards

        access, r = Access.of(request.user), REGISTRY["jobs"]
        job = access.filter(r).filter(pk=pk).first()
        if not job or not access.beyond_own(r, "view"):
            raise Http404
        return Response(boards(job))


class InterviewReply(APIView):
    @docs("interview_reply", "The candidate says whether they will come", {"reply": s.ChoiceField(["accepted", "declined", "other_time"]), "note": s.CharField(required=False)}, tag="Recruitment")
    def post(self, request, pk):
        from talent.flows import answer_interview
        from talent.models import Interview

        i = Interview.objects.select_related("application__candidate", "application__job__recruiter", "created_by").filter(pk=pk, application__candidate=request.user.candidate_id or 0).first()
        if not i:
            raise Http404
        answer_interview(i, request.data.get("reply"), str(request.data.get("note") or ""))
        return Response({"detail": "Thank you. The recruiter has your answer."})


class ExamView(APIView):
    """The candidate's own exam. Everybody else gets "not found"."""

    def one(self, request, pk):
        from talent.models import ExamSitting

        x = ExamSitting.objects.select_related("exam", "application__job__company", "application__candidate").filter(Q(application__candidate=request.user.candidate_id or 0) | Q(application__candidate__employee=request.user.employee_id or 0), pk=pk).first()
        if not x:
            raise Http404
        return x

    @docs("exam_show", "The candidate's exam, with the questions once it has started", tag="Recruitment")
    def get(self, request, pk):
        from talent import exams

        x = self.one(request, pk)
        if x.status == "started" and x.ends_at + exams.GRACE < timezone.now():
            x = exams.finish(x)
        return Response(exams.for_candidate(x))

    @docs("exam_do", "Start, answer, watch or hand in the exam", {"do": s.ChoiceField(["start", "answer", "watch", "finish"]), "agreed": s.BooleanField(required=False), "picture": s.CharField(required=False), "sign": s.CharField(required=False), "number": s.IntegerField(required=False), "choice": s.IntegerField(required=False)}, tag="Recruitment")
    def post(self, request, pk):
        from talent import exams

        x, d = self.one(request, pk), request.data
        what = d.get("do")
        if what == "start":
            x = exams.start(x, d.get("agreed") is True, d.get("picture"))
        elif what == "answer":
            exams.answer(x, d.get("number"), d.get("choice"))
            return Response({"saved": True})
        elif what == "watch":
            exams.watch(x, d.get("picture"), str(d.get("sign") or ""))
            return Response({"saved": True})
        elif what == "finish":
            x = exams.finish(x)
        else:
            raise Problem("Unknown step.", "do")
        return Response(exams.for_candidate(x))


class Joining(APIView):
    """What a candidate with an accepted offer still has to give."""

    def who(self, request):
        if not request.user.candidate_id or request.user.employee_id:
            raise Http404
        return request.user.candidate

    @docs("joining_show", "Details a new joiner gives before the first day", tag="Recruitment")
    def get(self, request):
        from talent import joining

        return Response(joining.show(self.who(request)))

    @docs("joining_save", "Save those details", tag="Recruitment")
    def post(self, request):
        from talent import joining

        e = joining.save(self.who(request), request.data if isinstance(request.data, dict) else {})
        return Response({"detail": f"Thank you. You are {e.code} now." if e else "Thank you. Your details are saved.", "code": e.code if e else ""})


class Missing(APIView):
    @docs("joining_missing", "What stands between an accepted offer and the staff record", tag="Recruitment")
    def get(self, request, pk):
        from talent import joining, rounds

        access, r = Access.of(request.user), REGISTRY["offers"]
        o = access.filter(r).filter(pk=pk).select_related("application__candidate").first()
        if not o or not access.beyond_own(r, "view"):
            raise Http404
        waiting = o.response == "accepted" and o.application.stage not in ("hired", "rejected", "withdrawn")
        return Response({"waiting": waiting, "by_itself": bool(rounds.option("create_staff_by_itself", True)), "missing": [{"who": a, "what": b} for a, b in joining.missing(o)] if waiting else []})


class Rounds(APIView):
    @docs("rounds", "Where a candidate stands in the rounds before an offer", tag="Recruitment")
    def get(self, request, pk):
        from talent import exams, rounds

        access, r = Access.of(request.user), REGISTRY["applications"]
        app = access.filter(r).filter(pk=pk).select_related("job", "candidate").first()
        if not app or not access.beyond_own(r, "view"):
            raise Http404
        out = []
        for x in rounds.state(app):
            i = x.pop("item")
            if x["key"] == "exam":
                x["exam"] = exams.for_recruiter(i) if i else None
            elif i:
                x["interview"] = {"id": i.pk, "at": i.starts_at, "mode": i.get_mode_display(), "place": i.place, "reply": i.reply, "note": i.result_note, "scored": i.scorecards.count(), "panel": i.panel.count()}
            out.append(x)
        pause = app.candidate.blocks.filter(until__gt=timezone.localdate(), lifted_at__isnull=True).order_by("-until").first()
        ready = rounds.exam_for(app.job) if app.job.process == "four_rounds" else None
        return Response({"rounds": out, "exam_ready": bool(ready), "paused_until": pause.until if pause else None})


class Pipeline(APIView):
    @docs("pipeline", "Candidates by stage", tag="Recruitment")
    def get(self, request):
        from talent.models import STAGES, Offer

        access, r = Access.of(request.user), REGISTRY["applications"]
        if not access.beyond_own(r, "view"):
            raise Problem("You do not have permission to see the hiring pipeline.", code=403)
        qs = access.filter(r)
        if request.GET.get("job", "").isdigit():
            qs = qs.filter(job=request.GET["job"])
        if request.GET.get("q"):
            qs = qs.filter(Q(candidate__name__icontains=request.GET["q"][:80]) | Q(job__title__icontains=request.GET["q"][:80]))
        if request.GET.get("advice") in ("strong", "possible", "weak", "look", "turn_down"):
            qs = qs.filter(screening__advice=request.GET["advice"])
        counts = dict(qs.order_by().values_list("stage").annotate(n=Count("id")))
        # Somebody who said no to an earlier offer is marked, for any job.
        turned = Offer.objects.filter(application__candidate=OuterRef("candidate"), response="declined").order_by().values("application__candidate").annotate(n=Count("id")).values("n")
        order = [F("screening__score").desc(nulls_last=True), "-stage_since"] if request.GET.get("sort") == "score" else ["-stage_since"]
        now, out = timezone.now(), []
        for key, label in STAGES:
            cards = qs.filter(stage=key).select_related("candidate", "job", "screening").annotate(rounds=Count("interviews"), before=Subquery(turned)).order_by(*order)[:30]
            out.append({"key": key, "label": label, "count": counts.get(key, 0), "cards": [{"id": a.pk, "name": a.candidate.name, "job": a.job.title, "experience": a.candidate.experience_years, "days": (now - a.stage_since).days, "interviews": a.rounds, "source": a.channel or a.candidate.get_source_display(), "before": a.before or 0, **checked(a)} for a in cards]})
        return Response(out)


class Compare(APIView):
    @docs("compare_candidates", "Shortlisted candidates for one job, side by side", tag="Recruitment")
    def get(self, request):
        from talent.models import Scorecard

        access, r = Access.of(request.user), REGISTRY["applications"]
        if not access.beyond_own(r, "view"):
            raise Problem("You do not have permission to compare candidates.", code=403)
        qs = access.filter(r).select_related("candidate", "job")
        ids = [i for i in request.GET.get("ids", "").split(",") if i.isdigit()][:6]
        qs = qs.filter(pk__in=ids) if ids else qs.filter(job=request.GET.get("job") if request.GET.get("job", "").isdigit() else 0, stage__in=["shortlisted", "assessment", "interview", "onsite", "hr_interview", "selected", "offered"])[:6]
        pay = access.sees("candidate_pay")
        out = []
        for a in qs:
            cards = list(Scorecard.objects.filter(interview__application=a).select_related("interviewer", "interview"))
            crit = defaultdict(list)
            for c in cards:
                for k, v in c.scores.items():
                    crit[k].append(Decimal(str(v)))
            want = {x.lower() for x in a.job.skills}
            has = {x.lower() for x in a.candidate.skills}
            tests = [{"name": t.name, "score": t.score, "max": t.max_score, "passed": t.score >= t.pass_score} for t in a.assessments.all()]
            out.append({"id": a.pk, "name": a.candidate.name, "stage": a.get_stage_display(), "job": a.job.title, "experience": a.candidate.experience_years, "needed": a.job.min_experience, "notice_days": a.candidate.notice_days, "qualifications": a.candidate.qualifications, "expected_ctc": a.candidate.expected_ctc if pay else None,
                        "skills_match": sorted(want & has), "skills_missing": sorted(want - has), "scores": {k: round(sum(v) / len(v), 1) for k, v in crit.items()}, "average": round(sum(sum(v) for v in crit.values()) / sum(len(v) for v in crit.values()), 2) if crit else None,
                        "opinions": [{"by": c.interviewer.name, "round": c.interview.get_round_display(), "says": c.get_recommendation_display(), "strengths": c.strengths, "concerns": c.concerns} for c in cards], "tests": tests})
        return Response(out)


class JobBoard(APIView):
    @docs("job_board", "Jobs open to people inside the company", tag="Recruitment")
    def get(self, request):
        from talent.models import Application, Job

        e = request.user.employee
        if not e:
            raise Problem("The job board is for employees.", code=403)
        mine = set(Application.objects.filter(candidate__employee=e).values_list("job", flat=True))
        return Response([{"id": j.pk, "title": j.title, "company": j.company.name, "site": str(j.site), "department": j.department.name, "body": j.body, "criteria": j.promotion_criteria, "experience": j.min_experience, "posted_on": j.posted_on, "closes_on": j.closes_on, "applied": j.pk in mine}
                         for j in Job.objects.filter(status="open", internal=True).select_related("company", "site", "department").order_by("-posted_on")[:200]])

    @docs("job_board_apply", "Apply inside the company, or refer somebody", {"job": s.IntegerField(), "refer": s.BooleanField(required=False), "name": s.CharField(required=False), "email": s.CharField(required=False), "phone": s.CharField(required=False), "note": s.CharField(required=False), "resume": s.IntegerField(required=False), "agreed": s.BooleanField(required=False)}, tag="Recruitment")
    def post(self, request):
        from core.models import Document
        from talent.careers import intake
        from talent.models import Job

        e, d = request.user.employee, request.data
        job = Job.objects.filter(pk=d.get("job") or 0, status="open", internal=True).first()
        if not e or not job:
            raise Problem("This job is not open.", "job")
        resume = Document.objects.filter(pk=d.get("resume") or 0, created_by=request.user, owner_resource="").first()
        if d.get("refer"):
            if d.get("agreed") is not True:
                raise Problem("Ask the person first, then tick the box to confirm that they agreed.", "agreed")
            app = intake(job, {**{k: d.get(k, "") for k in ("name", "email", "phone")}, "cover_note": d.get("note", "")}, "referral", resume, request.user, referred_by=e)
            return Response({"detail": "Already known for this job." if getattr(app, "repeated", False) else "Thank you. The recruiter has your referral."}, status=201)
        email = e.work_email or e.personal_email or request.user.email
        if not email:
            raise Problem("Your profile has no email address. Add one first.", code=409)
        app = intake(job, {"name": e.name, "email": email, "phone": e.phone, "location": e.site.city, "cover_note": d.get("note", "")}, "internal", resume, request.user, employee=e)
        return Response({"detail": f"Your application is in. The reference is {app.reference}."}, status=201)


class Person(APIView):
    @docs("person", "One employee on one page", tag="Employees")
    def get(self, request, pk):
        from core.api import detail

        r, access = REGISTRY["employees"], Access.of(request.user)
        e = access.filter(r).filter(pk=pk).first()
        if not e:
            raise Http404
        out = {"record": detail(r, e, request.user), "tabs": []}
        for key, field in r.children:
            c = REGISTRY[key]
            if e.pk in access.own_ids and access.can(c) or access.beyond_own(c, "view"):
                n = access.filter(c).filter(**{field: pk}).order_by().count()
                out["tabs"].append({"key": key, "label": c.label_plural, "count": n, "field": field, "create": access.can(c, "create") and c.creatable})
        return Response(out)


class HelpdeskThread(APIView):
    @docs("ticket_thread", "One request with its messages", tag="Helpdesk")
    def get(self, request, pk):
        from core.api import detail

        t = one(request.user, "tickets", pk)
        msgs = Access.of(request.user).filter(REGISTRY["ticket-messages"]).filter(ticket=t).select_related("created_by").order_by("id")
        return Response({"record": detail(REGISTRY["tickets"], t, request.user), "messages": [{"id": x.pk, "by": str(x.created_by or "System"), "mine": x.created_by_id == request.user.pk, "at": x.created_at, "text": x.body, "internal": x.internal, "file": x.attachment_id} for x in msgs]})
