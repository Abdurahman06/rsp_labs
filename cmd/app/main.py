"""Composition root: configuration -> pool -> repositories -> services -> HTTP pipeline."""
import logging
import signal
import sys
from pathlib import Path
from threading import Event
from http.server import ThreadingHTTPServer

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from internal.config.settings import Settings
from internal.controller.api_handler import ApiHandler, build_app
from internal.controller.request_context import configure_logging
from internal.database.postgres import connect
from internal.repository.health_repository import PostgresHealthRepository
from internal.repository.postgres.uow import PostgresRepositories, PostgresUnitOfWork
from internal.security.passwords import BcryptHasher
from internal.security.tokens import JwtProvider
from internal.service.auth_service import AuthService
from internal.service.booking_service import BookingService
from internal.service.health_service import HealthService
from internal.service.hotel_service import HotelService
from internal.service.room_service import RoomService


def create_server(settings, pool):
    repos = PostgresRepositories.from_source(pool)
    tokens = JwtProvider(settings.jwt_secret, settings.jwt_ttl)
    auth = AuthService(repos.users, BcryptHasher(), tokens)
    if settings.admin_email and settings.admin_password:
        auth.ensure_admin(settings.admin_email, settings.admin_password)
    app = build_app(
        health_service=HealthService(settings, PostgresHealthRepository(pool)),
        hotel_service=HotelService(repos.hotels),
        room_service=RoomService(repos.hotels, repos.rooms),
        booking_service=BookingService(PostgresUnitOfWork(pool)),
        auth_service=auth,
        tokens=tokens,
    )

    class RequestHandler(ApiHandler):
        pass
    RequestHandler.app = staticmethod(app)

    server = ThreadingHTTPServer((settings.host, settings.port), RequestHandler)
    server.daemon_threads = False
    server.timeout = 0.5
    return server


def main() -> int:
    configure_logging()
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    try:
        settings = Settings.from_environment(PROJECT_ROOT / ".env")
        pool = connect(settings, stop)
    except (ValueError, RuntimeError) as exc:
        logging.error("Startup: %s", exc)
        return 1
    try:
        with create_server(settings, pool) as server:
            logging.info("%s listening on %s:%s", settings.name, settings.host, settings.port)
            while not stop.is_set():
                server.handle_request()
    finally:
        pool.close()
        logging.info("HTTP server and database pool closed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
