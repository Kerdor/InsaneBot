"""Каркас /settings: реестр страниц и панель с меню.

Как добавить настройку в новый модуль (без правки чужих файлов):
1. Сделай класс-страницу (наследник Page) или возьми готовую ToggleListPage.
2. В __init__ своего cog'а: bot.settings.register(МояСтраница(...)).
Категория страницы должна быть в CATEGORIES ниже; пустые категории в меню не показываются.

Панель собрана на Components V2 (стиль в ui/layout.py). disnake не умеет класть
такие компоненты во View, поэтому Panel сам хранит свои кнопки и меню, а нажатия
ему передаёт cogs/general/settings.py по custom_id "set:<панель>:<номер>".
Страницам это не видно: они по-прежнему отдают строки и элементы с номерами рядов.

Безопасность: панель эфемерная (видит только открывший), на каждое нажатие
заново проверяется право «Управление сервером» и то, что нажимает владелец панели.
Названия каналов и ролей в панели не пишем текстом, только упоминаниями (<#id>, <@&id>).
"""
from __future__ import annotations

import asyncio
import logging
import secrets
from typing import Awaitable, Callable, Iterable

import disnake
from disnake import ui

from bot.ui import embeds, emojis, layout

log = logging.getLogger("insanebot.settings")

PANEL_TIMEOUT = 300  # секунд без нажатий, потом элементы панели убираются
MAX_SHOWN = 40       # сколько каналов или ролей показываем списком

# ряды компонентов: у сообщения их максимум 5
SELECT_ROW, EXTRA_ROW, SWITCH_ROW, NAV_ROW = 0, 1, 2, 3

# значки страниц: (категория, ключ) -> имя из ui/emojis.py. Нет здесь: берётся Page.icon
PAGE_ICONS = {
    ("logs", "overview"): "overview",
    ("logs", "switches"): "bell",
    ("logs", "chat_ignore"): "chatoff",
    ("logs", "voice_ignore"): "mute",
    ("logs", "danger"): "warn",
    ("logs", "watch"): "show",
    ("moderation", "appeals"): "appeals",
    ("voice", "rating_ignore"): "block",
    ("voice", "weights"): "limit",
    ("voice", "rating_panel"): "trophy",
    ("voice", "rooms"): "plus",
    ("tickets", "tickets"): "tickets",
    ("levels", "xp"): "trophy",
}

# категории меню: ключ -> (название, запасная иконка). Свой значок зовётся как ключ
CATEGORIES = {
    "logs": ("Логи", "🧾"),
    "moderation": ("Модерация", "🛡️"),
    "voice": ("Голос", "🔊"),
    "tickets": ("Тикеты", "🎫"),
    "levels": ("Уровни", "🏆"),
}
# у каких категорий свой значок называется иначе, чем ключ
CATEGORY_ICONS = {"levels": "trophy"}

# строка под названием категории на главном экране
CATEGORY_HINTS = {
    "logs": "что писать и что пропускать",
    "moderation": "апелляции",
    "voice": "рейтинг, веса, витрина и комнаты",
    "tickets": "канал и поддержка",
    "levels": "опыт за голос и сообщения",
}


# ---------- элементы с готовым обработчиком ----------
class HandlerSelect(ui.StringSelect):
    def __init__(self, handler: Callable[..., Awaitable], **kwargs):
        super().__init__(**kwargs)
        self._handler = handler

    async def callback(self, inter: disnake.MessageInteraction):
        await self._handler(inter, list(self.values or []))  # пусто = None


class HandlerChannelSelect(ui.ChannelSelect):
    def __init__(self, handler: Callable[..., Awaitable], **kwargs):
        super().__init__(**kwargs)
        self._handler = handler

    async def callback(self, inter: disnake.MessageInteraction):
        await self._handler(inter, list(self.values or []))  # пусто = None


class HandlerRoleSelect(ui.RoleSelect):
    def __init__(self, handler: Callable[..., Awaitable], **kwargs):
        super().__init__(**kwargs)
        self._handler = handler

    async def callback(self, inter: disnake.MessageInteraction):
        await self._handler(inter, list(self.values or []))  # пусто = None


class HandlerButton(ui.Button):
    def __init__(self, handler: Callable[..., Awaitable], **kwargs):
        super().__init__(**kwargs)
        self._handler = handler

    async def callback(self, inter: disnake.MessageInteraction):
        await self._handler(inter)


# ---------- страницы и реестр ----------
class Page:
    """Одна страница настроек. Наследник задаёт поля и два метода."""

    key = ""          # уникален внутри категории
    category = ""     # ключ из CATEGORIES
    title = ""
    icon = "⚙️"
    summary = ""      # строка под названием в списке страниц
    order = 100       # меньше = выше в списке

    async def render(self, panel: "Panel") -> list[str]:
        """Строки описания страницы (заголовок и пометку добавит панель)."""
        raise NotImplementedError

    async def items(self, panel: "Panel") -> list[ui.Item]:
        """Элементы управления страницы (меню, кнопки). Ряды: SELECT_ROW и EXTRA_ROW."""
        return []


def page_icon(page: Page):
    name = PAGE_ICONS.get((page.category, page.key))
    return emojis.get(name) if name else page.icon


class SettingsRegistry:
    def __init__(self):
        self._pages: dict[str, dict[str, Page]] = {}
        self.panels: dict[str, Panel] = {}  # открытые панели по их токену

    def register(self, page: Page) -> None:
        """Повторная регистрация с тем же ключом заменяет страницу (перезагрузка cog'а)."""
        if page.category not in CATEGORIES:
            raise ValueError(f"Неизвестная категория настроек: {page.category}")
        self._pages.setdefault(page.category, {})[page.key] = page

    def pages(self, category: str) -> list[Page]:
        return sorted(self._pages.get(category, {}).values(), key=lambda p: (p.order, p.title))

    def page(self, category: str, key: str) -> Page | None:
        return self._pages.get(category, {}).get(key)

    def categories(self) -> list[tuple[str, str, str]]:
        """[(ключ, название, иконка)] только для категорий, где есть страницы."""
        return [(k, t, i) for k, (t, i) in CATEGORIES.items() if self._pages.get(k)]


# ---------- панель ----------
class Panel:
    """Три уровня: главная (категории) -> категория (страницы) -> страница."""

    def __init__(self, bot, owner_id: int, guild: disnake.Guild):
        self.bot = bot
        self.owner_id = owner_id
        self.guild = guild
        self.state: dict[str, dict] = {}  # временное состояние страниц (например, номер листа)
        self.origin: disnake.Interaction | None = None  # чем править сообщение при таймауте
        self.token = secrets.token_hex(8)
        self._items: dict[str, ui.Item] = {}  # custom_id -> элемент текущего экрана
        self._added: list[ui.Item] = []
        self._seq = 0  # номера не повторяются: нажатие на старом экране не попадёт в новую кнопку
        self._screen: tuple = ("", [], None)
        self._timer: asyncio.Task | None = None

    # ----- построение экрана -----
    def add_item(self, item: ui.Item) -> None:
        self._added.append(item)

    async def build(
        self,
        category: str | None = None,
        page: Page | None = None,
        note: str | None = None,
    ) -> list:
        """Собирает элементы и возвращает компоненты для текущего экрана."""
        self._added = []
        registry: SettingsRegistry = self.bot.settings
        if page is not None:
            category = page.category
            lines = await page.render(self)
            items = await page.items(self)
            self._add_back(lambda inter: self.go(inter, category=category))
            for item in items:
                self.add_item(item)
            self._add_page_switcher(category, current=page)
            return self._assemble(f"{page_icon(page)} {page.title}", lines, note)
        if category is not None and registry.pages(category):
            title, _ = CATEGORIES[category]
            lines = []
            for p in registry.pages(category):
                lines.append(f"**{page_icon(p)} {p.title}**")
                if p.summary:
                    lines.append(f"-# {p.summary}")
            self._add_page_switcher(category, current=None)
            self._add_back(lambda inter: self.go(inter))
            return self._assemble(f"{emojis.get(CATEGORY_ICONS.get(category, category))} {title}", lines, note)
        # главная
        lines = ["-# Выбери раздел в меню ниже", ""]
        options = []
        for key, title, _ in registry.categories():
            names = ", ".join(p.title for p in registry.pages(key))
            hint = CATEGORY_HINTS.get(key)
            lines.append(f"{emojis.get(CATEGORY_ICONS.get(key, key))} **{title}**" + (f" · {hint}" if hint else ""))
            options.append(
                disnake.SelectOption(
                    label=title, value=key, emoji=emojis.get(CATEGORY_ICONS.get(key, key)), description=names[:100]
                )
            )
        if options:
            self.add_item(
                HandlerSelect(
                    self._on_category, placeholder="Выбери раздел", options=options, row=SELECT_ROW
                )
            )
        else:
            lines.append("Настроек пока нет.")
        return self._assemble(f"{emojis.get('settings')} Настройки", lines, note)

    def _assemble(self, title: str, lines: list[str], note: str | None) -> list:
        """Раздаёт элементам custom_id, раскладывает по рядам и заворачивает в блок."""
        items: dict[str, ui.Item] = {}
        rows: dict[int, list[ui.Item]] = {}
        for item in self._added:
            self._seq += 1
            item.custom_id = f"set:{self.token}:{self._seq}"
            emoji = getattr(item, "emoji", None)
            if emoji is not None and str(emoji) in emojis.SWAP:
                item.emoji = emojis.get(emojis.SWAP[str(emoji)])
            items[item.custom_id] = item
            rows.setdefault(item.row or 0, []).append(item)
        self._items = items
        self._screen = (title, lines, note)
        return self._draw(title, lines, note, [ui.ActionRow(*rows[r]) for r in sorted(rows)])

    def _draw(self, title: str, lines: list[str], note: str | None, rows: list) -> list:
        children = [layout.title(title)]
        if note:  # результат последнего действия, цитатой сверху
            children.append(layout.text(embeds.quote(emojis.restyle(note))))
        body = emojis.restyle("\n".join(lines))
        if body.strip():
            children.append(layout.text(body[:3500]))  # лимит Discord: 4000 на сообщение
        if rows:
            children += [layout.line(), *rows]
        return [layout.block(*children)]

    def _add_page_switcher(self, category: str, current: Page | None) -> None:
        options = [
            disnake.SelectOption(
                label=p.title,
                value=p.key,
                emoji=page_icon(p),
                description=(p.summary or None) and p.summary[:100],
                default=current is not None and p.key == current.key,
            )
            for p in self.bot.settings.pages(category)
        ]
        # на самой странице переключать не на что, если она в категории одна
        if not options or (current is not None and len(options) == 1):
            return

        async def switch(inter, values):
            page = self.bot.settings.page(category, values[0]) if values else None
            await self.go(inter, category=category, page=page)

        self.add_item(
            HandlerSelect(
                switch,
                placeholder="Другая страница" if current else "Выбери страницу",
                options=options,
                row=SWITCH_ROW,
            )
        )

    def _add_back(self, handler: Callable[..., Awaitable]) -> None:
        self.add_item(
            HandlerButton(handler, label="Назад", emoji="↩️", style=disnake.ButtonStyle.secondary, row=NAV_ROW)
        )

    async def _on_category(self, inter: disnake.MessageInteraction, values: list[str]) -> None:
        await self.go(inter, category=values[0] if values else None)

    async def go(
        self,
        inter: disnake.MessageInteraction,
        category: str | None = None,
        page: Page | None = None,
        note: str | None = None,
    ) -> None:
        """Перерисовывает панель на месте (правит то же сообщение)."""
        components = await self.build(category, page, note)
        await inter.response.edit_message(
            components=components, allowed_mentions=disnake.AllowedMentions.none()
        )

    # ----- нажатия, безопасность и жизненный цикл -----
    def open(self) -> None:
        """Начинает слушать нажатия. Вызывать после отправки панели."""
        self.bot.settings.panels[self.token] = self
        self._restart_timer()

    def _restart_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = asyncio.create_task(self._expire())

    async def handle(self, inter: disnake.MessageInteraction) -> None:
        item = self._items.get(inter.component.custom_id)
        try:
            if not await self.interaction_check(inter):
                return
            if item is None:  # двойное нажатие: экран уже другой
                await inter.response.defer()
                return
            self._restart_timer()
            item.refresh_state(inter)  # кладёт в меню выбранные значения
            await item.callback(inter)
        except Exception as error:
            await self.on_error(error, inter)

    async def interaction_check(self, inter: disnake.MessageInteraction) -> bool:
        # права проверяем при каждом нажатии: роль могли снять, пока панель открыта
        allowed = inter.author.id == self.owner_id and inter.permissions.manage_guild
        if not allowed:
            await inter.response.send_message(
                embed=embeds.error("Эта панель не для тебя или у тебя больше нет права «Управление сервером»."),
                ephemeral=True,
            )
            return False
        self.origin = inter
        return True

    async def _expire(self) -> None:
        await asyncio.sleep(PANEL_TIMEOUT)
        self.bot.settings.panels.pop(self.token, None)
        if self.origin is None:
            return
        try:  # тот же экран, но без меню и кнопок
            await self.origin.edit_original_message(
                components=self._draw(*self._screen, []),
                allowed_mentions=disnake.AllowedMentions.none(),
            )
        except disnake.HTTPException:
            pass  # сообщение закрыто или токен устарел: убирать нечего

    async def on_error(self, error: Exception, inter: disnake.MessageInteraction) -> None:
        log.exception("Ошибка в панели /settings", exc_info=error)
        self.bot.dispatch("system_error", "панель /settings", error, inter)
        embed = embeds.error("Что-то пошло не так. Я уже записал ошибку в лог.")
        try:
            if inter.response.is_done():
                await inter.followup.send(embed=embed, ephemeral=True)
            else:
                await inter.response.send_message(embed=embed, ephemeral=True)
        except disnake.HTTPException:
            pass


# ---------- готовая страница: список каналов или ролей ----------
class ToggleListPage(Page):
    """Список каналов или ролей. Выбрал в меню: добавилось, выбрал ещё раз: убралось.

    Так нет лимита Discord в 25 пунктов меню, а текущий список виден в эмбеде.
    Сохранение делают колбэки модуля (get/add/remove), чтобы кеши модуля не разъезжались.
    """

    def __init__(
        self,
        *,
        key: str,
        category: str,
        title: str,
        icon: str,
        summary: str,
        kind: str,  # "channel" или "role"
        get: Callable[[int], Awaitable[Iterable[int]]],
        add: Callable[[int, int], Awaitable],
        remove: Callable[[int, int], Awaitable],
        channel_types: list[disnake.ChannelType] | None = None,
        limit: int | None = None,
        intro: str = "",
        order: int = 100,
        placeholder: str | None = None,
    ):
        if kind not in ("channel", "role"):
            raise ValueError("kind: channel или role")
        self.key, self.category, self.title, self.icon = key, category, title, icon
        self.summary, self.order, self.kind = summary, order, kind
        self._get, self._add, self._remove = get, add, remove
        self.channel_types = channel_types
        self.limit = limit
        self.intro = intro
        self.placeholder = placeholder or (
            "Добавить или убрать канал" if kind == "channel" else "Добавить или убрать роль"
        )

    def _mention(self, obj_id: int) -> str:
        return f"<#{obj_id}>" if self.kind == "channel" else f"<@&{obj_id}>"

    async def render(self, panel: Panel) -> list[str]:
        ids = sorted(await self._get(panel.guild.id))
        lines = [self.intro] if self.intro else []
        if ids:
            shown = " ".join(self._mention(i) for i in ids[:MAX_SHOWN])
            lines.append(f"**Сейчас** {embeds.ARROW} {shown}")
            if len(ids) > MAX_SHOWN:
                lines.append(f"-# и ещё {len(ids) - MAX_SHOWN}")
        else:
            lines.append(f"**Сейчас** {embeds.ARROW} *пусто*")
        if self.limit:
            lines.append(f"-# {len(ids)} из {self.limit}")
        lines.append("-# Выбери в меню: добавится. Выбери ещё раз: уберётся.")
        return lines

    async def items(self, panel: Panel) -> list[ui.Item]:
        async def on_pick(inter, values):
            await self._on_pick(panel, inter, values)

        if self.kind == "channel":
            select = HandlerChannelSelect(
                on_pick,
                placeholder=self.placeholder,
                channel_types=self.channel_types,
                min_values=1,
                max_values=10,
                row=SELECT_ROW,
            )
        else:
            select = HandlerRoleSelect(
                on_pick, placeholder=self.placeholder, min_values=1, max_values=10, row=SELECT_ROW
            )
        return [select]

    async def _on_pick(self, panel: Panel, inter: disnake.MessageInteraction, values) -> None:
        guild_id = panel.guild.id
        current = set(await self._get(guild_id))
        added: list[int] = []
        removed: list[int] = []
        skipped: list[str] = []
        for value in values:
            obj_id = value.id
            if obj_id in current:
                await self._remove(guild_id, obj_id)
                current.discard(obj_id)
                removed.append(obj_id)
            elif self.kind == "role" and obj_id == guild_id:
                skipped.append("@everyone не берём")  # id роли @everyone равен id сервера
            elif self.limit is not None and len(current) >= self.limit:
                skipped.append(f"лимит {self.limit}")
            else:
                await self._add(guild_id, obj_id)
                current.add(obj_id)
                added.append(obj_id)
        parts = []
        if added:
            parts.append("Добавлено: " + " ".join(self._mention(i) for i in added))
        if removed:
            parts.append("Убрано: " + " ".join(self._mention(i) for i in removed))
        if skipped:
            parts.append("Пропущено: " + ", ".join(sorted(set(skipped))))
        await panel.go(inter, page=self, note=" · ".join(parts) or None)