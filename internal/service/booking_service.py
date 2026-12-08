from datetime import date, datetime, timezone

from internal.domain.errors import ErrConflict, ErrForbidden, ErrInvalidInput
from internal.domain.models import Booking, Principal
from internal.repository.interfaces import UnitOfWork


class BookingService:
    def __init__(self, uow: UnitOfWork, clock=lambda: datetime.now(timezone.utc).date()):
        self.uow, self.clock = uow, clock

    def book(self, user_id, room_id, check_in: date, check_out: date) -> Booking:
        if type(check_in) is not date or type(check_out) is not date or check_out <= check_in:
            raise ErrInvalidInput("Check-out must be after check-in")
        if check_in < self.clock():
            raise ErrInvalidInput("Check-in cannot be in the past")
        if not user_id or not room_id:
            raise ErrInvalidInput("userId and roomId are required")
        with self.uow.transaction() as repos:
            # All bookings for this room use the same lock, including simultaneous requests.
            room = repos.rooms.get_for_update(room_id)
            repos.users.get_by_id(user_id)
            if room.status != "AVAILABLE":
                raise ErrConflict("Room is not available for booking")
            if repos.bookings.has_overlap(room_id, check_in, check_out):
                raise ErrConflict("Room is already booked for these dates")
            booking = repos.bookings.create(Booking(
                user_id=user_id, room_id=room_id,
                check_in_date=check_in, check_out_date=check_out,
                total_cost=room.price_per_night * (check_out - check_in).days,
            ))
        return booking

    @staticmethod
    def _ensure_access(booking: Booking, actor: Principal) -> None:
        """Ownership rule: a user sees and changes only own bookings; admin sees all."""
        if not actor.is_admin and booking.user_id != actor.user_id:
            raise ErrForbidden("access denied to another user's booking")

    def get(self, booking_id, actor: Principal) -> Booking:
        with self.uow.transaction() as repos:
            booking = repos.bookings.get_by_id(booking_id)
        self._ensure_access(booking, actor)
        return booking

    def list(self, actor: Principal, limit=20, offset=0) -> list[Booking]:
        if not 1 <= limit <= 100 or offset < 0:
            raise ErrInvalidInput("limit must be 1..100 and offset must be >= 0")
        with self.uow.transaction() as repos:
            if actor.is_admin:
                return repos.bookings.list(limit, offset)
            return repos.bookings.list_by_user(actor.user_id, limit, offset)

    def cancel(self, booking_id, actor: Principal) -> Booking:
        with self.uow.transaction() as repos:
            booking = repos.bookings.get_by_id(booking_id)
            self._ensure_access(booking, actor)
            if booking.status == "CANCELED":
                raise ErrConflict("Booking is already canceled")
            booking.status = "CANCELED"
            return repos.bookings.update(booking)
