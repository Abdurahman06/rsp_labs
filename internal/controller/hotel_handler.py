"""Hotels and their rooms. Handlers only parse DTOs, call services and build responses;
every error is raised and converted by the central error handler."""
from internal.controller.dto import HotelRequest, ListQuery, RoomRequest, response_dto
from internal.controller.http import Request, Response, Router


class HotelHandler:
    def __init__(self, hotel_service, room_service):
        self.hotels, self.rooms = hotel_service, room_service

    def register(self, router: Router) -> None:
        router.add("GET", "/api/v1/hotels", self.list)
        router.add("POST", "/api/v1/hotels", self.create)
        router.add("GET", "/api/v1/hotels/{hotelId:uuid}", self.get)
        router.add("PUT", "/api/v1/hotels/{hotelId:uuid}", self.update)
        router.add("DELETE", "/api/v1/hotels/{hotelId:uuid}", self.delete)
        router.add("GET", "/api/v1/hotels/{hotelId:uuid}/rooms", self.list_rooms)
        router.add("POST", "/api/v1/hotels/{hotelId:uuid}/rooms", self.create_room)

    def list(self, request: Request) -> Response:
        query = request.query_params(ListQuery)
        return Response(200, response_dto(self.hotels.list(query.limit, query.offset)))

    def create(self, request: Request) -> Response:
        hotel = self.hotels.create(request.json(HotelRequest))
        return Response(201, response_dto(hotel), {"Location": f"/api/v1/hotels/{hotel.id}"})

    def get(self, request: Request) -> Response:
        return Response(200, response_dto(self.hotels.get(request.path_params["hotelId"])))

    def update(self, request: Request) -> Response:
        hotel = self.hotels.update(request.path_params["hotelId"], request.json(HotelRequest))
        return Response(200, response_dto(hotel))

    def delete(self, request: Request) -> Response:
        self.hotels.delete(request.path_params["hotelId"])
        return Response(204)

    def list_rooms(self, request: Request) -> Response:
        query = request.query_params(ListQuery)
        rooms = self.rooms.list_by_hotel(request.path_params["hotelId"], query.limit, query.offset)
        return Response(200, response_dto(rooms))

    def create_room(self, request: Request) -> Response:
        hotel_id = request.path_params["hotelId"]
        room = self.rooms.create(hotel_id, request.json(RoomRequest))
        return Response(201, response_dto(room), {"Location": f"/api/v1/hotels/{hotel_id}/rooms"})
