"""Логи категории «Голос»: вход, выход, перемещение, серверный мут и деафен.

Стримы, камеру, самомут и самодеафен не логируем. Вход/выход/перемещение берём
из событий трекера (voice_tracker.py), серверный мут и деафен смотрим сами.

Игнор-список (/settings → Логи → Игнор голоса): голосовые каналы и категории, события в которых
не пишутся. Вход и выход в игнорируемом канале пропускаются, перемещение пишется,
если хотя бы один из двух каналов не игнорируется. Рейтингу по голосу это не мешает:
трекер время считает независимо.
"""
import logging
from dataclasses import replace
from types import SimpleNamespace

import disnake
from disnake.ext import commands

from bot.ui import embeds
from bot.ui.settings import ToggleListPage
from bot.utils.audit import find_audit_entry
from bot.cogs.voice.voice_tracker import VoiceChange

log = logging.getLogger("insanebot.voice_log")

Inter = disnake.ApplicationCommandInteraction




class VoiceLog(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        self._ignore_cache: dict[int, set[int]] = {}
        self._before_trigger: dict[tuple[int, int], tuple] = {}
        bot.settings.register(
            ToggleListPage(
                key="voice_ignore",
                category="logs",
                title="Игнор голоса",
                icon="🔇",
                order=40,
                summary="Голосовые каналы и категории, где не ведётся лог голоса",
                kind="channel",
                channel_types=[
                    disnake.ChannelType.voice,
                    disnake.ChannelType.stage_voice,
                    disnake.ChannelType.category,
                ],
                get=self._ignored,
                add=self._ignore_add,
                remove=self._ignore_remove,
                intro="Касается только логов. Рейтинг по голосу получит свой список.",
            )
        )

    def _send(self, guild: disnake.Guild, embed: disnake.Embed, event: str | None = None) -> None:
        logs = getattr(self.bot, "logs", None)
        if logs is None:
            log.warning("Модуль логов не загружен, запись пропущена")
            return
        logs.send(guild, "voice", embed, event=event)

    # ---------- игнор-список ----------

    async def _ignored(self, guild_id: int) -> set[int]:
        """Игнор-список из БД; держим в памяти, чтобы не ходить в БД на каждое событие."""
        if guild_id not in self._ignore_cache:
            self._ignore_cache[guild_id] = await self.bot.db.get_voice_ignored(guild_id)
        return self._ignore_cache[guild_id]

    async def _ignore_add(self, guild_id: int, channel_id: int) -> None:
        await self.bot.db.add_voice_ignored(guild_id, channel_id)
        (await self._ignored(guild_id)).add(channel_id)

    async def _ignore_remove(self, guild_id: int, channel_id: int) -> None:
        await self.bot.db.remove_voice_ignored(guild_id, channel_id)
        (await self._ignored(guild_id)).discard(channel_id)

    async def _is_ignored(self, guild_id: int, channel) -> bool:
        """Канал игнорируется сам или через свою категорию."""
        if channel is None:
            return False
        ignored = await self._ignored(guild_id)
        return channel.id in ignored or getattr(channel, "category_id", None) in ignored

    # ---------- голосовые комнаты ----------

    def _through_trigger(self, change: VoiceChange) -> VoiceChange | None:
        """Прячет канал «Создать комнату»: в логе остаётся переход сразу в комнату."""
        guild_id = change.member.guild.id
        trigger = getattr(self.bot, "room_triggers", {}).get(guild_id)
        if trigger is None:
            return change
        key = (guild_id, change.member.id)
        if change.after is not None and change.after.id == trigger:
            self._before_trigger[key] = (change.before, change.spent, change.exact)
            return None
        if change.before is None or change.before.id != trigger:
            return change
        source, spent, exact = self._before_trigger.pop(key, (None, None, False))
        if source is None:
            return None if change.after is None else replace(change, kind="join", before=None)
        if source == change.after:
            return None
        kind = "leave" if change.after is None else "move"
        return replace(change, kind=kind, before=source, spent=spent, exact=exact)

    def _shown(self, channel):
        """Комнату пишем названием: после удаления канала упоминание не откроется."""
        if channel is None or channel.id not in getattr(self.bot, "room_ids", ()):
            return channel
        return SimpleNamespace(id=channel.id, mention=f"**{embeds.clean(channel.name, 100)}**")

    # ---------- логи ----------

    @commands.Cog.listener()
    async def on_voice_session_change(self, change: VoiceChange):
        change = self._through_trigger(change)
        if change is None:
            return
        guild = change.member.guild
        before_ignored = await self._is_ignored(guild.id, change.before)
        after_ignored = await self._is_ignored(guild.id, change.after)
        if change.kind == "join" and after_ignored:
            return
        if change.kind == "leave" and before_ignored:
            return
        if change.kind == "move" and before_ignored and after_ignored:
            return
        # длительность показываем, только если известно реальное время входа
        spent = change.spent if change.exact else None
        before, after = self._shown(change.before), self._shown(change.after)
        if change.kind == "join":
            embed = embeds.voice_join(change.member, after)
        elif change.kind == "leave":
            embed = embeds.voice_leave(change.member, before, spent)
        else:
            embed = embeds.voice_move(change.member, before, after, spent)
        self._send(guild, embed, event="voice.session")

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: disnake.Member, before: disnake.VoiceState, after: disnake.VoiceState
    ):
        if member.bot:
            return
        # mute / deaf: это серверные флаги (самомут называется self_mute и не логируется)
        for attr in ("mute", "deaf"):
            if getattr(before, attr) != getattr(after, attr):
                await self._server_state(member, after, attr)

    async def _server_state(self, member: disnake.Member, after: disnake.VoiceState, attr: str):
        if await self._is_ignored(member.guild.id, after.channel):
            return
        enabled = getattr(after, attr)
        entry = await find_audit_entry(
            member.guild,
            disnake.AuditLogAction.member_update,
            member.id,
            check=lambda e: getattr(e.after, attr, None) == enabled,
        )
        moderator_id = entry.user.id if entry is not None and entry.user is not None else None
        self._send(
            member.guild,
            embeds.voice_restrict(member, attr, enabled, self._shown(after.channel), moderator_id=moderator_id),
            event="voice.restrict",
        )


def setup(bot: commands.InteractionBot):
    bot.add_cog(VoiceLog(bot))