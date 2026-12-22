from rest_framework.authentication import SessionAuthentication

from .errors import Problem


class SessionAuth(SessionAuthentication):
    """Cookie session with CSRF checks. Uses the practice user when practice mode is on."""

    def authenticate(self, request):
        user = getattr(request._request, "user", None)
        if not user or not user.is_active or user.is_anonymous:
            return None
        self.enforce_csrf(request)
        if user.must_change_password and not request.path.startswith(("/api/auth/", "/api/me/")):
            raise Problem("Choose your own password first.", code=403, kind="change_password")
        return (user, None)

    def authenticate_header(self, request):
        return "Session"
