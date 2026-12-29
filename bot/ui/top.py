"""Каркас /top: реестр разделов и интерактивное сообщение с кнопками.

Как добавить раздел рейтинга (без правки чужих файлов):
1. Сделай наследника TopBoard: key, title, icon, ranking(), при нужде fmt().
2. В __init__ своего cog'а: bot.tops.register(МойРаздел(...)).

Кнопки разделов лежат в одном ряду, поэтому разделов не больше пяти (для большего
числа ряд заменим выпадающим меню).
Сообщение эфемерное: видит и нажимает только тот, кто открыл /top.
"""
from __future__ import annotations

import logging
from typing import Awaitable, Callable

import disnake
from disnake import ui

from bot.ui import embeds
from bot.ui.settings import HandlerButton

log = logging.getLogger("insanebot.top")

TOP_LIMIT = 10
VIEW_TIMEOUT = 300  # секунд без нажатий, потом кнопки убираются
MAX_BOARDS = 5      # кнопок в ряду

# (ключ, подпись на кнопке и в заголовке). Ключи понимают все разделы.
PERIODS = (
    ("today", "Сегодня"),
    ("week", "7 дней"),
    ("month", "30 дней"),
    ("year", "Год"),
    ("all", "Всё время"),
)
PERIOD_LABELS = dict(PERIODS)
DEFAULT_PERIOD = "week"

BOARD_ROW, PERIOD_ROW = 0, 1


class TopBoard:
    """Один раздел рейтинга. Наследник задаёт поля и ranking()."""

    key = ""
    title = ""
    icon = "🏆"
    order = 100  # меньше = левее

    async def ranking(self, guild: disnake.Guild, period: str) -> list[tuple[int, int]]:
        """[(user_id, значение)] по убыванию, только участники, которые сейчас на сервере."""
        raise NotImplementedError

    def fmt(self, value: int) -> str:
        return str(value)


class TopRegistry:
    def __init__(self):
        self._boards: dict[str, TopBoard] = {}

    def register(self, board: TopBoard) -> None:
        """Повторная регистрация с тем же ключом заменяет раздел (перезагрузка cog'а)."""
        if len(self._boards) >= MAX_BOARDS and board.key not in self._boards:
            raise ValueError("Разделов в /top больше пяти: нужно меню вместо кнопок")
        self._boards[board.key] = board

    def boards(self) -> list[TopBoard]:
        return sorted(self._boards.values(), key=lambda b: (b.order, b.title))

    def get(self, key: str) -> TopBoard | None:
        return self._boards.get(key)


class TopView(ui.View):
    def __init__(self, bot, owner_id: int, guild: disnake.Guild, board_key: str, period: str):
        super().__init__(timeout=VIEW_TIMEOUT)
        self.bot = bot
        self.owner_id = owner_id
        self.guild = guild
        self.board_key = board_key
        self.period = period
        self.origin: disnake.Interaction | None = None  # чем править сообщение при таймауте

    async def build(self) -> disnake.Embed:
        """Пересобирает кнопки и возвращает эмбед текущего раздела и периода."""
        board = self.bot.tops.get(self.board_key)
        rows = await board.ranking(self.guild, self.period)
        shown = [(i + 1, uid, board.fmt(v)) for i, (uid, v) in enumerate(rows[:TOP_LIMIT])]
        me = None
        for i, (uid, v) in enumerate(rows):
            if uid == self.owner_id:
                me = (i + 1, board.fmt(v))
                break

        self.clear_items()
        boards = self.bot.tops.boards()
        # с одним разделом переключать нечего
        for b in boards if len(boards) > 1 else []:
            self.add_item(
                HandlerButton(
                    self._pick(board=b.key),
                    label=b.title,
                    emoji=b.icon,
                    style=disnake.ButtonStyle.primary
                    if b.key == self.board_key
                    else disnake.ButtonStyle.secondary,
                    row=BOARD_ROW,
                )
            )
        for key, label in PERIODS:
            self.add_item(
                HandlerButton(
                    self._pick(period=key),
                    label=label,
                    style=disnake.ButtonStyle.primary
                    if key == self.period
                    else disnake.ButtonStyle.secondary,
                    row=PERIOD_ROW,
                )
            )
        return embeds.top_board(
            board.title, board.icon, PERIOD_LABELS[self.period], shown, me
        )

    def _pick(self, *, board: str | None = None, period: str | None = None) -> Callable[..., Awaitable]:
        async def handler(inter: disnake.MessageInteraction):
            if board is not None:
                self.board_key = board
            if period is not None:
                self.period = period
            embed = await self.build()
            await inter.response.edit_message(embed=embed, view=self)

        return handler

    async def interaction_check(self, inter: disnake.MessageInteraction) -> bool:
        if inter.author.id != self.owner_id:
            await inter.response.send_message(
                embed=embeds.error("Это окно открыл другой участник. Набери /top сам."),
                ephemeral=True,
            )
            return False
        return True

    async def on_timeout(self) -> None:
        if self.origin is None:
            return
        try:
            await self.origin.edit_original_message(view=None)
        except disnake.HTTPException:
            pass  # сообщение закрыто или токен устарел: убирать нечего

    async def on_error(self, error: Exception, item: ui.Item, inter: disnake.MessageInteraction) -> None:
        log.exception("Ошибка в /top", exc_info=error)
        self.bot.dispatch("system_error", "окно /top", error, inter)
        embed = embeds.error("Что-то пошло не так. Я уже записал ошибку в лог.")
        try:
            if inter.response.is_done():
                await inter.followup.send(embed=embed, ephemeral=True)
            else:
                await inter.response.send_message(embed=embed, ephemeral=True)
        except disnake.HTTPException:
            pass