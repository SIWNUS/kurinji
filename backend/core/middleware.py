import datetime

from django.conf import settings
from django.contrib.sessions.middleware import SessionMiddleware
from django.http import JsonResponse
from django.utils import timezone

from .context import Actor, actor
from .db import use_db


def client_ip(request):
    """Trust X-Forwarded-For only as far as the configured number of proxies."""
    n = settings.TRUSTED_PROXY_COUNT
    chain = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
    return chain[-n] if n and len(chain) >= n else request.META.get("REMOTE_ADDR", "")


class Sessions(SessionMiddleware):
    """Only signing out removes the cookie. A late request with an ended session would otherwise remove the cookie of the new sign-in."""

    def process_response(self, request, response):
        response = super().process_response(request, response)
        c = response.cookies.get(settings.SESSION_COOKIE_NAME)
        if c is not None and not c.value and request.path != "/api/auth/logout/":
            del response.cookies[settings.SESSION_COOKIE_NAME]
        return response


class SecurityHeadersMiddleware:
    CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
           "font-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        r = self.get_response(request)
        r.headers.setdefault("Content-Security-Policy", self.CSP)
        r.headers.setdefault("Permissions-Policy", "camera=(self), geolocation=(self), microphone=()")
        if request.path.startswith("/api/"):
            r.headers.setdefault("Cache-Control", "no-store")
        return r


class RequestContextMiddleware:
    """Sets who is acting for the audit log, checks the session is still valid, and switches to practice mode."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .models import User, UserSession

        user = request.user
        agent = request.META.get("HTTP_USER_AGENT", "")[:200]
        token = actor.set(Actor(user.pk if user.is_authenticated else None, client_ip(request), agent, "web"))
        try:
            if user.is_authenticated:
                s = UserSession.objects.filter(session_key=request.session.session_key).first()
                if s and s.ended_at:
                    request.session.flush()
                    return JsonResponse({"detail": "This session was ended. Sign in again."}, status=401)
                if s and s.last_seen < timezone.now() - datetime.timedelta(minutes=5):
                    UserSession.objects.filter(pk=s.pk).update(last_seen=timezone.now())
                practice = request.session.get("practice_user")
                if practice and not request.path.startswith(("/api/auth/", "/api/kiosk/")):
                    with use_db("practice"):
                        pu = User.objects.filter(pk=practice, is_active=True).first()
                        if not pu:  # the practice data was replaced; never fall through to live records
                            request.session.pop("practice_user", None)
                            return JsonResponse({"detail": "Practice mode has ended because its data was replaced. Turn it on again to go on practising.", "code": "practice_ended"}, status=409)
                        request.user = pu
                        actor.set(Actor(pu.pk, client_ip(request), agent, "practice"))
                        response = self.get_response(request)
                        response.headers["X-Practice"] = "1"
                        return response
            return self.get_response(request)
        finally:
            actor.reset(token)
