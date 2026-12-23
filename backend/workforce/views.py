"""Punching, the attendance month, leave preview, roster grid, team calendar and the shared phone."""
import base64
import datetime
import json
import math
from collections import defaultdict
from decimal import Decimal

from django.http import Http404
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import serializers as s
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core.access import Access
from core.dates import DAY, add_months, days, period_for
from core.db import atomic, use_db
from core.errors import Problem
from core.resources import REGISTRY
from core.views_auth import docs, limit

from . import cameras, engine, kiosk, leave
from . import models as m


def me(request):
    e = request.user.employee
    if not e:
        raise Problem("Your account is not linked to an employee record. Ask HR to link it.", code=409)
    return e


def the_day(text, name="date", default=None):
    d = parse_date(text or "") if text else default
    if d is None:
        raise Problem("Choose a date.", name)
    return d


def distance(a, b, c, d):
    """Metres between two points on the earth."""
    a, b, c, d = (math.radians(float(x)) for x in (a, b, c, d))
    h = math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2
    return round(6371000 * 2 * math.asin(math.sqrt(h)))


def today_card(e):
    """Shift and punches for the working day that is open now, which for a night shift may have started yesterday."""
    now = timezone.now()
    today = timezone.localdate(timezone=timezone.get_fixed_timezone(330))
    load = engine.Loader([e.pk], today - DAY, today + DAY)
    day = today if load.boundary(e, today) <= now else today - DAY
    d, p, _ = load.day_input(e, day)
    d.punches = engine.settle_seen(d.punches)
    last = d.punches[-1] if d.punches else None
    inside = len([x for x in d.punches if x[1] in ("in", "auto")]) % 2 == 1 if all(x[1] == "auto" for x in d.punches) else bool(last and last[1] in ("in", "break_in"))
    r = engine.calculate_day(d, p)
    return {"date": day, "shift": {"name": d.shift.name, "start": d.shift.start, "end": d.shift.end, "night": d.shift.crosses_midnight} if d.shift else None, "week_off": d.week_off, "holiday": d.holiday, "leave": d.leave,
            "punches": [{"at": a, "direction": b} for a, b in d.punches], "inside": inside, "worked_minutes": r.worked, "can_punch": p.web_punch and e.status in ("active", "on_notice"), "needs_location": p.require_location, "outdoor": d.outdoor}


class PunchView(APIView):
    @docs("my_punch_state", "Today's shift and punches", tag="Attendance")
    def get(self, request):
        return Response(today_card(me(request)))

    @docs("my_punch", "Punch in or out", {"direction": s.ChoiceField(["in", "out", "break_out", "break_in", "auto"], required=False), "client_id": s.CharField(required=False), "at": s.DateTimeField(required=False), "latitude": s.FloatField(required=False), "longitude": s.FloatField(required=False)}, tag="Attendance")
    def post(self, request):
        from django.utils.dateparse import parse_datetime

        e, d, now = me(request), request.data, timezone.now()
        if e.status not in ("active", "on_notice") or e.joined_on > timezone.localdate():
            raise Problem("Attendance starts on your joining date.", code=409)
        _, policy, _ = engine.Loader([e.pk], timezone.localdate(), timezone.localdate()).day_input(e, timezone.localdate())
        if not policy.web_punch:
            raise Problem("Your site records attendance on the shared phone or a device, not here.", code=403)
        client = f"web:{request.user.pk}:{str(d['client_id'])[:50]}" if d.get("client_id") else None
        if client and m.Punch.objects.filter(client_id=client).exists():
            return Response({**today_card(e), "detail": "Already recorded."})
        at = parse_datetime(str(d["at"])) if d.get("at") else now  # a punch made without a connection carries its own time
        if at is None or timezone.is_naive(at) or at > now + datetime.timedelta(minutes=2) or at < now - datetime.timedelta(hours=48):
            raise Problem("This punch is too old to sync. Ask for an attendance correction instead.", "at")
        direction = d.get("direction") if d.get("direction") in ("in", "out", "break_out", "break_in") else "auto"
        away, outside, site = None, False, e.site
        try:
            here = (float(d["latitude"]), float(d["longitude"])) if d.get("latitude") is not None and d.get("longitude") is not None else None
        except (TypeError, ValueError):
            here = None
        if here and not (-90 <= here[0] <= 90 and -180 <= here[1] <= 180):
            here = None
        if policy.require_location and not here:
            raise Problem("Your site needs your location to record attendance. Allow location for this site in the browser, then try again.", "location")
        if here and site.latitude is not None and site.longitude is not None:
            away = distance(*here, site.latitude, site.longitude)
            outside = bool(site.geofence_m and away > site.geofence_m)
        with atomic():
            m.Punch.objects.create(employee=e, at=at, direction=direction, source="mobile" if "Mobi" in request.META.get("HTTP_USER_AGENT", "") else "web", site=site, client_id=client, distance_m=away, outside_fence=outside,
                                   latitude=Decimal(str(round(here[0], 6))) if here else None, longitude=Decimal(str(round(here[1], 6))) if here else None)
            day = timezone.localtime(at, timezone.get_fixed_timezone(330)).date()
            engine.recalculate(e, day - DAY, min(day + DAY, timezone.localdate()), request.user)
        return Response({**today_card(e), "detail": "Recorded." + (f" You are {away} m from the site, so your manager will see it." if outside else "")}, status=201)


class MonthView(APIView):
    @docs("attendance_month", "One person's attendance for a pay period", tag="Attendance")
    def get(self, request):
        access = Access.of(request.user)
        e = access.employees("attendance-days").filter(pk=request.GET["employee"]).first() if request.GET.get("employee", "").isdigit() else me(request)
        if not e:
            raise Http404
        day = the_day(request.GET.get("date"), default=timezone.localdate())
        a, b = period_for(e.pay_cycle, day) if e.pay_cycle else (day.replace(day=1), add_months(day.replace(day=1), 1) - DAY)
        rows = {r.date: r for r in m.AttendanceDay.objects.filter(employee=e, date__range=(a, b)).select_related("shift")}
        load = engine.Loader([e.pk], a, b)
        out = []
        for d in days(a, b):
            r = rows.get(d)
            if r:
                out.append({"date": d, "status": r.status, "label": r.get_status_display(), "first_in": r.first_in, "last_out": r.last_out, "worked": r.worked_minutes, "late": r.late_minutes, "overtime": r.overtime_minutes, "exception": r.exception, "exception_label": r.get_exception_display() if r.exception else "", "frozen": r.frozen, "shift": str(r.shift or ""), "payable": r.payable})
            else:
                x, _, _ = load.day_input(e, d)
                out.append({"date": d, "status": "week_off" if x.week_off else "holiday" if x.holiday else "leave" if x.leave else "", "label": "", "shift": str(x.shift or ""), "future": True})
        done = rows.values()
        return Response({"employee": {"id": e.pk, "name": e.name, "code": e.code}, "start": a, "end": b, "days": out, "totals": {"payable": sum((r.payable for r in done), Decimal(0)), "lop": sum((r.lop for r in done), Decimal(0)), "late": sum(1 for r in done if r.late_minutes), "overtime_hours": round(sum(r.overtime_minutes for r in done) / 60, 1), "exceptions": sum(1 for r in done if r.exception)}})


class LeaveSummary(APIView):
    @docs("leave_summary", "Balances, requests and coming holidays", tag="Leave")
    def get(self, request):
        access = Access.of(request.user)
        e = access.employees("leave-ledger").filter(pk=request.GET["employee"]).first() if request.GET.get("employee", "").isdigit() else me(request)
        if not e:
            raise Http404
        return Response({"employee": {"id": e.pk, "name": e.name}, "balances": leave.balances(e), "holidays": holidays_for(e, 12)})


def holidays_for(e, n):
    from org.models import Holiday

    return [{"date": h.date, "name": h.name, "optional": h.optional} for h in Holiday.objects.filter(calendar=engine.calendar_for(e, engine.calendars()), date__gte=timezone.localdate()).order_by("date")[:n]]


class LeavePreview(APIView):
    @docs("leave_preview", "How many days a request would use, and why", {"leave_type": s.IntegerField(), "start": s.DateField(), "end": s.DateField(), "half": s.CharField(required=False), "employee": s.IntegerField(required=False)}, tag="Leave")
    def post(self, request):
        d = request.data
        e = me(request) if not d.get("employee") else Access.of(request.user).employees("leave-requests", "create").filter(pk=d["employee"]).first()
        t = m.LeaveType.objects.filter(pk=d.get("leave_type") or 0, active=True).first()
        if not e or not t:
            raise Problem("Choose a kind of leave.", "leave_type")
        req = m.LeaveRequest(employee=e, leave_type=t, start=the_day(d.get("start"), "start"), end=the_day(d.get("end"), "end"), half=d.get("half") or "", document_id=d.get("document") or None)
        problem = None
        try:
            leave.check(req)
        except Problem as x:
            problem = {"field": x.field, "message": x.message}
        balance = leave.balance(e, t)
        away = m.LeaveRequest.objects.filter(employee__manager=e.manager_id, status__in=["approved", "pending"], start__lte=req.end, end__gte=req.start).exclude(employee=e).values("employee").distinct().count() if e.manager_id else 0
        return Response({"days": req.days, "dates": req.counted_dates, "balance": balance, "after": balance - req.days, "problem": problem, "team_away": away})


class RosterGrid(APIView):
    @docs("roster_grid", "Shifts for a site over up to 31 days", tag="Shifts")
    def get(self, request):
        access = Access.of(request.user)
        if not access.can("roster"):
            raise Problem("You do not have permission to see the roster.", code=403)
        a = the_day(request.GET.get("start"), default=timezone.localdate() - DAY * timezone.localdate().weekday())
        b = min(the_day(request.GET.get("end"), "end", a + DAY * 6), a + DAY * 30)
        people = access.employees("roster").filter(status__in=["active", "on_notice"], joined_on__lte=b)
        for k in ("site", "department"):
            if request.GET.get(k, "").isdigit():
                people = people.filter(**{k: request.GET[k]})
        if request.GET.get("q"):
            people = people.filter(search__icontains=request.GET["q"][:60])
        n, page = people.count(), max(int(request.GET.get("page") or 1) if str(request.GET.get("page") or 1).isdigit() else 1, 1)
        people = list(people.order_by("code")[(page - 1) * 50:page * 50])
        load = engine.Loader([e.pk for e in people], a, b)
        editable = set(access.employees("roster", "update").filter(pk__in=[e.pk for e in people]).values_list("pk", flat=True))
        rows = []
        for e in people:
            cells = []
            for d in days(a, b):
                job = load.job(e, d)
                sh, off = load.shift(e, d, job)
                lv, _ = load.leaves[e.pk].get(d.isoformat(), (0, True))
                cells.append({"date": d, "shift": sh.pk if sh else None, "code": "OFF" if off else (sh.code if sh else ""), "set": (e.pk, d) in load.roster, "leave": bool(lv), "holiday": load.holiday(job, d)})
            rows.append({"id": e.pk, "code": e.code, "name": e.name, "department": str(e.department or ""), "editable": e.pk in editable, "cells": cells})
        return Response({"start": a, "end": b, "count": n, "page": page, "rows": rows, "shifts": [{"id": x.pk, "code": x.code, "name": x.name, "start": x.start, "end": x.end} for x in m.Shift.objects.filter(active=True)]})

    @docs("roster_set", "Change one person's shift on one day", {"employee": s.IntegerField(), "date": s.DateField(), "shift": s.IntegerField(allow_null=True), "week_off": s.BooleanField(required=False)}, tag="Shifts")
    def post(self, request):
        from core import services

        d, r = request.data, REGISTRY["roster"]
        old = m.RosterEntry.objects.filter(employee=d.get("employee") or 0, date=the_day(d.get("date"))).first()
        values = {"shift": d.get("shift"), "week_off": bool(d.get("week_off"))}
        if old:
            services.save(r, request.user, values, services.get(r, old.pk, request.user, "update"))
        else:
            services.save(r, request.user, {**values, "employee": d.get("employee"), "date": d["date"], "published": True})
        return Response({"detail": "Saved."})


class TeamCalendar(APIView):
    @docs("team_calendar", "Who is away, by day", tag="Leave")
    def get(self, request):
        access = Access.of(request.user)
        first = the_day(request.GET.get("date"), default=timezone.localdate()).replace(day=1)
        last = add_months(first, 1) - DAY
        if not access.can("leave-requests"):
            raise Problem("You do not have permission to see this.", code=403)
        people = access.employees("leave-requests").exclude(status="separated")
        out = defaultdict(list)
        for q in m.LeaveRequest.objects.filter(employee__in=people, status__in=["approved", "pending"], start__lte=last, end__gte=first).select_related("employee", "leave_type")[:2000]:
            for d in q.counted_dates:
                if first.isoformat() <= d <= last.isoformat():
                    out[d].append({"name": q.employee.name, "type": q.leave_type.name, "colour": q.leave_type.colour, "status": q.status, "id": q.pk})
        return Response({"month": first, "days": out})


# ---------------------------------------------------------------- shared phone


class Kiosk(APIView):
    """The phone is known by its own token, not by anybody's session."""

    authentication_classes: list = []
    permission_classes = [AllowAny]

    def dispatch(self, request, *a, **k):
        # A phone set up in practice mode keeps to the practice data. Its token says so.
        with use_db("practice" if request.headers.get("X-Kiosk-Token", "").startswith("p.") else "default"):
            return super().dispatch(request, *a, **k)

    def device(self, request):
        limit(f"kiosk:{request.META.get('REMOTE_ADDR')}", 600, 60)
        return kiosk.device(request.headers.get("X-Kiosk-Token", ""))


class CameraLive(APIView):
    @docs("camera_live", "The live picture of a camera and the last people it recorded", tag="Cameras")
    def get(self, request, pk):
        access, r = Access.of(request.user), REGISTRY["cameras"]
        cam = access.filter(r).filter(pk=pk).select_related("site").first() if access.can(r, "view") else None
        if not cam:
            raise Http404
        out = {"status": cam.status, "error": cam.last_error, "last_seen": cam.last_seen, **cameras.overview(cam)}
        if request.GET.get("picture") == "1" and access.can(r, "process"):
            if cameras.ask_for_picture(cam):
                cameras.note_viewing(cam)
            p = cameras.picture(cam)
            out["picture"] = {"image": "data:image/jpeg;base64," + base64.b64encode(p["image"]).decode(), "at": p["at"], "names": p["names"]} if p else None
        return Response(out)


class KioskActivate(APIView):
    @docs("kiosk_activate", "Sign this phone in to one site", {"site": s.IntegerField(), "name": s.CharField(required=False)}, tag="Shared phone")
    def post(self, request):
        d, token = kiosk.activate(request.user, request.data.get("site") or 0, str(request.data.get("name") or "")[:100])
        return Response({"token": token, "device": d.pk, "site": str(d.site)}, status=201)


class KioskState(Kiosk):
    @docs("kiosk_state", "The site, today's numbers and the consent text", tag="Shared phone")
    def get(self, request):
        d = self.device(request)
        return Response({"site": str(d.site), "name": d.name, "supervisor": d.activated_by.full_name, "consent": kiosk.consent_text(d.site), "turn": kiosk.asks_turn(), **kiosk.summary(d.site)})


class KioskEnrol(Kiosk):
    @docs("kiosk_enrol", "Register a worker's face after they agree", {"code": s.CharField(), "images": s.ListField(child=s.CharField()), "consent": s.BooleanField(), "turn": s.CharField(required=False), "frames": s.ListField(child=s.CharField(), required=False)}, tag="Shared phone")
    def post(self, request):
        d = self.device(request)
        images = request.data.get("images")
        if not isinstance(images, list):
            raise Problem("Take at least two pictures.", "images")
        e = kiosk.enrol(d, str(request.data.get("code") or ""), images, request.data.get("consent") is True, d.activated_by, {"turn": request.data.get("turn"), "frames": request.data.get("frames")})
        return Response({"detail": f"{e.name} is registered.", "name": e.name}, status=201)


class KioskPunch(Kiosk):
    @docs("kiosk_punch", "One or more punches, sent now or synced later", {"punches": s.ListField(child=s.DictField())}, tag="Shared phone")
    def post(self, request):
        d = self.device(request)
        items = request.data.get("punches")
        if not isinstance(items, list) or not items or len(items) > 25:
            raise Problem("Send from 1 to 25 punches at a time.", "punches")
        out = []
        for x in items:
            try:
                if not isinstance(x, dict):
                    raise Problem("This punch is not valid.")
                out.append(kiosk.punch(d, x))
            except Problem as e:
                out.append({"id": x.get("id") if isinstance(x, dict) else None, "result": "refused", "reason": e.message})
        return Response({"results": out})


class KioskSignOut(Kiosk):
    @docs("kiosk_sign_out", "Sign this phone out of the site", {}, tag="Shared phone")
    def post(self, request):
        d = self.device(request)
        m.KioskDevice.objects.filter(pk=d.pk).update(active=False)
        return Response({"detail": "This phone is signed out."})


class Webhook(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]

    @docs("webhook_in", "Signed data from another system", {}, tag="Integrations")
    def post(self, request, pk):
        from core.connectors import receive

        limit(f"hook:{pk}", 600, 60)
        body = request.body
        if len(body) > 5_000_000:
            raise Problem("The message is too large. Send fewer rows at a time.", code=413)
        with use_db("default"):
            return Response(json.loads(json.dumps(receive(pk, request.headers, body), default=str)))
