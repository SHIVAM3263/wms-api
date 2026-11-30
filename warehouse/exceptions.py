from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.views import exception_handler


class Conflict(APIException):
    """The request is valid but conflicts with current warehouse state (HTTP 409)."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "The warehouse state changed. Refresh and try again."
    default_code = "conflict"

    def __init__(self, detail=None, code=None, field: str | None = None):
        super().__init__(detail, code)
        self.field = field


class ServiceUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "The shuttle is not available."
    default_code = "shuttle_unavailable"


def api_exception_handler(exc, context):
    """Uniform error body: {"detail": str, "code": str, "errors": {field: [msg]}?}."""
    response = exception_handler(exc, context)
    if response is None:
        return None
    if isinstance(exc, ValidationError):
        errors = response.data if isinstance(response.data, dict) else {"non_field_errors": response.data}
        non_field = errors.get("non_field_errors")
        detail = non_field[0] if non_field else "Please correct the highlighted fields."
        response.data = {"detail": str(detail), "code": "invalid", "errors": errors}
    else:
        detail = response.data.get("detail", "Request failed.") if isinstance(response.data, dict) else str(response.data)
        code = getattr(detail, "code", None) or getattr(exc, "default_code", "error")
        body = {"detail": str(detail), "code": str(code)}
        field = getattr(exc, "field", None)
        if field:
            body["errors"] = {field: [str(detail)]}
        response.data = body
    return response
