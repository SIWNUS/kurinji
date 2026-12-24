"""Tools for India's data protection law: a copy of a person's data, erasure after leaving, and retention limits."""
import datetime
import io
import json
import zipfile

from django.db.models import Q
from django.utils import timezone

from .access import Access
from .audit import note
from .dates import add_months
from .db import atomic
from .errors import Problem
from .fields import EncryptedField
from .models import Document, Notification, RetentionRule
from .resources import REGISTRY

NOT_COPIED = {"case-entries", "cases"}  # confidential to an investigation; notices sent to the person are included


def person_export(employee):
    """Everything held about one person as readable JSON, plus the files they can open."""
    from .models import User

    user = User.objects.filter(employee=employee).first()
    access = Access(user) if user else None
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for r in REGISTRY.values():
            if r.emp_path is None or r.key in NOT_COPIED:
                continue
            if access and not access.can(r):
                continue
            qs = r.queryset().filter(**{r.emp_path or "pk": employee.pk})
            if access:
                qs = r.restrict(qs, access, "view")
            rows = []
            for o in qs[:20000]:
                row = {}
                for n in r.field_names:
                    f = r.fields[n]
                    if f.many_to_many:
                        continue
                    v = getattr(o, n) if not f.is_relation else (str(getattr(o, n)) if getattr(o, f.attname) else None)
                    row[n] = v if not isinstance(f, EncryptedField) else (v or "")
                rows.append(row)
            if rows:
                z.writestr(f"{r.key}.json", json.dumps(rows, default=str, indent=1, ensure_ascii=False))
        for d in Document.objects.filter(employee=employee).exclude(owner_resource__in=NOT_COPIED)[:500]:
            try:
                z.writestr(f"files/{d.pk}-{d.name}", d.file.open("rb").read())
            except FileNotFoundError:
                continue
    return out.getvalue()


def erase(employee, user):
    """Removes personal details that no law requires. Pay, tax and attendance records are kept for the statutory period."""
    from people import models as p
    from workforce.models import FaceTemplate

    if employee.status != "separated":
        raise Problem("Details of a current employee cannot be erased. Correct them, or withdraw a consent instead.")
    with atomic():
        for f in ("personal_email", "phone", "current_address", "permanent_address", "blood_group"):
            setattr(employee, f, "")
        employee.photo, employee.marital_status = None, "not_stated"
        employee.save()
        n = 0
        for model in (p.FamilyMember, p.EmergencyContact, p.Education):
            n += model.objects.filter(employee=employee).delete()[0]
        n += FaceTemplate.objects.filter(employee=employee).delete()[0]
        n += remove_documents(Document.objects.filter(employee=employee, owner_resource__in=["employees", "family", "education", "punches", "kiosk-reviews"]))
        note("erasure", f"Personal details of {employee.code}", {"records removed": [n, 0]}, "people.Employee", employee.pk)
    return n


def remove_documents(qs):
    n = 0
    for d in qs:
        d.file.delete(save=False)
        d.delete()
        n += 1
    return n


def due(rule, today):
    from talent.models import Candidate
    from workforce.models import FaceTemplate

    cut = add_months(today, -rule.keep_months)
    t = rule.target
    if t == "documents_of_leavers":
        return Document.objects.filter(employee__status="separated", employee__left_on__lt=cut).filter(Q(retain_until__isnull=True) | Q(retain_until__lt=today))
    if t == "rejected_candidates":
        return Candidate.objects.filter(employee__isnull=True, talent_pool=False, created_at__date__lt=cut).exclude(applications__stage__in=["applied", "screening", "shortlisted", "assessment", "interview", "onsite", "hr_interview", "selected", "offered", "hired"]).exclude(blocks__until__gte=today).filter(applications__offers__isnull=True)
    if t == "attendance_photos":
        return Document.objects.filter(owner_resource__in=["punches", "kiosk-reviews"], created_at__date__lt=cut)
    if t == "face_templates_of_leavers":
        return FaceTemplate.objects.filter(employee__status="separated", employee__left_on__lt=cut)
    return Notification.objects.filter(created_at__date__lt=cut)


def run_rule(rule, today=None):
    today = today or timezone.localdate()
    rows = due(rule, today)
    with atomic():
        if rows.model is Document:
            n = remove_documents(rows[:5000])
        elif rule.target == "rejected_candidates":
            n = 0
            for c in rows.distinct()[:2000]:
                if c.resume:
                    remove_documents([c.resume])
                c.applications.all().delete()
                c.delete()
                n += 1
        else:
            n = rows.count()
            rows.delete()
        rule.last_run, rule.last_count = timezone.now(), n
        rule.save()
        if n:
            note("retention", rule.name, {"removed": [n, 0]}, "core.RetentionRule", rule.pk)
    return n


def run_all(today=None):
    return sum(run_rule(r, today) for r in RetentionRule.objects.filter(active=True))


def due_date():
    return timezone.localdate() + datetime.timedelta(days=30)
