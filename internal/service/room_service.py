from internal.domain.errors import ErrInvalidInput
from internal.domain.models import Room


class RoomService:
    """Rooms belong to a hotel: the hotel must exist before a room is added."""
    def __init__(self, hotels, rooms):
        self.hotels, self.rooms = hotels, rooms

    def create(self, hotel_id, data) -> Room:
        self.hotels.get_by_id(hotel_id)          # ErrNotFound -> 404 instead of an FK error
        return self.rooms.create(Room(
            hotel_id=hotel_id, room_number=data.roomNumber, category=data.category,
            price_per_night=data.pricePerNight, capacity=data.capacity, status=data.status))

    def list_by_hotel(self, hotel_id, limit=20, offset=0) -> list[Room]:
        if not 1 <= limit <= 100 or offset < 0:
            raise ErrInvalidInput("limit must be 1..100 and offset must be >= 0")
        self.hotels.get_by_id(hotel_id)
        return self.rooms.list_by_hotel(hotel_id, limit, offset)
