import json
import logging
import time
from datetime import datetime, timezone
from typing import Union

import disnake
from disnake.ext import commands, tasks

from bot.ui import embeds
from bot.ui.settings import ToggleListPage
from bot.utils.audit import find_audit_entry

log = logging.getLogger("insanebot.chat_log")

Inter = disnake.ApplicationCommandInteraction

RETENTION_DAYS = 7    # сколько хранить тексты сообщений
FLUSH_SECONDS = 5     # как часто сбрасывать накопленные сообщения в БД
BUFFER_LIMIT = 5000   # предохранитель, если БД вдруг недоступна
MAX_FILE_CHARS = 500_000  # потолок размера .txt к массовому удалению

IgnorableChannel = Union[
    disnake.TextChannel,
    disnake.VoiceChannel,
    disnake.CategoryChannel,
    disnake.ForumChannel,
]


def _stamp(unix: int) -> str:
    return datetime.fromtimestamp(unix, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class ChatLog(commands.Cog):
    """Логи чата: удаление, правка, массовое удаление сообщений.

    Тексты новых сообщений хранятся в БД RETENTION_DAYS дней: так удалённое
    или изменённое сообщение можно показать и после перезапуска бота.
    """

    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        self._ignore_cache: dict[int, set[int]] = {}
        self._buffer: dict[int, dict] = {}  # сообщения, ещё не записанные в БД
        bot.settings.register(
            ToggleListPage(
                key="chat_ignore",
                category="logs",
                title="Игнор чата",
                icon="🙈",
                order=30,
                summary="Каналы и категории, где не ведётся лог чата",
                kind="channel",
                channel_types=[
                    disnake.ChannelType.text,
                    disnake.ChannelType.news,
                    disnake.ChannelType.voice,
                    disnake.ChannelType.category,
                    disnake.ChannelType.forum,
                ],
                get=self._ignored,
                add=self._ignore_add,
                remove=self._ignore_remove,
                intro="Категория в списке отключает логи для всех каналов внутри.",
            )
        )

    def cog_unload(self) -> None:
        self._flush_loop.cancel()
        self._cleanup_loop.cancel()

    @commands.Cog.listener()
    async def on_ready(self):
        # фоновые задачи стартуют, когда цикл событий уже работает
        if not self._flush_loop.is_running():
            self._flush_loop.start()
        if not self._cleanup_loop.is_running():
            self._cleanup_loop.start()

    # ---------- вспомогательное ----------

    def _send(self, guild: disnake.Guild, embed: disnake.Embed, event: str | None = None) -> None:
        logs = getattr(self.bot, "logs", None)
        if logs is None:
            log.warning("Модуль логов не загружен, запись пропущена")
            return
        logs.send(guild, "chat", embed, event=event)

    def _send_file(
        self, guild: disnake.Guild, embed: disnake.Embed, filename: str, data: bytes
    ) -> None:
        logs = getattr(self.bot, "logs", None)
        if logs is None:
            log.warning("Модуль логов не загружен, запись пропущена")
            return
        logs.send_file(guild, "chat", embed, filename, data)

    async def _bulk_report(
        self, guild: disnake.Guild, payload: disnake.RawBulkMessageDeleteEvent
    ) -> tuple[bytes | None, int]:
        """Текст для .txt и число сообщений, попавших в него. (None, 0), если текстов нет."""
        cached = {m.id: m for m in payload.cached_messages}
        rows = []  # (время, id автора, автор или None, текст, имена вложений)
        for mid in sorted(payload.message_ids):  # ID растут со временем: порядок хронологический
            message = cached.get(mid)
            if message is not None:
                if message.author.bot:
                    continue
                author_id, author = message.author.id, message.author
                content = message.content
                names = [a.filename for a in message.attachments]
                sent = int(message.created_at.timestamp())
            else:
                stored = await self._lookup(mid)  # буфер, затем БД
                if stored is None:
                    continue
                author_id = stored["author_id"]
                author = guild.get_member(author_id)
                content = stored["content"]
                names = json.loads(stored["attachments"] or "[]")
                sent = stored["created_ts"]
            if not content and not names:
                continue
            rows.append((sent, author_id, author, content, names))
        if not rows:
            return None, 0

        channel = guild.get_channel_or_thread(payload.channel_id)
        lines = [
            f"Массовое удаление сообщений. Сервер: {guild.name}",
            f"Канал: {channel.name if channel else '?'} ({payload.channel_id})",
            f"Удалено: {len(payload.message_ids)}, с текстом: {len(rows)}",
            f"Время (UTC): {_stamp(int(time.time()))}",
            "-" * 40,
            "",
        ]
        written, size = 0, 0
        for sent, author_id, author, content, names in rows:
            who = f"{author.display_name} ({author_id})" if author else str(author_id)
            text = content.replace("\n", "\n    ")  # продолжение многострочных с отступом
            if names:
                text += (" " if text else "") + f"[вложения: {', '.join(names)}]"
            line = f"[{_stamp(sent)}] {who}: {text}"
            size += len(line)
            if size > MAX_FILE_CHARS:
                lines.append(f"... не поместилось сообщений: {len(rows) - written}")
                break
            lines.append(line)
            written += 1
        return "\n".join(lines).encode("utf-8"), written

    async def _ignored(self, guild_id: int) -> set[int]:
        """Игнор-список из БД; держим в памяти, чтобы не ходить в БД на каждое сообщение."""
        if guild_id not in self._ignore_cache:
            self._ignore_cache[guild_id] = await self.bot.db.get_ignored_channels(guild_id)
        return self._ignore_cache[guild_id]

    async def _ignore_add(self, guild_id: int, channel_id: int) -> None:
        await self.bot.db.add_ignored_channel(guild_id, channel_id)
        (await self._ignored(guild_id)).add(channel_id)

    async def _ignore_remove(self, guild_id: int, channel_id: int) -> None:
        await self.bot.db.remove_ignored_channel(guild_id, channel_id)
        (await self._ignored(guild_id)).discard(channel_id)

    async def _skip(self, guild: disnake.Guild, channel_id: int) -> bool:
        """Не логируем игнорируемые каналы и сам форум логов (иначе получится петля)."""
        ids = {channel_id}
        channel = guild.get_channel_or_thread(channel_id)
        if isinstance(channel, disnake.Thread):
            forum_id = await self.bot.db.get_log_forum(guild.id)
            if forum_id is not None and channel.parent_id == forum_id:
                return True
            ids.add(channel.parent_id)
            parent = channel.parent
            if parent is not None and parent.category_id:
                ids.add(parent.category_id)
        elif channel is not None and getattr(channel, "category_id", None):
            ids.add(channel.category_id)
        return bool(ids & await self._ignored(guild.id))

    # ---------- хранилище текстов ----------

    @staticmethod
    def _pack(message: disnake.Message) -> dict:
        return {
            "message_id": message.id,
            "guild_id": message.guild.id,
            "channel_id": message.channel.id,
            "author_id": message.author.id,
            "content": message.content,
            "attachments": json.dumps(
                [a.filename for a in message.attachments], ensure_ascii=False
            ),
            "created_ts": int(message.created_at.timestamp()),
        }

    async def _lookup(self, message_id: int):
        """Сообщение из буфера (ещё не в БД) или из БД; None, если не хранилось."""
        stored = self._buffer.get(message_id)
        if stored is not None:
            return stored
        return await self.bot.db.get_stored_message(message_id)

    async def _update_stored(self, message_id: int, content: str) -> None:
        item = self._buffer.get(message_id)
        if item is not None:
            self._buffer[message_id] = {**item, "content": content}
        else:
            await self.bot.db.update_stored_message(message_id, content)

    async def _forget(self, message_ids) -> None:
        """Удалённые сообщения из хранилища убираем: лишнего не держим."""
        ids = list(message_ids)
        for mid in ids:
            self._buffer.pop(mid, None)
        await self.bot.db.delete_stored_messages(ids)

    async def _flush(self) -> None:
        if not self._buffer:
            return
        rows = list(self._buffer.values())
        try:
            await self.bot.db.add_stored_messages(rows)
        except Exception:
            log.exception("Не удалось записать сообщения в БД")
            return
        for row in rows:
            # если сообщение успели отредактировать, в буфере уже другая запись: оставляем её
            if self._buffer.get(row["message_id"]) is row:
                del self._buffer[row["message_id"]]

    @tasks.loop(seconds=FLUSH_SECONDS)
    async def _flush_loop(self):
        await self._flush()

    @tasks.loop(hours=1)
    async def _cleanup_loop(self):
        cutoff = int(time.time()) - RETENTION_DAYS * 86400
        try:
            removed = await self.bot.db.purge_stored_messages(cutoff)
        except Exception:
            log.exception("Не удалось почистить старые сообщения")
            return
        if removed:
            log.info("Удалено старых сообщений из хранилища: %s", removed)

    @commands.Cog.listener()
    async def on_message(self, message: disnake.Message):
        if message.guild is None or message.author.bot:
            return
        if not message.content and not message.attachments:
            return
        if len(self._buffer) >= BUFFER_LIMIT:
            return
        if await self._skip(message.guild, message.channel.id):
            return
        self._buffer[message.id] = self._pack(message)

    # ---------- события ----------

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: disnake.RawMessageDeleteEvent):
        # «сырое» событие приходит всегда, даже если сообщения нет в кеше
        if payload.guild_id is None:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None or await self._skip(guild, payload.channel_id):
            return
        message = payload.cached_message
        if message is not None and message.author.bot:
            return

        author = author_id = content = sent_at = None
        names: list[str] = []
        if message is not None:
            author, author_id = message.author, message.author.id
            content = message.content
            names = [a.filename for a in message.attachments]
            sent_at = message.created_at
        else:
            stored = await self._lookup(payload.message_id)
            if stored is not None:
                author_id = stored["author_id"]
                author = guild.get_member(author_id)
                content = stored["content"]
                names = json.loads(stored["attachments"] or "[]")
                sent_at = stored["created_ts"]

        moderator_id = None
        if author_id is not None:
            entry = await find_audit_entry(
                guild,
                disnake.AuditLogAction.message_delete,
                author_id,
                check=lambda e: getattr(getattr(e.extra, "channel", None), "id", None)
                == payload.channel_id,
            )
            if entry is not None and entry.user is not None and entry.user.id != self.bot.user.id:
                moderator_id = entry.user.id

        self._send(
            guild,
            embeds.message_deleted(
                author=author,
                author_id=author_id,
                channel_id=payload.channel_id,
                message_id=payload.message_id,
                content=content,
                attachment_names=names,
                sent_at=sent_at,
                moderator_id=moderator_id,
            ),
            event="chat.delete",
        )
        await self._forget([payload.message_id])

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: disnake.RawMessageUpdateEvent):
        if payload.guild_id is None:
            return
        data = payload.data
        new_content = data.get("content")
        if new_content is None:
            return  # обновление без текста
        if (data.get("author") or {}).get("bot"):
            return
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None or await self._skip(guild, payload.channel_id):
            return

        cached = payload.cached_message  # сообщение ДО правки, если было в кеше
        if cached is not None:
            before_text, author = cached.content, cached.author
            jump_url = cached.jump_url
        else:
            stored = await self._lookup(payload.message_id)
            before_text = stored["content"] if stored else None
            author = None
            if stored is not None:
                author = guild.get_member(stored["author_id"]) or self.bot.get_user(
                    stored["author_id"]
                )
            jump_url = (
                f"https://discord.com/channels/{guild.id}/{payload.channel_id}/{payload.message_id}"
            )

        await self._update_stored(payload.message_id, new_content)
        # без «было» или автора писать нечего; одинаковый текст значит правка не текста
        if before_text is None or before_text == new_content or author is None:
            return
        self._send(
            guild,
            embeds.message_edited(
                author, payload.channel_id, jump_url, before_text, new_content
            ),
            event="chat.edit",
        )

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload: disnake.RawBulkMessageDeleteEvent):
        if payload.guild_id is None:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None or await self._skip(guild, payload.channel_id):
            return
        data, in_file = await self._bulk_report(guild, payload)  # до _forget, иначе тексты уже стёрты
        embed = embeds.messages_bulk_deleted(
            payload.channel_id, len(payload.message_ids), in_file
        )
        if data is not None:
            filename = f"deleted-{payload.channel_id}-{int(time.time())}.txt"
            self._send_file(guild, embed, filename, data)
        else:
            self._send(guild, embed)
        await self._forget(payload.message_ids)

    # ---------- настройка игнор-списка ----------

    @commands.slash_command(name="chatlog", description="Настройка логов чата")
    @commands.default_member_permissions(manage_guild=True)
    @commands.has_permissions(manage_guild=True)
    async def chatlog_group(self, inter: Inter):
        pass

    @chatlog_group.sub_command(name="ignore", description="Не логировать канал или категорию")
    @commands.has_permissions(manage_guild=True)
    async def ignore_add(
        self,
        inter: Inter,
        channel: IgnorableChannel = commands.Param(description="Канал или категория"),
    ):
        await self.bot.db.add_ignored_channel(inter.guild.id, channel.id)
        (await self._ignored(inter.guild.id)).add(channel.id)
        await inter.response.send_message(
            embed=embeds.notice(f"Логи чата не ведутся: {channel.mention}"), ephemeral=True
        )

    @chatlog_group.sub_command(name="unignore", description="Снова логировать канал или категорию")
    @commands.has_permissions(manage_guild=True)
    async def ignore_remove(
        self,
        inter: Inter,
        channel: IgnorableChannel = commands.Param(description="Канал или категория"),
    ):
        removed = await self.bot.db.remove_ignored_channel(inter.guild.id, channel.id)
        (await self._ignored(inter.guild.id)).discard(channel.id)
        embed = (
            embeds.notice(f"Логи чата снова ведутся: {channel.mention}")
            if removed
            else embeds.error("Этого канала нет в списке игнорируемых.")
        )
        await inter.response.send_message(embed=embed, ephemeral=True)

    @chatlog_group.sub_command(name="ignored", description="Список игнорируемых каналов")
    @commands.has_permissions(manage_guild=True)
    async def ignore_list(self, inter: Inter):
        ids = sorted(await self._ignored(inter.guild.id))
        if not ids:
            await inter.response.send_message(
                embed=embeds.notice("Игнорируемых каналов нет", "info"), ephemeral=True
            )
            return
        body = "\n".join(f"<#{cid}>" for cid in ids[:40])
        if len(ids) > 40:
            body += f"\n-# и ещё {len(ids) - 40}"
        await inter.response.send_message(
            embed=embeds.event_log("🙈 Игнорируемые каналы", body), ephemeral=True
        )


def setup(bot: commands.InteractionBot):
    bot.add_cog(ChatLog(bot))