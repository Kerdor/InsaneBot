import asyncio
import time

import disnake
from disnake import ui
from disnake.ext import commands

from bot.cogs.levels.levels import level_progress
from bot.cogs.voice.voice_rating import period_starts
from bot.ui import card, embeds, emojis

Inter = disnake.ApplicationCommandInteraction
MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня",
          "июля", "августа", "сентября", "октября", "ноября", "декабря")
CLICK_COOLDOWN = 3  # секунд между нажатиями, после которых бот что-то рисует или считает


def number(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def voice_text(minutes: int) -> str:
    """Коротко, чтобы влезло в карточку."""
    return f"{minutes} мин" if minutes < 60 else f"{number(minutes // 60)} ч"


class Profile(commands.Cog):
    """/profile: карточка участника картинкой. Под ней «подробнее» и настройка вида.

    Кнопки ловятся по custom_id, поэтому живут и после перезапуска.
    """

    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        self._clicks: dict[int, float] = {}

    # ---------- данные и картинка ----------

    async def _totals(self, guild_id: int, user_id: int):
        starts = period_starts()
        args = (guild_id, user_id, starts["today"], starts["week"], starts["month"])
        voice = await self.bot.db.get_voice_totals(*args)
        messages = await self.bot.db.get_message_totals(*args)
        level = level_progress(await self.bot.db.get_xp(guild_id, user_id))
        return voice, messages, level

    async def _rank(self, guild: disnake.Guild, user_id: int) -> str:
        """Место по XP среди тех, кто сейчас на сервере."""
        above = await self.bot.db.get_xp_above(guild.id, user_id)
        if above is None:
            return "—"
        return f"#{1 + sum(1 for other in above if guild.get_member(other) is not None)}"

    async def _card(self, member: disnake.Member, style: str, color: str) -> disnake.File:
        voice, messages, (level, have, need) = await self._totals(member.guild.id, member.id)
        joined = member.joined_at
        data = card.CardData(
            name=card.clean_name(member.display_name, member.name),
            joined=f"с {MONTHS[joined.month - 1]} {joined.year}" if joined else "",
            level=level,
            have=have,
            need=need,
            voice=voice_text(voice["total"]),
            messages=number(messages["total"]),
            rank=await self._rank(member.guild, member.id),
        )
        avatar = await member.display_avatar.replace(size=256, static_format="png").read()
        image = await asyncio.to_thread(card.render, data, avatar, style, color)
        return disnake.File(image, filename="profile.png")

    async def _style(self, user_id: int) -> tuple[str, str]:
        stored = await self.bot.db.get_profile_style(user_id)
        return stored or (card.DEFAULT_STYLE, card.DEFAULT_COLOR)

    # ---------- команда ----------

    @commands.slash_command(description="Профиль участника")
    @commands.guild_only()
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def profile(
        self,
        inter: Inter,
        user: disnake.Member = commands.Param(None, description="Участник (по умолчанию ты)"),
    ):
        member = user or inter.author
        if member.bot:
            await inter.response.send_message(
                embed=embeds.error("У ботов профиля нет."), ephemeral=True
            )
            return
        await inter.response.defer()  # картинка может рисоваться дольше трёх секунд
        file = await self._card(member, *await self._style(member.id))
        buttons = [
            ui.Button(emoji=emojis.get("overview"), custom_id=f"card:more:{member.id}"),
            ui.Button(emoji=emojis.get("settings"), custom_id=f"card:set:{member.id}"),
        ]
        await inter.edit_original_response(file=file, components=buttons)

    # ---------- кнопки и меню ----------

    def _too_fast(self, user_id: int) -> bool:
        now = time.monotonic()
        if now - self._clicks.get(user_id, -CLICK_COOLDOWN) < CLICK_COOLDOWN:
            return True
        self._clicks[user_id] = now
        return False

    def _menus(self, style: str, color: str) -> list:
        return [
            ui.StringSelect(
                custom_id="card:style",
                options=[disnake.SelectOption(label=label, value=key, default=key == style)
                         for key, label in card.STYLES.items()],
            ),
            ui.StringSelect(
                custom_id="card:color",
                options=[disnake.SelectOption(label=label, value=key, default=key == color)
                         for key, (label, _) in card.COLORS.items()],
            ),
        ]

    async def _refuse(self, inter: disnake.MessageInteraction, text: str) -> None:
        await inter.response.send_message(embed=embeds.error(text), ephemeral=True)

    @commands.Cog.listener()
    async def on_button_click(self, inter: disnake.MessageInteraction):
        parts = (inter.component.custom_id or "").split(":")
        if len(parts) != 3 or parts[0] != "card" or inter.guild is None:
            return
        _, action, raw_id = parts
        owner_id = int(raw_id)
        if action == "set" and inter.author.id != owner_id:
            await self._refuse(inter, "Настраивать карточку может только её владелец.")
            return
        member = inter.guild.get_member(owner_id)
        if member is None:
            await self._refuse(inter, "Этого участника уже нет на сервере.")
            return
        if self._too_fast(inter.author.id):
            await self._refuse(inter, "Не так быстро, подожди пару секунд.")
            return
        if action == "more":
            voice, messages, level = await self._totals(inter.guild.id, member.id)
            await inter.response.send_message(
                embed=embeds.profile_card(member, voice=voice, messages=messages, level=level),
                ephemeral=True,
            )
        elif action == "set":
            await inter.response.defer(with_message=True, ephemeral=True)
            style, color = await self._style(member.id)
            await inter.edit_original_response(
                file=await self._card(member, style, color),
                components=self._menus(style, color),
            )

    @commands.Cog.listener()
    async def on_dropdown(self, inter: disnake.MessageInteraction):
        custom_id = inter.component.custom_id
        if custom_id not in ("card:style", "card:color") or inter.guild is None:
            return
        # меню эфемерное, его видит только владелец; меняем всегда вид нажавшего
        value = inter.values[0]
        style, color = await self._style(inter.author.id)
        if custom_id == "card:style" and value in card.STYLES:
            style = value
        elif custom_id == "card:color" and value in card.COLORS:
            color = value
        if self._too_fast(inter.author.id):
            await self._refuse(inter, "Не так быстро, подожди пару секунд.")
            return
        await inter.response.defer()
        await self.bot.db.set_profile_style(inter.author.id, style, color)
        await inter.edit_original_response(
            file=await self._card(inter.author, style, color),
            attachments=[],  # старая картинка заменяется новой
            components=self._menus(style, color),
        )


def setup(bot: commands.InteractionBot):
    bot.add_cog(Profile(bot))
