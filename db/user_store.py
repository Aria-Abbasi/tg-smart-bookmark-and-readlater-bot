"""User account persistence."""

from __future__ import annotations

from datetime import datetime

from db.database import Database
from db.models import User
from time_utils import to_iso, utc_now


class UserStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def ensure_user(
        self,
        user_id: int,
        username: str | None = None,
        first_name: str | None = None,
        now: datetime | None = None,
    ) -> User:
        timestamp = to_iso(now or utc_now())
        async with self._db.transaction() as connection:
            await connection.execute(
                """
                INSERT INTO users (user_id, username, first_name, created_at, digest_enabled)
                VALUES (?, ?, ?, ?, 1)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    first_name = excluded.first_name
                """,
                (user_id, username, first_name, timestamp),
            )
        user = await self.get(user_id)
        if user is None:
            raise RuntimeError("User could not be created")
        return user

    async def get(self, user_id: int) -> User | None:
        row = await self._db.fetch_one("SELECT * FROM users WHERE user_id = ?", (user_id,))
        return User.from_row(row) if row is not None else None

    async def set_digest_enabled(self, user_id: int, enabled: bool) -> User | None:
        async with self._db.transaction() as connection:
            await connection.execute(
                "UPDATE users SET digest_enabled = ? WHERE user_id = ?",
                (1 if enabled else 0, user_id),
            )
        return await self.get(user_id)

    async def list_digest_users(self) -> list[User]:
        rows = await self._db.fetch_all(
            "SELECT * FROM users WHERE digest_enabled = 1 ORDER BY user_id ASC"
        )
        return [User.from_row(row) for row in rows]

    async def count(self) -> int:
        row = await self._db.fetch_one("SELECT COUNT(*) AS total FROM users")
        return int(row["total"]) if row is not None else 0
