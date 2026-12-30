"""Элементы управления голосовой комнатой: панель в чате комнаты, выбор людей, окошки ввода.

Панель собрана на Components V2 (стиль в ui/layout.py). Нажатия её кнопок ловит
cog по custom_id "room:...", поэтому они живут и после перезапуска.
Здесь только кнопки и окошки. Вся логика и проверки прав в cogs/voice/voice_rooms.py.
"""
import logging

import disnake
from disnake import ui

from bot.ui import embeds, emojis, layout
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


def _button(action: str, icon: str, active: bool = False) -> ui.Button:
    style = disnake.ButtonStyle.success if active else disnake.ButtonStyle.secondary
    return ui.Button(emoji=emojis.get(icon), style=style, custom_id=f"room:{action}")


def room_panel(owner_id: int, locked: bool, hidden: bool, limit: int, lists: dict) -> list:
    """Панель в чате комнаты. lists: {'allow' | 'block' | 'mute': {user_id}}.

    Кнопки без подписей, чтобы были одного размера: что они делают, написано в тексте
    в том же порядке. Добавляя кнопку, добавь её и в расшифровку.
    """
    e = emojis.get
    if locked:
        access = f"{e('lock')} **Закрыта** · заходят только из списка «Пускать»"
    elif hidden:
        access = f"{e('unlock')} **Открыта** · но зайти может только тот, кто её видит"
    else:
        access = f"{e('unlock')} **Открыта** · заходят все, кроме списка «Не пускать»"
    visible = (
        f"{e('hide')} **Скрыта** · видят «Пускать» и те, кто уже внутри"
        if hidden
        else f"{e('show')} **Видна** в списке каналов"
    )
    info = [
        f"Хозяин: <@{owner_id}>", "", access, visible,
        f"{e('limit')} Лимит: **{limit or 'без лимита'}**",
    ]
    for kind, label in (("allow", "Пускать"), ("block", "Не пускать"), ("mute", "Не говорят")):
        ids = sorted(lists.get(kind, ()))
        if ids:
            info.append(f"{e(kind)} {label}: " + " ".join(f"<@{i}>" for i in ids))

    # замок и скрытие показывают, что произойдёт по нажатию
    lock_icon = "unlock" if locked else "lock"
    hide_icon = "show" if hidden else "hide"
    legend = [
        f"{e(lock_icon)} {'открыть' if locked else 'закрыть'} · "
        f"{e(hide_icon)} {'показать' if hidden else 'скрыть'} · "
        f"{e('rename')} название · {e('limit')} лимит",
        f"{e('allow')} пускать · {e('block')} не пускать · "
        f"{e('kick')} выгнать · {e('mute')} запретить говорить",
        f"{e('give')} передать · {e('claim')} забрать · {e('presets')} наборы",
    ]

    return [
        layout.block(
            layout.title("Твоя комната"),
            layout.text(*info),
            layout.line(),
            layout.text(*legend),
            ui.ActionRow(
                _button("lock", lock_icon, locked),
                _button("hide", hide_icon, hidden),
                _button("name", "rename"),
                _button("limit", "limit"),
            ),
            ui.ActionRow(*(_button(a, a) for a in ("allow", "block", "kick", "mute"))),
            ui.ActionRow(*(_button(a, a) for a in ("give", "claim", "presets"))),
            layout.text("-# Настраивает только хозяин. Пустая комната удаляется."),
        )
    ]


class _Picker(ui.UserSelect):
    """Меню списка: отмеченные в нём люди и есть список. Для «Выгнать» и «Передать» отметок нет."""

    def __init__(self, cog, action: str, placeholder: str, selected):
        if action in ("kick", "give"):
            most = 10 if action == "kick" else 1
            super().__init__(placeholder=placeholder, min_values=1, max_values=most)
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