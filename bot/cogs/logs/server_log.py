"""Логи категории «Сервер», часть 1: каналы и роли.

Что логируем:
  каналы: создание, удаление, изменение (название, тема, медленный режим,
          возрастное ограничение, категория, права доступа одной строкой);
  роли:   создание, удаление, изменение (название, цвет, отдельное отображение,
          упоминаемость, права: что добавили и что убрали).
Опасные права (см. bot/perms.py) выделяются жирным, а роль, которой выдали
опасное право, получает акцентный цвет эмбеда.
НЕ логируем: перестановку каналов и ролей, а также любые действия самого бота.
"""
import logging

import disnake
from disnake.ext import commands

from bot.ui import embeds
from bot.utils import perms
from bot.utils.audit import find_audit_entry

log = logging.getLogger("insanebot.server_log")

A = disnake.AuditLogAction
OVERWRITE_ACTIONS = (A.overwrite_create, A.overwrite_update, A.overwrite_delete)


class ServerLog(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot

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

    async def _dangerous(self, guild: disnake.Guild) -> frozenset:
        """Набор опасных прав сервера: список по умолчанию с учётом /logs danger."""
        settings = getattr(self.bot, "log_settings", None)
        if settings is None:
            return perms.DEFAULT_DANGEROUS
        return await settings.dangerous(guild.id)

    async def _is_watched(self, guild: disnake.Guild, role_id: int) -> bool:
        """Стоит ли роль в списке отслеживаемых (/logs watch)."""
        settings = getattr(self.bot, "log_settings", None)
        return settings is not None and role_id in await settings.watched(guild.id)

    def _is_log_forum(self, forum_id: int | None, channel_id: int) -> bool:
        return forum_id is not None and forum_id == channel_id

    # ---------- каналы ----------

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: disnake.abc.GuildChannel):
        entry = await find_audit_entry(channel.guild, A.channel_create, channel.id)
        executor = self._executor_id(entry)
        if executor == self.bot.user.id:
            return
        category = channel.category.name if channel.category else None
        self._send(
            channel.guild,
            embeds.channel_created(channel.id, channel.type.name, category=category, moderator_id=executor),
        )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: disnake.abc.GuildChannel):
        # удаление самого форума логов писать некуда: ветки исчезли вместе с ним
        if self._is_log_forum(await self.bot.db.get_log_forum(channel.guild.id), channel.id):
            return
        entry = await find_audit_entry(channel.guild, A.channel_delete, channel.id)
        executor = self._executor_id(entry)
        if executor == self.bot.user.id:
            return
        category = channel.category.name if channel.category else None
        self._send(
            channel.guild,
            embeds.channel_deleted(
                channel.id, channel.name, channel.type.name, category=category, moderator_id=executor
            ),
        )

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before: disnake.abc.GuildChannel, after: disnake.abc.GuildChannel):
        changes = {}
        if before.name != after.name:
            changes["name"] = (before.name, after.name)
        old_topic, new_topic = getattr(before, "topic", None), getattr(after, "topic", None)
        if (old_topic or None) != (new_topic or None):
            changes["topic"] = (old_topic, new_topic)
        old_slow, new_slow = getattr(before, "slowmode_delay", None), getattr(after, "slowmode_delay", None)
        if old_slow != new_slow and old_slow is not None and new_slow is not None:
            changes["slowmode"] = (old_slow, new_slow)
        old_nsfw, new_nsfw = getattr(before, "nsfw", None), getattr(after, "nsfw", None)
        if old_nsfw != new_nsfw and old_nsfw is not None and new_nsfw is not None:
            changes["nsfw"] = (old_nsfw, new_nsfw)
        if before.category_id != after.category_id:
            changes["category"] = (
                before.category.name if before.category else None,
                after.category.name if after.category else None,
            )
        overwrites = before.overwrites != after.overwrites

        # перестановка (position) сюда не попадает: без изменений выше выходим
        if not changes and not overwrites:
            return

        actions = ()
        if changes:
            actions += (A.channel_update,)
        if overwrites:
            actions += OVERWRITE_ACTIONS
        entry = await find_audit_entry(after.guild, actions, after.id)
        executor = self._executor_id(entry)
        if executor == self.bot.user.id:
            return
        # права канала, синхронизированного с категорией, поменялись из-за категории:
        # это уже записано как изменение категории, дубли по каждому каналу не нужны
        if not changes and entry is None and getattr(after, "permissions_synced", False):
            return
        self._send(
            after.guild,
            embeds.channel_updated(after.id, changes, overwrites=overwrites, moderator_id=executor),
        )

    # ---------- роли ----------

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: disnake.Role):
        entry = await find_audit_entry(role.guild, A.role_create, role.id)
        executor = self._executor_id(entry)
        if executor == self.bot.user.id:
            return
        dangerous = await self._dangerous(role.guild)
        found = [p for p in perms.granted(role.permissions) if p in dangerous]
        self._send(
            role.guild,
            embeds.role_created(role.id, color=role.color.value, dangerous=found, moderator_id=executor),
        )

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: disnake.Role):
        watched = await self._is_watched(role.guild, role.id)
        if watched:
            # удалённой роли в списке наблюдения делать нечего
            await self.bot.log_settings.unwatch_role(role.guild.id, role.id)
        entry = await find_audit_entry(role.guild, A.role_delete, role.id)
        executor = self._executor_id(entry)
        if executor == self.bot.user.id:
            return
        dangerous = await self._dangerous(role.guild)
        found = [p for p in perms.granted(role.permissions) if p in dangerous]
        self._send(
            role.guild,
            embeds.role_deleted(
                role.id,
                role.name,
                color=role.color.value,
                dangerous=found,
                watched=watched,
                moderator_id=executor,
            ),
        )

    @commands.Cog.listener()
    async def on_guild_role_update(self, before: disnake.Role, after: disnake.Role):
        changes = {}
        if before.name != after.name:
            changes["name"] = (before.name, after.name)
        if before.color.value != after.color.value:
            changes["color"] = (before.color.value, after.color.value)
        if before.hoist != after.hoist:
            changes["hoist"] = (before.hoist, after.hoist)
        if before.mentionable != after.mentionable:
            changes["mentionable"] = (before.mentionable, after.mentionable)
        added, removed = perms.diff(before.permissions, after.permissions)

        # перестановка (position) сюда не попадает: без изменений выше выходим
        if not changes and not added and not removed:
            return

        entry = await find_audit_entry(after.guild, A.role_update, after.id)
        executor = self._executor_id(entry)
        if executor == self.bot.user.id:
            return
        self._send(
            after.guild,
            embeds.role_updated(
                after.id,
                changes,
                added,
                removed,
                await self._dangerous(after.guild),
                watched=await self._is_watched(after.guild, after.id),
                moderator_id=executor,
            ),
        )


def setup(bot: commands.InteractionBot):
    bot.add_cog(ServerLog(bot))