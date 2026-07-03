"""
Infrastructure Adapter: Bcrypt Password Hasher
Implements IPasswordHasher. bcrypt is the industry standard for
password hashing due to its adaptive work factor (slows brute-force over time).
"""
import bcrypt
from app.application.ports.password_hasher import IPasswordHasher


class BcryptPasswordHasher(IPasswordHasher):
    def __init__(self, rounds: int = 12) -> None:
        self._rounds = rounds  # cost factor; increase as hardware improves

    async def hash(self, plain: str) -> str:
        salt = bcrypt.gensalt(rounds=self._rounds)
        return bcrypt.hashpw(plain.encode(), salt).decode()

    async def verify(self, plain: str, hashed: str) -> bool:
        return bcrypt.checkpw(plain.encode(), hashed.encode())
