"""Adapter between http.server and the application pipeline (middleware + router)."""
import json
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit

from internal.controller import middleware
from internal.controller.auth_handler import AuthHandler
from internal.controller.booking_handler import BookingHandler
from internal.controller.health_handler import HealthHandler
from internal.controller.hotel_handler import HotelHandler
from internal.controller.http import Handler, Request, Response, Router, chain


def build_app(*, health_service, hotel_service, room_service, booking_service,
              auth_service, tokens) -> Handler:
    router = Router()
    HealthHandler(health_service).register(router)
    AuthHandler(auth_service).register(router)
    HotelHandler(hotel_service, room_service).register(router)
    BookingHandler(booking_service).register(router)
    return chain([middleware.request_id, middleware.error_handler, middleware.routing(router),
                  middleware.authenticate(tokens)],
                 router.dispatch)


class ApiHandler(BaseHTTPRequestHandler):
    """Every HTTP method goes through the same pipeline; `app` is set by the composition root."""
    app: Handler = None            # set as staticmethod by the composition root
    server_version = "CityHotelsAPI/1.0"
    sys_version = ""

    def _handle(self) -> None:
        url = urlsplit(self.path)
        request = Request(method=self.command, path=url.path, headers=self.headers,
                          query=parse_qs(url.query, keep_blank_values=True),
                          read_body=self.rfile.read)
        self._send(self.app(request))

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _handle

    def _send(self, response: Response) -> None:
        body = b"" if response.body is None else json.dumps(
            response.body, ensure_ascii=False).encode("utf-8")
        self.send_response(response.status)
        if response.body is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for name, value in response.headers.items():
            self.send_header(name, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        # The standard stderr line has no request id; application logging is used instead.
        return
