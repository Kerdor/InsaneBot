"""Настройки логов: акценты (опасные права, отслеживаемые роли) и переключатели.

Хранится в БД, а читается из кеша в памяти: логи вызывают эти методы на каждое
событие, и ходить за ними в SQLite каждый раз незачем.
Доступ из cog'ов: self.bot.log_settings (создаётся в cog'е логов).

Переключатели: выключенными хранятся ключи двух видов. Ключ категории ("voice")
глушит всю категорию. Ключ события ("voice.session") глушит одно шумное событие;
такие события помечены параметром event= в вызове logs.send(...).
Категорию «Модерация» выключить нельзя: это история наказаний.
"""
from __future__ import annotations

from bot.utils import perms
from bot.logsys.logmanager import CATEGORIES

MAX_WATCHED_ROLES = 50  # потолок отслеживаемых ролей на сервер

ALWAYS_ON = frozenset({"moderation"})  # эти категории выключить нельзя

# ключ события -> (категория, название для команд)
LOG_EVENTS = {
    "voice.session": ("voice", "Голос: вход, выход, перемещение"),
    "voice.restrict": ("voice", "Голос: серверный мут и деафен"),
    "chat.edit": ("chat", "Чат: правка сообщения"),
    "chat.delete": ("chat", "Чат: удаление сообщения"),
    "members.profile": ("members", "Участники: ник, имя, аватар"),
}


def toggle_choices() -> dict[str, str]:
    """Что можно включать и выключать: {ключ: название}. Сначала категории, потом события."""
    choices = {}
    for key, (title, icon) in CATEGORIES.items():
        if key not in ALWAYS_ON:
            choices[key] = f"{icon} {title}: вся категория"
    for key, (_category, label) in LOG_EVENTS.items():
        choices[key] = label
    return choices


def toggle_label(key: str) -> str:
    return toggle_choices().get(key, key)


class LogSettings:
    def __init__(self, bot):
        self.bot = bot
        self._danger: dict[int, frozenset[str]] = {}
        self._watched: dict[int, frozenset[int]] = {}
        self._disabled: dict[int, frozenset[str]] = {}

    # ---------- опасные права ----------

    async def dangerous(self, guild_id: int) -> frozenset[str]:
        """Текущий набор опасных прав: список по умолчанию с учётом настроек сервера."""
        cached = self._danger.get(guild_id)
        if cached is not None:
            return cached
        overrides = await self.bot.db.get_perm_overrides(guild_id)
        result = set(perms.DEFAULT_DANGEROUS)
        for perm, dangerous in overrides.items():
            if dangerous:
                result.add(perm)
            else:
                result.discard(perm)
        self._danger[guild_id] = frozenset(result)
        return self._danger[guild_id]

    async def set_dangerous(self, guild_id: int, perm: str, enabled: bool) -> None:
        """Включает или выключает право в списке. Храним только отличия от списка по умолчанию."""
        if perm not in perms.PERM_NAMES:
            raise ValueError(f"Неизвестное право: {perm}")
        if enabled == (perm in perms.DEFAULT_DANGEROUS):
            await self.bot.db.delete_perm_override(guild_id, perm)
        else:
            await self.bot.db.set_perm_override(guild_id, perm, enabled)
        self._danger.pop(guild_id, None)

    async def reset_dangerous(self, guild_id: int) -> None:
        await self.bot.db.clear_perm_overrides(guild_id)
        self._danger.pop(guild_id, None)

    # ---------- отслеживаемые роли ----------

    async def watched(self, guild_id: int) -> frozenset[int]:
        cached = self._watched.get(guild_id)
        if cached is not None:
            return cached
        self._watched[guild_id] = frozenset(await self.bot.db.get_watched_roles(guild_id))
        return self._watched[guild_id]

    async def watch_role(self, guild_id: int, role_id: int) -> bool:
        """True, если роль добавлена; False, если уже была в списке."""
        if role_id in await self.watched(guild_id):
            return False
        await self.bot.db.add_watched_role(guild_id, role_id)
        self._watched.pop(guild_id, None)
        return True

    async def unwatch_role(self, guild_id: int, role_id: int) -> bool:
        removed = await self.bot.db.remove_watched_role(guild_id, role_id)
        self._watched.pop(guild_id, None)
        return removed

    # ---------- переключатели логов ----------

    async def load_disabled(self, guild_id: int) -> frozenset[str]:
        self._disabled[guild_id] = frozenset(await self.bot.db.get_disabled_logs(guild_id))
        return self._disabled[guild_id]

    async def preload(self, guild_ids) -> None:
        """Загружает переключатели заранее: LogManager проверяет их синхронно, из кеша."""
        for guild_id in guild_ids:
            await self.load_disabled(guild_id)

    async def disabled(self, guild_id: int) -> frozenset[str]:
        cached = self._disabled.get(guild_id)
        return cached if cached is not None else await self.load_disabled(guild_id)

    def is_disabled(self, guild_id: int, category: str, event: str | None = None) -> bool:
        """Синхронная проверка для LogManager. Если кеш ещё не загружен, считаем всё включённым."""
        if category in ALWAYS_ON:
            return False
        disabled = self._disabled.get(guild_id)
        if not disabled:
            return False
        return category in disabled or (event is not None and event in disabled)

    async def set_enabled(self, guild_id: int, key: str, enabled: bool) -> bool:
        """Включает или выключает пункт. True, если состояние изменилось."""
        if key not in toggle_choices():
            raise ValueError(f"Неизвестный пункт логов: {key}")
        current = await self.disabled(guild_id)
        if enabled and key in current:
            await self.bot.db.remove_disabled_log(guild_id, key)
        elif not enabled and key not in current:
            await self.bot.db.add_disabled_log(guild_id, key)
        else:
            return False
        await self.load_disabled(guild_id)
        return True