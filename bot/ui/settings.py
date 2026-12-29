"""Каркас /settings: реестр страниц и панель с меню.

Как добавить настройку в новый модуль (без правки чужих файлов):
1. Сделай класс-страницу (наследник Page) или возьми готовую ToggleListPage.
2. В __init__ своего cog'а: bot.settings.register(МояСтраница(...)).
Категория страницы должна быть в CATEGORIES ниже; пустые категории в меню не показываются.

Безопасность: панель эфемерная (видит только открывший), на каждое нажатие
заново проверяется право «Управление сервером» и то, что нажимает владелец панели.
Названия каналов и ролей в панели не пишем текстом, только упоминаниями (<#id>, <@&id>).
"""
from __future__ import annotations

import logging
from typing import Awaitable, Callable, Iterable

import disnake
from disnake import ui

from bot.ui import embeds

log = logging.getLogger("insanebot.settings")

PANEL_TIMEOUT = 300  # секунд без нажатий, потом элементы панели убираются
MAX_SHOWN = 40       # сколько каналов или ролей показываем списком

# ряды компонентов: у сообщения их максимум 5
SELECT_ROW, EXTRA_ROW, SWITCH_ROW, NAV_ROW = 0, 1, 2, 3

# категории меню: ключ -> (название, иконка)
CATEGORIES = {
    "logs": ("Логи", "🧾"),
    "moderation": ("Модерация", "🛡️"),
    "voice": ("Голос", "🔊"),
    "tickets": ("Тикеты", "🎫"),
}

# строка под названием категории на главном экране
CATEGORY_HINTS = {
    "logs": "что писать и что пропускать",
    "moderation": "апелляции",
    "voice": "рейтинг, витрина и комнаты",
    "tickets": "канал и поддержка",
}


# ---------- элементы с готовым обработчиком ----------
class HandlerSelect(ui.StringSelect):
    def __init__(self, handler: Callable[..., Awaitable], **kwargs):
        super().__init__(**kwargs)
        self._handler = handler

    async def callback(self, inter: disnake.MessageInteraction):
        await self._handler(inter, list(self.values))


class HandlerChannelSelect(ui.ChannelSelect):
    def __init__(self, handler: Callable[..., Awaitable], **kwargs):
        super().__init__(**kwargs)
        self._handler = handler

    async def callback(self, inter: disnake.MessageInteraction):
        await self._handler(inter, list(self.values))


class HandlerRoleSelect(ui.RoleSelect):
    def __init__(self, handler: Callable[..., Awaitable], **kwargs):
        super().__init__(**kwargs)
        self._handler = handler

    async def callback(self, inter: disnake.MessageInteraction):
        await self._handler(inter, list(self.values))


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


class SettingsRegistry:
    def __init__(self):
        self._pages: dict[str, dict[str, Page]] = {}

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
class Panel(ui.View):
    """Три уровня: главная (категории) -> категория (страницы) -> страница."""

    def __init__(self, bot, owner_id: int, guild: disnake.Guild):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.bot = bot
        self.owner_id = owner_id
        self.guild = guild
        self.state: dict[str, dict] = {}  # временное состояние страниц (например, номер листа)
        self.origin: disnake.Interaction | None = None  # чем править сообщение при таймауте

    # ----- построение экрана -----
    async def build(
        self,
        category: str | None = None,
        page: Page | None = None,
        note: str | None = None,
    ) -> disnake.Embed:
        """Пересобирает элементы панели и возвращает эмбед для текущего экрана."""
        self.clear_items()
        registry: SettingsRegistry = self.bot.settings
        if page is not None:
            category = page.category
            lines = await page.render(self)
            for item in await page.items(self):
                self.add_item(item)
            self._add_page_switcher(category, current=page)
            self._add_back(lambda inter: self.go(inter, category=category))
            return embeds.settings_panel(page.title, lines, icon=page.icon, note=note)
        if category is not None and registry.pages(category):
            title, icon = CATEGORIES[category]
            pages = registry.pages(category)
            lines = []
            for p in pages:
                lines.append(f"**{p.icon} {p.title}**")
                if p.summary:
                    lines.append(f"-# {p.summary}")
            self._add_page_switcher(category, current=None)
            self._add_back(lambda inter: self.go(inter))
            return embeds.settings_panel(title, lines, icon=icon, note=note)
        # главная
        cats = registry.categories()
        lines = ["-# Выбери раздел в меню ниже", ""]
        options = []
        for key, title, icon in cats:
            names = ", ".join(p.title for p in registry.pages(key))
            hint = CATEGORY_HINTS.get(key)
            lines.append(f"{icon} **{title}**" + (f" · {hint}" if hint else ""))
            options.append(
                disnake.SelectOption(label=title, value=key, emoji=icon, description=names[:100])
            )
        if options:
            self.add_item(
                HandlerSelect(
                    self._on_category, placeholder="Выбери раздел", options=options, row=SELECT_ROW
                )
            )
        else:
            lines.append("Настроек пока нет.")
        return embeds.settings_panel("Настройки", lines, icon="⚙️", note=note)

    def _add_page_switcher(self, category: str, current: Page | None) -> None:
        options = [
            disnake.SelectOption(
                label=p.title,
                value=p.key,
                emoji=p.icon,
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
        embed = await self.build(category, page, note)
        await inter.response.edit_message(embed=embed, view=self)

    # ----- безопасность и жизненный цикл -----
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

    async def on_timeout(self) -> None:
        if self.origin is None:
            return
        try:
            await self.origin.edit_original_message(view=None)
        except disnake.HTTPException:
            pass  # сообщение закрыто или токен устарел: убирать нечего

    async def on_error(self, error: Exception, item: ui.Item, inter: disnake.MessageInteraction) -> None:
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