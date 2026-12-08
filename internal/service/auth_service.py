"""Registration, login and administrator bootstrap. Knows nothing about HTTP."""
import logging

from internal.domain.errors import ErrAlreadyExists, ErrNotFound, ErrUnauthorized
from internal.domain.models import ROLE_ADMIN, ROLE_USER, User

LOG = logging.getLogger(__name__)
INVALID_CREDENTIALS = "invalid email or password"


class AuthService:
    def __init__(self, users, hasher, tokens):
        self.users, self.hasher, self.tokens = users, hasher, tokens
        # Verifying against a dummy hash keeps the response time the same
        # whether the email exists or not (no account enumeration by timing).
        self._dummy_hash = hasher.hash("dummy-password-for-timing")

    def register(self, full_name: str, email: str, password: str, phone: str | None = None,
                 role: str = ROLE_USER) -> User:
        email = email.strip().lower()
        if self._exists(email):
            raise ErrAlreadyExists("email is already registered")
        # A concurrent duplicate is still stopped by UNIQUE(email) -> ErrAlreadyExists -> 409.
        return self.users.create(User(full_name=full_name, email=email, phone=phone, role=role,
                                      password_hash=self.hasher.hash(password)))

    def login(self, email: str, password: str) -> tuple[str, int]:
        try:
            user = self.users.get_by_email(email.strip().lower())
        except ErrNotFound:
            self.hasher.verify(password, self._dummy_hash)
            raise ErrUnauthorized(INVALID_CREDENTIALS) from None
        if not self.hasher.verify(password, user.password_hash):
            raise ErrUnauthorized(INVALID_CREDENTIALS)
        return self.tokens.issue(user.id, user.role), self.tokens.ttl_seconds

    def get_user(self, user_id) -> User:
        return self.users.get_by_id(user_id)

    def ensure_admin(self, email: str, password: str) -> None:
        """Create the administrator from ADMIN_EMAIL/ADMIN_PASSWORD if it does not exist yet."""
        if self._exists(email.strip().lower()):
            LOG.info("Administrator account already exists")
            return
        self.register("Administrator", email, password, role=ROLE_ADMIN)
        LOG.info("Administrator account created from ADMIN_EMAIL")

    def _exists(self, email: str) -> bool:
        try:
            self.users.get_by_email(email)
            return True
        except ErrNotFound:
            return False
