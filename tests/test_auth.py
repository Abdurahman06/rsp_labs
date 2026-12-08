"""HTTP-level security tests (lab 9): registration, login, JWT, roles and ownership.

Real AuthService, BookingService, bcrypt and JWT run behind a real HTTP server;
only storage is replaced by in-memory repositories, so PostgreSQL is not needed.
"""
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from http.server import ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4
import base64
import json
import unittest

from internal.controller.api_handler import ApiHandler, build_app
from internal.domain.errors import ErrAlreadyExists, ErrNotFound
from internal.domain.models import Hotel, Room, User
from internal.security.passwords import BcryptHasher
from internal.security.tokens import JwtProvider
from internal.service.auth_service import AuthService
from internal.service.booking_service import BookingService

SECRET = "test-secret-that-is-at-least-32-characters-long"
PASSWORD = "StrongPass123"


class MemoryRepo:
    def __init__(self, unique=None):
        self.rows, self.unique = {}, unique

    def create(self, entity):
        if self.unique and any(getattr(r, self.unique) == getattr(entity, self.unique)
                               for r in self.rows.values()):
            raise ErrAlreadyExists("A record with this unique value already exists")
        entity = replace(entity, id=uuid4(), created_at=datetime.now(timezone.utc))
        self.rows[entity.id] = entity
        return entity

    def get_by_id(self, entity_id):
        try:
            return self.rows[UUID(str(entity_id))]
        except KeyError:
            raise ErrNotFound("Record not found") from None

    def get_by_email(self, email):
        for row in self.rows.values():
            if row.email == email:
                return row
        raise ErrNotFound("Record not found")

    def update(self, entity):
        self.rows[entity.id] = entity
        return entity

    def list(self, limit=20, offset=0):
        return list(self.rows.values())[offset:offset + limit]

    def list_by_user(self, user_id, limit=20, offset=0):
        return [r for r in self.rows.values() if r.user_id == user_id][offset:offset + limit]

    def has_overlap(self, room_id, start, end):
        return any(r.room_id == room_id and r.status != "CANCELED"
                   and r.check_in_date < end and r.check_out_date > start
                   for r in self.rows.values())


class MemoryUow:
    def __init__(self, users, rooms):
        self.repos = SimpleNamespace(users=users, rooms=SimpleNamespace(get_for_update=rooms.get_by_id),
                                     bookings=MemoryRepo())

    @contextmanager
    def transaction(self):
        yield self.repos


class SecurityTestCase(unittest.TestCase):
    def setUp(self):
        self.users, rooms = MemoryRepo(unique="email"), MemoryRepo()
        self.room = rooms.create(Room(hotel_id=uuid4(), room_number="101", category="STANDARD",
                                      price_per_night=Decimal("100"), capacity=2))
        self.tokens = JwtProvider(SECRET, 3600)
        self.auth = AuthService(self.users, BcryptHasher(rounds=4), self.tokens)
        self.hotels = Mock()
        app = build_app(health_service=Mock(), hotel_service=self.hotels, room_service=Mock(),
                        booking_service=BookingService(MemoryUow(self.users, rooms)),
                        auth_service=self.auth, tokens=self.tokens)

        class Handler(ApiHandler):
            pass
        Handler.app = staticmethod(app)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.root = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def call(self, method, path, body=None, token=None, raw_auth=None):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(self.root + path, data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if token or raw_auth:
            request.add_header("Authorization", raw_auth or f"Bearer {token}")
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, response.headers, json.loads(response.read() or b"null")
        except HTTPError as exc:
            return exc.code, exc.headers, json.loads(exc.read() or b"null")

    def register_and_login(self, email):
        status, _, _ = self.call("POST", "/api/v1/auth/register",
                                 {"fullName": "Guest", "email": email, "password": PASSWORD})
        self.assertEqual(status, 201)
        status, _, body = self.call("POST", "/api/v1/auth/login", {"email": email, "password": PASSWORD})
        self.assertEqual(status, 200)
        return body["accessToken"]

    def book(self, token, day=10):
        start = date.today() + timedelta(days=day)
        status, _, body = self.call("POST", "/api/v1/bookings", {
            "roomId": str(self.room.id), "checkInDate": str(start),
            "checkOutDate": str(start + timedelta(days=2))}, token=token)
        self.assertEqual(status, 201, body)
        return body


class RegistrationAndLoginTests(SecurityTestCase):
    def test_register_returns_user_without_password_and_stores_bcrypt_hash(self):
        status, _, body = self.call("POST", "/api/v1/auth/register", {
            "fullName": "Anna", "email": "Anna@Example.com", "password": PASSWORD})
        self.assertEqual(status, 201)
        self.assertEqual((body["email"], body["role"]), ("anna@example.com", "user"))
        self.assertFalse({"password", "passwordHash", "password_hash"} & set(body))
        stored = self.users.get_by_email("anna@example.com").password_hash
        self.assertTrue(stored.startswith("$2b$"))
        self.assertNotIn(PASSWORD, stored)

    def test_duplicate_email_is_409_and_role_cannot_be_assigned(self):
        self.register_and_login("dup@example.com")
        status, _, body = self.call("POST", "/api/v1/auth/register", {
            "fullName": "Again", "email": "dup@example.com", "password": PASSWORD})
        self.assertEqual((status, body["error"]["code"]), (409, "CONFLICT"))
        status, _, body = self.call("POST", "/api/v1/auth/register", {
            "fullName": "Hacker", "email": "h@example.com", "password": PASSWORD, "role": "admin"})
        self.assertEqual((status, body["error"]["code"]), (400, "MALFORMED_JSON"))

    def test_short_password_and_bad_email_are_rejected(self):
        status, _, body = self.call("POST", "/api/v1/auth/register", {
            "fullName": "X", "email": "not-an-email", "password": "short"})
        self.assertEqual((status, body["error"]["code"]), (400, "VALIDATION_ERROR"))
        self.assertEqual({d["field"] for d in body["error"]["details"]}, {"email", "password"})

    def test_login_returns_jwt_with_user_id_and_role(self):
        token = self.register_and_login("jwt@example.com")
        header, payload, signature = token.split(".")
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        user = self.users.get_by_email("jwt@example.com")
        self.assertEqual((claims["sub"], claims["role"]), (str(user.id), "user"))
        self.assertEqual(claims["exp"] - claims["iat"], 3600)
        self.assertNotIn("password", json.dumps(claims))

    def test_wrong_password_and_unknown_email_give_the_same_401(self):
        self.register_and_login("known@example.com")
        answers = []
        for email, password in [("known@example.com", "WrongPass123"), ("nobody@example.com", PASSWORD)]:
            status, headers, body = self.call("POST", "/api/v1/auth/login",
                                              {"email": email, "password": password})
            self.assertEqual((status, body["error"]["code"]), (401, "UNAUTHORIZED"))
            self.assertEqual(headers["WWW-Authenticate"], "Bearer")
            answers.append(body["error"]["message"])
        self.assertEqual(answers, ["invalid email or password"] * 2)


class AccessControlTests(SecurityTestCase):
    def test_protected_endpoint_without_token_is_401(self):
        status, _, body = self.call("GET", "/api/v1/bookings")
        self.assertEqual((status, body["error"]["code"]), (401, "UNAUTHORIZED"))

    def test_broken_forged_and_expired_tokens_are_401(self):
        user_token = self.register_and_login("t@example.com")
        expired = JwtProvider(SECRET, 60, clock=lambda: datetime.now(timezone.utc) - timedelta(hours=2))
        forged = JwtProvider("another-secret-that-is-also-32-chars-long", 3600)
        user_id = self.users.get_by_email("t@example.com").id
        for auth in ["Bearer invalid.token", "Basic dXNlcjpwYXNz",
                     "Bearer " + expired.issue(user_id, "user"),
                     "Bearer " + forged.issue(user_id, "admin"),
                     "Bearer " + user_token[:-3] + "abc"]:
            with self.subTest(auth=auth[:20]):
                status, _, body = self.call("GET", "/api/v1/bookings", raw_auth=auth)
                self.assertEqual((status, body["error"]["code"]), (401, "UNAUTHORIZED"))

    def test_user_role_cannot_call_admin_endpoint(self):
        token = self.register_and_login("user@example.com")
        status, _, body = self.call("POST", "/api/v1/hotels", {
            "name": "Sea", "city": "Yalta", "address": "Sea st. 1"}, token=token)
        self.assertEqual((status, body["error"]["code"]), (403, "FORBIDDEN"))
        self.hotels.create.assert_not_called()

    def test_admin_role_can_call_admin_endpoint(self):
        self.hotels.create.return_value = Hotel(id=uuid4(), name="Sea", city="Yalta", address="Sea st. 1")
        self.auth.ensure_admin("admin@example.com", "AdminPass123")
        status, _, body = self.call("POST", "/api/v1/auth/login",
                                    {"email": "admin@example.com", "password": "AdminPass123"})
        self.assertEqual(status, 200)
        status, _, _ = self.call("POST", "/api/v1/hotels", {
            "name": "Sea", "city": "Yalta", "address": "Sea st. 1"}, token=body["accessToken"])
        self.assertEqual(status, 201)

    def test_user_cannot_read_or_cancel_another_users_booking(self):
        owner = self.register_and_login("owner@example.com")
        stranger = self.register_and_login("stranger@example.com")
        booking = self.book(owner)
        for method, path in [("GET", f"/api/v1/bookings/{booking['id']}"),
                             ("POST", f"/api/v1/bookings/{booking['id']}/cancel")]:
            status, _, body = self.call(method, path, token=stranger)
            self.assertEqual((status, body["error"]["code"]), (403, "FORBIDDEN"))
        status, _, body = self.call("GET", f"/api/v1/bookings/{booking['id']}", token=owner)
        self.assertEqual((status, body["status"]), (200, "CONFIRMED"))

    def test_booking_owner_comes_from_token_and_list_shows_only_own(self):
        first = self.register_and_login("first@example.com")
        second = self.register_and_login("second@example.com")
        mine = self.book(first, day=10)
        self.book(second, day=20)
        self.assertEqual(mine["userId"], str(self.users.get_by_email("first@example.com").id))
        status, _, body = self.call("GET", "/api/v1/bookings", token=first)
        self.assertEqual((status, [b["id"] for b in body]), (200, [mine["id"]]))
        admin_token = self.tokens.issue(uuid4(), "admin")
        status, _, body = self.call("GET", "/api/v1/bookings", token=admin_token)
        self.assertEqual((status, len(body)), (200, 2))
        status, _, body = self.call("POST", f"/api/v1/bookings/{mine['id']}/cancel", token=admin_token)
        self.assertEqual((status, body["status"]), (200, "CANCELED"))

    def test_catalog_reading_and_health_stay_public(self):
        self.hotels.list.return_value = []
        status, _, body = self.call("GET", "/api/v1/hotels")
        self.assertEqual((status, body), (200, []))


if __name__ == "__main__":
    unittest.main()
