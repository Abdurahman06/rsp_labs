"""Middleware runs around every handler in this order:

    request_id -> error_handler -> routing -> handler

request_id is outermost, so even error responses and 404s carry X-Request-ID.
"""
from uuid import uuid4

from internal.controller.errors import error_body, to_api_error
from internal.controller.http import Handler, Request, Response, Router
from internal.controller.request_context import request_id_var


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
