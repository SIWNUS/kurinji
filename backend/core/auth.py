from rest_framework.authentication import SessionAuthentication


class SessionAuth(SessionAuthentication):
    """Cookie session with CSRF checks. Uses the practice user when practice mode is on."""

    def authenticate(self, request):
        user = getattr(request._request, "user", None)
        if not user or not user.is_active or user.is_anonymous:
            return None
        self.enforce_csrf(request)
        return (user, None)

    def authenticate_header(self, request):
        return "Session"
