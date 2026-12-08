"""Small framework-free HTTP toolkit: request/response objects, router, middleware chain."""
from dataclasses import dataclass, field
import re
from typing import Any, Callable
from urllib.parse import parse_qs
from uuid import UUID

from pydantic import BaseModel, ValidationError

from internal.controller.errors import (from_validation_error, invalid_parameter,
                                        malformed_json, method_not_allowed, not_found,
                                        payload_too_large, unsupported_media_type)

MAX_BODY_BYTES = 1024 * 1024


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, list[str]]
    headers: Any                      # email.message.Message from http.server
    read_body: Callable[[int], bytes]
    path_params: dict[str, Any] = field(default_factory=dict)
    state: dict[str, Any] = field(default_factory=dict)

    def json(self, model: type[BaseModel]) -> BaseModel:
        """Strictly parse the body into a DTO: syntax, types, unknown fields and rules."""
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type != "application/json":
            raise unsupported_media_type()
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise malformed_json() from None
        if size > MAX_BODY_BYTES:
            raise payload_too_large(MAX_BODY_BYTES)
        raw = self.read_body(size) if size > 0 else b""
        if not raw.strip():
            raise malformed_json([{"field": "body", "issue": "request body is required"}])
        try:
            return model.model_validate_json(raw)
        except ValidationError as exc:
            raise from_validation_error(exc, "body") from None

    def query_params(self, model: type[BaseModel]) -> BaseModel:
        values = {key: items[-1] for key, items in self.query.items()}
        try:
            return model.model_validate(values)
        except ValidationError as exc:
            raise from_validation_error(exc, "query") from None


@dataclass
class Response:
    status: int
    body: Any = None
    headers: dict[str, str] = field(default_factory=dict)


Handler = Callable[[Request], Response]
Middleware = Callable[[Request, Handler], Response]


def chain(middlewares: list[Middleware], endpoint: Handler) -> Handler:
    """Wrap the endpoint so that middlewares run in list order before it."""
    handler = endpoint
    for middleware in reversed(middlewares):
        handler = (lambda mw, nxt: lambda request: mw(request, nxt))(middleware, handler)
    return handler


_PARAM = re.compile(r"\{(\w+)(?::(\w+))?\}")


def _uuid(name: str, value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        raise invalid_parameter(name, "must be a valid UUID") from None


_CONVERTERS = {"uuid": _uuid, "str": lambda _name, value: value}


@dataclass(frozen=True)
class Route:
    method: str
    template: str
    pattern: re.Pattern
    converters: tuple[tuple[str, str], ...]
    handler: Handler
    options: dict


PUBLIC, AUTHENTICATED, ADMIN = "public", "authenticated", "admin"


class Router:
    """Declarative route table, e.g.
    router.add("PUT", "/api/v1/hotels/{hotelId:uuid}", fn, access=ADMIN).
    Routes are closed by default: a route is public only when it says so."""

    def __init__(self):
        self.routes: list[Route] = []

    def add(self, method: str, template: str, handler: Handler, access: str = AUTHENTICATED,
            **options) -> None:
        if access not in (PUBLIC, AUTHENTICATED, ADMIN):
            raise ValueError(f"unknown access level {access}")
        options["access"] = access
        converters = tuple((m.group(1), m.group(2) or "str") for m in _PARAM.finditer(template))
        regex = "^" + _PARAM.sub(lambda m: f"(?P<{m.group(1)}>[^/]+)", template) + "$"
        self.routes.append(Route(method, template, re.compile(regex), converters, handler, options))

    def match(self, method: str, path: str) -> tuple[Route, dict[str, str]]:
        allowed = []
        for route in self.routes:
            found = route.pattern.match(path)
            if found:
                if route.method == method:
                    return route, found.groupdict()
                allowed.append(route.method)
        if allowed:
            raise method_not_allowed(allowed)
        raise not_found()

    def dispatch(self, request: Request) -> Response:
        route = request.state["route"]
        raw = request.state["raw_path_params"]
        request.path_params = {name: _CONVERTERS[kind](name, raw[name])
                               for name, kind in route.converters}
        return route.handler(request)
