"""One-way adaptive password hashing (bcrypt with a random per-password salt)."""
import bcrypt


class BcryptHasher:
    def __init__(self, rounds: int = 12):
        self.rounds = rounds   # cost factor: 2^12 iterations, ~0.2 s per hash

    def hash(self, password: str) -> str:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(self.rounds)).decode("ascii")

    def verify(self, password: str, password_hash: str) -> bool:
        try:
            return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
        except ValueError:     # malformed stored hash: never authenticate
            return False
