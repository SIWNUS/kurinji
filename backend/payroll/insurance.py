"""The insurance of one person, as they need it at a hospital desk: insurer, numbers, who is covered, until when, and how to claim."""
from django.db.models import Q
from django.utils import timezone

from core.dates import DAY

INSURANCE = ("medical_insurance", "accident_insurance", "life_insurance")


def cover(e, own_ids=None):
    from people.models import FamilyMember

    from .models import BenefitEnrolment, MedicalClaim, Payslip

    t = timezone.localdate()
    ids = own_ids or [e.pk]
    rows = BenefitEnrolment.objects.filter(employee=e, scheme__kind__in=INSURANCE, start__lte=t).filter(Q(end__isnull=True) | Q(end__gte=t)).select_related("scheme").prefetch_related("dependants").order_by("scheme__kind", "scheme__name")
    family = list(FamilyMember.objects.filter(employee=e, dependent=True).order_by("id"))
    policies = []
    rows = sorted(rows, key=lambda r: (r.scheme.kind != "medical_insurance", r.scheme.kind))  # the card asked for most often comes first
    for r in rows:
        s, inside = r.scheme, list(r.dependants.all())
        policies.append({"id": r.pk, "name": s.name, "kind": s.get_kind_display(), "insurer": s.provider, "policy_number": s.policy_number, "member_number": r.member_number, "amount": s.cover_amount, "monthly": s.employee_cost, "since": r.start, "renews_on": s.renews_on,
                         "ended": bool(s.renews_on and s.renews_on < t), "family": s.covers_dependants, "covered": [{"name": f.name, "relation": f.get_relation_display()} for f in inside], "not_covered": [f.name for f in family if f not in inside] if s.covers_dependants else [],
                         "helpline": s.helpline, "how": s.claim_help, "card": r.card_id})
    slip = Payslip.objects.filter(employee__in=ids, run__status__in=["locked", "paid"], run__published_at__isnull=False).order_by("-end").first()
    pays_esi = bool(slip and slip.lines.filter(code__in=["ESI", "ESI_ER"], amount__gt=0).exists())
    return {"policies": policies, "esi": {"end": e.esi_number[-4:]} if pays_esi else None,
            "claims": [{"id": c.pk, "patient": c.patient, "on": c.treated_on, "amount": c.amount, "settled": c.settled_amount, "status": c.status, "label": c.get_status_display()} for c in MedicalClaim.objects.filter(employee__in=ids).filter(Q(status__in=["submitted", "with_insurer"]) | Q(updated_at__date__gte=t - DAY * 60)).order_by("-treated_on")[:3]]}
