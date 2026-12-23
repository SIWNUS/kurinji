"""The shared phone at a site. The supervisor signs the phone in; workers only show their face or enter a code."""
import datetime
import hashlib
import secrets

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core import services
from core.access import Access
from core.dates import DAY
from core.db import atomic, in_practice
from core.errors import Problem
from core.models import Setting
from people.models import Employee

from . import engine, faces
from .models import Camera, FaceTemplate, KioskDevice, KioskReview, Punch

CONSENT = ("I agree that my employer may store a mathematical template of my face and use it only to record my attendance at work. I can say no and use my worker code with a photo instead. "
           "I can ask for my face data to be deleted at any time, and it is deleted when I leave.")
CAMERAS = "I also agree that the cameras at the gate of my workplace compare the faces they see with my template, to record when I come and go. "
MAX_AGE = datetime.timedelta(days=14)


def consent_text(site=None):
    s = Setting.objects.filter(key="face-consent").first()
    text = s.value.get("text", CONSENT) if s else CONSENT
    return f"{text} {CAMERAS}".strip() if has_cameras(site) else text


def asks_turn():
    """Whether the phone asks for a head turn. HR can switch it off for a gate where queues matter more."""
    s = Setting.objects.filter(key="face-turn").first()
    return s.value.get("on") is not False if s else True


def pictures(item):
    """The pictures taken while the head turns. They are compared and never stored."""
    frames = item.get("frames")
    return [faces.decode(x) for x in frames[:8] if isinstance(x, str)] if isinstance(frames, list) else []


def has_cameras(site):
    return bool(site) and Camera.objects.filter(site=site, active=True).exists()


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def activate(user, site, name):
    if not Access.of(user).filter(services.resource("kiosk-devices"), "update", KioskDevice.objects.all()).exists() and not Access.of(user).can("kiosk-devices", "update"):
        raise Problem("Only a site supervisor or HR can set up a shared phone.", code=403)
    allowed = Access.of(user).filter(services.resource("sites")).filter(pk=site).first()
    if not allowed:
        raise Problem("Choose one of your sites.", "site")
    token = ("p." if in_practice() else "") + secrets.token_urlsafe(32)
    d = KioskDevice.objects.create(name=name or "Shared phone", site=allowed, token_hash=digest(token), activated_by=user, created_by=user)
    return d, token


def device(token):
    d = KioskDevice.objects.filter(token_hash=digest(token or ""), active=True).select_related("site", "activated_by").first()
    if not d or not d.activated_by or not d.activated_by.is_active:
        raise Problem("This phone is not signed in. Ask the supervisor to set it up again.", code=401)
    if not d.last_seen or d.last_seen < timezone.now() - datetime.timedelta(minutes=1):
        KioskDevice.objects.filter(pk=d.pk).update(last_seen=timezone.now())
    return d


def workers(site):
    today = timezone.localdate()
    return Employee.objects.filter(Q(site=site) | Q(pk__in=deployed(site)), status__in=["active", "on_notice"], joined_on__lte=today)


def deployed(site):
    from contractors.models import Deployment

    return Deployment.objects.filter(site=site, end__isnull=True, demobilised_on__isnull=True).values("worker")


def save_photo(data, name, user, owner, pk, employee=None):
    doc = services.store_file(SimpleUploadedFile(name, data), user, allowed=["jpg", "jpeg", "png", "webp"])
    type(doc).objects.filter(pk=doc.pk).update(owner_resource=owner, owner_id=pk, employee=employee)
    return doc


def shape(data):
    """The real type of a picture, whatever the phone calls it."""
    return "jpg" if data[:3] == b"\xff\xd8\xff" else "png" if data[:4] == b"\x89PNG" else "webp"


def enrol(d, code, images, agreed, witness, turn=None):
    """Registers a face only after the worker has agreed. The supervisor on this phone is the witness."""
    if not agreed:
        raise Problem("The worker must agree before a face is registered. They can use a code and photo instead.", "consent")
    e = workers(d.site).filter(code__iexact=code.strip()).first()
    if not e:
        raise Problem("No worker at this site has this code.", "code")
    if len(images) < 2:
        raise Problem("Take at least two pictures.", "images")
    a = faces.adapter()
    try:
        shots = [faces.picture(faces.decode(x)) for x in images[:5]]
        vectors = [a.embed(x) for x in shots]
        lives = [a.live(x) for x in shots]
    except faces.FaceProblem as x:
        raise Problem(str(x), "images")
    if any(v is not None and v < faces.LIVE for v in lives):
        raise Problem("This looks like a photograph. The worker must be present.", "images")
    if asks_turn():
        why = faces.turn_problem(faces.decode(images[0]), pictures(turn or {}), (turn or {}).get("turn"))
        if why:
            raise Problem("This looks like a photograph. The worker must be present." if why == faces.PHOTOGRAPH else f"{why}. Turn the head a little when the phone asks.", "frames")
    if any(a.compare(vectors[0], v) < faces.UNSURE for v in vectors[1:]):
        raise Problem("The pictures do not show the same person. Take them again.", "images")
    import json

    for t in FaceTemplate.objects.filter(adapter=a.name).exclude(employee=e).filter(employee__site=d.site):
        if a.compare(vectors[0], json.loads(t.data)) >= faces.MATCH:
            raise Problem(f"This face is already registered for {t.employee.code}.", "code", 409)
    mean = [sum(x) / len(vectors) for x in zip(*vectors)]
    FaceTemplate.objects.update_or_create(employee=e, defaults=dict(adapter=a.name, data=faces.pack(mean), consent_at=timezone.now(), consent_text=consent_text(d.site), cameras=has_cameras(d.site), consent_witness=witness, created_by=witness))
    return e


def accept(e, at, direction, client_id, site, user, score=None, photo=None, verified=None, source="kiosk"):
    p, made = Punch.objects.get_or_create(client_id=client_id, defaults=dict(employee=e, at=at, direction=direction, source=source, site=site, match_score=score, verified_by=verified, latitude=site.latitude, longitude=site.longitude))
    if made:
        if photo:
            Punch.objects.filter(pk=p.pk).update(photo=save_photo(photo, f"{e.code}.{shape(photo)}", user, "punches", p.pk, e))
        day = timezone.localtime(at, timezone.get_fixed_timezone(330)).date()
        engine.recalculate(e, day - DAY, min(day + DAY, timezone.localdate()), user)
    return p, made


def punch(d, item):
    """One punch from the phone, live or synced later. The same client_id never counts twice."""
    cid = f"kiosk:{d.pk}:{item.get('id', '')}"[:80]
    if not item.get("id"):
        raise Problem("The punch has no number.", "id")
    old = Punch.objects.filter(client_id=cid).select_related("employee").first()
    if old:
        return {"id": item["id"], "result": "recorded", "repeated": True, "name": old.employee.name, "at": old.at}
    rev = KioskReview.objects.filter(client_id=cid).first()
    if rev:
        return {"id": item["id"], "result": "review", "repeated": True, "reason": rev.reason}
    at = parse_datetime(str(item.get("at", ""))) or timezone.now()
    if timezone.is_naive(at) or at > timezone.now() + datetime.timedelta(minutes=5) or at < timezone.now() - MAX_AGE:
        raise Problem("The time on this punch is not possible. Check the clock on the phone.", "at")
    code, direction = (item.get("code") or "").strip(), item.get("direction") if item.get("direction") in ("in", "out") else "auto"
    data = faces.decode(item["image"]) if item.get("image") else None
    if not data:
        raise Problem("Take a photo.", "image")
    user = d.activated_by
    here = workers(d.site)
    claimed = here.filter(code__iexact=code).first() if code else None
    templates = list(FaceTemplate.objects.filter(employee__in=here).select_related("employee"))
    if claimed:
        mine = [t for t in templates if t.employee_id == claimed.pk]
        if mine:
            t, score, reason = faces.identify(data, mine, claimed)
        else:
            t, score, reason = None, None, "This worker uses a code and photo"
        guess = claimed
    else:
        t, score, reason = faces.identify(data, templates)
        guess = t.employee if t else None
        if code:
            reason = f"No worker here has the code {code}"
    if t and not reason and asks_turn():
        reason = faces.turn_problem(data, pictures(item), item.get("turn"))
        if reason and item.get("can_retry") is True:
            return {"id": item["id"], "result": "again", "reason": reason}
    with atomic():
        if t and not reason:
            p, _ = accept(t.employee, at, direction, cid, d.site, user, round(score, 4), data)
            return {"id": item["id"], "result": "recorded", "name": t.employee.name, "code": t.employee.code, "at": p.at}
        r = KioskReview.objects.create(device=d, site=d.site, at=at, client_id=cid, direction=direction, claimed_code=code, suggestion=guess, score=round(score, 4) if score is not None else None, reason=reason[:120], created_by=user)
        r.photo = save_photo(data, f"review.{shape(data)}", user, "kiosk-reviews", r.pk, None)
        r.save()
    return {"id": item["id"], "result": "review", "reason": reason, "name": guess.name if guess and claimed else ""}


def accept_review(r, employee, user):
    if user.employee_id == employee.pk:
        raise Problem("Someone else must confirm your own attendance.", code=403)
    if not workers(r.site).filter(pk=employee.pk).exists():
        raise Problem("This person does not work at this site.", "employee")
    with atomic():
        photo = r.photo.file.open("rb").read() if r.photo else None
        accept(employee, r.at, r.direction, r.client_id, r.site, user, r.score, photo, verified=user, source="camera" if r.camera_id else "kiosk")
        r.status, r.employee, r.decided_by = "accepted", employee, user
        r.save()


def summary(site):
    today = timezone.localdate()
    ids = list(workers(site).values_list("pk", flat=True))
    seen = Punch.objects.filter(employee__in=ids, at__date=today, ignored=False).values("employee").distinct().count()
    return {"workers": len(ids), "seen_today": seen, "to_review": KioskReview.objects.filter(site=site, status="open").count(), "registered": FaceTemplate.objects.filter(employee__in=ids).count()}


