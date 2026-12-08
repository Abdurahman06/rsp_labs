from decimal import Decimal, InvalidOperation

from internal.domain.errors import ErrInvalidInput
from internal.domain.models import Hotel


class HotelService:
    """Hotel business operations. The repository is injected by the composition root.

    Field formats are validated by HTTP DTOs; the service keeps a minimal guard
    because it can also be called without HTTP (scripts, tests).
    """
    def __init__(self, hotels):
        self.hotels = hotels

    @staticmethod
    def _rating(rating) -> Decimal:
        try:
            rating = Decimal(str(rating))
        except (InvalidOperation, ValueError):
            raise ErrInvalidInput("rating must be a number") from None
        if not rating.is_finite() or not 0 <= rating <= 5:
            raise ErrInvalidInput("rating must be between 0 and 5")
        return rating

    @staticmethod
    def _require_text(*values):
        if not all(isinstance(v, str) and v.strip() for v in values):
            raise ErrInvalidInput("name, city and address are required")

    def create(self, data):
        self._require_text(data.name, data.city, data.address)
        return self.hotels.create(Hotel(name=data.name.strip(), city=data.city.strip(),
                                        address=data.address.strip(),
                                        rating=self._rating(data.rating),
                                        description=data.description))

    def get(self, hotel_id):
        return self.hotels.get_by_id(hotel_id)

    def list(self, limit=20, offset=0):
        if not 1 <= limit <= 100 or offset < 0:
            raise ErrInvalidInput("limit must be 1..100 and offset must be >= 0")
        return self.hotels.list(limit, offset)

    def update(self, hotel_id, data):
        """PUT semantics: every field is replaced by the value from the request."""
        hotel = self.get(hotel_id)
        self._require_text(data.name, data.city, data.address)
        hotel.name, hotel.city, hotel.address = data.name.strip(), data.city.strip(), data.address.strip()
        hotel.rating, hotel.description = self._rating(data.rating), data.description
        return self.hotels.update(hotel)

    def delete(self, hotel_id):
        self.get(hotel_id)
        self.hotels.delete(hotel_id)
