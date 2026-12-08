"""Bookings of the authenticated user. Ownership is checked by BookingService."""
from internal.controller.dto import CreateBookingRequest, ListQuery, response_dto
from internal.controller.http import AUTHENTICATED, Request, Response, Router


class BookingHandler:
    def __init__(self, booking_service):
        self.bookings = booking_service

    def register(self, router: Router) -> None:
        router.add("GET", "/api/v1/bookings", self.list, access=AUTHENTICATED)
        router.add("POST", "/api/v1/bookings", self.create, access=AUTHENTICATED)
        router.add("GET", "/api/v1/bookings/{bookingId:uuid}", self.get, access=AUTHENTICATED)
        router.add("POST", "/api/v1/bookings/{bookingId:uuid}/cancel", self.cancel,
                   access=AUTHENTICATED)

    def list(self, request: Request) -> Response:
        query = request.query_params(ListQuery)
        actor = request.state["principal"]
        return Response(200, response_dto(self.bookings.list(actor, query.limit, query.offset)))

    def create(self, request: Request) -> Response:
        data = request.json(CreateBookingRequest)
        actor = request.state["principal"]
        booking = self.bookings.book(actor.user_id, data.roomId, data.checkInDate, data.checkOutDate)
        return Response(201, response_dto(booking), {"Location": f"/api/v1/bookings/{booking.id}"})

    def get(self, request: Request) -> Response:
        booking = self.bookings.get(request.path_params["bookingId"], request.state["principal"])
        return Response(200, response_dto(booking))

    def cancel(self, request: Request) -> Response:
        booking = self.bookings.cancel(request.path_params["bookingId"], request.state["principal"])
        return Response(200, response_dto(booking))
