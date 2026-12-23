"""Attendance from network cameras. The pictures are invented: b"face:anna:live" is one live person in the fake adapter."""
import datetime
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.utils import timezone

from core.errors import Problem
from core.models import AuditLog, Document, Notification
from workforce import cameras, engine, faces, kiosk
from workforce.models import AttendanceDay, Camera, FaceTemplate, KioskReview, Punch, ShiftAssignment

pytestmark = pytest.mark.django_db
S = datetime.timedelta(seconds=1)


@pytest.fixture(autouse=True)
def fake(settings):
    settings.FACE_ADAPTER = "fake"
    cache.clear()


def register(e, name, agreed=True):
    v = faces.Fake().embed(f"face:{name}".encode())
    return FaceTemplate.objects.create(employee=e, adapter="fake", data=faces.pack(v), consent_at=timezone.now(), consent_text="x", cameras=agreed)


@pytest.fixture
def gate(w):
    return Camera.objects.create(name="Main gate", site=w.site, address="rtsp://192.168.1.20/one")


def film(mind, picture, at, times, every=S):
    return [mind.look(picture, at + every * i, lambda box: b"\xff\xd8\xffcut") for i in range(times)]


def test_a_person_is_recorded_after_three_pictures_and_only_once(w, gate):
    e = w.employee()
    register(e, "anna")
    mind, now = cameras.Recogniser(gate), timezone.now() - datetime.timedelta(hours=1)
    film(mind, b"face:anna:live", now, 2)
    assert not Punch.objects.exists()  # two pictures are not enough
    marks = film(mind, b"face:anna:live", now + 2 * S, 60)
    p = Punch.objects.get()
    assert (p.employee, p.source, p.direction, p.site) == (e, "camera", "seen", w.site) and p.photo and marks[0][0][1:] == (e.name, "ok")
    film(cameras.Recogniser(gate), b"face:anna:live", now + 90 * S, 4)  # the program was started again
    assert Punch.objects.count() == 1
    film(mind, b"face:anna:live", now + datetime.timedelta(minutes=11), 4)
    assert Punch.objects.count() == 2


def test_pictures_far_apart_do_not_add_up(w, gate):
    register(w.employee(), "anna")
    film(cameras.Recogniser(gate), b"face:anna:live", timezone.now() - datetime.timedelta(hours=1), 6, 5 * S)
    assert not Punch.objects.exists()


def test_a_photograph_with_some_good_pictures_is_not_recorded(w, gate):
    register(w.employee(), "anna")
    mind, now = cameras.Recogniser(gate), timezone.now() - datetime.timedelta(hours=1)
    for i in range(40):  # two good pictures for every bad one: no single picture decides
        mind.look(b"face:anna:photo" if i % 3 == 0 else b"face:anna:live", now + S / 4 * i, lambda box: b"\xff\xd8\xffcut")
    assert not Punch.objects.exists() and KioskReview.objects.get().reason == faces.PHOTOGRAPH


def test_several_people_at_once_and_strangers_leave_no_trace(w, gate):
    a, b = w.employee(), w.employee()
    register(a, "anna")
    register(b, "binu")
    marks = film(cameras.Recogniser(gate), b"face:anna:live|face:stranger:live|face:binu:live", timezone.now() - datetime.timedelta(hours=1), 10)
    assert set(Punch.objects.values_list("employee", flat=True)) == {a.pk, b.pk}
    assert [m[1] for m in marks[-1]] == [a.name, "Not known", b.name]
    assert not KioskReview.objects.exists() and Document.objects.count() == 2


def test_only_workers_of_the_site_who_agreed_to_cameras(w, gate):
    register(w.employee(), "anna", agreed=False)
    register(w.employee(site=w.site2), "binu")
    left = w.employee()
    register(left, "chitra")
    type(left).objects.filter(pk=left.pk).update(status="separated")
    film(cameras.Recogniser(gate), b"face:anna:live|face:binu:live|face:chitra:live", timezone.now() - datetime.timedelta(hours=1), 12)
    assert not Punch.objects.exists() and not KioskReview.objects.exists()


def test_a_photograph_goes_to_the_supervisor_and_is_answered_when_the_person_is_seen(w, gate, web):
    e = w.employee()
    register(e, "anna")
    mind, now = cameras.Recogniser(gate), timezone.now() - datetime.timedelta(hours=1)
    film(mind, b"face:anna:photo", now, 30)
    r = KioskReview.objects.get()
    assert (r.camera, r.device, r.suggestion, r.status) == (gate, None, e, "open") and "photograph" in r.reason and not Punch.objects.exists()
    sup = web(w.user(w.employee(), "site_supervisor", sites=[w.site]))
    sup.send("post", f"r/kiosk-reviews/{r.pk}/do/accept/", {})
    assert Punch.objects.get().source == "camera"
    later = now + datetime.timedelta(minutes=20)
    film(mind, b"face:anna:photo", later, 7)
    film(mind, b"face:anna:live", later + 20 * S, 3)
    assert Punch.objects.count() == 2 and not KioskReview.objects.filter(status="open").exists()


def test_seen_opens_and_closes_the_day_without_breaks():
    t = [datetime.datetime(2026, 5, 4, h, m, tzinfo=datetime.UTC) for h, m in ((3, 30), (5, 0), (6, 0), (12, 30), (13, 0))]
    span = engine.work_span
    assert span([(x, "seen") for x in t[:4]]) == (t[0], t[3], 0, "")  # walking past twice in between is not a break
    assert span([(t[0], "seen")]) == (t[0], None, 0, "missing_out")
    assert span([(t[0], "in"), (t[1], "seen"), (t[3], "out"), (t[4], "seen")]) == (t[0], t[3], 0, "")  # a real punch is not overridden
    assert span([(t[0], "in"), (t[1], "break_out"), (t[2], "break_in"), (t[3], "seen")]) == (t[0], t[3], 60, "")
    assert span([(t[0], "seen"), (t[1], "in"), (t[3], "out")]) == (t[1], t[3], 0, "")


def test_a_night_shift_across_midnight_by_camera(w, gate):
    e = w.employee()
    ShiftAssignment.objects.create(employee=e, shift=w.night, start=datetime.date(2020, 1, 1), week_offs=[])
    register(e, "anna")
    mind = cameras.Recogniser(gate)
    day = timezone.localdate() - datetime.timedelta(days=2)
    start = datetime.datetime.combine(day, datetime.time(21, 55), datetime.timezone(datetime.timedelta(hours=5, minutes=30)))
    film(mind, b"face:anna:live", start, 3)
    film(mind, b"face:anna:live", start + datetime.timedelta(hours=8, minutes=10), 3)
    d = AttendanceDay.objects.get(employee=e, date=day)
    assert d.first_in and d.last_out and d.last_out - d.first_in == datetime.timedelta(hours=8, minutes=10)
    assert e.punches.count() == 2 and Decimal(d.payable) == 1


def test_consent_mentions_cameras_only_where_there_are_some(w, gate):
    assert "cameras at the gate" in kiosk.consent_text(w.site) and "cameras at the gate" not in kiosk.consent_text(w.site2)


def test_passwords_stay_hidden_and_do_not_travel(w, web):
    c = web(w.user(w.employee(), "hr_head"))
    cam = c.send("post", "r/cameras/", {"name": "Gate", "site": w.site.pk, "address": "rtsp://admin:top%40secret@192.168.1.9:554/Streaming/Channels/101"})
    pk = cam["id"]
    row = Camera.objects.get(pk=pk)
    assert row.address == "rtsp://192.168.1.9:554/Streaming/Channels/101" and (row.username, row.password) == ("admin", "top@secret")
    assert cameras.full_address(row) == "rtsp://admin:top%40secret@192.168.1.9:554/Streaming/Channels/101"
    text = str(c.read(f"r/cameras/{pk}/")) + str(c.read("r/cameras/")) + str(list(AuditLog.objects.values_list("changes", flat=True)))
    assert "top@secret" not in text and "top%40secret" not in text and c.read(f"r/cameras/{pk}/")["has_password"]
    c.send("patch", f"r/cameras/{pk}/", {"address": "rtsp://192.168.1.9:554/two"})
    assert Camera.objects.get(pk=pk).password == "top@secret"
    c.send("patch", f"r/cameras/{pk}/", {"address": "rtsp://10.0.0.66:554/two"})
    assert Camera.objects.get(pk=pk).password == ""  # not sent to another machine
    for bad in ("http://192.168.1.9/", "file:///etc/passwd", "rtsp://", "rtsp://x:99999/a", "rtsp://cam/a b"):
        c.send("post", "r/cameras/", {"name": "Bad", "site": w.site.pk, "address": bad}, want=400)


@pytest.mark.parametrize("address", ["rtsp://127.0.0.1/x", "rtsp://169.254.169.254/x", "rtsp://[::1]/x", "rtsp://0.0.0.0/x"])
def test_the_server_itself_cannot_be_used_as_a_camera(address):
    with pytest.raises(Problem, match="cannot have this address"):
        cameras.reachable(Camera(address=address))


def test_who_may_watch(w, web, gate):
    cache.set(f"camera:{gate.pk}:picture", {"image": b"jpg", "at": "now", "names": ["Someone"]}, 60)
    path = f"cameras/{gate.pk}/live/?picture=1"
    mine = web(w.user(w.employee(), "site_supervisor", sites=[w.site]))
    assert mine.read(path)["picture"]["names"] == ["Someone"]
    mine.read(path)
    assert AuditLog.objects.filter(label__startswith="Watched the live picture").count() == 1  # once, not every second
    for person in (w.user(w.employee(), "site_supervisor", sites=[w.site2]), w.user(w.employee(), "employee"), w.user(w.employee(), "manager"), w.user(w.employee(), "payroll")):
        web(person).read(path, want=404)


def test_people_are_told_once_when_a_camera_is_lost_and_when_it_is_back(w, gate):
    sup = w.user(w.employee(), "site_supervisor", sites=[w.site])
    watcher = cameras.Watcher()

    class Dead:
        moment, error = None, "The camera does not answer."

    watcher.report(gate, Dead)
    gate.refresh_from_db()
    assert gate.status == "offline" and not Notification.objects.filter(user=sup).exists()
    Camera.objects.update(lost_at=timezone.now() - datetime.timedelta(minutes=6))
    for _ in range(3):
        gate.refresh_from_db()
        watcher.report(gate, Dead)
    assert Notification.objects.filter(user=sup).count() == 1
    import time

    class Alive:
        moment, error = time.monotonic(), ""

    gate.refresh_from_db()
    watcher.report(gate, Alive)
    gate.refresh_from_db()
    assert gate.status == "online" and Notification.objects.filter(user=sup).count() == 2
