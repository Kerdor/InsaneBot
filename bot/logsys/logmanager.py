"""Менеджер логов: форум с ветками по категориям.

Cog'и сами в Discord логи не пишут, а кладут эмбед в очередь:
    self.bot.logs.send(guild, "chat", embed)
У каждой ветки своя очередь и свой воркер. Воркер склеивает накопившиеся
записи в одно сообщение (до 10 эмбедов) и шлёт не чаще раза в секунду,
чтобы не упереться в лимиты Discord и не терять записи при всплесках.
"""
from __future__ import annotations

import asyncio
import io
import logging
from collections import defaultdict
from dataclasses import dataclass

import disnake

from bot.ui import embeds

log = logging.getLogger("insanebot.logs")

# ключ категории -> (название ветки, иконка)
CATEGORIES = {
    "moderation": ("Модерация", "🛡️"),
    "members": ("Участники", "👤"),
    "chat": ("Чат", "💬"),
    "voice": ("Голос", "🔊"),
    "server": ("Сервер", "📁"),
    "system": ("Система", "🤖"),
    "tickets": ("Тикеты", "🎫"),
}

QUEUE_LIMIT = 500             # больше записей в очереди не копим
BATCH_EMBEDS = 10             # максимум эмбедов в одном сообщении
BATCH_CHARS = 5500            # лимит Discord: 6000 символов на все эмбеды сообщения
SEND_INTERVAL = 1.0           # пауза между отправками в одну ветку
THREAD_ARCHIVE_MINUTES = 10080  # 7 дней, максимум


@dataclass
class LogFile:
    """Запись с вложением: уходит отдельным сообщением, без склейки с другими."""
    embed: disnake.Embed
    filename: str
    data: bytes


class LogManager:
    def __init__(self, bot):
        self.bot = bot
        self._queues: dict[tuple[int, str], asyncio.Queue] = {}
        self._workers: dict[tuple[int, str], asyncio.Task] = {}
        # замок на (сервер, категория): ветку не создадут дважды одновременно
        self._locks: defaultdict[tuple[int, str], asyncio.Lock] = defaultdict(asyncio.Lock)

    # ---------- публичное ----------

    def send(
        self, guild: disnake.Guild, category: str, embed: disnake.Embed, event: str | None = None
    ) -> None:
        """Кладёт запись в очередь. Не ждёт отправки, поэтому не тормозит команды.

        event: ключ шумного события (например "chat.edit"), которое можно выключить отдельно.
        """
        self._put(guild, category, embed, event)

    def send_file(
        self, guild: disnake.Guild, category: str, embed: disnake.Embed, filename: str, data: bytes
    ) -> None:
        """Запись с файлом (например, .txt). Уходит отдельным сообщением."""
        self._put(guild, category, LogFile(embed, filename, data))

    def _put(self, guild: disnake.Guild, category: str, item, event: str | None = None) -> None:
        if category not in CATEGORIES:
            raise ValueError(f"Неизвестная категория логов: {category}")
        # категорию или событие выключили в /settings: запись не копим
        settings = getattr(self.bot, "log_settings", None)
        if settings is not None and settings.is_disabled(guild.id, category, event):
            return
        key = (guild.id, category)
        queue = self._queues.get(key)
        if queue is None:
            queue = self._queues[key] = asyncio.Queue(maxsize=QUEUE_LIMIT)
            self._workers[key] = asyncio.create_task(self._worker(key, queue))
        try:
            queue.put_nowait(item)
        except asyncio.QueueFull:
            log.warning("Очередь логов %s переполнена, запись потеряна", key)

    def shutdown(self) -> None:
        for task in self._workers.values():
            task.cancel()
        self._workers.clear()
        self._queues.clear()

    async def ensure_thread(self, guild: disnake.Guild, category: str) -> disnake.Thread | None:
        """Возвращает ветку категории, при необходимости создаёт (или пересоздаёт)."""
        async with self._locks[(guild.id, category)]:
            forum_id = await self.bot.db.get_log_forum(guild.id)
            if forum_id is None:
                return None
            thread_id = await self.bot.db.get_log_thread(guild.id, category)
            if thread_id is not None:
                thread = await self._find_thread(guild, thread_id, forum_id)
                if thread is not None:
                    return thread
            forum = guild.get_channel(forum_id)
            if not isinstance(forum, disnake.ForumChannel):
                log.warning("Форум логов %s не найден на сервере %s", forum_id, guild.id)
                return None
            title, icon = CATEGORIES[category]
            created = await forum.create_thread(
                name=f"{icon} {title}",
                auto_archive_duration=THREAD_ARCHIVE_MINUTES,
                embed=embeds.event_log(
                    f"{icon} {title}",
                    f"Сюда бот пишет события категории «{title}».",
                ),
                reason="Ветка логов InsaneBot",
            )
            await self.bot.db.set_log_thread(guild.id, category, created.thread.id)
            return created.thread

    # ---------- внутреннее ----------

    async def _find_thread(self, guild, thread_id: int, forum_id: int):
        thread = guild.get_thread(thread_id)  # в кеше только активные ветки
        if thread is None:
            try:
                thread = await self.bot.fetch_channel(thread_id)  # архивные достаём запросом
            except (disnake.NotFound, disnake.Forbidden):
                return None
        if isinstance(thread, disnake.Thread) and thread.parent_id == forum_id:
            return thread
        return None

    async def _worker(self, key: tuple[int, str], queue: asyncio.Queue) -> None:
        guild_id, category = key
        carry = None  # запись, которая не влезла в прошлую пачку
        while True:
            try:
                first = carry if carry is not None else await queue.get()
                carry = None
                if isinstance(first, LogFile):
                    await self._deliver(guild_id, category, [first.embed], first)
                    await asyncio.sleep(SEND_INTERVAL)
                    continue
                batch, size = [first], len(first)
                while len(batch) < BATCH_EMBEDS and not queue.empty():
                    nxt = queue.get_nowait()
                    if isinstance(nxt, LogFile) or size + len(nxt) > BATCH_CHARS:
                        carry = nxt
                        break
                    batch.append(nxt)
                    size += len(nxt)
                await self._deliver(guild_id, category, batch)
                await asyncio.sleep(SEND_INTERVAL)
            except Exception:
                # воркер не должен умирать из-за одной ошибки
                log.exception("Сбой воркера логов %s", key)
                await asyncio.sleep(SEND_INTERVAL)

    async def _deliver(
        self, guild_id: int, category: str, batch: list[disnake.Embed], file: LogFile | None = None
    ) -> None:
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            return
        for _ in range(2):  # вторая попытка: ветку могли удалить вручную
            try:
                thread = await self.ensure_thread(guild, category)
                if thread is None:
                    return  # форум не настроен
                if thread.archived:
                    await thread.edit(archived=False)
                # BytesIO одноразовый, поэтому файл собираем заново на каждой попытке
                attachment = (
                    disnake.File(io.BytesIO(file.data), filename=file.filename) if file else None
                )
                await thread.send(embeds=batch, file=attachment)
                return
            except disnake.NotFound:
                await self.bot.db.delete_log_thread(guild_id, category)
            except disnake.HTTPException:
                log.exception("Не удалось отправить лог (%s, %s)", guild_id, category)
                if file is None:
                    return
                file = None  # не прошёл файл: повторяем без него, эмбед важнее