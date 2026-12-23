"""Attendance from network cameras (RTSP).

`manage.py watch_cameras` opens the stream of every active camera, looks for faces about twice a second and compares them
with the workers of that site who agreed to it. Someone is recorded only after being recognised in several pictures.
Pictures of people who are not recognised are never stored.
"""
import datetime
import ipaddress
import json
import logging
import os
import socket
import threading
import time
from collections import defaultdict
from urllib.parse import quote, urlsplit

from django.core.cache import cache
from django.utils import timezone

from core.audit import record
from core.db import atomic
from core.errors import Problem

from . import faces, kiosk
from .models import Camera, FaceTemplate, KioskReview, Punch

log = logging.getLogger(__name__)
WIDTH = 1280  # wider pictures are made smaller before faces are looked for
SMALLEST = 80  # pixels; smaller faces are not reliable enough to record somebody's attendance
SIGHTINGS, WITHIN = 3, 6.0  # recognised this many times within this many seconds
LOST_AFTER, TELL_AFTER = 20, datetime.timedelta(minutes=5)
WATCH_FOR = 15  # seconds that a live picture stays available after somebody last asked for it


# ---------------------------------------------------------------- the address


def tidy(cam):
    """Moves a user name and password typed inside the address to their own, protected places."""
    try:
        p = urlsplit((cam.address or "").strip())
        port = p.port
    except ValueError:
        raise Problem("The address is not valid. Check the port number.", "address")
    if p.scheme not in ("rtsp", "rtsps") or not p.hostname:
        raise Problem("Enter the camera's address. It starts with rtsp:// or rtsps://.", "address")
    if any(ord(c) < 33 for c in cam.address.strip()):
        raise Problem("The address must not contain spaces.", "address")
    if p.username:
        from urllib.parse import unquote

        cam.username, cam.password = unquote(p.username), unquote(p.password or "")
    host = f"[{p.hostname}]" if ":" in p.hostname else p.hostname
    cam.address = f"{p.scheme}://{host}{f':{port}' if port else ''}{p.path}{f'?{p.query}' if p.query else ''}"


def full_address(cam):
    p = urlsplit(cam.address)
    who = f"{quote(cam.username, safe='')}:{quote(cam.password or '', safe='')}@" if cam.username else ""
    return f"{p.scheme}://{who}{cam.address.split('://', 1)[1]}"


def reachable(cam):
    """Cameras live on the internal network, so private addresses are fine. The server itself and link-local services are not."""
    from django.conf import settings

    p = urlsplit(cam.address)
    try:
        found = {a[4][0] for a in socket.getaddrinfo(p.hostname, p.port or (322 if p.scheme == "rtsps" else 554), type=socket.SOCK_STREAM)}
    except OSError:
        raise Problem(f"{p.hostname} could not be found on the network. Check the address.", "address")
    for ip in found:
        a = ipaddress.ip_address(ip.split("%")[0])
        a = getattr(a, "ipv4_mapped", None) or a
        if (a.is_loopback and not settings.CAMERAS_ALLOW_LOCAL) or a.is_link_local or a.is_multicast or a.is_unspecified:
            raise Problem("A camera cannot have this address.", "address")


def connect(cam, wait=8):
    """An open stream, or a Problem that says what to check. The password never appears in a message or a log."""
    reachable(cam)
    os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|protocol_whitelist;rtsp,rtsps,rtp,rtcp,tcp,tls,udp,crypto,srtp")
    os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "-8")
    import cv2

    p = urlsplit(cam.address)
    try:
        socket.create_connection((p.hostname, p.port or (322 if p.scheme == "rtsps" else 554)), 4).close()
    except OSError:
        raise Problem("The camera does not answer. Check that it is switched on and that the server can reach it on the network.", "address")
    cap = cv2.VideoCapture(full_address(cam), cv2.CAP_FFMPEG, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, wait * 1000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, wait * 1000])
    if not cap.isOpened():
        cap.release()
        raise Problem("The camera answered but sent no video. Check the user name, the password and the last part of the address.", "address")
    return cap


def smaller(frame):
    import cv2

    h, w = frame.shape[:2]
    return cv2.resize(frame, (WIDTH, round(h * WIDTH / w)), interpolation=cv2.INTER_AREA) if w > WIDTH else frame


def test(cam):
    """Opens the stream once and reports what it saw."""
    import cv2

    cap = connect(cam)
    try:
        frame = None
        for _ in range(15):
            ok, f = cap.read()
            frame = f if ok else frame
    finally:
        cap.release()
    if frame is None:
        raise Problem("The connection works, but no picture came. Check the stream settings of the camera.", "address")
    h, w = frame.shape[:2]
    found = faces.Dlib().everyone(cv2.cvtColor(smaller(frame), cv2.COLOR_BGR2RGB), 40)
    size = max((b[2] - b[0] for b, _, _ in found), default=0)
    say = "Nobody was in the picture." if not found else f"{len(found)} {'face was' if len(found) == 1 else 'faces were'} seen, the largest {size} pixels wide." + ("" if size >= SMALLEST else f" Faces must be at least {SMALLEST} pixels wide, so move the camera closer or zoom in.")
    return f"The camera works. The picture is {w} by {h}. {say}"


# ---------------------------------------------------------------- recognising


class Recogniser:
    """Turns pictures from one camera into punches. It has no knowledge of streams, so it can be tested without one."""

    def __init__(self, cam):
        self.cam, self.known, self.loaded = cam, [], 0.0
        self.sightings = defaultdict(list)  # (employee, reason) -> [(moment, score)]
        self.lives = defaultdict(list)  # employee -> [(moment, liveness)]
        self.done = {}  # (employee, kind) -> time of the last record

    def load(self):
        here = kiosk.workers(self.cam.site)
        name = faces.adapter().name
        self.known = [(json.loads(t.data), t.employee) for t in FaceTemplate.objects.filter(employee__in=here, cameras=True, adapter=name).select_related("employee")]
        self.loaded = time.monotonic()

    def look(self, image, at, crop=None):
        """Returns [(box, label, tone)] for the live picture. `crop` cuts one face out of the picture as JPEG."""
        if not self.loaded or time.monotonic() - self.loaded > 30:
            self.load()
        out = []
        for box, vector, alive in faces.adapter().everyone(image, SMALLEST):
            who, score, reason = faces.best_match(vector, None, self.known)
            if who and self.steady(who, at, alive) < faces.LIVE:
                reason = faces.PHOTOGRAPH
            if who is None:
                out.append((box, "Not known", ""))  # nothing about this person is kept
                continue
            if self.seen_enough(who, reason, at, score):
                cut = crop(box) if crop else None
                if reason:
                    self.ask(who, at, score, reason, cut)
                else:
                    self.punch(who, at, score, cut)
            out.append((box, f"{who.name}?" if reason else who.name, "unsure" if reason else "ok"))
        return out

    def steady(self, who, at, alive):
        """The average over the last seconds. A real person has a bad picture now and then, and a photograph has a good one."""
        self.lives[who.pk] = [(t, v) for t, v in self.lives[who.pk] if (at - t).total_seconds() <= WITHIN * 2] + ([(at, alive)] if alive is not None else [])
        recent = [v for _, v in self.lives[who.pk]]
        return sum(recent) / len(recent) if recent else 1.0

    def seen_enough(self, who, reason, at, score):
        # Being unsure needs twice as many pictures: people are often unclear for a moment while they walk up.
        key, need, within = (who.pk, bool(reason)), SIGHTINGS * (2 if reason else 1), WITHIN * (2 if reason else 1)
        recent = [x for x in self.sightings[key] if (at - x).total_seconds() <= within] + [at]
        self.sightings[key] = recent
        if len(recent) < need:
            return False
        self.sightings.pop(key)
        last = self.done.get((who.pk, "ok"))  # recorded a moment ago, so a later unclear picture is not a question
        gap = datetime.timedelta(minutes=self.cam.gap_minutes)
        return not (last and at - last < gap) and not (reason and self.done.get((who.pk, "ask")) and at - self.done[(who.pk, "ask")] < gap)

    def punch(self, who, at, score, cut):
        gap = datetime.timedelta(minutes=self.cam.gap_minutes)
        self.done[(who.pk, "ok")] = at
        # Asked of the database too, so that a restart does not record the same person twice.
        if Punch.objects.filter(employee=who, site=self.cam.site, source="camera", direction=self.cam.direction, at__gt=at - gap, at__lte=at + gap).exists():
            return
        with atomic():
            kiosk.accept(who, at, self.cam.direction, f"camera:{self.cam.pk}:{who.pk}:{at:%Y%m%d%H%M%S}", self.cam.site, None, round(score, 4), cut, source="camera")
            # A question asked while they were still walking up is answered now.
            KioskReview.objects.filter(camera=self.cam, suggestion=who, status="open", at__gt=at - gap).update(status="accepted", employee=who)
        remember(self.cam, who, at)

    def ask(self, who, at, score, reason, cut):
        self.done[(who.pk, "ask")] = at
        gap = datetime.timedelta(minutes=self.cam.gap_minutes)
        if KioskReview.objects.filter(site=self.cam.site, suggestion=who, at__gt=at - gap).exists():
            return
        with atomic():
            r = KioskReview.objects.create(camera=self.cam, site=self.cam.site, at=at, client_id=f"camera:{self.cam.pk}:{who.pk}:{at:%Y%m%d%H%M%S}", direction=self.cam.direction, suggestion=who, score=round(score, 4), reason=reason)
            if cut:
                r.photo = kiosk.save_photo(cut, "review.jpg", None, "kiosk-reviews", r.pk)
                r.save()


def remember(cam, who, at):
    key = f"camera:{cam.pk}:recent"
    cache.set(key, [{"name": who.name, "code": who.code, "employee": who.pk, "at": at.isoformat()}, *cache.get(key, [])][:8], 86400)


# ---------------------------------------------------------------- the live picture


def ask_for_picture(cam):
    """True when nobody has been watching this camera for a while."""
    first = cache.get(f"camera:{cam.pk}:watched") is None
    cache.set(f"camera:{cam.pk}:watched", 1, WATCH_FOR)
    return first


def picture(cam):
    return cache.get(f"camera:{cam.pk}:picture")


def share_picture(cam, bgr, marks):
    """Kept in memory for a few seconds, and only while somebody with permission is watching."""
    import cv2

    if not cache.get(f"camera:{cam.pk}:watched"):
        return
    small = bgr.copy()
    for (x1, y1, x2, y2), _, tone in marks:
        cv2.rectangle(small, (x1, y1), (x2, y2), {"ok": (110, 190, 60), "unsure": (40, 160, 240)}.get(tone, (190, 190, 190)), 3)
    h, w = small.shape[:2]
    ok, data = cv2.imencode(".jpg", cv2.resize(small, (720, round(h * 720 / w))), [cv2.IMWRITE_JPEG_QUALITY, 75])
    if ok:
        cache.set(f"camera:{cam.pk}:picture", {"image": data.tobytes(), "at": timezone.now().isoformat(), "names": [n for _, n, _ in marks]}, 8)


# ---------------------------------------------------------------- running


class Stream(threading.Thread):
    """Reads one camera and keeps only the newest picture, so that recognition never falls behind the real time."""

    def __init__(self, cam):
        super().__init__(daemon=True, name=f"camera-{cam.pk}")
        self.cam, self.lock, self.newest, self.error, self.moment = cam, threading.Lock(), None, "", None
        self.stopping, self.identity = threading.Event(), identity(cam)

    def run(self):
        wait = 2
        while not self.stopping.is_set():
            cap = None
            try:
                cap = connect(self.cam)
                while not self.stopping.is_set():
                    ok, frame = cap.read()
                    if not ok:
                        raise Problem("The video stopped.")
                    with self.lock:
                        self.newest, self.moment, self.error = (frame, timezone.now()), time.monotonic(), ""
                    wait = 2
            except Problem as e:
                self.error = e.message
            except Exception as e:
                self.error = f"The stream could not be read ({type(e).__name__})."
            finally:
                if cap is not None:
                    cap.release()
            self.stopping.wait(wait)
            wait = min(wait * 2, 60)

    def take(self):
        with self.lock:
            got, self.newest = self.newest, None
        return got


def identity(cam):
    return cam.address, cam.username, cam.password


class Watcher:
    """All cameras of this installation, or one part of them when several programs share the work."""

    def __init__(self, part=1, parts=1):
        self.part, self.parts = part, parts
        self.streams, self.minds, self.quiet = {}, {}, {}

    def refresh(self):
        live = {c.pk: c for c in Camera.objects.filter(active=True).select_related("site") if c.pk % self.parts == self.part - 1}
        for pk in list(self.streams):
            if pk not in live or self.streams[pk].identity != identity(live[pk]):
                self.streams.pop(pk).stopping.set()
                self.minds.pop(pk, None)
                self.quiet.pop(pk, None)
        for pk, cam in live.items():
            if pk not in self.streams:
                self.streams[pk], self.minds[pk] = Stream(cam), Recogniser(cam)
                self.streams[pk].start()
            else:
                self.streams[pk].cam = self.minds[pk].cam = cam
        for pk, cam in live.items():
            self.report(cam, self.streams[pk])

    def report(self, cam, s):
        now = timezone.now()
        if s.moment and time.monotonic() - s.moment < LOST_AFTER:
            Camera.objects.filter(pk=cam.pk).update(status="online", last_seen=now, last_error="", lost_at=None, told_at=None)
            if cam.told_at:
                tell(cam, f"{cam.name} is back", f"The camera at {cam.site} is working again.")
        elif s.error or s.moment:
            lost = cam.lost_at or now
            Camera.objects.filter(pk=cam.pk).update(status="offline", last_error=(s.error or "The video stopped.")[:200], lost_at=lost)
            if not cam.told_at and now - lost >= TELL_AFTER:
                Camera.objects.filter(pk=cam.pk).update(told_at=now)
                tell(cam, f"{cam.name} has no picture", f"No attendance is recorded by the camera at {cam.site} since {timezone.localtime(lost):%H:%M}. {s.error} Use the shared phone until it works again.")

    def step(self):
        """Looks once at every camera that has a new picture. Returns how many were looked at."""
        import cv2

        n = 0
        for pk, s in list(self.streams.items()):
            got = s.take()
            if not got:
                continue
            bgr, at = smaller(got[0]), got[1]
            if self.still(pk, bgr):
                share_picture(s.cam, bgr, [])
                continue
            n += 1
            marks = self.minds[pk].look(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), at, lambda box, bgr=bgr: cut_face(bgr, box))
            self.quiet[pk] = (self.quiet[pk][0], not marks)
            share_picture(s.cam, bgr, marks)
        return n

    def still(self, pk, bgr):
        """An empty gate at night costs nothing: nothing moved, and there was no face in the last picture."""
        import cv2
        import numpy as np

        tiny = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(bgr, (96, 54), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY), (3, 3), 0).astype(np.int16)
        before, empty = self.quiet.get(pk, (None, False))
        if before is not None and empty and int((abs(tiny - before) > 12).sum()) < 8:
            return True
        self.quiet[pk] = (tiny, empty)
        return False

    def stop(self):
        for s in self.streams.values():
            s.stopping.set()
        for s in self.streams.values():
            s.join(10)


def cut_face(bgr, box):
    """Only this person, not the others in the picture."""
    import cv2

    h, w = bgr.shape[:2]
    x1, y1, x2, y2 = box
    m = round((x2 - x1) * 0.35)
    ok, data = cv2.imencode(".jpg", bgr[max(0, y1 - m):min(h, y2 + m), max(0, x1 - m):min(w, x2 + m)], [cv2.IMWRITE_JPEG_QUALITY, 88])
    return data.tobytes() if ok else None


def tell(cam, title, body):
    from core.access import users_with_role
    from core.notify import notify

    people = {u.pk: u for role in ("site_supervisor", "hr_exec") for u in users_with_role(role, cam.site.company_id, cam.site_id)}
    notify(people.values(), title, body, "/cameras", "alert")


def overview(cam):
    """What the cameras screen shows about one camera."""
    here = kiosk.workers(cam.site)
    return {"recent": cache.get(f"camera:{cam.pk}:recent", []), "workers": here.count(), "agreed": FaceTemplate.objects.filter(employee__in=here, cameras=True).count(),
            "running": cache.get("cameras:alive") is not None}


def note_viewing(cam):
    record(cam, "view", label=f"Watched the live picture of {cam}")
