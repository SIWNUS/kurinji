"""The resume check, the links in it, and the three rules before a position, a selection and an offer. Nothing here uses the internet."""
import base64
import datetime
import io
import json

import httpx
import pytest
from django.utils import timezone

from ai import providers
from ai.models import AiFeature, AiKey
from core import net
from core.dates import DAY, tax_year
from core.errors import Problem
from talent import links, screening
from talent.models import Application, Candidate, Job, Screening

from .test_ai import Fake
from .test_talent import apply, simple  # noqa: F401

pytestmark = [pytest.mark.django_db(databases=["default", "practice"]), pytest.mark.usefixtures("fresh")]
HOUR = datetime.timedelta(hours=1)
CV = "Asha Example\nasha@example.com\n9000000001\nDeveloper, Example Works, Jan 2019 - Present\nBuilt a stock app with Python and Django.\nSkills: Python, Django, React\nhttps://github.com/asha/stock-app"


class Site:
    """Pages by address. A missing one is not found; an exception is raised."""

    def __init__(self):
        self.pages, self.seen = {}, []

    def __call__(self, url, headers=None, **kw):
        self.seen.append(url)
        p = self.pages.get(url, 404)
        if isinstance(p, Exception):
            raise p
        status, body, head = p if isinstance(p, tuple) else (p, "", {}) if isinstance(p, int) else (200, p, {})
        return status, url, body if isinstance(body, str) else json.dumps(body), head

    def repo(self, path, commits=120, readme="How to run it. " * 40, **kw):
        api = f"https://api.github.com/repos/{path}"
        self.pages[api] = {"private": False, "fork": False, "size": 900, "language": "Python", "created_at": "2020-01-01T00:00:00Z", "pushed_at": "2026-01-01T00:00:00Z", "description": "Stock app", **kw}
        self.pages[f"{api}/commits?per_page=1"] = (200, [{}], {"link": f'<https://api.github.com/x?per_page=1&page={commits}>; rel="last"'})
        self.pages[f"{api}/readme"] = readme


@pytest.fixture
def site(monkeypatch):
    s = Site()
    monkeypatch.setattr(net, "fetch", s)
    return s


@pytest.fixture
def dev(w):
    return Job.objects.create(title="Developer", company=w.company, site=w.site, department=w.department, body="Build tools.", status="open", skills=["Python", "Django", "React"], min_experience=3, needs_projects=True)


def person(job, text=CV, **kw):
    c = Candidate.objects.create(name="Asha Example", email="asha@example.com", phone="9000000001", experience_years=kw.pop("years", 5), resume_text=text, resume_links=links.unique(links.ADDRESS.findall(text)))
    return Application.objects.create(job=job, candidate=c, **kw)


@pytest.fixture
def ai(monkeypatch):
    Fake.seen, Fake.replies = [], []
    monkeypatch.setattr(providers, "get", lambda k: Fake(k.secret))
    AiFeature.objects.create(feature="resume", key=AiKey.objects.create(name="Company", provider="anthropic", secret="x"), model="model-a")  # noqa: S106
    return Fake


# ---------------------------------------------------------------- links


def test_links_are_found_also_behind_words():
    import docx
    from docx.opc.constants import RELATIONSHIP_TYPE as R

    d = docx.Document()
    d.add_paragraph("See www.example.org/work, github.com/asha/one. and my-app.vercel.app or mail me at a@example.com")
    d.part.relate_to("https://hidden.example.org/portfolio", R.HYPERLINK, is_external=True)
    b = io.BytesIO()
    d.save(b)

    class Doc:
        content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

        class file:  # noqa: N801
            open = staticmethod(lambda mode: io.BytesIO(b.getvalue()))

    from talent.resume import extract_text

    got = links.in_resume(Doc, extract_text(Doc))
    assert got == ["https://www.example.org/work", "https://github.com/asha/one", "https://my-app.vercel.app", "https://hidden.example.org/portfolio"]
    assert [links.kind(u) for u in (*got, "https://github.com/asha", "https://in.linkedin.com/in/x", "https://play.google.com/store/apps/details?id=x")] == ["web", "repo", "app", "web", "github_user", "by_hand", "store"]


def test_a_missing_repository_counts_only_after_three_looks_on_two_days(site, dev):
    site.pages["https://api.github.com/users/asha"] = {"login": "asha"}
    app = person(dev)
    s = screening.run(app)
    x = s.links[0]
    assert x["state"] == "failing" and s.advice != "turn_down" and s.status == "checking" and "private or does not exist" in x["checks"][0]["note"]
    assert datetime.timedelta(minutes=59) < s.next_check - timezone.now() <= HOUR
    for _ in range(4):  # pressing the button again and again is still one look
        s = screening.run(app)
    assert len(s.links[0]["checks"]) == 1 and s.advice != "turn_down"

    def later(hours):
        s = Screening.objects.get(application=app)
        for c in s.links[0]["checks"]:
            c["at"] = (datetime.datetime.fromisoformat(c["at"]) - hours * HOUR).isoformat()
        s.next_check = timezone.now()
        s.save()
        assert screening.run_due() == 1
        return Screening.objects.get(application=app)

    assert later(2).links[0]["state"] == "failing"
    s = later(25)
    assert s.links[0]["state"] == "gone" and s.proof == 0 and s.score <= 40 and s.advice == "turn_down" and s.next_check is None
    assert "looked at 3 times" in s.reasons[0]
    app.refresh_from_db()
    assert app.stage == "applied"  # only a person rejects
    # It is public after all: the next press of the button puts it right.
    s.links[0]["checks"][-1]["at"] = (timezone.now() - 2 * HOUR).isoformat()
    s.save()
    site.repo("asha/stock-app")
    s = screening.run(app)
    assert s.links[0]["state"] == "ok" and s.proof == 100 and s.advice in ("strong", "possible")


def test_what_a_repository_is_worth(site, dev):
    app = person(dev)
    for change, most, why in (({"fork": True}, 20, "copy"), ({"size": 0}, 5, "empty"), ({"commits": 1}, 40, "only 1 commits"), ({"created_at": f"{timezone.localdate()}T00:00:00Z"}, 50, "two weeks"), ({}, 100, "")):
        site.repo("asha/stock-app", **change)
        Screening.objects.all().delete()
        s = screening.run(app)
        assert s.proof == most and why in " ".join(s.links[0]["why"]), change
    site.pages["https://api.github.com/repos/asha/stock-app"] = 403  # the hourly limit is not the applicant's fault
    Screening.objects.all().delete()
    s = screening.run(app)
    assert s.links[0]["checks"][0]["result"] == "unsure" and s.proof is None and s.advice != "turn_down"


def test_pages_that_answer_but_show_nothing(site):
    site.pages |= {"https://a.example.org": "<title>404: Not Found</title>", "https://b.example.org": "<title>x</title><p>This domain is for sale", "https://c.example.org": "<title>Asha</title>" + "<p>I built a stock app for shops. " * 9, "https://d.example.org": 503, "https://e.example.org": httpx.ConnectTimeout("x"), "https://f.example.org": 403, "https://i.example.org": "<title>Just a moment...</title><p>Checking",
                   "https://g.example.org": net.NoSuchSite("no"), "https://h.example.org": Problem("This address is on the internal network.")}
    got = {u[8]: links.look(u)[0] for u in site.pages}
    assert got == {"a": "gone", "b": "gone", "c": "ok", "d": "gone", "e": "gone", "f": "unsure", "g": "gone", "h": "gone", "i": "unsure"}


def test_a_stranger_cannot_make_the_server_look_inside(monkeypatch):
    monkeypatch.setattr(net, "getproxies", dict)
    for url in ("http://127.0.0.1/", "http://169.254.169.254/latest/meta-data", "http://[::1]/", "http://10.0.0.8/", "https://user:pw@example.org/", "file:///etc/passwd", "https://127.0.0.1:8443/"):
        with pytest.raises(Problem):
            net.fetch(url)
    sent = []

    class Client(httpx.Client):
        def __init__(self, **kw):
            def answer(r):
                sent.append(r)
                return httpx.Response(302, headers={"location": "http://10.0.0.8/admin"})
            super().__init__(**kw, transport=httpx.MockTransport(answer))

    monkeypatch.setattr(net.httpx, "Client", Client)
    monkeypatch.setattr(net, "addresses", lambda p: {"93.184.216.34"} if p.hostname == "good.example.org" else {p.hostname})
    with pytest.raises(Problem, match="internal"):  # a public page that sends visitors inside
        net.fetch("https://good.example.org/a?b=1", {"Authorization": "Bearer k"})
    assert len(sent) == 1 and str(sent[0].url) == "https://93.184.216.34/a?b=1" and sent[0].headers["host"] == "good.example.org" and sent[0].extensions["sni_hostname"] == "good.example.org"


# ---------------------------------------------------------------- the score


def test_without_ai_words_are_compared_and_never_give_a_full_score(site, dev):
    site.repo("asha/stock-app")
    s = screening.run(person(dev, CV.replace("Skills:", "Wrote screens in React.\nSkills:")))
    assert s.by == "words" and s.match == 85 and {r["found"] for r in s.requirements} == {"yes"}
    Application.objects.all().delete()
    Candidate.objects.all().delete()
    s = screening.run(person(dev, "Asha Example\nasha@example.com\n5 years\nSkills: Python, JavaScript, Reactor"))
    assert {r["text"]: r["found"] for r in s.requirements} == {"Python": "listed", "Django": "no", "React": "no", "3 years of experience": "yes"}
    assert s.proof == 0 and s.advice == "turn_down" and "no project link" in " ".join(s.reasons)  # this job asks for projects


def test_ai_must_quote_the_resume(site, dev, ai):
    site.repo("asha/stock-app")
    app = person(dev)
    want = {"requirements": [{"text": "Python", "must": True}, {"text": "Django", "must": True}, {"text": "Kubernetes", "must": True}, {"text": "React", "must": False}]}
    found = {"findings": [{"number": 1, "found": "yes", "quote": "Built a stock app with Python"}, {"number": 2, "found": "yes", "quote": "stock app with Python and Django."}, {"number": 3, "found": "yes", "quote": "Ran Kubernetes for 200 services"}, {"number": 4, "found": "listed", "quote": "Skills: Python, Django, React"}]}
    read = {"links": [{"number": 1, "own": True, "fits": "yes", "why": "A stock app in Django."}]}
    ai.replies = [want, found, read]
    s = screening.run(app)
    by = {r["text"]: r for r in s.requirements}
    assert s.by == "ai" and by["Python"]["found"] == "yes" and by["Kubernetes"] == {"text": "Kubernetes", "must": True, "found": "no", "quote": ""}  # invented words count for nothing
    assert s.match == round(100 * (3 + 3 + 0 + 0.6 + 3) / 13) and s.proof == 100 and s.score == round(0.7 * s.match + 30)
    sent = " ".join(m["messages"][0]["text"] for m in ai.seen)
    assert "Asha" not in sent and "asha@example.com" not in sent and "9000000001" not in sent
    # The next applicant is measured by the same list: the job is not read a second time.
    ai.seen.clear()
    ai.replies = [found]
    screening.run(app)
    assert len(ai.seen) == 1 and "Kubernetes" in ai.seen[0]["messages"][0]["text"]
    # Everything shown, and a real project: the full score is possible.
    app.job.refresh_from_db()
    app.job.criteria["items"] = want["requirements"][:2]
    ai.replies = [{"findings": found["findings"][:2]}]
    assert screening.run(app).score == 100
    # Out of budget or offline: words are compared and it says so.
    ai.replies = [providers.ProviderError("Try later.")]
    s = screening.run(app)
    assert s.by == "words" and "Try later" in s.note


def test_a_page_that_is_something_else(site, dev, ai):
    text = CV.replace("https://github.com/asha/stock-app", "https://asha-stock.vercel.app and https://www.bigcorp.example.org")
    page = "<title>Start</title>" + "<p>Welcome to your new template project. " * 9
    site.pages |= {"https://asha-stock.vercel.app": page, "https://www.bigcorp.example.org": 404}
    app = person(dev, text)
    ai.replies = [{"requirements": [{"text": "Python", "must": True}]}, {"findings": []}, {"links": [{"number": 1, "own": True, "fits": "no", "why": "It is an empty template."}]}]
    s = screening.run(app)
    x = {i["url"]: i for i in s.links}
    assert s.proof == 10 and x["https://asha-stock.vercel.app"]["points"] == 10
    assert x["https://www.bigcorp.example.org"]["own"] is False and s.advice != "turn_down"  # an employer's dead page is not held against anybody


def test_form_against_resume(dev):
    app = person(dev, years=9, answers={"name": "Asha Example", "email": "asha@example.com", "phone": "9000000001", "experience_years": "12"})
    d = {x["field"]: x for x in screening.differences(app)}
    assert set(d) == {"Experience"} and d["Experience"]["level"] == "serious"  # dates say about seven years or more, not twelve
    app.candidate.resume_text = "Someone Else\nother@example.com\n9111111111\n12 years of work"
    d = screening.differences(app)
    assert d[0]["field"] == "Person" and d[0]["level"] == "serious"
    s = screening.run(app, online=False)
    assert s.score <= 40 and "somebody else" in " ".join(s.reasons)
    assert screening.dated_years("Jan 2019 - Dec 2020\nJun 2020 to Dec 2021\n2015 - 2015") == pytest.approx(3.8, abs=0.2)


# ---------------------------------------------------------------- on the screens


def test_the_check_runs_by_itself_and_shows_on_the_board(web, w, rec, dev, site):
    site.repo("asha/stock-app")
    e = web(w.user(w.employee(), "employee"))
    app = person(dev)
    assert rec.read(f"ai/match/?application={app.pk}") == {"check": None}
    c = rec.send("post", "ai/match/", {"application": app.pk})["check"]
    assert c["links"][0]["state"] == "ok" and "text" not in c["links"][0] and c["score"]
    assert e.get(f"/api/ai/match/?application={app.pk}").status_code == 404
    _, b = apply(rec, dev, "Bina")  # nothing pressed
    assert Screening.objects.get(application=b["id"]).advice == "look"  # no resume to read
    lane = next(x for x in rec.read(f"pipeline/?job={dev.pk}&sort=score") if x["key"] == "applied")
    assert [x["name"] for x in lane["cards"]] == ["Asha Example", "Bina"] and lane["cards"][0]["score"] == c["score"]
    assert next(x for x in rec.read("pipeline/?advice=look") if x["key"] == "applied")["count"] == 1


def test_every_board_brings_its_people_here(w, rec, client, net_boards, dev):
    from core.connectors import receive, signature
    from core.models import Connector

    a = Connector.objects.create(kind="rest", name="Naukri", enabled=True, status="connected", secret="k", config={"post_url": "https://board.example.org/jobs", "test_url": "https://board.example.org", "auth_header": "X-Key"})  # noqa: S106
    dev.status, dev.needs_projects = "draft", False
    dev.save()
    assert rec.send("post", f"r/jobs/{dev.pk}/do/open/")
    assert net_boards[-1]["json"]["url"].endswith(f"/careers/{dev.slug}?from={a.pk}")
    assert f'name="via" value="{a.pk}"' in client.get(f"/careers/{dev.slug}?from={a.pk}").content.decode()
    # A board that sends applications itself, with the resume.
    import docx

    d, b = docx.Document(), io.BytesIO()
    d.add_paragraph("Hari Example\nhari@example.com\nPython at Example Works, Jan 2020 - Present")
    d.save(b)
    inn = Connector.objects.create(kind="webhook_in", name="Shine", enabled=True, secret="s", config={"purpose": "applications"})  # noqa: S106
    body = json.dumps({"job": dev.slug, "name": "Hari Example", "email": "hari@example.com", "phone": "9000000002", "consent": True, "experience_years": 5, "resume": {"name": "cv.docx", "data": base64.b64encode(b.getvalue()).decode()}}).encode()
    now = str(int(timezone.now().timestamp()))
    receive(inn.pk, {"X-Timestamp": now, "X-Signature": signature("s", now, body)}, body)
    app = Application.objects.get(job=dev)
    assert app.channel == "Shine" and app.candidate.resume_id and "Python at Example" in app.candidate.resume_text and app.screening.score
    rows = {r["name"]: r for r in rec.read(f"jobs/{dev.pk}/boards/")}
    assert rows["Careers site"]["state"] == "live" and rows["Naukri"]["state"] == "sent" and rows["Shine"]["came"] == 1 and rows["LinkedIn Jobs"]["state"] == "not_set_up"


@pytest.fixture
def net_boards(monkeypatch):
    calls = []

    def answer(method, url, **kw):
        calls.append(kw)
        return httpx.Response(200, json={}, request=httpx.Request(method, url))

    monkeypatch.setattr(net, "request", answer)
    return calls


# ---------------------------------------------------------------- the three rules, and the candidate's answers


def test_a_request_must_fit_the_manpower_plan(web, w, rec, ok, today):
    from org.models import HeadcountPlan

    from .conftest import place

    m = web(w.user(w.employee(), "manager", "employee"))
    ask = {"title": "Fitter", **place(w), "reason": "additional", "justification": "x"}
    first = m.send("post", "r/requisitions/", {**ask, "openings": 9})  # no plan covers it, so the approvers are told
    from core.models import WorkflowInstance

    assert "No approved plan" in json.dumps(WorkflowInstance.objects.get(key="requisition", object_id=first["id"]).summary)
    from talent.models import Requisition

    Requisition.objects.all().delete()
    here = w.employee()
    n = here.__class__.objects.filter(site=here.site, department=here.department, designation=here.designation).count()
    HeadcountPlan.objects.create(year=tax_year(today), **{k: getattr(here, k) for k in ("company", "site", "department", "designation")}, approved=n + 3, status="approved", salary_budget=1, recruitment_budget=1, overtime_budget_hours=1, training_budget=1)
    a = m.send("post", "r/requisitions/", {**ask, "openings": 2})
    r = m.send("post", "r/requisitions/", {**ask, "openings": 2}, want=400)
    assert "1 are left" in str(r)
    m.send("post", "r/requisitions/", {**ask, "openings": 1, "reason": "replacement", "replaces": here.pk})  # takes no extra place
    m.send("post", "r/requisitions/", {**ask, "openings": 1})
    ok("requisitions", a["id"])


def test_interview_before_selection_and_management_above_budget(web, w, rec, dev, ok, simple, today, mailoutbox):  # noqa: F811
    from core.models import User
    from talent.models import Interview, Offer, Requisition

    from .conftest import place
    from .test_talent import interviewed, offer_for

    _, a = apply(rec, dev, "Arun")
    interviewed(a, but=["technical", "onsite", "hr"])
    move = f"r/applications/{a['id']}/do/move/"
    rec.send("post", move, {"stage": "selected"}, want=409)
    assert rec.post("/api/r/offers/", {"application": a["id"]}, content_type="application/json").status_code == 400
    iv = rec.send("post", "r/interviews/", {"application": a["id"], "round": "technical", "starts_at": (timezone.now() + DAY).isoformat(), "minutes": 30, "mode": "video", "place": "https://meet.example.org/a", "panel": [w.employee().pk]})
    assert any("candidate-link" in m.body for m in mailoutbox)
    rec.send("post", move, {"stage": "selected"}, want=409)  # planned is not held
    cand = web(User.objects.get(candidate__email="arun@example.com"))
    assert cand.read("home/candidate/")["applications"][0]["interviews"][0]["reply"] == "waiting"
    cand.send("post", f"interviews/{iv['id']}/reply/", {"reply": "other_time", "note": "After 4 pm"})
    i = Interview.objects.get(pk=iv["id"])
    assert i.reply == "other_time" and i.reply_note == "After 4 pm" and i.replied_at
    rec.send("post", f"interviews/{iv['id']}/reply/", {"reply": "accepted"}, want=404)  # nobody answers for the candidate here
    mailoutbox.clear()
    rec.send("patch", f"r/interviews/{iv['id']}/", {"starts_at": (timezone.now() + 2 * DAY).isoformat()})
    i.refresh_from_db()
    assert i.reply == "waiting" and any("New time" in m.subject for m in mailoutbox)
    rec.send("post", f"r/interviews/{iv['id']}/do/answer/", {"reply": "accepted", "note": "By phone"})
    rec.send("post", f"r/interviews/{iv['id']}/do/pass/", {"note": "Knows the work"})
    rec.send("post", move, {"stage": "selected"}, want=409)  # two rounds are still open
    interviewed(a, but=["exam", "technical"])
    rec.send("post", move, {"stage": "selected"})
    dev.requisition = Requisition.objects.create(title="Developer", budget_ctc=450000, status="approved", openings=1, **{k: getattr(w, k) for k in ("company", "site", "department", "designation")})
    dev.save()
    assert place(w)
    o = offer_for(rec, w, a, today)
    assert Offer.objects.get(pk=o["id"]).over_budget == 30000
    steps = rec.read(f"r/offers/{o['id']}/")["_workflow"][0]["steps"]
    assert [s["name"] for s in steps] == ["HR head", "Management, above the budget"]
    ok("offers", o["id"])
    rec.send("post", f"r/offers/{o['id']}/do/revise/", {"annual_ctc": 440000, "expires_on": str(today + 6 * DAY)})
    new = Offer.objects.get(application=a["id"], version=2)
    assert not new.over_budget and len(rec.read(f"r/offers/{new.pk}/")["_workflow"][0]["steps"]) == 1
    # Declined: it stays with the reason, and the board remembers it.
    ok("offers", new.pk)
    rec.send("post", f"r/offers/{new.pk}/do/send/")
    cand.send("post", f"r/offers/{new.pk}/do/decline/", {"note": "Better offer"})
    lane = next(x for x in rec.read(f"pipeline/?job={dev.pk}") if x["key"] == "withdrawn")
    assert lane["cards"][0]["before"] == 1 and Application.objects.get(pk=a["id"]).rejection_reason == "candidate_declined"
