"""Mandatory courses, quizzes and certificates."""
from django.utils import timezone

from core.conditions import match
from core.dates import DAY, add_months
from core.errors import Problem

from .models import Course, EmployeeSkill, Enrolment


def assign_mandatory(employees, due_days=30):
    """Enrols people in the mandatory courses that apply to them, unless they hold a valid certificate."""
    today, n = timezone.localdate(), 0
    courses = list(Course.objects.filter(mandatory=True, active=True))
    for e in employees:
        have = set(Enrolment.objects.filter(employee=e).exclude(status__in=["rejected", "withdrawn", "cancelled"]).exclude(expires_on__lt=today).values_list("course", flat=True))
        for c in courses:
            if c.pk not in have and match(e, c.applies_to):
                Enrolment.objects.create(employee=e, course=c, status="approved", due=max(e.joined_on, today) + DAY * due_days)
                n += 1
    return n


def finish(enrolment, day=None):
    """Marks the course complete, sets the expiry date and raises the linked skill."""
    c, day = enrolment.course, day or timezone.localdate()
    enrolment.completed_on = day
    enrolment.expires_on = add_months(day, c.validity_months) if c.validity_months else None
    enrolment.certify()
    enrolment.save()
    if c.skill_id:
        s, new = EmployeeSkill.objects.get_or_create(employee=enrolment.employee, skill=c.skill, defaults={"level": 2, "assessed_on": day})
        if not new and s.level < 2:
            s.level, s.assessed_on = 2, day
            s.save()
    return enrolment


def quiz(enrolment, answers, pre=False):
    qs = list(enrolment.course.questions.order_by("id"))
    if not qs:
        raise Problem("This course has no questions.")
    if enrolment.status != "approved" or enrolment.completed_on:
        raise Problem("This course is not open for you.", code=409)
    lessons = list(enrolment.course.lessons.values_list("pk", flat=True))
    if not pre and set(lessons) - set(enrolment.lessons_done):
        raise Problem("Read every lesson before you take the test.")
    right = sum(str(answers.get(str(q.pk), "")) == str(q.answer) for q in qs)
    score = round(100 * right / len(qs), 2)
    if pre:
        if enrolment.pre_score is None:
            enrolment.pre_score = score
            enrolment.save()
        return {"score": score, "passed": None}
    enrolment.post_score = score
    passed = score >= enrolment.course.pass_percent
    if passed:
        finish(enrolment)
    else:
        enrolment.save()
    return {"score": score, "passed": passed}
