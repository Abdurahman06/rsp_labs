"""Bookings: creation, reading and cancellation."""
from internal.controller.dto import CreateBookingRequest, response_dto
from internal.controller.http import Request, Response, Router


class BookingHandler:
    def __init__(self, booking_service):
        self.bookings = booking_service

    def register(self, router: Router) -> None:
        router.add("POST", "/api/v1/bookings", self.create)
        router.add("GET", "/api/v1/bookings/{bookingId:uuid}", self.get)
        router.add("POST", "/api/v1/bookings/{bookingId:uuid}/cancel", self.cancel)

    def create(self, request: Request) -> Response:
        data = request.json(CreateBookingRequest)
        booking = self.bookings.book(data.userId, data.roomId, data.checkInDate, data.checkOutDate)
        return Response(201, response_dto(booking), {"Location": f"/api/v1/bookings/{booking.id}"})

    def get(self, request: Request) -> Response:
        return Response(200, response_dto(self.bookings.get(request.path_params["bookingId"])))

    def cancel(self, request: Request) -> Response:
        return Response(200, response_dto(self.bookings.cancel(request.path_params["bookingId"])))
