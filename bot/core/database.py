import json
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
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS log_forums (
                guild_id INTEGER PRIMARY KEY,
                forum_id INTEGER NOT NULL
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS log_threads (
                guild_id INTEGER NOT NULL,
                category TEXT NOT NULL,
                thread_id INTEGER NOT NULL,
                PRIMARY KEY (guild_id, category)
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS name_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                value TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        await self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_name_history_user "
            "ON name_history (guild_id, user_id, kind)"
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS log_ignored_channels (
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                PRIMARY KEY (guild_id, channel_id)
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS stored_messages (
                message_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                author_id INTEGER NOT NULL,
                content TEXT NOT NULL,
                attachments TEXT,
                created_ts INTEGER NOT NULL
            )
            """
        )
        await self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_stored_messages_ts ON stored_messages (created_ts)"
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS log_perm_overrides (
                guild_id INTEGER NOT NULL,
                perm TEXT NOT NULL,
                dangerous INTEGER NOT NULL,
                PRIMARY KEY (guild_id, perm)
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS log_watched_roles (
                guild_id INTEGER NOT NULL,
                role_id INTEGER NOT NULL,
                PRIMARY KEY (guild_id, role_id)
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS log_disabled (
                guild_id INTEGER NOT NULL,
                key TEXT NOT NULL,
                PRIMARY KEY (guild_id, key)
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS log_voice_ignored (
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                PRIMARY KEY (guild_id, channel_id)
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS voice_daily (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                day TEXT NOT NULL,
                minutes INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (guild_id, user_id, day)
            )
            """
        )
        await self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_voice_daily_day ON voice_daily (guild_id, day)"
        )
        # веса минут: minutes = обычные, solo/deaf/listen = реальное время по видам,
        # points = засчитанное в сотых долях минуты (вес применяется в момент записи)
        async with self.conn.execute("PRAGMA table_info(voice_daily)") as cur:
            columns = [row["name"] for row in await cur.fetchall()]
        if "points" not in columns:
            await self.conn.commit()
            await self.conn.execute("BEGIN")  # колонки и перенос старых минут: всё или ничего
            for column in ("solo", "deaf", "listen", "points"):
                await self.conn.execute(
                    f"ALTER TABLE voice_daily ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0"
                )
            await self.conn.execute("UPDATE voice_daily SET points = minutes * 100")
            await self.conn.commit()
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS voice_weights (
                guild_id INTEGER PRIMARY KEY,
                solo INTEGER NOT NULL,
                deaf INTEGER NOT NULL,
                listen INTEGER NOT NULL
            )
            """
        )
        # то же по каналам; channel_id 0 = все личные комнаты (они временные)
        for table, fields in (
            ("voice_channel_daily", "points INTEGER NOT NULL, real INTEGER NOT NULL"),
            ("message_channel_daily", "count INTEGER NOT NULL"),
        ):
            await self.conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {table} (
                    guild_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    day TEXT NOT NULL,
                    {fields},
                    PRIMARY KEY (guild_id, day, channel_id, user_id)
                )
                """
            )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS emoji_daily (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                day TEXT NOT NULL,
                emoji TEXT NOT NULL,
                count INTEGER NOT NULL,
                PRIMARY KEY (guild_id, day, emoji, user_id)
            )
            """
        )
        # XP в сотых долях. При создании таблицы старое время в голосе идёт в зачёт (10 XP за минуту)
        async with self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'user_xp'"
        ) as cur:
            has_xp = await cur.fetchone() is not None
        if not has_xp:
            await self.conn.commit()
            await self.conn.execute("BEGIN")  # таблица и перенос: всё или ничего
            await self.conn.execute(
                """
                CREATE TABLE user_xp (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    xp INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, user_id)
                )
                """
            )
            await self.conn.execute(
                """
                INSERT INTO user_xp (guild_id, user_id, xp)
                SELECT guild_id, user_id, SUM(points) * 10 FROM voice_daily
                GROUP BY guild_id, user_id
                """
            )
            await self.conn.commit()
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS profile_style (
                user_id INTEGER PRIMARY KEY,
                style TEXT NOT NULL,
                color TEXT NOT NULL
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS xp_config (
                guild_id INTEGER PRIMARY KEY,
                voice INTEGER NOT NULL,
                message INTEGER NOT NULL
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS message_daily (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                day TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (guild_id, user_id, day)
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS voice_rating_ignored (
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                PRIMARY KEY (guild_id, channel_id)
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS top_panels (
                guild_id INTEGER NOT NULL,
                board TEXT NOT NULL,
                channel_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                PRIMARY KEY (guild_id, board)
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ticket_config (
                guild_id INTEGER PRIMARY KEY,
                channel_id INTEGER,
                message_id INTEGER,
                role_id INTEGER
            )
            """
        )
        async with self.conn.execute("PRAGMA table_info(ticket_config)") as cur:
            columns = [row["name"] for row in await cur.fetchall()]
        if "threads_channel_id" not in columns:
            await self.conn.execute("ALTER TABLE ticket_config ADD COLUMN threads_channel_id INTEGER")
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                thread_id INTEGER,
                topic TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                closed_by INTEGER,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                closed_at TEXT
            )
            """
        )
        await self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_tickets_thread ON tickets (thread_id)"
        )
        await self.conn.execute(
            "CREATE TABLE IF NOT EXISTS appeal_config (guild_id INTEGER PRIMARY KEY, channel_id INTEGER)"
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS appeals (
                guild_id INTEGER NOT NULL,
                case_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                text TEXT NOT NULL,
                dm_message_id INTEGER,
                status TEXT NOT NULL DEFAULT 'pending',
                decided_by INTEGER,
                comment TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (guild_id, case_id)
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS voice_room_config (
                guild_id INTEGER PRIMARY KEY,
                trigger_id INTEGER
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS voice_rooms (
                channel_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                owner_id INTEGER NOT NULL,
                locked INTEGER NOT NULL DEFAULT 1,
                message_id INTEGER
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS voice_room_members (
                channel_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                PRIMARY KEY (channel_id, user_id, kind)
            )
            """
        )
        await self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS voice_presets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                room_name TEXT NOT NULL,
                user_limit INTEGER NOT NULL,
                is_open INTEGER NOT NULL,
                lists TEXT NOT NULL,
                is_main INTEGER NOT NULL DEFAULT 0,
                UNIQUE (guild_id, user_id, name)
            )
            """
        )
        for table, column in (("voice_rooms", "hidden"), ("voice_presets", "is_hidden")):
            async with self.conn.execute(f"PRAGMA table_info({table})") as cur:
                columns = {row["name"] for row in await cur.fetchall()}
            if column not in columns:  # имена заданы прямо здесь, не от пользователя
                await self.conn.execute(
                    f"ALTER TABLE {table} ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0"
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

    async def set_log_forum(self, guild_id: int, forum_id: int) -> None:
        await self.conn.execute(
            "INSERT INTO log_forums (guild_id, forum_id) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET forum_id = excluded.forum_id",
            (guild_id, forum_id),
        )
        await self.conn.commit()

    async def get_log_forum(self, guild_id: int) -> int | None:
        async with self.conn.execute(
            "SELECT forum_id FROM log_forums WHERE guild_id = ?", (guild_id,)
        ) as cur:
            row = await cur.fetchone()
        return row["forum_id"] if row else None

    async def set_log_thread(self, guild_id: int, category: str, thread_id: int) -> None:
        await self.conn.execute(
            "INSERT INTO log_threads (guild_id, category, thread_id) VALUES (?, ?, ?) "
            "ON CONFLICT(guild_id, category) DO UPDATE SET thread_id = excluded.thread_id",
            (guild_id, category, thread_id),
        )
        await self.conn.commit()

    async def get_log_thread(self, guild_id: int, category: str) -> int | None:
        async with self.conn.execute(
            "SELECT thread_id FROM log_threads WHERE guild_id = ? AND category = ?",
            (guild_id, category),
        ) as cur:
            row = await cur.fetchone()
        return row["thread_id"] if row else None

    async def get_log_threads(self, guild_id: int) -> dict:
        async with self.conn.execute(
            "SELECT category, thread_id FROM log_threads WHERE guild_id = ?", (guild_id,)
        ) as cur:
            rows = await cur.fetchall()
        return {row["category"]: row["thread_id"] for row in rows}

    async def delete_log_thread(self, guild_id: int, category: str) -> None:
        await self.conn.execute(
            "DELETE FROM log_threads WHERE guild_id = ? AND category = ?",
            (guild_id, category),
        )
        await self.conn.commit()

    async def clear_log_threads(self, guild_id: int) -> None:
        await self.conn.execute(
            "DELETE FROM log_threads WHERE guild_id = ?", (guild_id,)
        )
        await self.conn.commit()

    async def add_name(
        self, guild_id: int, user_id: int, kind: str, value: str | None, seed: bool = False
    ) -> None:
        """kind: nick / display / username. seed=True: значение известно, а дата нет."""
        if seed:
            await self.conn.execute(
                "INSERT INTO name_history (guild_id, user_id, kind, value, created_at) "
                "VALUES (?, ?, ?, ?, NULL)",
                (guild_id, user_id, kind, value),
            )
        else:
            await self.conn.execute(
                "INSERT INTO name_history (guild_id, user_id, kind, value) VALUES (?, ?, ?, ?)",
                (guild_id, user_id, kind, value),
            )
        # храним последние 50 значений каждого типа, чтобы таблица не росла бесконечно
        await self.conn.execute(
            "DELETE FROM name_history WHERE guild_id = ? AND user_id = ? AND kind = ? "
            "AND id NOT IN (SELECT id FROM name_history WHERE guild_id = ? AND user_id = ? "
            "AND kind = ? ORDER BY id DESC LIMIT 50)",
            (guild_id, user_id, kind, guild_id, user_id, kind),
        )
        await self.conn.commit()

    async def get_last_name(self, guild_id: int, user_id: int, kind: str):
        async with self.conn.execute(
            "SELECT * FROM name_history WHERE guild_id = ? AND user_id = ? AND kind = ? "
            "ORDER BY id DESC LIMIT 1",
            (guild_id, user_id, kind),
        ) as cur:
            return await cur.fetchone()

    async def get_names(self, guild_id: int, user_id: int, kind: str, limit: int = 10):
        async with self.conn.execute(
            "SELECT * FROM name_history WHERE guild_id = ? AND user_id = ? AND kind = ? "
            "ORDER BY id DESC LIMIT ?",
            (guild_id, user_id, kind, limit),
        ) as cur:
            return await cur.fetchall()

    async def add_ignored_channel(self, guild_id: int, channel_id: int) -> None:
        await self.conn.execute(
            "INSERT OR IGNORE INTO log_ignored_channels (guild_id, channel_id) VALUES (?, ?)",
            (guild_id, channel_id),
        )
        await self.conn.commit()

    async def remove_ignored_channel(self, guild_id: int, channel_id: int) -> bool:
        cur = await self.conn.execute(
            "DELETE FROM log_ignored_channels WHERE guild_id = ? AND channel_id = ?",
            (guild_id, channel_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def get_ignored_channels(self, guild_id: int) -> set[int]:
        async with self.conn.execute(
            "SELECT channel_id FROM log_ignored_channels WHERE guild_id = ?", (guild_id,)
        ) as cur:
            rows = await cur.fetchall()
        return {row["channel_id"] for row in rows}

    async def add_stored_messages(self, rows: list[dict]) -> None:
        await self.conn.executemany(
            "INSERT OR REPLACE INTO stored_messages "
            "(message_id, guild_id, channel_id, author_id, content, attachments, created_ts) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    r["message_id"], r["guild_id"], r["channel_id"], r["author_id"],
                    r["content"], r["attachments"], r["created_ts"],
                )
                for r in rows
            ],
        )
        await self.conn.commit()

    async def get_stored_message(self, message_id: int):
        async with self.conn.execute(
            "SELECT * FROM stored_messages WHERE message_id = ?", (message_id,)
        ) as cur:
            return await cur.fetchone()

    async def update_stored_message(self, message_id: int, content: str) -> None:
        await self.conn.execute(
            "UPDATE stored_messages SET content = ? WHERE message_id = ?",
            (content, message_id),
        )
        await self.conn.commit()

    async def delete_stored_messages(self, message_ids: list[int]) -> None:
        ids = list(message_ids)
        for i in range(0, len(ids), 500):  # лимит SQLite на число параметров
            chunk = ids[i : i + 500]
            marks = ",".join("?" * len(chunk))  # в запрос попадают только знаки ?
            await self.conn.execute(
                f"DELETE FROM stored_messages WHERE message_id IN ({marks})", chunk
            )
        await self.conn.commit()

    async def purge_stored_messages(self, older_than_ts: int) -> int:
        cur = await self.conn.execute(
            "DELETE FROM stored_messages WHERE created_ts < ?", (older_than_ts,)
        )
        await self.conn.commit()
        return cur.rowcount

    async def get_perm_overrides(self, guild_id: int) -> dict[str, bool]:
        """Отличия от списка опасных прав по умолчанию: {право: True (добавлено) / False (убрано)}."""
        async with self.conn.execute(
            "SELECT perm, dangerous FROM log_perm_overrides WHERE guild_id = ?", (guild_id,)
        ) as cur:
            rows = await cur.fetchall()
        return {row["perm"]: bool(row["dangerous"]) for row in rows}

    async def set_perm_override(self, guild_id: int, perm: str, dangerous: bool) -> None:
        await self.conn.execute(
            "INSERT INTO log_perm_overrides (guild_id, perm, dangerous) VALUES (?, ?, ?) "
            "ON CONFLICT(guild_id, perm) DO UPDATE SET dangerous = excluded.dangerous",
            (guild_id, perm, int(dangerous)),
        )
        await self.conn.commit()

    async def delete_perm_override(self, guild_id: int, perm: str) -> None:
        await self.conn.execute(
            "DELETE FROM log_perm_overrides WHERE guild_id = ? AND perm = ?", (guild_id, perm)
        )
        await self.conn.commit()

    async def clear_perm_overrides(self, guild_id: int) -> None:
        await self.conn.execute("DELETE FROM log_perm_overrides WHERE guild_id = ?", (guild_id,))
        await self.conn.commit()

    async def add_watched_role(self, guild_id: int, role_id: int) -> None:
        await self.conn.execute(
            "INSERT OR IGNORE INTO log_watched_roles (guild_id, role_id) VALUES (?, ?)",
            (guild_id, role_id),
        )
        await self.conn.commit()

    async def remove_watched_role(self, guild_id: int, role_id: int) -> bool:
        cur = await self.conn.execute(
            "DELETE FROM log_watched_roles WHERE guild_id = ? AND role_id = ?",
            (guild_id, role_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def get_watched_roles(self, guild_id: int) -> set[int]:
        async with self.conn.execute(
            "SELECT role_id FROM log_watched_roles WHERE guild_id = ?", (guild_id,)
        ) as cur:
            rows = await cur.fetchall()
        return {row["role_id"] for row in rows}

    async def get_disabled_logs(self, guild_id: int) -> set[str]:
        """Выключенные пункты логов: ключи категорий ('voice') и событий ('voice.session')."""
        async with self.conn.execute(
            "SELECT key FROM log_disabled WHERE guild_id = ?", (guild_id,)
        ) as cur:
            rows = await cur.fetchall()
        return {row["key"] for row in rows}

    async def add_disabled_log(self, guild_id: int, key: str) -> None:
        await self.conn.execute(
            "INSERT OR IGNORE INTO log_disabled (guild_id, key) VALUES (?, ?)", (guild_id, key)
        )
        await self.conn.commit()

    async def remove_disabled_log(self, guild_id: int, key: str) -> bool:
        cur = await self.conn.execute(
            "DELETE FROM log_disabled WHERE guild_id = ? AND key = ?", (guild_id, key)
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def add_voice_ignored(self, guild_id: int, channel_id: int) -> None:
        await self.conn.execute(
            "INSERT OR IGNORE INTO log_voice_ignored (guild_id, channel_id) VALUES (?, ?)",
            (guild_id, channel_id),
        )
        await self.conn.commit()

    async def remove_voice_ignored(self, guild_id: int, channel_id: int) -> bool:
        cur = await self.conn.execute(
            "DELETE FROM log_voice_ignored WHERE guild_id = ? AND channel_id = ?",
            (guild_id, channel_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def get_voice_ignored(self, guild_id: int) -> set[int]:
        async with self.conn.execute(
            "SELECT channel_id FROM log_voice_ignored WHERE guild_id = ?", (guild_id,)
        ) as cur:
            rows = await cur.fetchall()
        return {row["channel_id"] for row in rows}

    # ---------- рейтинг по голосу ----------

    async def add_voice_minutes(self, rows: list[tuple], channel_rows: list[tuple]) -> None:
        """Строки (guild_id, user_id, day, minutes, solo, deaf, listen, points) прибавляются к дню."""
        await self.conn.executemany(
            """
            INSERT INTO voice_daily (guild_id, user_id, day, minutes, solo, deaf, listen, points)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (guild_id, user_id, day) DO UPDATE SET
                minutes = minutes + excluded.minutes,
                solo = solo + excluded.solo,
                deaf = deaf + excluded.deaf,
                listen = listen + excluded.listen,
                points = points + excluded.points
            """,
            rows,
        )
        # (guild_id, channel_id, user_id, day, points): по каналам, real = одна минута
        await self.conn.executemany(
            """
            INSERT INTO voice_channel_daily (guild_id, channel_id, user_id, day, points, real)
            VALUES (?, ?, ?, ?, ?, 1)
            ON CONFLICT (guild_id, day, channel_id, user_id) DO UPDATE SET
                points = points + excluded.points, real = real + 1
            """,
            channel_rows,
        )
        await self.conn.commit()

    async def get_voice_totals(
        self, guild_id: int, user_id: int, today: str, week: str, month: str
    ) -> dict[str, int]:
        """Засчитанные минуты по периодам и "real": всё реальное время в голосе."""
        async with self.conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN day >= ? THEN points END), 0) / 100 AS today,
                COALESCE(SUM(CASE WHEN day >= ? THEN points END), 0) / 100 AS week,
                COALESCE(SUM(CASE WHEN day >= ? THEN points END), 0) / 100 AS month,
                COALESCE(SUM(points), 0) / 100 AS total,
                COALESCE(SUM(minutes + solo + deaf + listen), 0) AS real
            FROM voice_daily WHERE guild_id = ? AND user_id = ?
            """,
            (today, week, month, guild_id, user_id),
        ) as cur:
            row = await cur.fetchone()
        return {key: row[key] for key in ("today", "week", "month", "total", "real")}

    async def get_voice_ranking(self, guild_id: int, since_day: str | None) -> list[tuple[int, int]]:
        """[(user_id, засчитанные минуты)] по убыванию; since_day: с даты, None = всё время."""
        async with self.conn.execute(
            """
            SELECT user_id, SUM(points) AS total FROM voice_daily
            WHERE guild_id = ? AND day >= ?
            GROUP BY user_id HAVING total >= 100
            ORDER BY total DESC, user_id
            """,
            (guild_id, since_day or ""),
        ) as cur:
            rows = await cur.fetchall()
        return [(row["user_id"], row["total"] // 100) for row in rows]

    async def get_voice_weights(self, guild_id: int) -> tuple[int, int, int] | None:
        """(solo, deaf, listen) в сотых долях или None, если не меняли."""
        async with self.conn.execute(
            "SELECT solo, deaf, listen FROM voice_weights WHERE guild_id = ?", (guild_id,)
        ) as cur:
            row = await cur.fetchone()
        return (row["solo"], row["deaf"], row["listen"]) if row else None

    async def set_voice_weights(self, guild_id: int, solo: int, deaf: int, listen: int) -> None:
        await self.conn.execute(
            """
            INSERT INTO voice_weights (guild_id, solo, deaf, listen) VALUES (?, ?, ?, ?)
            ON CONFLICT (guild_id) DO UPDATE SET
                solo = excluded.solo, deaf = excluded.deaf, listen = excluded.listen
            """,
            (guild_id, solo, deaf, listen),
        )
        await self.conn.commit()

    # ---------- XP и уровни ----------

    async def add_xp(self, rows: list[tuple[int, int, int]]) -> None:
        """Строки (guild_id, user_id, XP в сотых долях)."""
        await self.conn.executemany(
            """
            INSERT INTO user_xp (guild_id, user_id, xp) VALUES (?, ?, ?)
            ON CONFLICT (guild_id, user_id) DO UPDATE SET xp = xp + excluded.xp
            """,
            rows,
        )
        await self.conn.commit()

    async def get_xp(self, guild_id: int, user_id: int) -> int:
        """Целые XP участника."""
        async with self.conn.execute(
            "SELECT xp FROM user_xp WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
        ) as cur:
            row = await cur.fetchone()
        return row["xp"] // 100 if row else 0

    async def get_xp_above(self, guild_id: int, user_id: int) -> list[int] | None:
        """ID тех, у кого XP больше. None, если у самого участника XP ещё нет."""
        async with self.conn.execute(
            "SELECT xp FROM user_xp WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
        ) as cur:
            mine = await cur.fetchone()
        if mine is None:
            return None
        async with self.conn.execute(
            "SELECT user_id FROM user_xp WHERE guild_id = ? AND xp > ?", (guild_id, mine["xp"])
        ) as cur:
            return [row["user_id"] for row in await cur.fetchall()]

    async def get_profile_style(self, user_id: int) -> tuple[str, str] | None:
        async with self.conn.execute(
            "SELECT style, color FROM profile_style WHERE user_id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
        return (row["style"], row["color"]) if row else None

    async def set_profile_style(self, user_id: int, style: str, color: str) -> None:
        await self.conn.execute(
            """
            INSERT INTO profile_style (user_id, style, color) VALUES (?, ?, ?)
            ON CONFLICT (user_id) DO UPDATE SET style = excluded.style, color = excluded.color
            """,
            (user_id, style, color),
        )
        await self.conn.commit()

    async def get_xp_rates(self, guild_id: int) -> tuple[int, int] | None:
        async with self.conn.execute(
            "SELECT voice, message FROM xp_config WHERE guild_id = ?", (guild_id,)
        ) as cur:
            row = await cur.fetchone()
        return (row["voice"], row["message"]) if row else None

    async def set_xp_rates(self, guild_id: int, voice: int, message: int) -> None:
        await self.conn.execute(
            """
            INSERT INTO xp_config (guild_id, voice, message) VALUES (?, ?, ?)
            ON CONFLICT (guild_id) DO UPDATE SET voice = excluded.voice, message = excluded.message
            """,
            (guild_id, voice, message),
        )
        await self.conn.commit()

    # ---------- счётчик сообщений ----------

    async def add_message_count(
        self, guild_id: int, user_id: int, day: str, channel_id: int, emojis: list[str]
    ) -> None:
        await self.conn.execute(
            """
            INSERT INTO message_daily (guild_id, user_id, day, count) VALUES (?, ?, ?, 1)
            ON CONFLICT (guild_id, user_id, day) DO UPDATE SET count = count + 1
            """,
            (guild_id, user_id, day),
        )
        await self.conn.execute(
            """
            INSERT INTO message_channel_daily (guild_id, channel_id, user_id, day, count)
            VALUES (?, ?, ?, ?, 1)
            ON CONFLICT (guild_id, day, channel_id, user_id) DO UPDATE SET count = count + 1
            """,
            (guild_id, channel_id, user_id, day),
        )
        await self.conn.executemany(
            """
            INSERT INTO emoji_daily (guild_id, user_id, day, emoji, count) VALUES (?, ?, ?, ?, 1)
            ON CONFLICT (guild_id, day, emoji, user_id) DO UPDATE SET count = count + 1
            """,
            [(guild_id, user_id, day, emoji) for emoji in emojis],
        )
        await self.conn.commit()

    async def get_message_totals(
        self, guild_id: int, user_id: int, today: str, week: str, month: str
    ) -> dict[str, int]:
        async with self.conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN day >= ? THEN count END), 0) AS today,
                COALESCE(SUM(CASE WHEN day >= ? THEN count END), 0) AS week,
                COALESCE(SUM(CASE WHEN day >= ? THEN count END), 0) AS month,
                COALESCE(SUM(count), 0) AS total
            FROM message_daily WHERE guild_id = ? AND user_id = ?
            """,
            (today, week, month, guild_id, user_id),
        ) as cur:
            row = await cur.fetchone()
        return {key: row[key] for key in ("today", "week", "month", "total")}

    async def add_rating_ignored(self, guild_id: int, channel_id: int) -> None:
        await self.conn.execute(
            "INSERT OR IGNORE INTO voice_rating_ignored (guild_id, channel_id) VALUES (?, ?)",
            (guild_id, channel_id),
        )
        await self.conn.commit()

    async def remove_rating_ignored(self, guild_id: int, channel_id: int) -> bool:
        cur = await self.conn.execute(
            "DELETE FROM voice_rating_ignored WHERE guild_id = ? AND channel_id = ?",
            (guild_id, channel_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def get_rating_ignored(self, guild_id: int) -> set[int]:
        async with self.conn.execute(
            "SELECT channel_id FROM voice_rating_ignored WHERE guild_id = ?", (guild_id,)
        ) as cur:
            rows = await cur.fetchall()
        return {row["channel_id"] for row in rows}

    # ---------- витрина рейтинга ----------

    async def set_top_panel(self, guild_id: int, board: str, channel_id: int, message_id: int) -> None:
        await self.conn.execute(
            """
            INSERT INTO top_panels (guild_id, board, channel_id, message_id) VALUES (?, ?, ?, ?)
            ON CONFLICT (guild_id, board) DO UPDATE
            SET channel_id = excluded.channel_id, message_id = excluded.message_id
            """,
            (guild_id, board, channel_id, message_id),
        )
        await self.conn.commit()

    async def get_top_panel(self, guild_id: int, board: str) -> tuple[int, int] | None:
        """(channel_id, message_id) или None."""
        async with self.conn.execute(
            "SELECT channel_id, message_id FROM top_panels WHERE guild_id = ? AND board = ?",
            (guild_id, board),
        ) as cur:
            row = await cur.fetchone()
        return (row["channel_id"], row["message_id"]) if row else None

    async def get_top_panels(self, board: str) -> list[tuple[int, int, int]]:
        """[(guild_id, channel_id, message_id)] по всем серверам."""
        async with self.conn.execute(
            "SELECT guild_id, channel_id, message_id FROM top_panels WHERE board = ?", (board,)
        ) as cur:
            rows = await cur.fetchall()
        return [(r["guild_id"], r["channel_id"], r["message_id"]) for r in rows]

    async def delete_top_panel(self, guild_id: int, board: str) -> None:
        await self.conn.execute(
            "DELETE FROM top_panels WHERE guild_id = ? AND board = ?", (guild_id, board)
        )
        await self.conn.commit()

    # ---------- тикеты ----------

    async def get_ticket_config(self, guild_id: int):
        async with self.conn.execute(
            "SELECT * FROM ticket_config WHERE guild_id = ?", (guild_id,)
        ) as cur:
            return await cur.fetchone()

    async def set_ticket_panel(self, guild_id: int, channel_id: int | None, message_id: int | None) -> None:
        await self.conn.execute(
            "INSERT INTO ticket_config (guild_id, channel_id, message_id) VALUES (?, ?, ?) "
            "ON CONFLICT (guild_id) DO UPDATE SET "
            "channel_id = excluded.channel_id, message_id = excluded.message_id",
            (guild_id, channel_id, message_id),
        )
        await self.conn.commit()

    async def set_ticket_role(self, guild_id: int, role_id: int) -> None:
        await self.conn.execute(
            "INSERT INTO ticket_config (guild_id, role_id) VALUES (?, ?) "
            "ON CONFLICT (guild_id) DO UPDATE SET role_id = excluded.role_id",
            (guild_id, role_id),
        )
        await self.conn.commit()

    async def set_ticket_threads_channel(self, guild_id: int, channel_id: int) -> None:
        await self.conn.execute(
            "INSERT INTO ticket_config (guild_id, threads_channel_id) VALUES (?, ?) "
            "ON CONFLICT (guild_id) DO UPDATE SET threads_channel_id = excluded.threads_channel_id",
            (guild_id, channel_id),
        )
        await self.conn.commit()

    async def add_ticket(self, guild_id: int, user_id: int, topic: str) -> int:
        cur = await self.conn.execute(
            "INSERT INTO tickets (guild_id, user_id, topic) VALUES (?, ?, ?)",
            (guild_id, user_id, topic),
        )
        await self.conn.commit()
        return cur.lastrowid

    async def set_ticket_thread(self, ticket_id: int, thread_id: int) -> None:
        await self.conn.execute("UPDATE tickets SET thread_id = ? WHERE id = ?", (thread_id, ticket_id))
        await self.conn.commit()

    async def delete_ticket(self, ticket_id: int) -> None:
        await self.conn.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))
        await self.conn.commit()

    async def get_open_ticket(self, guild_id: int, user_id: int):
        async with self.conn.execute(
            "SELECT * FROM tickets WHERE guild_id = ? AND user_id = ? AND status = 'open'",
            (guild_id, user_id),
        ) as cur:
            return await cur.fetchone()

    async def get_ticket_by_thread(self, thread_id: int):
        async with self.conn.execute("SELECT * FROM tickets WHERE thread_id = ?", (thread_id,)) as cur:
            return await cur.fetchone()

    async def close_ticket(self, ticket_id: int, closed_by: int) -> bool:
        """True, если тикет был открыт и закрыт именно этим вызовом."""
        cur = await self.conn.execute(
            "UPDATE tickets SET status = 'closed', closed_by = ?, closed_at = CURRENT_TIMESTAMP "
            "WHERE id = ? AND status = 'open'",
            (closed_by, ticket_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def reopen_ticket(self, ticket_id: int) -> None:
        await self.conn.execute(
            "UPDATE tickets SET status = 'open', closed_by = NULL, closed_at = NULL WHERE id = ?",
            (ticket_id,),
        )
        await self.conn.commit()

    # ---------- апелляции ----------

    async def get_appeal_channel(self, guild_id: int) -> int | None:
        async with self.conn.execute(
            "SELECT channel_id FROM appeal_config WHERE guild_id = ?", (guild_id,)
        ) as cur:
            row = await cur.fetchone()
        return row["channel_id"] if row else None

    async def set_appeal_channel(self, guild_id: int, channel_id: int | None) -> None:
        await self.conn.execute(
            "INSERT INTO appeal_config (guild_id, channel_id) VALUES (?, ?) "
            "ON CONFLICT (guild_id) DO UPDATE SET channel_id = excluded.channel_id",
            (guild_id, channel_id),
        )
        await self.conn.commit()

    async def add_appeal(self, guild_id: int, case_id: int, user_id: int, text: str,
                         dm_message_id: int | None) -> bool:
        """False, если апелляция по этому кейсу уже есть."""
        cur = await self.conn.execute(
            "INSERT OR IGNORE INTO appeals (guild_id, case_id, user_id, text, dm_message_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (guild_id, case_id, user_id, text, dm_message_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def get_appeal(self, guild_id: int, case_id: int):
        async with self.conn.execute(
            "SELECT * FROM appeals WHERE guild_id = ? AND case_id = ?", (guild_id, case_id)
        ) as cur:
            return await cur.fetchone()

    async def delete_appeal(self, guild_id: int, case_id: int) -> None:
        await self.conn.execute(
            "DELETE FROM appeals WHERE guild_id = ? AND case_id = ?", (guild_id, case_id)
        )
        await self.conn.commit()

    async def decide_appeal(self, guild_id: int, case_id: int, status: str,
                            decided_by: int, comment: str | None) -> bool:
        """True, если апелляция ждала решения и решена именно этим вызовом."""
        cur = await self.conn.execute(
            "UPDATE appeals SET status = ?, decided_by = ?, comment = ? "
            "WHERE guild_id = ? AND case_id = ? AND status = 'pending'",
            (status, decided_by, comment, guild_id, case_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def reopen_appeal(self, guild_id: int, case_id: int) -> None:
        await self.conn.execute(
            "UPDATE appeals SET status = 'pending', decided_by = NULL, comment = NULL "
            "WHERE guild_id = ? AND case_id = ?",
            (guild_id, case_id),
        )
        await self.conn.commit()

    async def has_newer_case(self, guild_id: int, user_id: int, action: str, case_id: int) -> bool:
        async with self.conn.execute(
            "SELECT 1 FROM mod_cases WHERE guild_id = ? AND user_id = ? AND action = ? AND id > ?",
            (guild_id, user_id, action, case_id),
        ) as cur:
            return await cur.fetchone() is not None

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()

        # ---------- голосовые комнаты ----------

    async def set_room_trigger(self, guild_id: int, channel_id: int | None) -> None:
        await self.conn.execute(
            """
            INSERT INTO voice_room_config (guild_id, trigger_id) VALUES (?, ?)
            ON CONFLICT (guild_id) DO UPDATE SET trigger_id = excluded.trigger_id
            """,
            (guild_id, channel_id),
        )
        await self.conn.commit()

    async def get_room_trigger(self, guild_id: int) -> int | None:
        async with self.conn.execute(
            "SELECT trigger_id FROM voice_room_config WHERE guild_id = ?", (guild_id,)
        ) as cur:
            row = await cur.fetchone()
        return row["trigger_id"] if row else None

    async def add_voice_room(self, channel_id: int, guild_id: int, owner_id: int) -> None:
        await self.conn.execute(
            "INSERT INTO voice_rooms (channel_id, guild_id, owner_id) VALUES (?, ?, ?)",
            (channel_id, guild_id, owner_id),
        )
        await self.conn.commit()

    async def get_voice_room(self, channel_id: int):
        async with self.conn.execute(
            "SELECT * FROM voice_rooms WHERE channel_id = ?", (channel_id,)
        ) as cur:
            return await cur.fetchone()

    async def get_voice_rooms(self):
        async with self.conn.execute("SELECT * FROM voice_rooms") as cur:
            return await cur.fetchall()

    async def get_room_by_owner(self, guild_id: int, owner_id: int):
        async with self.conn.execute(
            "SELECT * FROM voice_rooms WHERE guild_id = ? AND owner_id = ?", (guild_id, owner_id)
        ) as cur:
            return await cur.fetchone()

    async def set_room_locked(self, channel_id: int, locked: bool) -> None:
        await self.conn.execute(
            "UPDATE voice_rooms SET locked = ? WHERE channel_id = ?", (int(locked), channel_id)
        )
        await self.conn.commit()

    async def set_room_hidden(self, channel_id: int, hidden: bool) -> None:
        await self.conn.execute(
            "UPDATE voice_rooms SET hidden = ? WHERE channel_id = ?", (int(hidden), channel_id)
        )
        await self.conn.commit()

    async def set_room_owner(self, channel_id: int, owner_id: int) -> None:
        await self.conn.execute(
            "UPDATE voice_rooms SET owner_id = ? WHERE channel_id = ?", (owner_id, channel_id)
        )
        await self.conn.commit()

    async def set_room_message(self, channel_id: int, message_id: int) -> None:
        await self.conn.execute(
            "UPDATE voice_rooms SET message_id = ? WHERE channel_id = ?", (message_id, channel_id)
        )
        await self.conn.commit()

    async def delete_voice_room(self, channel_id: int) -> None:
        await self.conn.execute("DELETE FROM voice_room_members WHERE channel_id = ?", (channel_id,))
        await self.conn.execute("DELETE FROM voice_rooms WHERE channel_id = ?", (channel_id,))
        await self.conn.commit()

    async def add_room_member(self, channel_id: int, user_id: int, kind: str) -> None:
        """kind: allow (пускать), block (не пускать), mute (не может говорить)."""
        await self.conn.execute(
            "INSERT OR IGNORE INTO voice_room_members (channel_id, user_id, kind) VALUES (?, ?, ?)",
            (channel_id, user_id, kind),
        )
        await self.conn.commit()

    async def remove_room_member(self, channel_id: int, user_id: int, kind: str) -> None:
        await self.conn.execute(
            "DELETE FROM voice_room_members WHERE channel_id = ? AND user_id = ? AND kind = ?",
            (channel_id, user_id, kind),
        )
        await self.conn.commit()

    async def get_room_lists(self, channel_id: int) -> dict[str, set[int]]:
        async with self.conn.execute(
            "SELECT user_id, kind FROM voice_room_members WHERE channel_id = ?", (channel_id,)
        ) as cur:
            rows = await cur.fetchall()
        lists: dict[str, set[int]] = {}
        for row in rows:
            lists.setdefault(row["kind"], set()).add(row["user_id"])
        return lists

        # ---------- наборы настроек комнат ----------

    async def save_preset(self, guild_id: int, user_id: int, name: str, room_name: str,
                          user_limit: int, is_open: bool, lists: dict, is_hidden: bool) -> None:
        """Набор с тем же названием перезаписывается."""
        packed = json.dumps({kind: sorted(ids) for kind, ids in lists.items()})
        await self.conn.execute(
            """
            INSERT INTO voice_presets
                (guild_id, user_id, name, room_name, user_limit, is_open, lists, is_hidden)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (guild_id, user_id, name) DO UPDATE SET
                room_name = excluded.room_name, user_limit = excluded.user_limit,
                is_open = excluded.is_open, lists = excluded.lists,
                is_hidden = excluded.is_hidden
            """,
            (guild_id, user_id, name, room_name, user_limit, int(is_open), packed, int(is_hidden)),
        )
        await self.conn.commit()

    async def get_presets(self, guild_id: int, user_id: int) -> list[dict]:
        async with self.conn.execute(
            "SELECT * FROM voice_presets WHERE guild_id = ? AND user_id = ? ORDER BY id",
            (guild_id, user_id),
        ) as cur:
            rows = await cur.fetchall()
        return [
            {**dict(row), "lists": {k: set(v) for k, v in json.loads(row["lists"]).items()}}
            for row in rows
        ]

    async def set_main_preset(self, guild_id: int, user_id: int, preset_id: int | None) -> None:
        await self.conn.execute(
            "UPDATE voice_presets SET is_main = (id IS ?) WHERE guild_id = ? AND user_id = ?",
            (preset_id, guild_id, user_id),
        )
        await self.conn.commit()

    async def delete_preset(self, guild_id: int, user_id: int, preset_id: int) -> None:
        await self.conn.execute(
            "DELETE FROM voice_presets WHERE id = ? AND guild_id = ? AND user_id = ?",
            (preset_id, guild_id, user_id),
        )
        await self.conn.commit()

    async def replace_room_lists(self, channel_id: int, lists: dict) -> None:
        await self.conn.execute("DELETE FROM voice_room_members WHERE channel_id = ?", (channel_id,))
        await self.conn.executemany(
            "INSERT INTO voice_room_members (channel_id, user_id, kind) VALUES (?, ?, ?)",
            [(channel_id, user_id, kind) for kind, ids in lists.items() for user_id in ids],
        )
        await self.conn.commit()