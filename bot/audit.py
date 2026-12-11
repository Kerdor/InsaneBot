"""Поиск записи в журнале аудита: «кто это сделал»."""
import asyncio
import logging

import disnake

log = logging.getLogger("insanebot.audit")

MAX_AGE = 15  # секунд: старше этого запись считаем чужой


async def find_audit_entry(guild: disnake.Guild, actions, target_id: int, check=None, delay: float = 1.5):
    """Свежая запись аудита про цель target_id или None.

    actions: одно действие AuditLogAction или кортеж действий.
    check: необязательная функция entry -> bool для уточнения.
    """
    if isinstance(actions, disnake.AuditLogAction):
        actions = (actions,)
    # запись в журнале появляется с небольшой задержкой
    await asyncio.sleep(delay)
    kwargs = {"action": actions[0]} if len(actions) == 1 else {}
    try:
        async for entry in guild.audit_logs(limit=15, **kwargs):
            age = (disnake.utils.utcnow() - entry.created_at).total_seconds()
            if age > MAX_AGE:
                break
            if entry.action not in actions:
                continue
            if entry.target is None or entry.target.id != target_id:
                continue
            if check is not None and not check(entry):
                continue
            return entry
    except disnake.Forbidden:
        log.warning("Нет права View Audit Log, поле «Кем» в логах будет пустым")
    except disnake.HTTPException:
        log.exception("Не удалось прочитать журнал аудита")
    return None