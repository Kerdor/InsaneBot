"""Элементы управления голосовой комнатой: панель в чате комнаты, выбор людей, окошки ввода.

Здесь только кнопки и окошки. Вся логика и проверки прав в cogs/voice/voice_rooms.py.
"""
import logging

import disnake
from disnake import ui

from bot.ui import embeds
from bot.ui.settings import HandlerButton

log = logging.getLogger("insanebot.rooms")


async def report(cog, error: Exception, inter) -> None:
    log.exception("Ошибка в управлении комнатой", exc_info=error)
    cog.bot.dispatch("system_error", "голосовая комната", error, inter)
    embed = embeds.error("Что-то пошло не так.")
    try:
        if inter.response.is_done():
            await inter.followup.send(embed=embed, ephemeral=True)
        else:
            await inter.response.send_message(embed=embed, ephemeral=True)
    except disnake.HTTPException:
        pass


class RoomView(ui.View):
    """Панель комнаты. Постоянная: кнопки живут после перезапуска бота."""

    def __init__(self, cog, locked: bool = True):
        super().__init__(timeout=None)
        self.cog = cog
        grey = disnake.ButtonStyle.secondary
        buttons = [
            ("lock", "Открыть" if locked else "Закрыть", "🔓" if locked else "🔒",
             disnake.ButtonStyle.success if locked else grey, 0),
            ("name", "Название", "✏️", grey, 0),
            ("limit", "Лимит", "👥", grey, 0),
            ("claim", "Забрать", "👑", grey, 0),
            ("allow", "Пускать", "✅", grey, 1),
            ("block", "Не пускать", "⛔", grey, 1),
            ("kick", "Выгнать", "👢", grey, 1),
            ("mute", "Запретить говорить", "🔇", grey, 1),
            ("presets", "Наборы", "💾", grey, 2),
        ]
        for action, label, emoji, style, row in buttons:
            self.add_item(
                HandlerButton(
                    self._handler(action),
                    label=label,
                    emoji=emoji,
                    style=style,
                    row=row,
                    custom_id=f"room:{action}",
                )
            )

    def _handler(self, action: str):
        async def handler(inter: disnake.MessageInteraction):
            await self.cog.on_button(inter, action)

        return handler

    async def on_error(self, error, item, inter):
        await report(self.cog, error, inter)


class _Picker(ui.UserSelect):
    """Меню списка: отмеченные в нём люди и есть список. Для «Выгнать» отметок нет."""

    def __init__(self, cog, action: str, placeholder: str, selected):
        if action == "kick":
            super().__init__(placeholder=placeholder, min_values=1, max_values=10)
        else:
            # min_values=0: можно снять все отметки и очистить список
            super().__init__(
                placeholder=placeholder, min_values=0, max_values=25, default_values=list(selected)
            )
        self.cog = cog
        self.action = action

    async def callback(self, inter: disnake.MessageInteraction):
        # при пустом выборе disnake отдаёт None, а не пустой список
        await self.cog.on_pick(inter, self.action, [user.id for user in self.values or []])


class PickView(ui.View):
    """Временное меню выбора людей (видит только хозяин)."""

    def __init__(self, cog, action: str, placeholder: str, selected=()):
        super().__init__(timeout=120)
        self.cog = cog
        self.add_item(_Picker(cog, action, placeholder, selected))

    async def on_error(self, error, item, inter):
        await report(self.cog, error, inter)


class RoomModal(ui.Modal):
    """Окошко с одним полем: название комнаты, лимит или название набора."""

    def __init__(self, cog, action: str, custom_id: str):
        self.cog = cog
        self.action = action
        if action == "name":
            title, field = "Название комнаты", ui.TextInput(
                label="Новое название", custom_id="value", min_length=1, max_length=100
            )
        elif action == "preset":
            title, field = "Сохранить набор", ui.TextInput(
                label="Название набора (то же имя перезапишет)",
                custom_id="value", min_length=1, max_length=30,
            )
        else:
            title, field = "Лимит участников", ui.TextInput(
                label="От 1 до 99 (0 = без лимита)", custom_id="value", min_length=1, max_length=2
            )
        super().__init__(title=title, custom_id=custom_id, timeout=300, components=[field])

    async def callback(self, inter: disnake.ModalInteraction):
        await self.cog.on_modal(inter, self.action, inter.text_values["value"])

    async def on_error(self, error, inter):
        await report(self.cog, error, inter)

class PresetView(ui.View):
    """Наборы настроек (видит только хозяин): выбрать из меню, потом нажать кнопку."""

    def __init__(self, cog, presets: list[dict], selected: int | None = None):
        super().__init__(timeout=180)
        self.cog = cog
        current = next((p for p in presets if p["id"] == selected), None)
        if presets:
            options = [
                disnake.SelectOption(
                    label=p["name"],
                    value=str(p["id"]),
                    emoji="⭐" if p["is_main"] else "💾",
                    default=p["id"] == selected,
                )
                for p in presets
            ]
            menu = ui.StringSelect(placeholder="Выбери набор", options=options, row=0)

            async def on_select(inter: disnake.MessageInteraction):
                await cog.on_preset(inter, "show", int(menu.values[0]))

            menu.callback = on_select
            self.add_item(menu)

        main_label = "Убрать основной" if current and current["is_main"] else "Сделать основным"
        for action, label, style, row in (
            ("apply", "Применить", disnake.ButtonStyle.primary, 1),
            ("main", main_label, disnake.ButtonStyle.secondary, 1),
            ("delete", "Удалить", disnake.ButtonStyle.danger, 1),
            ("save", "Сохранить текущие", disnake.ButtonStyle.success, 2),
        ):
            self.add_item(
                HandlerButton(
                    self._handler(action, selected),
                    label=label,
                    style=style,
                    row=row,
                    disabled=action != "save" and current is None,
                )
            )

    def _handler(self, action: str, selected: int | None):
        async def handler(inter: disnake.MessageInteraction):
            await self.cog.on_preset(inter, action, selected)

        return handler

    async def on_error(self, error, item, inter):
        await report(self.cog, error, inter)