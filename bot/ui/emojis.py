"""Свои значки бота (Developer Portal -> Emojis), в коде зовутся по имени без "ib_".

Список берём у Discord при запуске, поэтому ID нигде не прописаны.
Если значка нет (не загружен или Discord не ответил), вместо него обычный эмодзи.
"""
import logging

import disnake

log = logging.getLogger("insanebot.emojis")

FALLBACK = {
    "lock": "🔒", "unlock": "🔓", "show": "👁️", "hide": "🙈", "rename": "✏️",
    "limit": "👥", "allow": "✅", "block": "⛔", "kick": "👢", "mute": "🔇",
    "give": "🤝", "claim": "👑", "presets": "💾",
    # разделы и страницы /settings
    "logs": "🧾", "moderation": "🛡️", "voice": "🔊", "tickets": "🎫", "settings": "⚙️",
    "overview": "🗂️", "bell": "🔔", "chatoff": "🙈", "appeals": "⚖️", "trophy": "🏆",
    # кнопки и статусы
    "plus": "➕", "yes": "✅", "no": "⛔", "warn": "⚠️", "refresh": "🔄", "trash": "🗑️",
    "prev": "◀️", "next": "▶️", "back": "↩️",
    "medal1": "🥇", "medal2": "🥈", "medal3": "🥉",
}
# обычные эмодзи, которые в панелях заменяются на свои прямо в тексте и на кнопках
SWAP = {FALLBACK[name]: name for name in (
    "plus", "yes", "no", "warn", "refresh", "trash", "prev", "next", "back"
)}
_loaded: dict[str, disnake.Emoji] = {}


async def load(bot) -> None:
    try:
        found = await bot.fetch_application_emojis()
    except disnake.HTTPException:
        log.warning("Не получилось получить свои значки, будут обычные эмодзи")
        return
    _loaded.clear()
    _loaded.update({emoji.name: emoji for emoji in found})
    missing = [f"ib_{name}" for name in FALLBACK if f"ib_{name}" not in _loaded]
    if missing:
        log.warning("Не загружены значки: %s", ", ".join(missing))
    else:
        log.info("Свои значки загружены")


def get(name: str) -> disnake.Emoji | str:
    """Годится и для кнопки (emoji=...), и для вставки в текст через f-строку."""
    return _loaded.get(f"ib_{name}", FALLBACK[name])


def restyle(text: str) -> str:
    """Меняет обычные эмодзи из SWAP на свои. Только для текста самого бота."""
    for char, name in SWAP.items():
        text = text.replace(char, str(get(name)))
    return text