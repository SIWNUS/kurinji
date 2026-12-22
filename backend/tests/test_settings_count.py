"""Settings that HR and payroll can enter must change what the system does."""
import datetime
from decimal import Decimal as N

import pytest

from core.dates import DAY, tax_year

from .conftest import png

pytestmark = [pytest.mark.django_db(databases=["default", "practice"]), pytest.mark.usefixtures("fresh")]


def test_pay_on_top_of_the_ctc_is_not_taken_out_of_it(w):
    from payroll.models import SalaryComponent, SalaryStructure, StructureLine
    from payroll.structure import breakup

    s = SalaryStructure.objects.create(name="With site allowance")
    SalaryComponent.objects.filter(code="SITE").update(in_ctc=False)
    c = {x.code: x for x in SalaryComponent.objects.all()}
    StructureLine.objects.create(structure=s, component=c["BASIC"], calc="percent_ctc", amount=50, order=1)
    StructureLine.objects.create(structure=s, component=c["SITE"], calc="fixed", amount=3000, order=2)
    StructureLine.objects.create(structure=s, component=c["SPECIAL"], calc="balance", order=3)
    # 6,00,000 a year is 50,000 a month: 25,000 basic and 25,000 special, with 3,000 on top.
    assert {k: N(v) for k, v in breakup(s, 600000).items()} == {"BASIC": 25000, "SITE": 3000, "SPECIAL": 25000}


def test_dependants_are_checked_against_the_scheme(w, hr):
    e, other = w.employee(), w.employee()
    wife = hr.send("post", "r/family/", {"employee": e.pk, "name": "Spouse", "relation": "spouse", "dependent": True})["id"]
    grown = hr.send("post", "r/family/", {"employee": e.pk, "name": "Son", "relation": "child", "dependent": False})["id"]
    stranger = hr.send("post", "r/family/", {"employee": other.pk, "name": "Someone", "relation": "child", "dependent": True})["id"]
    alone = hr.send("post", "r/benefit-schemes/", {"name": "Accident cover", "kind": "accident_insurance"})["id"]
    family = hr.send("post", "r/benefit-schemes/", {"name": "Medical cover", "kind": "medical_insurance", "covers_dependants": True})["id"]
    enrol = lambda scheme, who, want=None: hr.send("post", "r/benefit-enrolments/", {"employee": e.pk, "scheme": scheme, "start": "2026-04-01", "dependants": [who]}, want=want)  # noqa: E731
    enrol(alone, wife, 400)
    enrol(family, grown, 400)
    enrol(family, stranger, 400)
    assert hr.read("r/benefit-enrolments/")["count"] == 0  # nothing is kept from a refused request
    assert enrol(family, wife)["id"]


def test_a_document_that_expires_needs_its_date(w, hr, today):
    from org.models import DocumentType

    k = DocumentType.objects.create(code="LIC", name="Driving licence", has_expiry=True)
    e = w.employee()
    f = hr.c.post("/api/files/", {"file": png()}).json() if hasattr(hr, "c") else hr.post("/api/files/", {"file": png()}).json()
    row = {"employee": e.pk, "type": k.pk, "file": f["id"]}
    hr.send("post", "r/employee-documents/", row, want=400)
    hr.send("post", "r/employee-documents/", {**row, "expires_on": str(today + 90 * DAY)})


def test_equipment_due_for_replacement_is_announced(web, w, today):
    from core.automation import scan
    from core.models import Notification
    from people.models import Asset, AssetAllocation

    u = w.user(None, "hr_exec", everywhere=True)
    e = w.employee()
    AssetAllocation.objects.create(employee=e, asset=Asset.objects.create(tag="H1", name="Helmet", kind="ppe", status="allocated"), issued_on=today - 300 * DAY, replacement_due=today + 5 * DAY)
    AssetAllocation.objects.create(employee=e, asset=Asset.objects.create(tag="H2", name="Old boots", kind="ppe"), issued_on=today - 300 * DAY, returned_on=today, replacement_due=today + 5 * DAY)
    scan(today)
    got = list(Notification.objects.filter(user=u).values_list("title", flat=True))
    assert any("Helmet" in t for t in got) and not any("boots" in t for t in got)


def test_the_increment_guide_fills_a_missing_recommendation(web, w, hr, today):
    from performance.models import Appraisal, ReviewCycle

    e = w.employee()
    cy = ReviewCycle.objects.create(name="Year", kind="annual", start=today - 300 * DAY, end=today, self_due=today, manager_due=today, status="calibration", increment_guide={"4": 9, "3": 6})
    open_ = Appraisal.objects.create(employee=e, cycle=cy, stage="calibration", manager_rating=4)
    set_ = Appraisal.objects.create(employee=w.employee(), cycle=cy, stage="calibration", manager_rating=4, recommended_increment=5)
    for a in (open_, set_):
        hr.send("post", f"r/appraisals/{a.pk}/do/calibrate/", {"rating": 4, "note": "Same as others"})
        a.refresh_from_db()
    assert (open_.recommended_increment, set_.recommended_increment) == (9, 5)  # what the manager wrote stays


def test_promotion_eligibility_compares_service_and_rating(web, w, hr, today):
    from django.utils import timezone

    from org.models import Designation
    from performance.models import Appraisal, ReviewCycle

    cy = ReviewCycle.objects.create(name="Year", kind="annual", start=today - 300 * DAY, end=today, self_due=today, manager_due=today, status="closed")
    old = today - datetime.timedelta(days=1200)
    ready, low_, new = w.employee(joined=old), w.employee(joined=old), w.employee(joined=today - 60 * DAY)
    for e, r in ((ready, 4), (low_, 2), (new, 5)):
        Appraisal.objects.create(employee=e, cycle=cy, stage="completed", final_rating=r, completed_at=timezone.now())
    p = hr.send("post", "r/career-paths/", {"name": "Up", "from_designation": w.designation.pk, "to_designation": Designation.objects.create(name="Senior").pk, "min_service_months": 24, "min_rating": 3})
    rows = {r["code"]: r["eligible"] for r in hr.send("post", f"r/career-paths/{p['id']}/do/eligible/")["rows"]}
    assert rows[ready.code] == "Yes" and "rating below" in rows[low_.code] and "more months" in rows[new.code]


def test_budgets_in_the_plan_are_compared_with_spending(web, w, today):
    from org.models import HeadcountPlan
    from performance.models import Course, TrainingSession
    from talent.models import Job, RecruitmentCost

    HeadcountPlan.objects.create(year=tax_year(today), company=w.company, site=w.site, department=w.department, designation=w.designation, approved=5, recruitment_budget=100000, training_budget=40000, overtime_budget_hours=120, status="approved")
    TrainingSession.objects.create(course=Course.objects.create(code="S1", name="Safety"), company=w.company, site=w.site, start=today, end=today, actual_cost=15000)
    job = Job.objects.create(title="Fitter", company=w.company, site=w.site, department=w.department)
    RecruitmentCost.objects.create(job=job, kind="advertising", amount=7500, date=today)
    cards = lambda key: {c["label"]: c for c in web(w.approver).read(f"dashboards/{key}/")["cards"]}  # noqa: E731
    t, c = cards("training")["Training spending this year"], cards("cost")["Recruitment spending this year"]
    assert t["value"] == 15000 and "40,000" in t["hint"] and c["value"] == 7500 and "1,00,000" in c["hint"].replace("100,000", "1,00,000")
    ch = next(x for x in web(w.approver).read("dashboards/attendance/")["charts"] if x["title"].startswith("Overtime"))
    assert [s["name"] for s in ch["series"]] == ["Hours", "Budget"]
