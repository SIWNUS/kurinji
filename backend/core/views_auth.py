"""Sign-in, two-step sign-in, single sign-on, sessions and practice mode."""
import base64
import datetime
import hashlib
import secrets
import time
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import Http404, HttpResponseRedirect
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.crypto import salted_hmac
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers as s
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import audit, net
from .auth import SessionAuth
from .db import atomic
from .errors import Problem
from .middleware import client_ip
from .models import User, UserSession

WAIT = "Too many attempts. Wait 15 minutes and try again."


def docs(name, summary, fields=None, tag="Sign-in", responses=dict, **kw):
    body = inline_serializer(name, fields) if fields else kw.pop("request", None)
    return extend_schema(operation_id=name, summary=summary, tags=[tag], request=body, responses=responses, **kw)


def limit(key, most, seconds=900):
    """Counts attempts in the shared cache, so the limit holds across server processes."""
    k = "rl:" + hashlib.sha256(key.encode()).hexdigest()
    cache.add(k, 0, seconds)
    try:
        n = cache.incr(k)
    except ValueError:
        cache.set(k, 1, seconds)
        n = 1
    if n > most:
        raise Problem(WAIT, code=429)
    return k


class Public(APIView):
    """Open to people who have not signed in. The CSRF check still applies, so another site cannot post here."""

    permission_classes = [AllowAny]

    def initial(self, request, *a, **k):
        super().initial(request, *a, **k)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            SessionAuth().enforce_csrf(request)


def start_session(request, user):
    login(request._request, user, backend="django.contrib.auth.backends.ModelBackend")
    if not request.session.session_key:
        request.session.save()
    UserSession.objects.create(user=user, session_key=request.session.session_key, ip=client_ip(request), agent=request.META.get("HTTP_USER_AGENT", "")[:300])
    from .context import acting

    with acting(user, "web", client_ip(request), request.META.get("HTTP_USER_AGENT", "")[:200]):
        audit.note("sign in", str(user), model="core.User", object_id=user.pk)


class Demo(Public):
    """Signs in as a demo account with one press. Only with DEMO_MODE, and only for the invented people."""

    def initial(self, request, *a, **k):
        super().initial(request, *a, **k)
        if not settings.DEMO_MODE:
            raise Http404

    @docs("auth_demo", "The people and the story of the demo. Only in demo mode")
    def get(self, request):
        from seed import story

        return Response(story.told(request.user))

    @docs("auth_demo_sign_in", "Sign in as one of the demo people. Only in demo mode", {"who": s.CharField()})
    def post(self, request):
        from seed.story import PEOPLE

        who = str(request.data.get("who", ""))
        u = User.objects.filter(username=f"demo.{who}", is_active=True).first() if who in PEOPLE else None
        if not u:
            raise Problem("There is no such person in the demo.", "who")
        limit(f"demo:{client_ip(request)}", 300)
        logout(request._request)
        start_session(request, u)
        return Response({"signed_in": True})


class State(Public):
    @docs("auth_state", "Whether someone is signed in. Also sets the CSRF cookie")
    def get(self, request):
        get_token(request)
        u = request.user
        return Response({"signed_in": u.is_authenticated, "product": settings.PRODUCT_NAME, "sso": bool(settings.OIDC_ISSUER and settings.OIDC_CLIENT_ID), "push_key": settings.VAPID_PUBLIC_KEY,
                         "practice": bool(getattr(request._request, "session", {}).get("practice_user")), "first": not u.is_authenticated and is_new(), "loading": bool(cache.get("demo-loading")), "demo": settings.DEMO_MODE})


def is_new():
    """Whether nobody can sign in yet. Once an account exists this stays false, and the answer is remembered."""
    if cache.get("has-users"):
        return False
    if User.objects.exists():
        cache.set("has-users", 1, None)
        return False
    return True


def first_code():
    """Printed in the server log, so only someone who runs the server can create the first account."""
    return salted_hmac("first account", settings.SECRET_KEY, algorithm="sha256").hexdigest()[:8]


class First(Public):
    @docs("auth_first", "Create the first account of a new installation, or load demo data. Works only while there is no account", {"code": s.CharField(), "name": s.CharField(required=False), "email": s.EmailField(required=False), "password": s.CharField(required=False), "demo": s.BooleanField(required=False)})
    def post(self, request):
        from .models import Role, UserRole

        limit(f"first-ip:{client_ip(request)}", 20)
        if not is_new():
            raise Problem("This installation already has accounts. Sign in instead.", code=409)
        d = request.data
        if not secrets.compare_digest(str(d.get("code", "")).strip().lower(), first_code()):
            raise Problem("This is not the setup code. It is in the log of the server, in the line that starts with “Setup code”.", "code")
        if d.get("demo"):
            from seed.demo import ROLES

            from .tasks import load_demo

            if cache.add("demo-loading", 1, 1800):
                password = secrets.token_hex(6)
                load_demo.delay(password)
                return Response({"password": password, "accounts": [{"username": f"demo.{k}", "role": v} for k, v in ROLES.items()]})
            raise Problem("The demo data is already being loaded. Wait two minutes, then open this page again.", code=409)
        name, email, password = str(d.get("name", "")).strip()[:150], str(d.get("email", "")).strip().lower(), str(d.get("password", ""))
        if not name:
            raise Problem("Enter your name.", "name")
        try:
            validate_email(email)
        except ValidationError:
            raise Problem("Enter a full email address, for example asha@company.example.", "email")
        u = User(username=email, email=email, full_name=name)
        try:
            validate_password(password, u)
        except ValidationError as e:
            raise Problem(" ".join(e.messages), "password")
        with atomic():
            Role.objects.select_for_update().get(key="sysadmin")  # one at a time
            if User.objects.exists():
                raise Problem("This installation already has accounts. Sign in instead.", code=409)
            u.set_password(password)
            u.save()
            for key in ("sysadmin", "hr_head"):
                UserRole.objects.create(user=u, role=Role.objects.get(key=key), all_companies=True)
        cache.set("has-users", 1, None)
        start_session(request, u)
        return Response({"signed_in": True}, status=201)


class Login(Public):
    @docs("auth_login", "Sign in with an email address or worker code", {"username": s.CharField(), "password": s.CharField()})
    def post(self, request):
        name, password = str(request.data.get("username", ""))[:150].strip().lower(), str(request.data.get("password", ""))[:200]
        ip = client_ip(request)
        keys = [limit(f"login:{name}", 8), limit(f"login-ip:{ip}", 60)]
        if not name or not password:
            raise Problem("Enter your email or worker code, and your password.")
        user = authenticate(request._request, username=name, password=password)
        if user is None and "@" in name:  # people whose sign-in name is their worker code can also use a unique email address
            match = User.objects.filter(email__iexact=name, is_active=True)[:2]
            if len(match) == 1:
                user = authenticate(request._request, username=match[0].username, password=password)
        if user is None:
            audit.note("failed sign in", name[:60], model="core.User")
            raise Problem("The name or password is wrong. If you are locked out, use “Forgot password” or ask HR.", code=400)
        cache.delete(keys[0])
        if user.mfa_enabled:
            request.session["mfa_user"], request.session["mfa_at"] = user.pk, time.time()
            return Response({"mfa": True})
        start_session(request, user)
        return Response({"signed_in": True})


def check_code(user, code):
    """A code works once. The last used time step is remembered so it cannot be replayed."""
    import pyotp

    code = str(code or "").replace(" ", "")
    totp = pyotp.TOTP(user.mfa_secret)
    now = timezone.now()
    for step in (-1, 0, 1):
        if secrets.compare_digest(totp.at(now, counter_offset=step), code):
            slot = int(now.timestamp()) // 30 + step
            return cache.add(f"otp:{user.pk}:{slot}", 1, 120)
    return False


class Mfa(Public):
    @docs("auth_mfa", "Second step of sign-in", {"code": s.CharField()})
    def post(self, request):
        pk = request.session.get("mfa_user")
        if not pk or time.time() - request.session.get("mfa_at", 0) > 300:
            raise Problem("This took too long. Sign in again.", code=401)
        limit(f"mfa:{pk}", 8)
        user = User.objects.filter(pk=pk, is_active=True, mfa_enabled=True).first()
        if not user or not check_code(user, request.data.get("code")):
            raise Problem("The code is wrong or has expired. Use the newest code in your authenticator app.", "code")
        del request.session["mfa_user"]
        start_session(request, user)
        return Response({"signed_in": True})


class Logout(APIView):
    @docs("auth_logout", "Sign out")
    def post(self, request):
        UserSession.objects.filter(session_key=request.session.session_key).update(ended_at=timezone.now())
        logout(request._request)
        return Response({"signed_in": False})


class Password(APIView):
    @docs("auth_password", "Change your password", {"old": s.CharField(), "new": s.CharField()})
    def post(self, request):
        u = request.user
        limit(f"pw:{u.pk}", 8)
        if not u.check_password(str(request.data.get("old", ""))):
            raise Problem("Your present password is wrong.", "old")
        new = str(request.data.get("new", ""))
        if new == request.data.get("old"):
            raise Problem("Choose a password that is different from the present one.", "new")
        set_password(u, new)
        update_session_auth_hash(request._request, u)
        from .resources_core import end_sessions

        UserSession.objects.filter(user=u, ended_at__isnull=True, session_key=request.session.session_key).delete()
        end_sessions(u)
        request.session.save()
        UserSession.objects.create(user=u, session_key=request.session.session_key, ip=client_ip(request), agent=request.META.get("HTTP_USER_AGENT", "")[:300])
        return Response({"detail": "Your password is changed. Other devices are signed out."})


def set_password(user, new):
    from django.core.exceptions import ValidationError

    try:
        validate_password(new, user)
    except ValidationError as e:
        raise Problem(" ".join(e.messages), "new")
    user.set_password(new)
    user.must_change_password = False
    user.save()


class Forgot(Public):
    @docs("auth_forgot", "Ask for a password link by email", {"username": s.CharField()})
    def post(self, request):
        from django.core.mail import send_mail

        name = str(request.data.get("username", ""))[:150].strip().lower()
        limit(f"forgot:{name}", 4)
        limit(f"forgot-ip:{client_ip(request)}", 30)
        u = User.objects.filter(username=name, is_active=True).first() or User.objects.filter(email__iexact=name, is_active=True).order_by("pk").first() if name else None
        if u and u.email:
            token = signing.dumps({"u": u.pk, "p": u.password[-12:]}, salt="reset")
            send_mail(f"Set your {settings.PRODUCT_NAME} password", f"Open this link within one hour to choose a password:\n\n{settings.SITE_URL}/reset?token={token}\n\nIf you did not ask for this, ignore this message.", settings.DEFAULT_FROM_EMAIL, [u.email], fail_silently=True)
        return Response({"detail": "If this account has an email address, a link is on its way. If not, ask HR to reset your password."})


def from_token(token, salt, age):
    try:
        d = signing.loads(str(token or ""), salt=salt, max_age=age)
    except signing.BadSignature:
        raise Problem("This link has expired or was already used. Ask for a new one.", code=400) from None
    u = User.objects.filter(pk=d["u"], is_active=True).first()
    if not u or u.password[-12:] != d["p"]:
        raise Problem("This link has expired or was already used. Ask for a new one.", code=400)
    return u


class Reset(Public):
    @docs("auth_reset", "Set a new password from an emailed link", {"token": s.CharField(), "new": s.CharField()})
    def post(self, request):
        from .resources_core import end_sessions

        limit(f"reset-ip:{client_ip(request)}", 30)
        u = from_token(request.data.get("token"), "reset", 3600)
        set_password(u, str(request.data.get("new", "")))
        end_sessions(u)
        return Response({"detail": "Your password is set. You can sign in now."})


class CandidateLink(Public):
    @docs("auth_candidate_link", "Open a candidate's account from the link in their email", {"token": s.CharField()})
    def post(self, request):
        limit(f"clink-ip:{client_ip(request)}", 60)
        u = from_token(request.data.get("token"), "candidate-link", 60 * 60 * 24 * 30)
        if not u.candidate_id or u.employee_id:
            raise Problem("Sign in with your staff account instead.", code=403)
        start_session(request, u)
        return Response({"signed_in": True})


class CandidateLinkAgain(Public):
    @docs("auth_candidate_link_again", "Send the candidate link again", {"email": s.EmailField()})
    def post(self, request):
        from talent.flows import email_candidate, signin_link

        email = str(request.data.get("email", ""))[:254].strip().lower()
        limit(f"clink:{email}", 4)
        limit(f"clink-mail:{client_ip(request)}", 20)
        u = User.objects.filter(candidate__email__iexact=email, employee__isnull=True, is_active=True).order_by("-pk").first() if email else None
        if u:
            email_candidate(u.candidate, "Your application", f"Dear {u.candidate.name},\n\nOpen this link to see your application:\n{signin_link(u)}")
        return Response({"detail": "If you have applied with this address, a link is on its way."})


class MfaSetup(APIView):
    @docs("auth_mfa_setup", "Start setting up two-step sign-in")
    def post(self, request):
        import io

        import pyotp
        import qrcode
        import qrcode.image.svg

        u = request.user
        if u.mfa_enabled:
            raise Problem("Two-step sign-in is already on.")
        u.mfa_secret = pyotp.random_base32()
        u.save()
        uri = pyotp.TOTP(u.mfa_secret).provisioning_uri(name=u.username, issuer_name=settings.PRODUCT_NAME)
        buf = io.BytesIO()
        qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage).save(buf)
        return Response({"secret": u.mfa_secret, "qr": "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()})


class MfaChange(APIView):
    @docs("auth_mfa_change", "Turn two-step sign-in on or off", {"on": s.BooleanField(), "code": s.CharField()})
    def post(self, request):
        u, on = request.user, bool(request.data.get("on"))
        limit(f"mfa:{u.pk}", 8)
        if not u.mfa_secret or not check_code(u, request.data.get("code")):
            raise Problem("The code is wrong. Use the newest code in your authenticator app.", "code")
        u.mfa_enabled = on
        if not on:
            u.mfa_secret = ""
        u.save()
        return Response({"detail": "Two-step sign-in is on." if on else "Two-step sign-in is off."})


class Sessions(APIView):
    @docs("auth_sessions", "Where you are signed in", responses=dict)
    def get(self, request):
        here = request.session.session_key
        return Response([{"id": x.pk, "ip": x.ip, "agent": x.agent, "started": x.created_at, "last_seen": x.last_seen, "current": x.session_key == here}
                         for x in UserSession.objects.filter(user=request.user, ended_at__isnull=True, last_seen__gte=timezone.now() - datetime.timedelta(seconds=settings.SESSION_COOKIE_AGE)).order_by("-last_seen")])


class SessionEnd(APIView):
    @docs("auth_session_end", "Sign out one device", responses={204: None})
    def delete(self, request, pk):
        from django.contrib.sessions.models import Session
        from django.http import Http404

        x = UserSession.objects.filter(pk=pk, user=request.user, ended_at__isnull=True).first()
        if not x:
            raise Http404
        Session.objects.filter(session_key=x.session_key).delete()
        x.ended_at = timezone.now()
        x.save()
        return Response(status=204)


# ---------------------------------------------------------------- single sign-on


def oidc_config():
    if not settings.OIDC_ISSUER or not settings.OIDC_CLIENT_ID:
        raise Problem("Single sign-on is not set up.", code=404)
    c = cache.get("oidc")
    if not c:
        c = net.request("GET", settings.OIDC_ISSUER.rstrip("/") + "/.well-known/openid-configuration").json()
        if c.get("issuer", "").rstrip("/") != settings.OIDC_ISSUER.rstrip("/"):
            raise Problem("The sign-in service's settings do not match the configured issuer.", code=502)
        cache.set("oidc", c, 3600)
    return c


def callback_url():
    return f"{settings.SITE_URL}/api/auth/oidc/callback/"


class OidcStart(Public):
    @docs("auth_oidc_start", "Go to the company sign-in page", responses={302: None})
    def get(self, request):
        c = oidc_config()
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        request.session["oidc"] = {"state": state, "nonce": nonce, "verifier": verifier, "at": time.time()}
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        q = urlencode({"response_type": "code", "client_id": settings.OIDC_CLIENT_ID, "redirect_uri": callback_url(), "scope": "openid email profile", "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"})
        return HttpResponseRedirect(f"{c['authorization_endpoint']}?{q}")


def oidc_claims(id_token, nonce, c):
    from joserfc import jwt
    from joserfc.jwk import KeySet

    keys = KeySet.import_key_set(net.request("GET", c["jwks_uri"]).json())
    claims = jwt.decode(id_token, keys, algorithms=["RS256", "ES256", "PS256"]).claims
    jwt.JWTClaimsRegistry(iss={"essential": True, "value": c["issuer"]}, aud={"essential": True, "value": settings.OIDC_CLIENT_ID}, exp={"essential": True}, nonce={"essential": True, "value": nonce}).validate(claims)
    return claims


class OidcCallback(Public):
    @docs("auth_oidc_callback", "Return from the company sign-in page", responses={302: None})
    def get(self, request):
        saved = request.session.pop("oidc", None)
        if not saved or time.time() - saved["at"] > 600 or not secrets.compare_digest(saved["state"], request.GET.get("state", "")):
            return HttpResponseRedirect("/login?error=expired")
        c = oidc_config()
        try:
            r = net.request("POST", c["token_endpoint"], data={"grant_type": "authorization_code", "code": request.GET.get("code", ""), "redirect_uri": callback_url(), "client_id": settings.OIDC_CLIENT_ID, "client_secret": settings.OIDC_CLIENT_SECRET, "code_verifier": saved["verifier"]})
            claims = oidc_claims(r.json()["id_token"], saved["nonce"], c)
        except Exception as e:
            audit.note("failed sign in", f"Single sign-on: {type(e).__name__}", model="core.User")
            return HttpResponseRedirect("/login?error=sso")
        u = User.objects.filter(oidc_subject=claims["sub"], is_active=True).first()
        if not u and claims.get("email") and claims.get("email_verified") is True:
            found = User.objects.filter(email__iexact=claims["email"], is_active=True, oidc_subject="", candidate__isnull=True)[:2]
            if len(found) == 1:  # accounts are matched, never created, so an administrator still decides who has access
                u = found[0]
                u.oidc_subject = claims["sub"]
                u.save()
        if not u:
            return HttpResponseRedirect("/login?error=unknown")
        start_session(request, u)
        return HttpResponseRedirect("/")


# ---------------------------------------------------------------- practice mode


class Practice(APIView):
    """Switches this session to the practice database. Real records cannot be reached while it is on."""

    @docs("auth_practice", "Turn practice mode on or off", {"on": s.BooleanField(), "role": s.CharField(required=False)})
    def post(self, request):
        from .access import Access, reset
        from .db import use_db

        if not request.data.get("on"):
            request.session.pop("practice_user", None)
            return Response({"practice": False})
        roles = Access.of(request.user).roles
        role = request.data.get("role") or next((r for r in reversed(roles) if r != "employee"), "employee")
        if role not in roles or role == "candidate":
            raise Problem("You can practise only a role that you have.", "role", 403)
        with use_db("practice"):
            u = User.objects.filter(username=f"practice.{role}", is_active=True).first() or User.objects.filter(user_roles__role__key=role, is_active=True).order_by("pk").first()
        reset(request.user)
        if not u:
            raise Problem("There is no practice data yet. Ask an administrator to load it under Settings.", code=409)
        request.session["practice_user"] = u.pk
        return Response({"practice": True, "as": u.full_name})


class PracticeReset(APIView):
    @docs("auth_practice_reset", "Replace the practice data with a fresh copy")
    def post(self, request):
        from .access import Access
        from .tasks import reset_practice

        if not Access.of(request.user).has_role("sysadmin", "hr_head"):
            raise Problem("Only an administrator can do this.", code=403)
        limit("practice-reset", 3, 600)
        reset_practice.delay()
        return Response({"detail": "Fresh practice data is being prepared. It takes a minute or two."})
