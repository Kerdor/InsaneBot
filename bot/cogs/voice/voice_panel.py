"""Витрина рейтинга по голосу: одно сообщение бота в канале, обновляется раз в час.

Под сообщением кнопки периодов. Нажатие открывает эфемерное окно /top на нужном
периоде (топ и твоё место видишь только ты). Кнопки живут после перезапуска бота
(persistent view: timeout=None и постоянные custom_id).
Если сообщение удалили, бот отправит новое. Если удалили канал, витрина снимается.
Настраивается в /settings → Голос → Витрина рейтинга.
"""
import logging
import time
from datetime import datetime, timezone

import disnake
from disnake import ui
from disnake.ext import commands, tasks

from bot.ui import embeds
from bot.ui.settings import (
    EXTRA_ROW,
    SELECT_ROW,
    HandlerButton,
    HandlerChannelSelect,
    Page,
)
from bot.ui.top import PERIOD_LABELS, PERIODS, TOP_LIMIT, TopView

log = logging.getLogger("insanebot.voice_panel")

BOARD = "voice"
PANEL_PERIOD = "week"      # период, который показан в самом сообщении
REFRESH_MINUTES = 60
PRESS_COOLDOWN = 5         # секунд между нажатиями кнопок одного человека
CHANNEL_NAME = "🏆・рейтинг"
NEED_PERMS = ("view_channel", "send_messages", "embed_links")


class PanelView(ui.View):
    """Кнопки под витриной. Постоянные: переживают перезапуск бота."""

    def __init__(self, cog: "VoicePanel"):
        super().__init__(timeout=None)
        self.cog = cog
        for key, label in PERIODS:
            self.add_item(
                HandlerButton(
                    self._handler(key),
                    label=label,
                    style=disnake.ButtonStyle.secondary,
                    custom_id=f"toppanel:{BOARD}:{key}",
                    row=0,
                )
            )

    def _handler(self, period: str):
        async def handler(inter: disnake.MessageInteraction):
            await self.cog.on_press(inter, period)

        return handler

    async def on_error(self, error: Exception, item: ui.Item, inter: disnake.MessageInteraction) -> None:
        log.exception("Ошибка в кнопке витрины", exc_info=error)
        self.cog.bot.dispatch("system_error", "витрина рейтинга", error, inter)
        try:
            if inter.response.is_done():
                await inter.followup.send(embed=embeds.error("Что-то пошло не так."), ephemeral=True)
            else:
                await inter.response.send_message(embed=embeds.error("Что-то пошло не так."), ephemeral=True)
        except disnake.HTTPException:
            pass


class PanelPage(Page):
    key = "rating_panel"
    category = "voice"
    title = "Витрина рейтинга"
    icon = "🏆"
    summary = "Канал с топом, который обновляется раз в час"
    order = 20

    def __init__(self, cog: "VoicePanel"):
        self.cog = cog

    async def render(self, panel) -> list[str]:
        row = await self.cog.bot.db.get_top_panel(panel.guild.id, BOARD)
        lines = [
            "Бот держит в канале одно сообщение с топом за 7 дней и обновляет его раз в час. "
            "Кнопки под ним открывают топ за другой период и твоё место (видишь только ты)."
        ]
        if row:
            channel_id, message_id = row
            url = f"https://discord.com/channels/{panel.guild.id}/{channel_id}/{message_id}"
            lines.append(f"**Канал** {embeds.ARROW} <#{channel_id}>")
            lines.append(f"**Сообщение** {embeds.ARROW} [открыть]({url})")
        else:
            lines.append(f"**Канал** {embeds.ARROW} *не настроен*")
        lines.append("-# Выбери канал в меню: витрина появится там, прежняя уберётся.")
        lines.append("-# В канале лучше запретить писать всем, кроме бота (кнопка «Создать канал» делает это сама).")
        return lines

    async def items(self, panel) -> list[ui.Item]:
        async def on_pick(inter, values):
            channel = panel.guild.get_channel(values[0].id) if values else None
            note = await self.cog.place_panel(panel.guild, channel, inter.author)
            await panel.go(inter, page=self, note=note)

        async def on_create(inter):
            note = await self.cog.create_channel_and_panel(panel.guild, inter.author)
            await panel.go(inter, page=self, note=note)

        async def on_refresh(inter):
            ok = await self.cog.refresh(panel.guild.id)
            await panel.go(inter, page=self, note="Обновлено." if ok else "Витрина не настроена или недоступна.")

        async def on_remove(inter):
            removed = await self.cog.remove_panel(panel.guild.id)
            await panel.go(inter, page=self, note="Витрина убрана." if removed else "Витрина и не была настроена.")

        return [
            HandlerChannelSelect(
                on_pick,
                placeholder="Выбрать канал для витрины",
                channel_types=[disnake.ChannelType.text],
                min_values=1,
                max_values=1,
                row=SELECT_ROW,
            ),
            HandlerButton(on_create, label="Создать канал", emoji="➕", style=disnake.ButtonStyle.success, row=EXTRA_ROW),
            HandlerButton(on_refresh, label="Обновить сейчас", emoji="🔄", style=disnake.ButtonStyle.secondary, row=EXTRA_ROW),
            HandlerButton(on_remove, label="Убрать витрину", emoji="🗑️", style=disnake.ButtonStyle.danger, row=EXTRA_ROW),
        ]


class VoicePanel(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        self._last_press: dict[int, float] = {}
        bot.settings.register(PanelPage(self))

    def cog_unload(self):
        self.refresh_loop.cancel()

    @commands.Cog.listener()
    async def on_ready(self):
        # on_ready приходит и при переподключении: ничего не дублируем
        if not getattr(self, "_view_added", False):
            self.bot.add_view(PanelView(self))
            self._view_added = True
        if not self.refresh_loop.is_running():
            self.refresh_loop.start()

    # ---------- содержимое ----------

    async def _embed(self, guild: disnake.Guild) -> disnake.Embed:
        board = self.bot.tops.get(BOARD)
        rows = await board.ranking(guild, PANEL_PERIOD)
        shown = [(i + 1, uid, board.fmt(v)) for i, (uid, v) in enumerate(rows[:TOP_LIMIT])]
        return embeds.top_panel(
            board.title, board.icon, PERIOD_LABELS[PANEL_PERIOD], shown, datetime.now(timezone.utc)
        )

    # ---------- обновление ----------

    @tasks.loop(minutes=REFRESH_MINUTES)
    async def refresh_loop(self):
        try:
            for guild_id, _, _ in await self.bot.db.get_top_panels(BOARD):
                try:
                    await self.refresh(guild_id)
                except Exception as exc:  # один сервер не должен ломать остальные
                    log.exception("Ошибка обновления витрины")
                    self.bot.dispatch("system_error", "обновление витрины", exc, None)
        except Exception as exc:
            log.exception("Ошибка цикла витрины")
            self.bot.dispatch("system_error", "цикл витрины", exc, None)

    async def refresh(self, guild_id: int) -> bool:
        """Обновляет сообщение витрины. True, если витрина настроена и жива."""
        guild = self.bot.get_guild(guild_id)
        row = await self.bot.db.get_top_panel(guild_id, BOARD)
        if guild is None or row is None:
            return False
        channel_id, message_id = row
        channel = guild.get_channel(channel_id)
        if channel is None:  # канал удалили: витрину снимаем
            await self.bot.db.delete_top_panel(guild_id, BOARD)
            return False
        embed = await self._embed(guild)
        view = PanelView(self)
        try:
            await channel.get_partial_message(message_id).edit(embed=embed, view=view)
        except disnake.NotFound:  # сообщение удалили: отправляем заново
            try:
                message = await channel.send(embed=embed, view=view)
            except disnake.Forbidden:
                log.warning("Нет прав отправить витрину в канал %s", channel_id)
                return False
            await self.bot.db.set_top_panel(guild_id, BOARD, channel_id, message.id)
        except disnake.Forbidden:
            log.warning("Нет прав обновить витрину в канале %s", channel_id)
            return False
        return True

    # ---------- настройка (вызывается из страницы /settings) ----------

    async def place_panel(self, guild: disnake.Guild, channel, author) -> str:
        """Ставит витрину в канал. Возвращает заметку для панели настроек."""
        if not isinstance(channel, disnake.TextChannel):
            return "Нужен обычный текстовый канал."
        # бот не должен делать то, чего не мог бы сам нажавший
        if not channel.permissions_for(author).send_messages:
            return f"У тебя нет права писать в {channel.mention}."
        perms = channel.permissions_for(guild.me)
        if not all(getattr(perms, name) for name in NEED_PERMS):
            return f"У меня нет прав в {channel.mention} (нужны: видеть канал, писать, встраивать ссылки)."
        old = await self.bot.db.get_top_panel(guild.id, BOARD)
        try:
            message = await channel.send(embed=await self._embed(guild), view=PanelView(self))
        except disnake.HTTPException:
            return "Не получилось отправить сообщение в этот канал."
        await self.bot.db.set_top_panel(guild.id, BOARD, channel.id, message.id)
        if old and old != (channel.id, message.id):
            await self._delete_message(guild, *old)
        return f"Витрина создана в {channel.mention}."

    async def create_channel_and_panel(self, guild: disnake.Guild, author) -> str:
        if not (author.guild_permissions.manage_channels and guild.me.guild_permissions.manage_channels):
            return "Для создания канала нужно право «Управление каналами» у тебя и у меня."
        overwrites = {
            guild.default_role: disnake.PermissionOverwrite(
                send_messages=False,
                add_reactions=False,
                create_public_threads=False,
                create_private_threads=False,
                send_messages_in_threads=False,
            ),
            guild.me: disnake.PermissionOverwrite(
                view_channel=True, send_messages=True, embed_links=True, read_message_history=True
            ),
        }
        try:
            channel = await guild.create_text_channel(
                CHANNEL_NAME, overwrites=overwrites, reason="Витрина рейтинга InsaneBot"
            )
        except disnake.HTTPException:
            return "Не получилось создать канал."
        return await self.place_panel(guild, channel, author)

    async def remove_panel(self, guild_id: int) -> bool:
        guild = self.bot.get_guild(guild_id)
        row = await self.bot.db.get_top_panel(guild_id, BOARD)
        if row is None:
            return False
        await self.bot.db.delete_top_panel(guild_id, BOARD)
        if guild is not None:
            await self._delete_message(guild, *row)
        return True

    async def _delete_message(self, guild: disnake.Guild, channel_id: int, message_id: int) -> None:
        channel = guild.get_channel(channel_id)
        if channel is None:
            return
        try:
            await channel.get_partial_message(message_id).delete()
        except disnake.HTTPException:
            pass  # уже удалено или нет прав: не страшно

    # ---------- кнопки ----------

    async def on_press(self, inter: disnake.MessageInteraction, period: str) -> None:
        now = time.monotonic()
        if len(self._last_press) > 1000:  # чистим старое, чтобы словарь не рос
            self._last_press = {u: t for u, t in self._last_press.items() if now - t < PRESS_COOLDOWN}
        last = self._last_press.get(inter.author.id)
        if last is not None and now - last < PRESS_COOLDOWN:
            await inter.response.send_message(
                embed=embeds.error("Не так быстро, подожди пару секунд."), ephemeral=True
            )
            return
        self._last_press[inter.author.id] = now
        view = TopView(self.bot, inter.author.id, inter.guild, BOARD, period)
        embed = await view.build()
        await inter.response.send_message(embed=embed, view=view, ephemeral=True)
        view.origin = inter


def setup(bot: commands.InteractionBot):
    bot.add_cog(VoicePanel(bot))