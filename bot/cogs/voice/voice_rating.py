"""Счётчик минут для рейтинга по голосу.

«Пульс» раз в минуту смотрит, кто сейчас сидит в голосовых каналах (из кеша Discord),
и записывает каждому минуту прямо в БД. Рестарт бота теряет максимум одну минуту.
Трекер из логов («Был в канале») не используется: у рейтинга свои правила.

У минуты есть вид и вес (доля минуты, которая идёт в рейтинг):
- AFK-канал сервера и каналы из игнора рейтинга (/settings → Голос) не пишутся вовсе;
  игнор категории действует на каналы внутри;
- обычная: минимум двое людей без деафена (боты не в счёт), вес 1; самомут считается;
- в деафене: вес по умолчанию 0.1;
- один (или остальные в деафене): 0.1;
- слушатель на stage, когда кто-то выступает: 0.25.
Веса, кроме обычной минуты, меняются в /settings → Голос → Веса минут. Вес применяется
в момент записи, поэтому прошлое при изменении не пересчитывается.
Дни считаются по МСК (UTC+3, без перехода на летнее время).
"""
import logging
import time
from datetime import datetime, timedelta, timezone

import disnake
from disnake import ui
from disnake.ext import commands, tasks

from bot.ui import embeds
from bot.ui.settings import EXTRA_ROW, HandlerButton, Page, ToggleListPage
from bot.ui.top import TopBoard

log = logging.getLogger("insanebot.voice_rating")

MSK = timezone(timedelta(hours=3))
PULSE_SECONDS = 60
TOP_CACHE_SECONDS = 60  # как долго держим топ из БД, чтобы кнопками его не долбили

DEFAULT_WEIGHTS = (10, 10, 25)  # один, деафен, слушатель stage: в сотых долях минуты
WEIGHT_FIELDS = (("solo", "Один в канале"), ("deaf", "В деафене"), ("listen", "Слушатель на трибуне"))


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


def classify_members(channel) -> list[tuple[disnake.Member, str]]:
    """[(участник, вид минуты)]: "full", "solo", "deaf" или "listen". Боты не в счёт."""
    humans = [m for m in channel.members if not m.bot and m.voice is not None]
    awake = [m for m in humans if not _deaf(m)]
    stage = isinstance(channel, disnake.StageChannel)
    has_speaker = stage and any(not m.voice.suppress for m in humans)
    result = []
    for member in humans:
        if _deaf(member):
            kind = "deaf"
        elif stage and member.voice.suppress:
            kind = "listen" if has_speaker else "solo"
        elif stage:  # спикеру нужен хотя бы один человек рядом
            kind = "full" if len(humans) >= 2 else "solo"
        else:
            kind = "full" if len(awake) >= 2 else "solo"
        result.append((member, kind))
    return result


def parse_weight(raw: str) -> int | None:
    """'0,25' -> 25 (сотые доли). None, если это не число от 0 до 1."""
    try:
        value = float(raw.strip().replace(",", "."))
    except ValueError:
        return None
    if not 0 <= value <= 1:  # заодно отсеивает nan и inf
        return None
    return round(value * 100)


def fmt_weight(value: int) -> str:
    return f"{value / 100:g}"


class WeightsModal(ui.Modal):
    def __init__(self, page: "WeightsPage", panel, weights: tuple[int, int, int], custom_id: str):
        self.page = page
        self.panel = panel
        fields = [
            ui.TextInput(
                label=label, custom_id=key, value=fmt_weight(value), min_length=1, max_length=4
            )
            for (key, label), value in zip(WEIGHT_FIELDS, weights)
        ]
        super().__init__(title="Веса минут (от 0 до 1)", custom_id=custom_id,
                         timeout=300, components=fields)

    async def callback(self, inter: disnake.ModalInteraction):
        # пока окошко было открыто, права могли снять
        if not await self.panel.interaction_check(inter):
            return
        values = [parse_weight(inter.text_values[key]) for key, _ in WEIGHT_FIELDS]
        if None in values:
            note = "Не сохранено: нужны числа от 0 до 1, например 0.25."
        else:
            await self.page.cog.set_weights(inter.guild.id, tuple(values))
            note = "Сохранено. Действует на новые минуты."
        if self.panel.token in self.panel.bot.settings.panels:
            await self.panel.go(inter, page=self.page, note=note)
        else:  # панель успела закрыться, пока заполняли окошко
            await inter.response.send_message(note, ephemeral=True)

    async def on_error(self, error: Exception, inter: disnake.ModalInteraction):
        await self.panel.on_error(error, inter)


class WeightsPage(Page):
    key = "weights"
    category = "voice"
    title = "Веса минут"
    icon = "👥"
    summary = "Сколько стоит минута в одиночку, в деафене и на трибуне"
    order = 15

    def __init__(self, cog: "VoiceRating"):
        self.cog = cog

    async def render(self, panel) -> list[str]:
        solo, deaf, listen = await self.cog.weights(panel.guild.id)
        return [
            "Какая доля минуты идёт в рейтинг. Обычная минута (двое и больше) всегда 1.",
            f"**Один в канале** {embeds.ARROW} {fmt_weight(solo)}",
            f"**В деафене** {embeds.ARROW} {fmt_weight(deaf)}",
            f"**Слушатель на трибуне** {embeds.ARROW} {fmt_weight(listen)}",
            "-# Изменения действуют только вперёд. AFK и игнор не считаются никогда.",
        ]

    async def items(self, panel) -> list[ui.Item]:
        async def on_edit(inter):
            weights = await self.cog.weights(panel.guild.id)
            await inter.response.send_modal(
                WeightsModal(self, panel, weights, f"weights:{inter.id}")
            )

        return [
            HandlerButton(on_edit, label="Изменить", style=disnake.ButtonStyle.primary, row=EXTRA_ROW)
        ]


class VoiceBoard(TopBoard):
    """Раздел «Голос» в /top. Ушедших с сервера скрываем: вернутся, и минуты вернутся с ними."""

    key = "voice"
    title = "Голос"
    icon = "🔊"
    order = 10

    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        self._cache: dict[tuple[int, str | None], tuple[float, list[tuple[int, int]]]] = {}

    async def ranking(self, guild: disnake.Guild, period: str) -> list[tuple[int, int]]:
        since = None if period == "all" else period_starts()[period]
        key = (guild.id, since)
        now = time.monotonic()
        hit = self._cache.get(key)
        if hit is None or now - hit[0] >= TOP_CACHE_SECONDS:
            raw = await self.bot.db.get_voice_ranking(guild.id, since)
            # заодно выкидываем устаревшие записи (прошлые дни), чтобы кеш не рос
            self._cache = {
                k: v for k, v in self._cache.items() if now - v[0] < TOP_CACHE_SECONDS
            }
            self._cache[key] = (now, raw)
        else:
            raw = hit[1]
        return [(uid, minutes) for uid, minutes in raw if guild.get_member(uid) is not None]

    def fmt(self, value: int) -> str:
        return embeds.fmt_duration(value * 60)


class VoiceRating(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        self._ignore_cache: dict[int, set[int]] = {}
        self._weights_cache: dict[int, tuple[int, int, int]] = {}
        bot.settings.register(WeightsPage(self))
        bot.tops.register(VoiceBoard(bot))
        bot.settings.register(
            ToggleListPage(
                key="rating_ignore",
                category="voice",
                title="Игнор рейтинга",
                icon="🚫",
                order=10,
                summary="Где не считаются ни время в голосе, ни сообщения",
                kind="channel",
                channel_types=[
                    disnake.ChannelType.voice,
                    disnake.ChannelType.stage_voice,
                    disnake.ChannelType.text,
                    disnake.ChannelType.news,
                    disnake.ChannelType.forum,
                    disnake.ChannelType.category,
                ],
                get=self.ignored,
                add=self._ignore_add,
                remove=self._ignore_remove,
                intro=(
                    "Здесь не считаются минуты и сообщения. AFK-канал сервера не считается "
                    "всегда. Уже набранное не пропадает. Логи это не затрагивает."
                ),
            )
        )

    def cog_unload(self):
        self.pulse.cancel()

    # ---------- игнор-список ----------

    async def ignored(self, guild_id: int) -> set[int]:
        if guild_id not in self._ignore_cache:
            self._ignore_cache[guild_id] = await self.bot.db.get_rating_ignored(guild_id)
        return self._ignore_cache[guild_id]

    async def _ignore_add(self, guild_id: int, channel_id: int) -> None:
        await self.bot.db.add_rating_ignored(guild_id, channel_id)
        (await self.ignored(guild_id)).add(channel_id)

    async def _ignore_remove(self, guild_id: int, channel_id: int) -> None:
        await self.bot.db.remove_rating_ignored(guild_id, channel_id)
        (await self.ignored(guild_id)).discard(channel_id)

    # ---------- веса ----------

    async def weights(self, guild_id: int) -> tuple[int, int, int]:
        if guild_id not in self._weights_cache:
            stored = await self.bot.db.get_voice_weights(guild_id)
            self._weights_cache[guild_id] = stored or DEFAULT_WEIGHTS
        return self._weights_cache[guild_id]

    async def set_weights(self, guild_id: int, weights: tuple[int, int, int]) -> None:
        await self.bot.db.set_voice_weights(guild_id, *weights)
        self._weights_cache[guild_id] = weights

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
        """Один проход: пишет минуту всем в голосе. Возвращает число людей."""
        day = period_starts()["today"]
        rows: list[tuple] = []
        channel_rows: list[tuple] = []
        rooms = {row["channel_id"] for row in await self.bot.db.get_voice_rooms()}
        for guild in self.bot.guilds:
            ignored = await self.ignored(guild.id)
            solo, deaf, listen = await self.weights(guild.id)
            points = {"full": 100, "solo": solo, "deaf": deaf, "listen": listen}
            afk_id = guild.afk_channel.id if guild.afk_channel else None
            for channel in (*guild.voice_channels, *guild.stage_channels):
                if channel.id == afk_id or channel.id in ignored:
                    continue
                if channel.category_id in ignored:
                    continue
                for member, kind in classify_members(channel):
                    split = (int(kind == k) for k in ("full", "solo", "deaf", "listen"))
                    rows.append((guild.id, member.id, day, *split, points[kind]))
                    key = 0 if channel.id in rooms else channel.id  # 0 = личные комнаты
                    channel_rows.append((guild.id, key, member.id, day, points[kind]))
        if rows:
            await self.bot.db.add_voice_minutes(rows, channel_rows)
            levels = self.bot.get_cog("Levels")
            if levels is not None:
                await levels.add_voice([(g, u, points) for g, _, u, _, points in channel_rows])
        return len(rows)


def setup(bot: commands.InteractionBot):
    bot.add_cog(VoiceRating(bot))