import re

import pyotp
import pytest
from django.core import mail
from django.core.cache import cache

from core.db import use_db
from core.models import AuditLog, User

pytestmark = pytest.mark.django_db(databases=["default", "practice"])


@pytest.fixture(autouse=True)
def fresh():
    cache.clear()


@pytest.fixture
def person(w):
    u = w.user(w.employee(work_email="one@example.com"), "employee", username="one")
    u.email = "one@example.com"
    u.set_password("Correct-horse-7")
    u.save()
    return u


def test_sign_in_and_out(web, person):
    c = web()
    c.send("post", "auth/login/", {"username": "ONE@example.com", "password": "Correct-horse-7"})
    assert c.read("me/")["username"] == "one"
    c.send("post", "auth/logout/")
    c.read("me/", want=401 if c.get("/api/me/").status_code == 401 else 403)


def test_a_late_answer_does_not_end_a_new_sign_in(db):
    from django.test import Client

    c = Client()
    c.cookies["sessionid"] = "an-ended-session-key-0000000000"
    assert "sessionid" not in c.get("/api/auth/state/").cookies and "sessionid" not in c.get("/api/me/").cookies


def test_wrong_passwords_are_limited_and_logged_without_the_password(web, person):
    c = web()
    for _ in range(8):
        c.send("post", "auth/login/", {"username": "one", "password": "not-this-one"}, want=400)
    c.send("post", "auth/login/", {"username": "one", "password": "Correct-horse-7"}, want=429)
    assert AuditLog.objects.filter(action="failed sign in").exists()
    assert not AuditLog.objects.filter(label__contains="not-this-one").exists()


def test_two_step_sign_in_and_a_code_works_once(web, person):
    c = web(person)
    secret = c.send("post", "auth/mfa/setup/")["secret"]
    now = pyotp.TOTP(secret).now()
    c.send("post", "auth/mfa/change/", {"on": True, "code": now})
    d = web()
    assert d.send("post", "auth/login/", {"username": "one", "password": "Correct-horse-7"}) == {"mfa": True}
    assert d.get("/api/me/").status_code in (401, 403)
    d.send("post", "auth/mfa/", {"code": now}, want=400)  # already used
    cache.clear()
    d.send("post", "auth/mfa/", {"code": pyotp.TOTP(secret).now()})
    assert d.read("me/")["mfa"] is True


def test_ending_a_session_signs_that_device_out(web, person):
    a, b = web(), web()
    for c in (a, b):
        c.send("post", "auth/login/", {"username": "one", "password": "Correct-horse-7"})
    other = next(x for x in a.read("auth/sessions/") if not x["current"])
    a.send("delete", f"auth/sessions/{other['id']}/", want=204)
    assert b.get("/api/me/").status_code in (401, 403)
    a.read("me/")


def test_reset_link_works_once_and_never_says_if_the_account_exists(web, person):
    c = web()
    x = c.send("post", "auth/forgot/", {"username": "nobody@example.com"})
    y = c.send("post", "auth/forgot/", {"username": "one@example.com"})
    assert x == y and len(mail.outbox) == 1
    token = re.search(r"token=(\S+)", mail.outbox[0].body).group(1)
    c.send("post", "auth/reset/", {"token": token, "new": "short"}, want=400)
    c.send("post", "auth/reset/", {"token": token, "new": "Another-horse-8"})
    c.send("post", "auth/reset/", {"token": token, "new": "Third-horse-99"}, want=400)
    c.send("post", "auth/login/", {"username": "one", "password": "Another-horse-8"})


def test_posting_needs_the_csrf_token(person, settings):
    from django.test import Client

    settings.ALLOWED_HOSTS = ["*"]
    c = Client(enforce_csrf_checks=True)
    assert c.post("/api/auth/login/", {"username": "one", "password": "Correct-horse-7"}, content_type="application/json").status_code == 403


def test_practice_mode_never_touches_live_records(web, w, person, demo_data):
    from people.models import Employee
    from relations.models import Ticket

    c = web(person)
    c.send("post", "auth/practice/", {"on": True})
    r = c.get("/api/me/")
    assert r.headers["X-Practice"] == "1" and r.json()["practice"] is True and r.json()["username"] == "practice.employee"
    live = Ticket.objects.count()
    with use_db("practice"):
        cat = __import__("relations.models", fromlist=["TicketCategory"]).TicketCategory.objects.first().pk
        before = Ticket.objects.count()
    c.send("post", "r/tickets/", {"category": cat, "subject": "Practice only", "description": "Trying it out"})
    with use_db("practice"):
        assert Ticket.objects.count() == before + 1
    assert Ticket.objects.count() == live
    # If the practice data is replaced, the session must stop, not fall through to live records.
    with use_db("practice"):
        User.objects.filter(username="practice.employee").update(is_active=False)
    r = c.get("/api/me/")
    assert r.status_code == 409 and r.json()["code"] == "practice_ended"
    assert c.read("me/")["username"] == "one"
    assert Employee.objects.count() == 1


def test_practice_only_for_roles_the_person_holds(web, person, demo_data):
    c = web(person)
    c.send("post", "auth/practice/", {"on": True, "role": "hr_head"}, want=403)


def test_kiosk_token_from_practice_stays_in_practice(as_role):
    c = as_role("site_supervisor")
    with use_db("practice"):
        site = c.person.user_roles.filter(sites__isnull=False).first().sites.first().pk
    r = c.post("/api/kiosk-setup/", {"site": site}, content_type="application/json").json()
    assert r["token"].startswith("p.")
    assert c.get("/api/kiosk/state/", headers={"X-Kiosk-Token": r["token"]}).status_code == 200
    assert c.get("/api/kiosk/state/", headers={"X-Kiosk-Token": r["token"][2:]}).status_code == 401


@pytest.mark.django_db(databases=["default", "practice"])
def test_the_first_account_needs_the_setup_code_and_works_once(client):
    from django.core.cache import cache

    from core.models import User
    from core.views_auth import first_code

    cache.clear()
    assert not User.objects.exists()
    assert client.get("/api/auth/state/").json()["first"] is True
    row = {"name": "Asha Owner", "email": "asha@company.example", "password": "three quiet rivers"}
    post = lambda **kw: client.post("/api/auth/first/", {**row, **kw}, content_type="application/json")  # noqa: E731
    assert post(code="00000000").status_code == 400
    assert post(code=first_code(), password="short").status_code == 400
    assert post(code=first_code(), email="nobody").status_code == 400
    assert not User.objects.exists()
    assert post(code=first_code()).status_code == 201
    me = client.get("/api/me/").json()
    assert {r["key"] for r in me["roles"]} >= {"sysadmin", "hr_head"} and "sites" in me["can"]
    client.logout()
    assert client.get("/api/auth/state/").json()["first"] is False
    assert post(code=first_code(), email="second@company.example").status_code == 409
    assert User.objects.count() == 1
