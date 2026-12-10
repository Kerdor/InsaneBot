from pathlib import Path

import aiosqlite


class Database:
    def __init__(self, path: str):
        self.path = Path(path)
        self.conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.execute("PRAGMA journal_mode=WAL")
        await self.conn.execute("PRAGMA foreign_keys=ON")
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS guild_settings (
                guild_id INTEGER PRIMARY KEY,
                log_channel_id INTEGER
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS mod_cases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                moderator_id INTEGER NOT NULL,
                action TEXT NOT NULL,
                reason TEXT,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        async with self.conn.execute("PRAGMA table_info(mod_cases)") as cur:
            columns = [row["name"] for row in await cur.fetchall()]
        if "extra" not in columns:
            await self.conn.execute("ALTER TABLE mod_cases ADD COLUMN extra TEXT")
        await self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_mod_cases_user ON mod_cases (guild_id, user_id)"
        )
        await self.conn.commit()

    async def add_case(
        self,
        guild_id: int,
        user_id: int,
        moderator_id: int,
        action: str,
        reason: str | None,
        extra: str | None = None,
    ) -> int:
        cur = await self.conn.execute(
            "INSERT INTO mod_cases (guild_id, user_id, moderator_id, action, reason, extra) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (guild_id, user_id, moderator_id, action, reason, extra),
        )
        await self.conn.commit()
        return cur.lastrowid

    async def get_cases(
        self, guild_id: int, user_id: int, limit: int = 8, offset: int = 0
    ):
        async with self.conn.execute(
            "SELECT * FROM mod_cases WHERE guild_id = ? AND user_id = ? "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            (guild_id, user_id, limit, offset),
        ) as cur:
            return await cur.fetchall()

    async def count_cases(self, guild_id: int, user_id: int) -> int:
        async with self.conn.execute(
            "SELECT COUNT(*) AS n FROM mod_cases WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        ) as cur:
            row = await cur.fetchone()
        return row["n"]

    async def get_case(self, guild_id: int, case_id: int):
        async with self.conn.execute(
            "SELECT * FROM mod_cases WHERE id = ? AND guild_id = ?",
            (case_id, guild_id),
        ) as cur:
            return await cur.fetchone()

    async def delete_case(self, guild_id: int, case_id: int) -> None:
        """Откат кейса, если само наказание не удалось."""
        await self.conn.execute(
            "DELETE FROM mod_cases WHERE id = ? AND guild_id = ?",
            (case_id, guild_id),
        )
        await self.conn.commit()

    async def count_by_action(self, guild_id: int, user_id: int) -> dict:
        """Счётчики по типам для шапки истории + число активных варнов."""
        async with self.conn.execute(
            "SELECT action, COUNT(*) AS n FROM mod_cases "
            "WHERE guild_id = ? AND user_id = ? GROUP BY action",
            (guild_id, user_id),
        ) as cur:
            rows = await cur.fetchall()
        stats = {row["action"]: row["n"] for row in rows}
        async with self.conn.execute(
            "SELECT COUNT(*) AS n FROM mod_cases WHERE guild_id = ? AND user_id = ? "
            "AND action = 'warn' AND active = 1",
            (guild_id, user_id),
        ) as cur:
            row = await cur.fetchone()
        stats["active_warns"] = row["n"]
        return stats

    async def get_active_warns(self, guild_id: int, user_id: int):
        async with self.conn.execute(
            "SELECT * FROM mod_cases WHERE guild_id = ? AND user_id = ? "
            "AND action = 'warn' AND active = 1 ORDER BY id DESC",
            (guild_id, user_id),
        ) as cur:
            return await cur.fetchall()

    async def deactivate_warn(self, guild_id: int, case_id: int) -> bool:
        cur = await self.conn.execute(
            "UPDATE mod_cases SET active = 0 "
            "WHERE id = ? AND guild_id = ? AND action = 'warn' AND active = 1",
            (case_id, guild_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def set_log_channel(self, guild_id: int, channel_id: int) -> None:
        await self.conn.execute(
            "INSERT INTO guild_settings (guild_id, log_channel_id) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET log_channel_id = excluded.log_channel_id",
            (guild_id, channel_id),
        )
        await self.conn.commit()

    async def get_log_channel(self, guild_id: int) -> int | None:
        async with self.conn.execute(
            "SELECT log_channel_id FROM guild_settings WHERE guild_id = ?",
            (guild_id,),
        ) as cur:
            row = await cur.fetchone()
        return row["log_channel_id"] if row else None

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()