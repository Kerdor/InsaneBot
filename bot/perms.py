"""Права Discord по-русски и список «опасных» прав.

Здесь только данные и маленькие функции, без эмбедов и без Discord-запросов.
Embeds и cog'и берут названия и сравнение прав отсюда.
"""
from __future__ import annotations

import disnake

# канонические имена прав disnake -> русское название
PERM_NAMES = {
    "create_instant_invite": "создание приглашений",
    "kick_members": "выгонять участников",
    "ban_members": "банить участников",
    "administrator": "администратор",
    "manage_channels": "управление каналами",
    "manage_guild": "управление сервером",
    "add_reactions": "добавлять реакции",
    "view_audit_log": "просмотр журнала аудита",
    "priority_speaker": "приоритетный режим",
    "stream": "видео и трансляции",
    "view_channel": "просмотр каналов",
    "send_messages": "отправка сообщений",
    "send_tts_messages": "TTS-сообщения",
    "manage_messages": "управление сообщениями",
    "embed_links": "встраивание ссылок",
    "attach_files": "прикрепление файлов",
    "read_message_history": "чтение истории",
    "mention_everyone": "упоминание @everyone",
    "external_emojis": "внешние эмодзи",
    "view_guild_insights": "аналитика сервера",
    "connect": "подключение к голосовым",
    "speak": "говорить",
    "mute_members": "мутить участников",
    "deafen_members": "отключать звук участникам",
    "move_members": "перемещать участников",
    "use_voice_activation": "режим активации по голосу",
    "change_nickname": "смена своего ника",
    "manage_nicknames": "управление никами",
    "manage_roles": "управление ролями",
    "manage_webhooks": "управление вебхуками",
    "manage_guild_expressions": "управление эмодзи и стикерами",
    "use_application_commands": "слэш-команды",
    "request_to_speak": "запрос слова (трибуна)",
    "manage_events": "управление событиями",
    "manage_threads": "управление ветками",
    "create_public_threads": "публичные ветки",
    "create_private_threads": "приватные ветки",
    "external_stickers": "внешние стикеры",
    "send_messages_in_threads": "сообщения в ветках",
    "use_embedded_activities": "активности",
    "moderate_members": "тайм-аут участникам",
    "view_creator_monetization_analytics": "аналитика монетизации",
    "use_soundboard": "саундборд",
    "create_guild_expressions": "создание эмодзи и стикеров",
    "create_events": "создание событий",
    "use_external_sounds": "внешние звуки",
    "send_voice_messages": "голосовые сообщения",
    "send_polls": "создание опросов",
    "use_external_apps": "внешние приложения",
    "pin_messages": "закрепление сообщений",
    "bypass_slowmode": "обход медленного режима",
}

# опасные права по умолчанию (позже список можно будет настраивать командой)
DEFAULT_DANGEROUS = frozenset(
    {
        "administrator",
        "manage_guild",
        "manage_roles",
        "manage_channels",
        "manage_webhooks",
        "ban_members",
        "kick_members",
        "moderate_members",
        "mention_everyone",
    }
)


def perm_name(perm: str) -> str:
    """Русское название права; для новых прав, которых нет в словаре, читаемый запасной вариант."""
    return PERM_NAMES.get(perm) or perm.replace("_", " ")


def granted(perms: disnake.Permissions) -> set[str]:
    """Множество имён включённых прав."""
    return {name for name, value in perms if value}


def diff(before: disnake.Permissions, after: disnake.Permissions) -> tuple[list[str], list[str]]:
    """(добавлено, убрано): имена прав в порядке, как их отдаёт disnake."""
    old, new = granted(before), granted(after)
    order = [name for name, _ in after]
    added = [p for p in order if p in new and p not in old]
    removed = [p for p in order if p in old and p not in new]
    return added, removed


def format_perms(perms, dangerous=frozenset(), limit: int = 12) -> str:
    """Список прав через запятую. Опасные выделяются жирным, лишнее сворачивается в «и ещё N»."""
    perms = list(perms)
    # опасные вперёд, чтобы при обрезке они не потерялись
    perms.sort(key=lambda p: p not in dangerous)
    shown = [f"**{perm_name(p)}**" if p in dangerous else perm_name(p) for p in perms[:limit]]
    text = ", ".join(shown)
    if len(perms) > limit:
        text += f" и ещё {len(perms) - limit}"
    return text