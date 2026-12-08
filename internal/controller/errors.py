"""The single place where any exception becomes an HTTP error response.

Handlers never build error JSON themselves: they raise domain errors or let
validation errors propagate. Unknown exceptions always become a generic 500,
so internal details cannot be leaked by accident.
"""
from datetime import datetime, timezone
import logging

from pydantic import ValidationError

from internal.controller.request_context import request_id_var
from internal.domain.errors import (ErrAlreadyExists, ErrConflict, ErrForbidden,
                                    ErrInvalidInput, ErrNotFound, ErrUnauthorized)

LOG = logging.getLogger("api.errors")


class ApiError(Exception):
    """An error that already knows its HTTP status and API code."""

    def __init__(self, status: int, code: str, message: str,
                 details: list[dict] | None = None, headers: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.details = details or []
        self.headers = headers or {}


def not_found(message: str = "endpoint not found") -> ApiError:
    return ApiError(404, "NOT_FOUND", message)


def method_not_allowed(allowed: list[str]) -> ApiError:
    return ApiError(405, "METHOD_NOT_ALLOWED", "method is not allowed for this endpoint",
                    headers={"Allow": ", ".join(sorted(allowed))})


def unsupported_media_type() -> ApiError:
    return ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Content-Type must be application/json")


def payload_too_large(limit: int) -> ApiError:
    return ApiError(413, "PAYLOAD_TOO_LARGE", f"request body must not exceed {limit} bytes")


def malformed_json(details: list[dict] | None = None) -> ApiError:
    return ApiError(400, "MALFORMED_JSON", "request body is not valid JSON for this operation", details)


def invalid_parameter(field: str, issue: str) -> ApiError:
    return ApiError(400, "VALIDATION_ERROR", "request validation failed",
                    [{"field": field, "issue": issue}])


# Pydantic error types that mean "the JSON itself does not fit the contract":
# broken syntax, wrong JSON value type, not an object, or an unknown field.
_MALFORMED_TYPES = {"json_invalid", "json_type", "model_type", "model_attributes_type",
                    "dict_type", "extra_forbidden"}


def _issue(error: dict) -> dict:
    field = ".".join(str(part) for part in error["loc"]) or "body"
    if error["type"] == "extra_forbidden":
        return {"field": field, "issue": "unknown field"}
    if error["type"] == "missing":
        return {"field": field, "issue": "field is required"}
    message = error["msg"]
    if message.startswith("Value error, "):
        message = message[len("Value error, "):]
    return {"field": field, "issue": message}


def from_validation_error(exc: ValidationError, source: str) -> ApiError:
    """Body errors of JSON structure/type -> MALFORMED_JSON, rule violations -> VALIDATION_ERROR."""
    errors = exc.errors(include_url=False, include_input=False)
    if source == "body":
        structural = [e for e in errors
                      if e["type"] in _MALFORMED_TYPES or e["type"].endswith("_type")]
        if structural:
            details = [_issue(e) for e in structural if e["loc"]]
            if any(e["type"] != "extra_forbidden" for e in structural):
                details = [d if d["issue"] == "unknown field" else {**d, "issue": "invalid value"}
                           for d in details]
            return malformed_json(details)
    return ApiError(400, "VALIDATION_ERROR", "request validation failed",
                    [_issue(e) for e in errors])


def to_api_error(exc: BaseException) -> ApiError:
    if isinstance(exc, ApiError):
        return exc
    if isinstance(exc, ValidationError):
        return from_validation_error(exc, "body")
    if isinstance(exc, ErrInvalidInput):
        return ApiError(400, "INVALID_INPUT", str(exc))
    if isinstance(exc, ErrUnauthorized):
        return ApiError(401, "UNAUTHORIZED", str(exc), headers={"WWW-Authenticate": "Bearer"})
    if isinstance(exc, ErrForbidden):
        return ApiError(403, "FORBIDDEN", str(exc))
    if isinstance(exc, ErrNotFound):
        return ApiError(404, "NOT_FOUND", str(exc))
    if isinstance(exc, (ErrConflict, ErrAlreadyExists)):
        return ApiError(409, "CONFLICT", str(exc))
    # Anything else is a server fault: the full text and stack trace go to the log only.
    LOG.error("Unhandled error: %s: %s", type(exc).__name__, exc, exc_info=exc)
    return ApiError(500, "INTERNAL_ERROR", "internal server error")


def error_body(error: ApiError) -> dict:
    body = {"code": error.code, "message": error.message}
    if error.details:
        body["details"] = error.details
    body["requestId"] = request_id_var.get()
    body["timestamp"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"error": body}
