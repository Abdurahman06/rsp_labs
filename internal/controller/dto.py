"""HTTP DTOs: the JSON contract with declarative validation rules (Pydantic).

Request DTOs forbid unknown fields (protection from mass assignment) and use the
strict mode, so "capacity": "5" or "capacity": 2.5 is a type error, not a silent
conversion. Every rule is at least as strict as the matching PostgreSQL constraint
from migrations/000001_init_schema.up.sql.
"""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from internal.domain.models import Booking, Hotel, Room


class RequestDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


def _text(max_length: int, min_length: int = 1):
    return Annotated[str, Field(min_length=min_length, max_length=max_length)]


class HotelRequest(RequestDTO):
    """Body of POST /hotels and PUT /hotels/{id} (PUT is a full replacement)."""
    name: _text(200)                       # VARCHAR(200), CHECK btrim(name) <> ''
    city: _text(100)                       # VARCHAR(100), CHECK btrim(city) <> ''
    address: _text(300)                    # VARCHAR(300), CHECK btrim(address) <> ''
    rating: Annotated[Decimal, Field(ge=0, le=5, max_digits=3, decimal_places=2)] = Decimal("0")
    description: _text(2000, min_length=0) = ""


class RoomRequest(RequestDTO):
    """Body of POST /hotels/{hotelId}/rooms."""
    roomNumber: _text(20)                                    # VARCHAR(20), not blank
    category: Literal["STANDARD", "LUXE", "SUITE"]           # CHECK category IN (...)
    pricePerNight: Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
    capacity: Annotated[int, Field(ge=1, le=20)]             # CHECK capacity > 0
    status: Literal["AVAILABLE", "OCCUPIED", "MAINTENANCE"] = "AVAILABLE"


class CreateBookingRequest(RequestDTO):
    """Body of POST /bookings. Date order is checked here; "not in the past" is a
    time-dependent business rule and stays in BookingService."""
    userId: UUID
    roomId: UUID
    checkInDate: date
    checkOutDate: date

    @field_validator("checkOutDate")
    @classmethod
    def check_period(cls, value: date, info: ValidationInfo) -> date:
        check_in = info.data.get("checkInDate")
        if check_in is not None and value <= check_in:
            raise ValueError("checkOutDate must be later than checkInDate")
        if check_in is not None and (value - check_in).days > 30:
            raise ValueError("stay must not exceed 30 nights")
        return value


class ListQuery(BaseModel):
    """Query string of list endpoints; values arrive as text, so lax conversion is used."""
    model_config = ConfigDict(extra="ignore")
    limit: Annotated[int, Field(ge=1, le=100)] = 20
    offset: Annotated[int, Field(ge=0, le=1_000_000)] = 0


def response_dto(value):
    """Map domain objects to public camelCase DTOs; never expose password_hash."""
    if isinstance(value, list):
        return [response_dto(item) for item in value]
    if isinstance(value, Hotel):
        return {"id": str(value.id), "name": value.name, "city": value.city,
                "address": value.address, "rating": float(value.rating),
                "description": value.description,
                "createdAt": value.created_at.isoformat() if value.created_at else None}
    if isinstance(value, Room):
        return {"id": str(value.id), "hotelId": str(value.hotel_id), "roomNumber": value.room_number,
                "category": value.category, "pricePerNight": float(value.price_per_night),
                "status": value.status, "capacity": value.capacity}
    if isinstance(value, Booking):
        return {"id": str(value.id), "userId": str(value.user_id), "roomId": str(value.room_id),
                "checkInDate": value.check_in_date.isoformat(),
                "checkOutDate": value.check_out_date.isoformat(),
                "totalCost": float(value.total_cost), "status": value.status}
    return value
