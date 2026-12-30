"""XP и уровни.

XP даётся за засчитанные минуты в голосе (веса минут уже учтены) и за сообщения, но не
чаще раза в минуту, чтобы спам ничего не давал. Сколько давать, меняется в
/settings → Уровни и действует только вперёд. В базе XP лежит в сотых долях.
"""
import time

import disnake
from disnake import ui
from disnake.ext import commands

from bot.ui import embeds
from bot.ui.settings import EXTRA_ROW, HandlerButton, Page

DEFAULT_RATES = (10, 15)  # XP за минуту голоса, XP за сообщение (как при переносе старого времени)
MAX_RATE = 1000
MESSAGE_COOLDOWN = 60  # секунд между сообщениями, за которые даётся XP
RATE_FIELDS = (("voice", "За минуту в голосе"), ("message", "За сообщение"))


def xp_to_next(level: int) -> int:
    """Сколько XP от этого уровня до следующего (кривая как у MEE6)."""
    return 5 * level * level + 50 * level + 100


def level_progress(xp: int) -> tuple[int, int, int]:
    """(уровень, набрано на этом уровне, нужно до следующего)."""
    level = 0
    while xp >= xp_to_next(level):
        xp -= xp_to_next(level)
        level += 1
    return level, xp, xp_to_next(level)


def parse_rate(raw: str) -> int | None:
    raw = raw.strip()
    if not raw.isdecimal() or int(raw) > MAX_RATE:
        return None
    return int(raw)


class RatesModal(ui.Modal):
    def __init__(self, page: "RatesPage", panel, rates: tuple[int, int], custom_id: str):
        self.page = page
        self.panel = panel
        fields = [
            ui.TextInput(label=label, custom_id=key, value=str(value), min_length=1, max_length=4)
            for (key, label), value in zip(RATE_FIELDS, rates)
        ]
        super().__init__(title="Сколько давать XP (0–1000)", custom_id=custom_id,
                         timeout=300, components=fields)

    async def callback(self, inter: disnake.ModalInteraction):
        # пока окошко было открыто, права могли снять
        if not await self.panel.interaction_check(inter):
            return
        values = [parse_rate(inter.text_values[key]) for key, _ in RATE_FIELDS]
        if None in values:
            note = f"Не сохранено: нужны целые числа от 0 до {MAX_RATE}."
        else:
            await self.page.cog.set_rates(inter.guild.id, tuple(values))
            note = "Сохранено. Действует на новый опыт."
        if self.panel.token in self.panel.bot.settings.panels:
            await self.panel.go(inter, page=self.page, note=note)
        else:  # панель успела закрыться, пока заполняли окошко
            await inter.response.send_message(note, ephemeral=True)

    async def on_error(self, error: Exception, inter: disnake.ModalInteraction):
        await self.panel.on_error(error, inter)


class RatesPage(Page):
    key = "xp"
    category = "levels"
    title = "Начисление XP"
    icon = "🏆"
    summary = "Сколько XP дают голос и сообщения"
    order = 10

    def __init__(self, cog: "Levels"):
        self.cog = cog

    async def render(self, panel) -> list[str]:
        voice, message = await self.cog.rates(panel.guild.id)
        return [
            f"**За минуту в голосе** {embeds.ARROW} {voice} XP",
            f"**За сообщение** {embeds.ARROW} {message} XP, не чаще раза в минуту",
            "-# Изменения действуют только вперёд. Минуты считаются с учётом весов. "
            "Каналы из игнора рейтинга XP не дают.",
        ]

    async def items(self, panel) -> list[ui.Item]:
        async def on_edit(inter):
            rates = await self.cog.rates(panel.guild.id)
            await inter.response.send_modal(RatesModal(self, panel, rates, f"xp:{inter.id}"))

        return [
            HandlerButton(on_edit, label="Изменить", style=disnake.ButtonStyle.primary, row=EXTRA_ROW)
        ]


class Levels(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        self._rates: dict[int, tuple[int, int]] = {}
        self._last_message: dict[tuple[int, int], float] = {}
        bot.settings.register(RatesPage(self))

    async def rates(self, guild_id: int) -> tuple[int, int]:
        if guild_id not in self._rates:
            self._rates[guild_id] = await self.bot.db.get_xp_rates(guild_id) or DEFAULT_RATES
        return self._rates[guild_id]

    async def set_rates(self, guild_id: int, rates: tuple[int, int]) -> None:
        await self.bot.db.set_xp_rates(guild_id, *rates)
        self._rates[guild_id] = rates

    async def add_voice(self, rows: list[tuple[int, int, int]]) -> None:
        """rows = [(guild_id, user_id, засчитанное в сотых долях минуты)]."""
        gains = []
        for guild_id, user_id, points in rows:
            rate, _ = await self.rates(guild_id)
            if points * rate:
                gains.append((guild_id, user_id, points * rate))
        if gains:
            await self.bot.db.add_xp(gains)

    async def add_message(self, guild_id: int, user_id: int) -> None:
        _, rate = await self.rates(guild_id)
        now = time.monotonic()
        last = self._last_message.get((guild_id, user_id))
        if not rate or (last is not None and now - last < MESSAGE_COOLDOWN):
            return
        self._last_message[(guild_id, user_id)] = now
        await self.bot.db.add_xp([(guild_id, user_id, rate * 100)])


def setup(bot: commands.InteractionBot):
    bot.add_cog(Levels(bot))
