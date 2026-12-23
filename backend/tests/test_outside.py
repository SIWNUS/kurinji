"""Everything that touches the outside: careers pages, connectors, webhooks, imports and the shared phone."""
import datetime
import io
import json
import re
import time
from decimal import Decimal

import httpx
import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone

from core import connectors, imports, net
from core.errors import Problem
from core.models import Connector, ConnectorLog

pytestmark = pytest.mark.django_db(databases=["default", "practice"])


def instant(monkeypatch):
    """Each test is one transaction that never commits, so work meant for after the commit runs at once."""
    from django.db.backends.base.base import BaseDatabaseWrapper

    monkeypatch.setattr(BaseDatabaseWrapper, "on_commit", lambda self, fn, robust=False: fn())


@pytest.fixture(autouse=True)
def fresh(settings, monkeypatch):
    settings.ALLOWED_HOSTS = ["*"]
    cache.clear()
    instant(monkeypatch)


# ---------------------------------------------------------------- careers


@pytest.fixture
def job(w):
    from talent.models import Job

    return Job.objects.create(title="Site engineer", slug="site-engineer", company=w.company, site=w.site, department=w.department, body="Run the site.\n</script><b>x</b>", status="open", external=True, posted_on=timezone.localdate(), show_salary=False, salary_min=500000)


def docx():
    import docx as d

    x = d.Document()
    x.add_paragraph("Meera Example\nmeera@example.com\n6 years of experience")
    b = io.BytesIO()
    x.save(b)
    return SimpleUploadedFile("resume.docx", b.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")


def form(c, monkeypatch, **kw):
    stamp = re.search(r'name="stamp" value="([^"]+)"', c.get("/careers/site-engineer").content.decode()).group(1)
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 10)
    return {"name": "Meera Example", "email": "meera@example.com", "phone": "9000000001", "consent": "yes", "stamp": stamp, "resume": docx(), **kw}


def test_job_page_has_structured_data_that_cannot_break_out(job):
    c = Client()
    html = c.get("/careers/site-engineer").content.decode()
    ld = json.loads(re.search(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S).group(1))
    assert ld["@type"] == "JobPosting" and ld["title"] == "Site engineer" and ld["jobLocation"]["address"]["addressRegion"] == "Tamil Nadu" and "baseSalary" not in ld
    assert "<b>x</b>" not in html
    assert "500000" not in html and "5,00,000" not in html
    assert b"/careers/site-engineer" in c.get("/careers/sitemap.xml").content
    feed = c.get("/careers/jobs.xml").content
    from xml.etree import ElementTree as ET

    assert ET.fromstring(feed).find("job/title").text == "Site engineer"  # noqa: S314
    job.status = "closed"
    job.save()
    assert c.get("/careers/site-engineer").status_code == 410
    assert b"site-engineer" not in c.get("/careers/sitemap.xml").content


def test_applying_and_checks_on_the_form(job, monkeypatch, mailoutbox):
    from talent.models import Application

    c = Client()
    ok = form(c, monkeypatch)
    for change in ({"website": "http://spam"}, {"consent": ""}, {"stamp": "bad"}, {"resume": SimpleUploadedFile("x.exe", b"MZ")}, {"cover_note": "http://a http://b http://c http://d"}):
        assert c.post("/careers/site-engineer", {**ok, "resume": docx(), **change}).status_code == 422, change
    assert Application.objects.count() == 0
    r = c.post("/careers/site-engineer", {**ok, "resume": docx()})
    assert r.status_code == 302
    a = Application.objects.get()
    assert a.candidate.consent_at and a.candidate.experience_years == 6 and a.reference in mailoutbox[0].body
    # The same person again: no second application, and the page does not show the first one's reference.
    r = c.post("/careers/site-engineer", {**ok, "resume": docx()})
    assert Application.objects.count() == 1 and a.reference not in r.content.decode() and a.reference in mailoutbox[-1].body
    # Status needs both the reference and the email.
    assert b"No application" in c.post("/careers/status", {"reference": a.reference, "email": "other@example.com"}).content
    assert b"Received" in c.post("/careers/status", {"reference": a.reference, "email": "meera@example.com"}).content
    # The resume is private: a visitor cannot open it.
    assert c.get(f"/api/files/{a.candidate.resume_id}/").status_code in (401, 403, 404)


def test_too_many_applications_are_stopped(job, monkeypatch):
    c = Client()
    ok = form(c, monkeypatch)
    codes = [c.post("/careers/site-engineer", {**ok, "consent": "", "resume": docx()}).content for _ in range(12)]
    assert b"Too many" in codes[-1] and b"Too many" not in codes[0]


# ---------------------------------------------------------------- connectors


class Web:
    """Answers in place of the internet."""

    def __init__(self):
        self.calls, self.status = [], 200

    def __call__(self, method, url, **kw):
        self.calls.append((method, url, kw))
        body = {"access_token": "tok", "data": {}, "ok": True}
        return httpx.Response(self.status, json=body, request=httpx.Request(method, url))


@pytest.fixture
def net_(monkeypatch):
    x = Web()
    monkeypatch.setattr(net, "request", x)
    return x


def test_no_connector_claims_to_work_without_details(db):
    for key, a in connectors.ADAPTERS.items():
        if not a.fields and not a.secret_label:
            continue
        c = Connector.objects.create(kind=key, name=key, enabled=True)
        out = connectors.test(c)
        c.refresh_from_db()
        need = any(x[2] for x in a.fields) or a.secret_label
        assert (c.status == "not_connected" and "Still needed" in out["detail"]) if need else c.status in ("connected", "not_connected", "error"), key


def test_job_goes_to_connected_boards_and_failures_are_retried(job, net_, w, settings):
    c = Connector.objects.create(kind="rest", name="Board", enabled=True, status="connected", secret="k1", config={"post_url": "https://board.example/jobs", "test_url": "https://board.example/me", "auth_header": "X-Key", "template": '{"title": "{title}", "link": "{url}"}'})
    log = connectors.deliver(c, "job.open", connectors.job_payload(job))
    assert log.status == "ok" and net_.calls[-1][1].startswith("https://board.example")
    net_.status = 503
    log = connectors.deliver(c, "job.open", connectors.job_payload(job))
    assert log.status == "retrying" and log.next_retry
    assert "k1" not in f"{log.response}{log.payload}"
    ConnectorLog.objects.filter(pk=log.pk).update(next_retry=timezone.now() - datetime.timedelta(minutes=1))
    net_.status = 200
    connectors.retry_due()
    log.refresh_from_db()
    assert log.status == "ok" and log.attempts == 2


class Partner:
    """Stands in for a job board: gives a token, then the answers in order."""

    def __init__(self, *answers):
        self.calls, self.answers = [], list(answers)

    def __call__(self, method, url, **kw):
        self.calls.append((url, kw))
        body = {"access_token": "tok"} if "oauth" in url else self.answers.pop(0)
        return type("R", (), {"status_code": 200, "text": json.dumps(body), "json": lambda _: body})()


def test_linkedin_opens_and_closes_a_job(job, monkeypatch):
    c = Connector.objects.create(kind="linkedin", name="LinkedIn", enabled=True, status="connected", secret="k1", config={"client_id": "a", "organization_id": "77", "api_version": "202611"})
    net = Partner({"elements": [{"id": "urn:li:simpleJobPostingTask:1", "status": 202}]}, {"elements": [{"status": 400, "error": {"message": "Bad location"}}]}, {"elements": [{"id": "x", "status": 202}]})
    monkeypatch.setattr(connectors.net, "request", net)
    p = connectors.job_payload(job)
    assert connectors.deliver(c, "job.open", p).status == "ok"
    url, kw = net.calls[1]
    sent = kw["json"]["elements"][0]
    assert url == "https://api.linkedin.com/rest/simpleJobPostings:batchCreate" and kw["headers"] == {"Authorization": "Bearer tok", "LinkedIn-Version": "202611"}
    assert sent["jobPostingOperationType"] == "CREATE" and sent["integrationContext"] == "urn:li:organization:77" and sent["listedAt"].isdigit() and sent["companyApplyUrl"].endswith(job.slug)
    log = connectors.deliver(c, "job.open", p)
    assert log.status != "ok" and "Bad location" in log.response
    connectors.deliver(c, "job.close", p)
    assert net.calls[-1][1]["json"] == {"elements": [{"externalJobPostingId": p["id"], "jobPostingOperationType": "CLOSE"}]}
    c.config["api_version"] = "202501"
    assert "202611 or later" in connectors.test(c)["detail"]


def test_indeed_opens_and_closes_a_job(job, monkeypatch):
    c = Connector.objects.create(kind="indeed", name="Indeed", enabled=True, status="connected", secret="k1", config={"client_id": "a", "source_name": "Src", "contact_email": "hr@example.com"})
    net = Partner({"data": {"jobsIngest": {"createSourcedJobPostings": {"results": [{"jobPosting": {"sourcedPostingId": "ind-9"}}]}}}}, {"data": {"jobsIngest": {}}}, {"errors": [{"message": "No access"}]})
    monkeypatch.setattr(connectors.net, "request", net)
    p = connectors.job_payload(job)
    assert connectors.deliver(c, "job.open", p).status == "ok"
    sent = net.calls[1][1]["json"]["variables"]["input"]["jobPostings"][0]
    assert sent["body"]["title"] == job.title and sent["metadata"]["jobPostingId"] == p["id"] and sent["metadata"]["url"] == p["url"]
    c.refresh_from_db()
    assert c.config["posted"] == {p["id"]: "ind-9"}
    connectors.deliver(c, "job.close", p)
    assert net.calls[-1][1]["json"]["variables"]["input"] == {"jobs": [{"sourcedPostingId": "ind-9"}]}
    assert "No access" in connectors.deliver(c, "job.open", p).response


def test_secret_is_write_only(web, w, net_):
    admin = web(w.user(None, "sysadmin", everywhere=True))
    c = Connector.objects.create(kind="rest", name="Board", config={})
    admin.send("post", f"r/connectors/{c.pk}/do/secret/", {"secret": "very-secret-value"})
    c.refresh_from_db()
    assert c.secret == "very-secret-value"
    for u in (f"r/connectors/{c.pk}/", "r/connectors/", f"r/connectors/{c.pk}/history/", "r/audit/"):
        assert "very-secret-value" not in admin.get(f"/api/{u}").content.decode()


def test_signed_webhook_in(w, client):
    from talent.models import Application

    c = Connector.objects.create(kind="webhook_in", name="In", enabled=True, secret="s3cret", config={"purpose": "applications"})
    from talent.models import Job

    j = Job.objects.create(title="Fitter", slug="fitter", company=w.company, site=w.site, department=w.department, body="Fit.", status="open", external=True, posted_on=timezone.localdate())
    body = json.dumps({"job": j.slug, "name": "Hari Example", "email": "hari@example.com", "phone": "9000000002", "consent": True}).encode()

    def post(stamp, sig):
        return client.post(f"/api/webhooks/{c.pk}/", body, content_type="application/json", headers={"X-Timestamp": stamp, "X-Signature": sig}).status_code

    now = str(int(time.time()))
    assert post(now, "bad") == 401
    old = str(int(time.time()) - 3600)
    assert post(old, connectors.signature("s3cret", old, body)) == 401
    assert post(now, connectors.signature("s3cret", now, body)) == 200
    assert post(now, connectors.signature("s3cret", now, body)) == 200
    assert Application.objects.filter(job=j).count() == 1


def test_internal_addresses_are_refused():
    for url in ("http://127.0.0.1/", "http://10.1.2.3/", "http://169.254.169.254/latest", "http://[::1]/", "file:///etc/passwd", "http://localhost:6379/"):
        with pytest.raises(Problem):
            net.request("GET", url)


# ---------------------------------------------------------------- Excel import


def sheet(*rows, name="data.xlsx"):
    import openpyxl

    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    b = io.BytesIO()
    wb.save(b)
    return SimpleUploadedFile(name, b.getvalue())


def run_import(c, kind, f, want="committed", mapping=None):
    r = c.post("/api/imports/", {"kind": kind, "file": f})
    assert r.status_code == 201, (kind, r.content)
    j = r.json()
    j = c.send("post", f"imports/{j['id']}/", {"mapping": mapping or j["mapping"]})
    if want == "committed":
        assert not j["errors"], j["errors"][:5]
        j = c.send("post", f"imports/{j['id']}/", {"commit": True})
        assert j["status"] == "committed", j
    return j


def test_messy_employee_file_and_a_second_import(web, w):
    from people.models import Employee

    hr = web(w.user(None, "hr_exec", everywhere=True))
    kinds = {k["key"] for k in hr.read("imports/kinds/")}
    assert {"employees", "opening-leave", "attendance"} <= kinds
    assert hr.read("imports/template/employees/")[:2] == b"PK"
    heads = ["Emp Code", "First Name", "Last Name", "DOJ", "Company", "Site", "Department", "Designation", "Grade", "Category", "Pay cycle", "Mobile"]
    fixed = ["Alpha", "S1", "ops", "Engineer", "G1", "Staff", "SITE"]
    rows = [["X1", "Asha", "Rao", "05-01-2024", *fixed, "98400 00001"], ["X2", "Bala", "K", datetime.datetime(2024, 2, 1), *fixed, "9840000002"], ["X1", "Copy", "Row", "05/01/2024", *fixed, ""], ["X3", "Chitra", "", "31-02-2024", *fixed, ""], ["X4", "", "", "1 Mar 2024", *fixed, ""], ["X5", "Deva", "", "45352", *fixed[:1], "Nowhere", *fixed[2:], ""]]
    r = hr.post("/api/imports/", {"kind": "employees", "file": sheet(heads, *rows)}).json()
    m = r["mapping"]
    assert m.get("code") == "Emp Code" and m.get("joined_on") == "DOJ" and m.get("phone") == "Mobile", m
    before = Employee.objects.count()
    j = hr.send("post", f"imports/{r['id']}/", {"mapping": m})
    assert Employee.objects.count() == before  # a check saves nothing
    assert {e["row"] for e in j["errors"]} == {4, 5, 6, 7}, j["errors"]
    good = sheet(heads, *rows[:2])
    run_import(hr, "employees", good)
    e = Employee.objects.get(code="X1")
    assert e.joined_on == datetime.date(2024, 1, 5) and e.phone.endswith("9840000001")
    again = run_import(hr, "employees", sheet(heads, *rows[:2]))
    assert again["result"]["created"] == 0 and again["result"]["unchanged"] == 2 and Employee.objects.count() == before + 2
    rows[0][1] = "Aasha"
    third = run_import(hr, "employees", sheet(heads, *rows[:2]))
    assert third["result"]["updated"] == 1 and Employee.objects.get(code="X1").first_name == "Aasha"


def test_opening_balances_attendance_loans_and_salaries(web, w):
    from payroll.models import EmployeeSalary, Loan, LoanType
    from workforce import leave
    from workforce.models import AttendanceDay

    e = w.employee(code="E100", amounts={})
    LoanType.objects.create(name="Salary advance")
    c = web(w.user(None, "hr_exec", "payroll", everywhere=True))
    for _ in range(2):
        run_import(c, "opening-leave", sheet(["Employee code", "Leave type", "Days", "As on"], ["E100", "CL", "7.5", "01-04-2026"]))
        run_import(c, "attendance", sheet(["Employee code", "Date", "In", "Out", "Status"], ["E100", "02-11-2026", "09:00", "18:00", ""], ["E100", "03-11-2026", "22:00", "06:00", ""], ["E100", "04-11-2026", "", "", "A"]))
        run_import(c, "opening-loans", sheet(["Employee code", "Loan type", "Balance still owed", "Monthly recovery", "First recovery here", "Your loan number"], ["E100", "Salary advance", "10000", "3000", "01-12-2026", "L1"]))
        run_import(c, "salaries", sheet(["Employee", "Salary structure", "Start", "Yearly CTC", "Reason"], ["E100", "Test", "01-04-2026", "3,60,000", "Joining"]), mapping={"employee": "Employee", "structure": "Salary structure", "start": "Start", "annual_ctc": "Yearly CTC"})
    assert leave.balance(e, w.leave, datetime.date(2026, 4, 1)) == Decimal("7.5")
    assert AttendanceDay.objects.get(employee=e, date="2026-11-02").status == "present" and AttendanceDay.objects.get(employee=e, date="2026-11-04").lop == 1
    loan = Loan.objects.get()
    assert [r["amount"] for r in loan.schedule] == ["3000", "3000", "3000", "1000"]
    assert EmployeeSalary.objects.get(employee=e).annual_ctc == 360000


def test_import_needs_permission(web, w):
    c = web(w.user(w.employee(), "employee"))
    r = c.post("/api/imports/", {"kind": "employees", "file": sheet(["Code"], ["1"])})
    assert r.status_code == 403
    with pytest.raises(Problem):
        imports.importer("salaries", w.user(None, "sysadmin", everywhere=True))


# ---------------------------------------------------------------- shared site phone


@pytest.fixture
def faces_(monkeypatch):
    """Faces become numbers read from the picture's first pixel, so the rules around them can be tested."""
    import numpy as np

    from workforce import faces

    class Fake:
        name = "fake"

        def embed(self, img):
            v = np.zeros(128)
            v[int(img[0, 0, 0]) // 10] = 1
            return v, 1.0

    return faces, Fake()


def photo(shade):
    import base64

    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (300, 300), (shade, shade, shade)).save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def test_shared_phone_with_code_and_photo(web, w, client):
    from workforce.models import KioskReview, Punch

    a, other = w.employee(code="W1"), w.employee(code="W2", site=w.site2)
    sup = w.user(w.employee(code="S1"), "site_supervisor", sites=[w.site])
    c = web(sup)
    c.send("post", "kiosk-setup/", {"site": w.site2.pk}, want=400)
    tok = c.send("post", "kiosk-setup/", {"site": w.site.pk})["token"]

    def punch(*items, t=tok):
        return client.post("/api/kiosk/punch/", json.dumps({"punches": items}), content_type="application/json", headers={"X-Kiosk-Token": t})

    at = (timezone.now() - datetime.timedelta(hours=2)).isoformat()
    item = {"id": "p1", "code": "W1", "at": at, "direction": "in", "image": photo(10)}
    assert punch(item, t="wrong").status_code == 401
    r = punch(item, item, {**item, "id": "p2", "code": "W2"}, {**item, "id": "p3", "at": "2020-01-01T00:00:00Z"}).json()["results"]
    assert [x["result"] for x in r] == ["review", "review", "review", "refused"] and r[1]["repeated"]
    assert KioskReview.objects.count() == 2 and Punch.objects.count() == 0
    rows = c.read("r/kiosk-reviews/")["results"]
    mine = next(x for x in rows if x["claimed_code"] == "W1")
    c.send("post", f"r/kiosk-reviews/{mine['id']}/do/accept/", {"employee": other.pk}, want=400)
    c.send("post", f"r/kiosk-reviews/{mine['id']}/do/accept/", {"employee": a.pk})
    assert Punch.objects.get().employee == a
    assert punch(item).json()["results"][0]["result"] == "recorded"  # synced again later: still one punch
    assert Punch.objects.count() == 1
    client.post("/api/kiosk/sign-out/", headers={"X-Kiosk-Token": tok})
    assert punch(item).status_code == 401
