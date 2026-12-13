"""Логи категории «Сервер», часть 2: эмодзи и стикеры, настройки сервера, инвайты, вебхуки.

Что логируем:
  эмодзи и стикеры: добавлен, удалён, переименован (у стикера ещё описание и эмодзи-тег);
  настройки сервера: название, иконка, уровень проверки, фильтр контента, уведомления
                     по умолчанию, AFK-канал и таймаут, системный канал, владелец;
  инвайты:  создан (кем, канал, срок, лимит) и удалён (код, канал);
  вебхуки:  создан, изменён, удалён.
Действия самого бота не логируем. «Кем» берём из журнала аудита, а для создания
инвайта автор приходит в самом событии.
"""
import asyncio
import logging
from collections import deque

import disnake
from disnake.ext import commands

from bot.ui import embeds
from bot.utils.audit import find_audit_entry

log = logging.getLogger("insanebot.guild_log")

A = disnake.AuditLogAction
WEBHOOK_ACTIONS = (A.webhook_create, A.webhook_update, A.webhook_delete)
WEBHOOK_KINDS = {A.webhook_create: "create", A.webhook_update: "update", A.webhook_delete: "delete"}


async def recent_entries(guild: disnake.Guild, actions, *, delay: float = 1.5, max_age: int = 30, limit: int = 15):
    """Свежие записи журнала аудита с нужными действиями, новые первыми.

    Без права View Audit Log или при ошибке Discord вернёт пустой список.
    """
    await asyncio.sleep(delay)  # запись в журнале появляется с небольшой задержкой
    found = []
    try:
        async for entry in guild.audit_logs(limit=limit):
            age = (disnake.utils.utcnow() - entry.created_at).total_seconds()
            if age > max_age:
                break
            if entry.action in actions:
                found.append(entry)
    except disnake.Forbidden:
        log.warning("Нет права View Audit Log, часть записей в логах «Сервер» будет без «Кем»")
    except disnake.HTTPException:
        log.exception("Не удалось прочитать журнал аудита")
    return found


class GuildLog(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        # ID уже записанных событий вебхуков: одно изменение не должно логироваться дважды
        self._seen_webhook_entries: deque[int] = deque(maxlen=200)

    # ---------- служебное ----------

    def _send(self, guild: disnake.Guild, embed: disnake.Embed) -> None:
        logs = getattr(self.bot, "logs", None)
        if logs is None:
            log.warning("Модуль логов не загружен, запись пропущена")
            return
        logs.send(guild, "server", embed)

    @staticmethod
    def _executor_id(entry) -> int | None:
        return entry.user.id if entry is not None and entry.user is not None else None

    def _guild_of(self, invite: disnake.Invite) -> disnake.Guild | None:
        guild = invite.guild
        if isinstance(guild, disnake.Guild):
            return guild
        return self.bot.get_guild(guild.id) if guild is not None else None

    # ---------- настройки сервера ----------

    @commands.Cog.listener()
    async def on_guild_update(self, before: disnake.Guild, after: disnake.Guild):
        changes = {}
        if before.name != after.name:
            changes["name"] = (before.name, after.name)
        old_icon = before.icon.key if before.icon else None
        new_icon = after.icon.key if after.icon else None
        if old_icon != new_icon:
            changes["icon"] = (old_icon, new_icon)
        if before.verification_level != after.verification_level:
            changes["verification"] = (before.verification_level.name, after.verification_level.name)
        if before.explicit_content_filter != after.explicit_content_filter:
            changes["content_filter"] = (
                before.explicit_content_filter.name,
                after.explicit_content_filter.name,
            )
        if before.default_notifications != after.default_notifications:
            changes["notifications"] = (
                before.default_notifications.name,
                after.default_notifications.name,
            )
        old_afk = before.afk_channel.id if before.afk_channel else None
        new_afk = after.afk_channel.id if after.afk_channel else None
        if old_afk != new_afk:
            changes["afk_channel"] = (old_afk, new_afk)
        if before.afk_timeout != after.afk_timeout:
            changes["afk_timeout"] = (before.afk_timeout, after.afk_timeout)
        old_sys = before.system_channel.id if before.system_channel else None
        new_sys = after.system_channel.id if after.system_channel else None
        if old_sys != new_sys:
            changes["system_channel"] = (old_sys, new_sys)
        if before.owner_id != after.owner_id:
            changes["owner"] = (before.owner_id, after.owner_id)

        # остальное (баннер, описание, бусты и т.п.) не отслеживаем
        if not changes:
            return

        entry = await find_audit_entry(after, A.guild_update, after.id)
        executor = self._executor_id(entry)
        if executor == self.bot.user.id:
            return
        icon_urls = (
            before.icon.url if before.icon else None,
            after.icon.url if after.icon else None,
        )
        self._send(after, embeds.guild_updated(changes, icon_urls=icon_urls, moderator_id=executor))

    # ---------- эмодзи ----------

    @commands.Cog.listener()
    async def on_guild_emojis_update(self, guild: disnake.Guild, before, after):
        old = {e.id: e for e in before}
        new = {e.id: e for e in after}
        jobs = []
        for eid, emoji in new.items():
            if eid not in old:
                jobs.append(self._emoji_event(guild, "create", emoji))
            elif old[eid].name != emoji.name:
                jobs.append(self._emoji_event(guild, "rename", emoji, old_name=old[eid].name))
        for eid, emoji in old.items():
            if eid not in new:
                jobs.append(self._emoji_event(guild, "delete", emoji))
        # параллельно: иначе пачка эмодзи ждала бы паузу журнала аудита по очереди
        await asyncio.gather(*jobs)

    async def _emoji_event(self, guild, kind: str, emoji, old_name: str | None = None) -> None:
        action = {"create": A.emoji_create, "rename": A.emoji_update, "delete": A.emoji_delete}[kind]
        entry = await find_audit_entry(guild, action, emoji.id)
        executor = self._executor_id(entry)
        if executor == self.bot.user.id:
            return
        self._send(
            guild,
            embeds.emoji_changed(
                kind, emoji.id, emoji.name, animated=emoji.animated, old_name=old_name, moderator_id=executor
            ),
        )

    # ---------- стикеры ----------

    @commands.Cog.listener()
    async def on_guild_stickers_update(self, guild: disnake.Guild, before, after):
        old = {s.id: s for s in before}
        new = {s.id: s for s in after}
        jobs = []
        for sid, sticker in new.items():
            if sid not in old:
                jobs.append(self._sticker_event(guild, "create", sticker))
                continue
            prev = old[sid]
            changes = {}
            if prev.name != sticker.name:
                changes["name"] = (prev.name, sticker.name)
            if (prev.description or None) != (sticker.description or None):
                changes["description"] = (prev.description, sticker.description)
            if (prev.emoji or None) != (sticker.emoji or None):
                changes["emoji"] = (prev.emoji, sticker.emoji)
            if changes:
                jobs.append(self._sticker_event(guild, "update", sticker, changes=changes))
        for sid, sticker in old.items():
            if sid not in new:
                jobs.append(self._sticker_event(guild, "delete", sticker))
        await asyncio.gather(*jobs)

    async def _sticker_event(self, guild, kind: str, sticker, changes=None) -> None:
        action = {"create": A.sticker_create, "update": A.sticker_update, "delete": A.sticker_delete}[kind]
        entry = await find_audit_entry(guild, action, sticker.id)
        executor = self._executor_id(entry)
        if executor == self.bot.user.id:
            return
        self._send(
            guild,
            embeds.sticker_changed(
                kind,
                sticker.id,
                sticker.name,
                changes=changes,
                description=sticker.description,
                emoji=sticker.emoji,
                moderator_id=executor,
            ),
        )

    # ---------- инвайты ----------

    @commands.Cog.listener()
    async def on_invite_create(self, invite: disnake.Invite):
        guild = self._guild_of(invite)
        if guild is None:
            return
        inviter = invite.inviter
        if inviter is not None and inviter.id == self.bot.user.id:
            return
        self._send(
            guild,
            embeds.invite_created(
                invite.code,
                invite.channel.id if invite.channel else None,
                inviter.id if inviter else None,
                invite.max_age or 0,
                invite.max_uses or 0,
                bool(invite.temporary),
            ),
        )

    @commands.Cog.listener()
    async def on_invite_delete(self, invite: disnake.Invite):
        guild = self._guild_of(invite)
        if guild is None:
            return
        # у записи аудита про инвайт нет ID цели, поэтому ищем по коду ссылки
        entries = await recent_entries(guild, (A.invite_delete,))
        executor = None
        for entry in entries:
            if getattr(entry.before, "code", None) == invite.code:
                executor = self._executor_id(entry)
                break
        if executor == self.bot.user.id:
            return
        self._send(
            guild,
            embeds.invite_deleted(
                invite.code, invite.channel.id if invite.channel else None, moderator_id=executor
            ),
        )

    # ---------- вебхуки ----------

    @commands.Cog.listener()
    async def on_webhooks_update(self, channel: disnake.abc.GuildChannel):
        # Discord сообщает только «в канале что-то изменилось», подробности берём из аудита.
        # Вторая попытка нужна на случай, если запись в журнале появилась позже обычного.
        guild = channel.guild
        fresh = []
        for attempt in range(2):
            entries = await recent_entries(guild, WEBHOOK_ACTIONS, delay=1.5 if attempt == 0 else 3.0)
            for entry in reversed(entries):  # от старых к новым
                if entry.id in self._seen_webhook_entries:
                    continue
                # помечаем сразу, до любых await: параллельное событие не залогирует то же самое
                self._seen_webhook_entries.append(entry.id)
                fresh.append(entry)
            if fresh:
                break
        for entry in fresh:
            self._log_webhook_entry(guild, entry)

    def _log_webhook_entry(self, guild: disnake.Guild, entry) -> None:
        executor = self._executor_id(entry)
        if executor == self.bot.user.id:
            return
        kind = WEBHOOK_KINDS[entry.action]
        before, after = entry.before, entry.after

        def channel_id(diff):
            ch = getattr(diff, "channel", None)
            return ch.id if ch is not None else None

        name = getattr(after, "name", None) or getattr(before, "name", None)
        old_name = getattr(before, "name", None) if kind == "update" else None
        new_channel = channel_id(after) or channel_id(before)
        old_channel = channel_id(before) if kind == "update" else None
        avatar_changed = kind == "update" and hasattr(after, "avatar")
        webhook_id = entry.target.id if entry.target is not None else 0
        self._send(
            guild,
            embeds.webhook_changed(
                kind,
                webhook_id,
                name,
                new_channel,
                old_channel_id=old_channel,
                old_name=old_name,
                avatar_changed=avatar_changed,
                moderator_id=executor,
            ),
        )


def setup(bot: commands.InteractionBot):
    bot.add_cog(GuildLog(bot))