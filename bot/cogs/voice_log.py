"""Логи категории «Голос»: вход, выход, перемещение, серверный мут и деафен.

Стримы, камеру, самомут и самодеафен не логируем. Вход/выход/перемещение берём
из событий трекера (voice_tracker.py), серверный мут и деафен смотрим сами.
"""
import logging

import disnake
from disnake.ext import commands

from bot import embeds
from bot.audit import find_audit_entry
from bot.cogs.voice_tracker import VoiceChange

log = logging.getLogger("insanebot.voice_log")


class VoiceLog(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot

    def _send(self, guild: disnake.Guild, embed: disnake.Embed) -> None:
        logs = getattr(self.bot, "logs", None)
        if logs is None:
            log.warning("Модуль логов не загружен, запись пропущена")
            return
        logs.send(guild, "voice", embed)

    @commands.Cog.listener()
    async def on_voice_session_change(self, change: VoiceChange):
        # длительность показываем, только если известно реальное время входа
        spent = change.spent if change.exact else None
        if change.kind == "join":
            embed = embeds.voice_join(change.member, change.after)
        elif change.kind == "leave":
            embed = embeds.voice_leave(change.member, change.before, spent)
        else:
            embed = embeds.voice_move(change.member, change.before, change.after, spent)
        self._send(change.member.guild, embed)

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
            embeds.voice_restrict(member, attr, enabled, after.channel, moderator_id=moderator_id),
        )


def setup(bot: commands.InteractionBot):
    bot.add_cog(VoiceLog(bot))