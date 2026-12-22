import logging

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import ProtectedError
from django.db.utils import IntegrityError
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response

log = logging.getLogger(__name__)


class Problem(Exception):
    """A business rule said no. The message must tell the person how to fix it."""

    def __init__(self, message, field=None, code=400, kind=""):
        super().__init__(message)
        self.message, self.field, self.code, self.kind = message, field, code, kind


def handler(exc, context):
    from rest_framework.views import exception_handler

    if isinstance(exc, Problem):
        return Response({"detail": exc.message, **({"fields": {exc.field: [exc.message]}} if exc.field else {}), **({"code": exc.kind} if exc.kind else {})}, status=exc.code)
    if isinstance(exc, ValidationError):
        fields = exc.message_dict if hasattr(exc, "error_dict") else {}
        return Response({"detail": " ".join(exc.messages), "fields": fields}, status=400)
    if isinstance(exc, ProtectedError):
        return Response({"detail": "Other records use this one, so it cannot be deleted. Mark it inactive instead."}, status=409)
    if isinstance(exc, IntegrityError):
        log.warning("Integrity error: %s", exc)
        return Response({"detail": "A record with the same details already exists, or a required value is missing."}, status=409)
    if isinstance(exc, exceptions.ValidationError):
        data = exc.detail
        if isinstance(data, dict):
            first = next(iter(data.items()), ("", ["Check the form."]))
            text = first[1][0] if isinstance(first[1], list) and first[1] else first[1]
            label = "" if first[0] in ("non_field_errors", "detail") else f"{first[0].replace('_', ' ').capitalize()}: "
            return Response({"detail": f"{label}{text}", "fields": data}, status=400)
        return Response({"detail": " ".join(map(str, data))}, status=400)
    if isinstance(exc, (Http404, PermissionDenied)):
        code = status.HTTP_404_NOT_FOUND if isinstance(exc, Http404) else status.HTTP_403_FORBIDDEN
        text = "Not found, or you do not have access to it." if code == 404 else str(exc) or "You do not have permission to do this."
        return Response({"detail": text}, status=code)
    return exception_handler(exc, context)
