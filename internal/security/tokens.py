"""Issue and verify signed JWT access tokens (HS256, RFC 7519)."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt

from internal.domain.errors import ErrUnauthorized
from internal.domain.models import ROLE_ADMIN, ROLE_USER, Principal

ALGORITHM = "HS256"
ISSUER = "city-hotels-api"


class JwtProvider:
    def __init__(self, secret: str, ttl_seconds: int, clock=lambda: datetime.now(timezone.utc)):
        self._secret, self.ttl_seconds, self._clock = secret, ttl_seconds, clock

    def issue(self, user_id: UUID, role: str) -> str:
        now = self._clock()
        claims = {"sub": str(user_id), "role": role, "iss": ISSUER,
                  "iat": int(now.timestamp()),
                  "exp": int((now + timedelta(seconds=self.ttl_seconds)).timestamp())}
        return jwt.encode(claims, self._secret, algorithm=ALGORITHM)

    def parse(self, token: str) -> Principal:
        """Check signature, algorithm, issuer and expiry; any failure is 401."""
        try:
            claims = jwt.decode(token, self._secret, algorithms=[ALGORITHM], issuer=ISSUER,
                                options={"require": ["sub", "role", "iat", "exp", "iss"]})
            role = claims["role"]
            if role not in (ROLE_USER, ROLE_ADMIN):
                raise ValueError("unknown role")
            return Principal(user_id=UUID(claims["sub"]), role=role)
        except (jwt.PyJWTError, ValueError, TypeError):
            raise ErrUnauthorized("invalid or expired token") from None
