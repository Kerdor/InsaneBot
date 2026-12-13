"""Трекер голосовых сессий: кто в каком канале и с какого момента.

Сам ничего не логирует. Когда человек входит, выходит или меняет канал, трекер
рассылает событие bot.dispatch("voice_session_change", VoiceChange). Его слушают
логи («Голос»), а позже и рейтинг по времени: так время считается в одном месте.
"""
import time
from dataclasses import dataclass

import disnake
from disnake.ext import commands


@dataclass
class Session:
    channel_id: int
    since: float
    exact: bool  # False: человек уже был в канале при запуске бота, момент входа неизвестен


@dataclass
class VoiceChange:
    kind: str                # "join" | "leave" | "move"
    member: disnake.Member
    before: object | None    # канал, откуда ушёл (None при входе)
    after: object | None     # канал, куда пришёл (None при выходе)
    spent: int | None        # секунд в прежнем канале; None, если сессии не было
    exact: bool              # False: spent считается с запуска бота, а не с реального входа


class VoiceTracker(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        self.sessions: dict[tuple[int, int], Session] = {}

    @commands.Cog.listener()
    async def on_ready(self):
        # on_ready приходит и при переподключении: сверяем сессии с реальностью
        now = time.time()
        current: dict[tuple[int, int], int] = {}
        for guild in self.bot.guilds:
            for channel in [*guild.voice_channels, *guild.stage_channels]:
                for member in channel.members:
                    if not member.bot:
                        current[(guild.id, member.id)] = channel.id
        for key in list(self.sessions):
            if current.get(key) != self.sessions[key].channel_id:
                del self.sessions[key]  # ушёл, пока связи не было
        for key, channel_id in current.items():
            self.sessions.setdefault(key, Session(channel_id, now, exact=False))

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: disnake.Member, before: disnake.VoiceState, after: disnake.VoiceState
    ):
        if member.bot:
            return
        if before.channel == after.channel:
            return  # мут, деафен, стрим: канал тот же, сессию не трогаем

        key = (member.guild.id, member.id)
        now = time.time()
        old = self.sessions.pop(key, None)
        spent = int(now - old.since) if old is not None else None
        exact = old.exact if old is not None else True
        if after.channel is not None:
            self.sessions[key] = Session(after.channel.id, now, exact=True)

        if before.channel is None:
            kind = "join"
        elif after.channel is None:
            kind = "leave"
        else:
            kind = "move"
        self.bot.dispatch(
            "voice_session_change",
            VoiceChange(kind, member, before.channel, after.channel, spent, exact),
        )


def setup(bot: commands.InteractionBot):
    bot.add_cog(VoiceTracker(bot))