"""Middleware runs around every handler in this order:

    request_id -> error_handler -> routing -> authenticate -> handler

request_id is outermost, so even error responses and 404s carry X-Request-ID.
authenticate runs after routing because the route declares its access level.
"""
from uuid import uuid4

from internal.controller.errors import error_body, to_api_error
from internal.controller.http import ADMIN, PUBLIC, Handler, Request, Response, Router
from internal.controller.request_context import request_id_var
from internal.domain.errors import ErrForbidden, ErrUnauthorized


def request_id(request: Request, next_handler: Handler) -> Response:
    rid = str(uuid4())
    token = request_id_var.set(rid)
    try:
        request.state["request_id"] = rid
        response = next_handler(request)
        response.headers["X-Request-ID"] = rid
        return response
    finally:
        request_id_var.reset(token)


def error_handler(request: Request, next_handler: Handler) -> Response:
    try:
        return next_handler(request)
    except Exception as exc:  # the only place that turns exceptions into responses
        error = to_api_error(exc)
        return Response(error.status, error_body(error), dict(error.headers))


def routing(router: Router):
    def middleware(request: Request, next_handler: Handler) -> Response:
        route, raw = router.match(request.method, request.path)
        request.state["route"], request.state["raw_path_params"] = route, raw
        return next_handler(request)
    return middleware


def authenticate(tokens):
    """Verify `Authorization: Bearer <token>`, put the Principal into the request
    context and enforce the access level declared by the route (RBAC)."""
    def middleware(request: Request, next_handler: Handler) -> Response:
        header = request.headers.get("Authorization")
        principal = None
        if header is not None:
            scheme, _, token = header.partition(" ")
            if scheme.lower() != "bearer" or not token.strip():
                raise ErrUnauthorized("authorization header must be: Bearer <token>")
            principal = tokens.parse(token.strip())
        request.state["principal"] = principal
        access = request.state["route"].options["access"]
        if access != PUBLIC and principal is None:
            raise ErrUnauthorized("authentication required")
        if access == ADMIN and not principal.is_admin:
            raise ErrForbidden("admin role required")
        return next_handler(request)
    return middleware
