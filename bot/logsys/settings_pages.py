"""Страницы /settings для категории «Логи».

Лежит не в cogs/: load_extensions грузит каждый .py из cogs/ как cog и требует setup().
Регистрируются страницы из Logs.__init__ (register_log_pages), когда bot.log_settings готов.
Игнор чата и голоса регистрируют свои cog'и: у них свои кеши.
"""
from __future__ import annotations

import math

import disnake

from bot.logsys.logmanager import CATEGORIES
from bot.logsys.logsettings import ALWAYS_ON, MAX_WATCHED_ROLES, toggle_choices
from bot.ui import embeds
from bot.ui.settings import (
    EXTRA_ROW,
    SELECT_ROW,
    HandlerButton,
    HandlerSelect,
    Page,
    Panel,
    ToggleListPage,
)
from bot.utils import perms

SELECT_LIMIT = 25  # максимум пунктов в одном меню Discord


class OverviewPage(Page):
    key, category, title, icon, order = "overview", "logs", "Обзор", "🗂️", 10
    summary = "Где лежат логи и что выключено"

    async def render(self, panel: Panel) -> list[str]:
        bot, guild_id = panel.bot, panel.guild.id
        forum_id = await bot.db.get_log_forum(guild_id)
        if forum_id is None:
            return ["Форум логов не настроен. Запусти `/logs setup`."]
        threads = await bot.db.get_log_threads(guild_id)
        lines = [f"**Форум** {embeds.ARROW} <#{forum_id}>"]
        for key, (title, icon) in CATEGORIES.items():
            tid = threads.get(key)
            lines.append(f"**{icon} {title}** {embeds.ARROW} " + (f"<#{tid}>" if tid else "не создана"))
        return lines


class SwitchPage(Page):
    """Что логировать: категории целиком и отдельные шумные события."""

    key, category, title, icon, order = "switches", "logs", "Что логировать", "🔔", 20
    summary = "Включить или выключить категории и шумные события"

    async def render(self, panel: Panel) -> list[str]:
        choices = toggle_choices()
        disabled = await panel.bot.log_settings.disabled(panel.guild.id)
        lines = []
        for key, label in choices.items():
            lines.append(f"{'⛔' if key in disabled else '✅'} {label}")
        always = ", ".join(f"{CATEGORIES[k][1]} {CATEGORIES[k][0]}" for k in CATEGORIES if k in ALWAYS_ON)
        lines.append(f"-# {always}: выключить нельзя, это история наказаний.")
        lines.append("-# В меню отмечено то, что включено. Сними отметку, чтобы выключить.")
        return lines

    async def items(self, panel: Panel):
        choices = toggle_choices()
        disabled = await panel.bot.log_settings.disabled(panel.guild.id)
        options = [
            disnake.SelectOption(label=label[:100], value=key, default=key not in disabled)
            for key, label in choices.items()
        ][:SELECT_LIMIT]

        async def on_pick(inter, values):
            selected = set(values)
            settings = panel.bot.log_settings
            changed = 0
            for key in choices:
                if await settings.set_enabled(panel.guild.id, key, key in selected):
                    changed += 1
            note = f"Изменено пунктов: {changed}" if changed else None
            await panel.go(inter, page=self, note=note)

        return [
            HandlerSelect(
                on_pick,
                placeholder="Что включено",
                options=options,
                min_values=0,
                max_values=len(options),
                row=SELECT_ROW,
            )
        ]


class DangerPage(Page):
    """Какие права подсвечивать как опасные (⚠️) в логах ролей."""

    key, category, title, icon, order = "danger", "logs", "Опасные права", "⚠️", 50
    summary = "Какие права считать опасными в логах ролей"

    @staticmethod
    def _sheets() -> list[list[str]]:
        """Права по листам поровну (51 право: 3 листа по 17, а не 25 + 25 + 1)."""
        keys = sorted(perms.PERM_NAMES, key=perms.perm_name)
        count = math.ceil(len(keys) / SELECT_LIMIT)
        size = math.ceil(len(keys) / count)
        return [keys[i : i + size] for i in range(0, len(keys), size)]

    def _sheet_index(self, panel: Panel, sheets) -> int:
        state = panel.state.setdefault(self.key, {"sheet": 0})
        state["sheet"] = max(0, min(state["sheet"], len(sheets) - 1))
        return state["sheet"]

    async def render(self, panel: Panel) -> list[str]:
        current = await panel.bot.log_settings.dangerous(panel.guild.id)
        sheets = self._sheets()
        index = self._sheet_index(panel, sheets)
        names = ", ".join(perms.perm_name(p) for p in sorted(current, key=perms.perm_name))
        lines = [f"**Сейчас** {embeds.ARROW} {names or '*пусто*'}"]
        added = current - perms.DEFAULT_DANGEROUS
        removed = perms.DEFAULT_DANGEROUS - current
        if added:
            lines.append("-# добавлено: " + ", ".join(perms.perm_name(p) for p in sorted(added)))
        if removed:
            lines.append("-# убрано из списка по умолчанию: " + ", ".join(perms.perm_name(p) for p in sorted(removed)))
        lines.append(f"-# Лист {index + 1} из {len(sheets)}. В меню отмечены опасные права этого листа.")
        return lines

    async def items(self, panel: Panel):
        settings = panel.bot.log_settings
        current = await settings.dangerous(panel.guild.id)
        sheets = self._sheets()
        index = self._sheet_index(panel, sheets)
        sheet = sheets[index]
        options = [
            disnake.SelectOption(label=perms.perm_name(key)[:100], value=key, default=key in current)
            for key in sheet
        ]

        async def on_pick(inter, values):
            selected = set(values) & set(sheet)  # берём только права из этого листа
            now = await settings.dangerous(panel.guild.id)
            changed = 0
            for key in sheet:
                if (key in selected) != (key in now):
                    await settings.set_dangerous(panel.guild.id, key, key in selected)
                    changed += 1
            await panel.go(inter, page=self, note=f"Изменено прав: {changed}" if changed else None)

        async def shift(inter, step: int):
            panel.state[self.key]["sheet"] = index + step
            await panel.go(inter, page=self)

        async def prev(inter):
            await shift(inter, -1)

        async def nxt(inter):
            await shift(inter, +1)

        async def reset(inter):
            await settings.reset_dangerous(panel.guild.id)
            await panel.go(inter, page=self, note="Список вернулся к значениям по умолчанию")

        items = [
            HandlerSelect(
                on_pick,
                placeholder="Опасные права на этом листе",
                options=options,
                min_values=0,
                max_values=len(options),
                row=SELECT_ROW,
            )
        ]
        if len(sheets) > 1:
            items.append(
                HandlerButton(prev, label="Лист", emoji="◀️", disabled=index == 0, row=EXTRA_ROW)
            )
            items.append(
                HandlerButton(nxt, label="Лист", emoji="▶️", disabled=index >= len(sheets) - 1, row=EXTRA_ROW)
            )
        items.append(
            HandlerButton(reset, label="По умолчанию", emoji="🔄", row=EXTRA_ROW)
        )
        return items


def register_log_pages(bot) -> None:
    """Вызывается из Logs.__init__ после создания bot.logs и bot.log_settings."""
    registry = bot.settings
    registry.register(OverviewPage())
    registry.register(SwitchPage())
    registry.register(DangerPage())
    registry.register(
        ToggleListPage(
            key="watch",
            category="logs",
            title="Роли под наблюдением",
            icon="👁️",
            order=60,
            summary="Выдача и снятие этих ролей подсвечиваются в логах",
            kind="role",
            limit=MAX_WATCHED_ROLES,
            get=bot.log_settings.watched,
            add=bot.log_settings.watch_role,
            remove=bot.log_settings.unwatch_role,
        )
    )