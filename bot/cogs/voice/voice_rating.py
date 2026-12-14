"""Счётчик минут для рейтинга по голосу.

«Пульс» раз в минуту смотрит, кто сейчас сидит в голосовых каналах (из кеша Discord),
и тем, кому время засчитывается, прибавляет минуту прямо в БД. Рестарт бота теряет
максимум одну минуту. Трекер из логов («Был в канале») не используется: у рейтинга
свои правила, это другая величина («Засчитано»).

Правила засчёта:
- AFK-канал сервера и каналы из игнора рейтинга (/settings → Голос) не считаются;
  игнор канала действует и на каналы внутри игнорируемой категории;
- обычный канал: нужно минимум двое людей без деафена (боты не в счёт), минуту
  получают все, кто не в деафене (самомут считается);
- stage-канал: минуту получают только спикеры (не слушатели), если в канале есть
  ещё хоть один человек.
Дни считаются по МСК (UTC+3, без перехода на летнее время).
"""
import logging
from datetime import datetime, timedelta, timezone

import disnake
from disnake.ext import commands, tasks

from bot.ui.settings import ToggleListPage

log = logging.getLogger("insanebot.voice_rating")

MSK = timezone(timedelta(hours=3))
PULSE_SECONDS = 60


def period_starts(now: datetime | None = None) -> dict[str, str]:
    """Первые дни периодов (включая сегодня) в виде 'ГГГГ-ММ-ДД' по МСК."""
    today = (now or datetime.now(MSK)).astimezone(MSK).date()
    return {
        "today": today.isoformat(),
        "week": (today - timedelta(days=6)).isoformat(),
        "month": (today - timedelta(days=29)).isoformat(),
        "year": (today - timedelta(days=364)).isoformat(),
    }


def _deaf(member: disnake.Member) -> bool:
    state = member.voice
    return state is None or state.self_deaf or state.deaf


def countable_members(channel) -> list[disnake.Member]:
    """Кому в этом канале прямо сейчас засчитывается минута."""
    humans = [m for m in channel.members if not m.bot]
    if isinstance(channel, disnake.StageChannel):
        if len(humans) < 2:
            return []
        return [m for m in humans if m.voice is not None and not m.voice.suppress and not _deaf(m)]
    active = [m for m in humans if not _deaf(m)]
    return active if len(active) >= 2 else []


class VoiceRating(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        self._ignore_cache: dict[int, set[int]] = {}
        bot.settings.register(
            ToggleListPage(
                key="rating_ignore",
                category="voice",
                title="Игнор рейтинга",
                icon="🚫",
                order=10,
                summary="Каналы и категории, где время не идёт в рейтинг",
                kind="channel",
                channel_types=[
                    disnake.ChannelType.voice,
                    disnake.ChannelType.stage_voice,
                    disnake.ChannelType.category,
                ],
                get=self._ignored,
                add=self._ignore_add,
                remove=self._ignore_remove,
                intro=(
                    "Минуты в этих каналах не засчитываются. AFK-канал сервера не считается "
                    "всегда. Уже набранное время не пропадает. Логи голоса это не затрагивает."
                ),
            )
        )

    def cog_unload(self):
        self.pulse.cancel()

    # ---------- игнор-список ----------

    async def _ignored(self, guild_id: int) -> set[int]:
        if guild_id not in self._ignore_cache:
            self._ignore_cache[guild_id] = await self.bot.db.get_rating_ignored(guild_id)
        return self._ignore_cache[guild_id]

    async def _ignore_add(self, guild_id: int, channel_id: int) -> None:
        await self.bot.db.add_rating_ignored(guild_id, channel_id)
        (await self._ignored(guild_id)).add(channel_id)

    async def _ignore_remove(self, guild_id: int, channel_id: int) -> None:
        await self.bot.db.remove_rating_ignored(guild_id, channel_id)
        (await self._ignored(guild_id)).discard(channel_id)

    # ---------- пульс ----------

    @commands.Cog.listener()
    async def on_ready(self):
        # on_ready приходит и при переподключении: второй раз цикл не запускаем
        if not self.pulse.is_running():
            self.pulse.start()

    @tasks.loop(seconds=PULSE_SECONDS)
    async def pulse(self):
        try:
            await self.tick()
        except Exception as exc:  # одна ошибка не должна убить цикл
            log.exception("Ошибка пульса рейтинга")
            self.bot.dispatch("system_error", "пульс рейтинга", exc, None)

    async def tick(self) -> int:
        """Один проход: прибавляет минуту всем, кому она положена. Возвращает число людей."""
        day = period_starts()["today"]
        rows: list[tuple[int, int, str]] = []
        for guild in self.bot.guilds:
            ignored = await self._ignored(guild.id)
            afk_id = guild.afk_channel.id if guild.afk_channel else None
            for channel in (*guild.voice_channels, *guild.stage_channels):
                if channel.id == afk_id or channel.id in ignored:
                    continue
                if channel.category_id in ignored:
                    continue
                for member in countable_members(channel):
                    rows.append((guild.id, member.id, day))
        if rows:
            await self.bot.db.add_voice_minutes(rows)
        return len(rows)


def setup(bot: commands.InteractionBot):
    bot.add_cog(VoiceRating(bot))