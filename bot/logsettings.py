"""Настройки акцентов в логах: опасные права и отслеживаемые роли.

Хранится в БД, а читается из кеша в памяти: логи ролей и участников вызывают
эти методы на каждое событие, и ходить за ними в SQLite каждый раз незачем.
Доступ из cog'ов: self.bot.log_settings (создаётся в cog'е логов).
"""
from __future__ import annotations

from bot import perms

MAX_WATCHED_ROLES = 50  # потолок отслеживаемых ролей на сервер


class LogSettings:
    def __init__(self, bot):
        self.bot = bot
        self._danger: dict[int, frozenset[str]] = {}
        self._watched: dict[int, frozenset[int]] = {}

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