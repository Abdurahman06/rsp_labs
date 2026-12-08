"""HTTP-level tests of validation and centralized error handling (lab 8).

A real ThreadingHTTPServer is started in-process with the real router, DTOs,
middleware and error handler; services are mocks, so PostgreSQL is not needed.
"""
from datetime import date
from decimal import Decimal
from http.server import ThreadingHTTPServer
from threading import Thread
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4
import json
import unittest

from internal.controller.api_handler import ApiHandler, build_app
from internal.domain.errors import ErrConflict, ErrInvalidInput, ErrNotFound
from internal.domain.models import Booking, Hotel
from internal.security.tokens import JwtProvider

TEST_SECRET = "test-secret-that-is-at-least-32-characters-long"


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.health = Mock()
        self.health.get_status.return_value = {"status": "ok", "db": "up"}
        self.hotels, self.rooms, self.bookings, self.auth = Mock(), Mock(), Mock(), Mock()
        self.tokens = JwtProvider(TEST_SECRET, 3600)
        self.admin_token = self.tokens.issue(uuid4(), "admin")
        app = build_app(health_service=self.health, hotel_service=self.hotels,
                        room_service=self.rooms, booking_service=self.bookings,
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

    def call(self, method, path, body=None, raw=None, content_type="application/json", token=""):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        request = Request(self.root + path, data=data, method=method)
        token = self.admin_token if token == "" else token
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        if data is not None:
            request.add_header("Content-Type", content_type)
        try:
            with urlopen(request, timeout=5) as response:
                text = response.read().decode()
                return response.status, response.headers, json.loads(text) if text else None
        except HTTPError as exc:
            text = exc.read().decode()
            return exc.code, exc.headers, json.loads(text) if text else None

    def assertError(self, result, status, code):
        actual_status, headers, body = result
        self.assertEqual(actual_status, status, body)
        self.assertEqual(body["error"]["code"], code)
        self.assertEqual(body["error"]["requestId"], headers["X-Request-ID"])
        self.assertEqual(set(body["error"]) - {"details"}, {"code", "message", "requestId", "timestamp"})
        self.assertRegex(body["error"]["timestamp"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        return body["error"]


class ValidationTests(ApiTestCase):
    def test_every_invalid_field_is_reported_in_details(self):
        error = self.assertError(self.call("POST", "/api/v1/hotels",
                                           {"name": "  ", "city": "Simferopol", "address": "",
                                            "rating": 7}), 400, "VALIDATION_ERROR")
        self.assertEqual({d["field"] for d in error["details"]}, {"name", "address", "rating"})
        self.hotels.create.assert_not_called()

    def test_check_out_must_be_later_than_check_in(self):
        error = self.assertError(self.call("POST", "/api/v1/bookings", {
            "roomId": str(uuid4()),
            "checkInDate": "2027-01-12", "checkOutDate": "2027-01-10"}), 400, "VALIDATION_ERROR")
        self.assertEqual(error["details"][0]["field"], "checkOutDate")

    def test_unknown_field_is_rejected_as_malformed_json(self):
        error = self.assertError(self.call("POST", "/api/v1/hotels", {
            "name": "Hotel", "city": "Yalta", "address": "Sea st. 1", "role": "admin"}),
            400, "MALFORMED_JSON")
        self.assertEqual(error["details"], [{"field": "role", "issue": "unknown field"}])

    def test_syntax_error_and_wrong_type_are_malformed_json(self):
        self.assertError(self.call("POST", "/api/v1/hotels", raw=b'{"name":'), 400, "MALFORMED_JSON")
        error = self.assertError(self.call("POST", "/api/v1/hotels/" + str(uuid4()) + "/rooms", {
            "roomNumber": "101", "category": "STANDARD", "pricePerNight": 100, "capacity": "2"}),
            400, "MALFORMED_JSON")
        self.assertEqual(error["details"], [{"field": "capacity", "issue": "invalid value"}])

    def test_query_and_path_parameters_are_validated(self):
        error = self.assertError(self.call("GET", "/api/v1/hotels?limit=1000"), 400, "VALIDATION_ERROR")
        self.assertEqual(error["details"][0]["field"], "limit")
        error = self.assertError(self.call("GET", "/api/v1/hotels/abc"), 400, "VALIDATION_ERROR")
        self.assertEqual(error["details"], [{"field": "hotelId", "issue": "must be a valid UUID"}])

    def test_valid_request_reaches_service_with_typed_values(self):
        hotel_id = uuid4()
        self.hotels.create.return_value = Hotel(id=hotel_id, name="Sea", city="Yalta",
                                                address="Sea st. 1", rating=Decimal("4.50"))
        status, headers, body = self.call("POST", "/api/v1/hotels", {
            "name": " Sea ", "city": "Yalta", "address": "Sea st. 1", "rating": 4.5})
        self.assertEqual(status, 201)
        self.assertEqual(headers["Location"], f"/api/v1/hotels/{hotel_id}")
        dto = self.hotels.create.call_args.args[0]
        self.assertEqual((dto.name, dto.rating), ("Sea", Decimal("4.5")))


class ErrorHandlingTests(ApiTestCase):
    def test_business_rule_violation_is_invalid_input(self):
        self.bookings.book.side_effect = ErrInvalidInput("Check-in cannot be in the past")
        error = self.assertError(self.call("POST", "/api/v1/bookings", {
            "roomId": str(uuid4()),
            "checkInDate": "2020-01-10", "checkOutDate": "2020-01-12"}), 400, "INVALID_INPUT")
        self.assertEqual(error["message"], "Check-in cannot be in the past")

    def test_missing_resource_and_unknown_path_are_404(self):
        self.hotels.get.side_effect = ErrNotFound("Record not found")
        self.assertError(self.call("GET", f"/api/v1/hotels/{uuid4()}"), 404, "NOT_FOUND")
        self.assertError(self.call("GET", "/api/v1/unknown"), 404, "NOT_FOUND")

    def test_conflict_is_409(self):
        self.bookings.cancel.side_effect = ErrConflict("Booking is already canceled")
        self.assertError(self.call("POST", f"/api/v1/bookings/{uuid4()}/cancel"), 409, "CONFLICT")

    def test_internal_error_is_hidden_from_client_and_logged_with_request_id(self):
        self.hotels.get.side_effect = RuntimeError('relation "hotels" does not exist')
        with self.assertLogs("api.errors", level="ERROR") as logs:
            status, headers, body = self.call("GET", f"/api/v1/hotels/{uuid4()}")
        error = self.assertError((status, headers, body), 500, "INTERNAL_ERROR")
        self.assertEqual(error["message"], "internal server error")
        self.assertNotIn("relation", json.dumps(body))
        record = logs.records[0]
        self.assertIn('relation "hotels" does not exist', record.getMessage())
        self.assertIsNotNone(record.exc_info)

    def test_framework_errors_use_the_same_format(self):
        self.assertError(self.call("PATCH", "/api/v1/hotels"), 405, "METHOD_NOT_ALLOWED")
        self.assertError(self.call("GET", "/api/v1/hotels/abc/rooms/x"), 404, "NOT_FOUND")
        self.assertError(self.call("POST", "/api/v1/hotels", raw=b"name=x",
                                   content_type="text/plain"), 415, "UNSUPPORTED_MEDIA_TYPE")

    def test_every_response_has_request_id(self):
        booking = Booking(id=uuid4(), user_id=uuid4(), room_id=uuid4(),
                          check_in_date=date(2027, 1, 10), check_out_date=date(2027, 1, 12),
                          total_cost=Decimal("200"))
        self.bookings.get.return_value = booking
        status, headers, _ = self.call("GET", f"/api/v1/bookings/{booking.id}")
        self.assertEqual(status, 200)
        UUID(headers["X-Request-ID"])
        status, headers, body = self.call("DELETE", f"/api/v1/hotels/{uuid4()}")
        self.assertEqual((status, body), (204, None))
        UUID(headers["X-Request-ID"])
        status, headers, _ = self.call("GET", "/health")
        self.assertEqual(status, 200)
        UUID(headers["X-Request-ID"])


if __name__ == "__main__":
    unittest.main()
