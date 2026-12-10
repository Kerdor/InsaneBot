"""Единый стиль эмбедов InsaneBot.

Все цвета, иконки и подписи лежат в начале файла: меняешь здесь, меняется везде.
Cog'и передают в фабрики данные (ID, причину, срок), а не готовые строки.
Весь пользовательский текст (причины) проходит через clean(): экранируется
Markdown и упоминания, длина обрезается до лимита.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import disnake

# ---------- стиль ----------
FOOTER = "InsaneBot"
ARROW = "▸"  # если на телефоне съезжает, заменить на "·" или "—"

PALETTE = {
    "ban": 0x8B1E2D,
    "kick": 0xB5573A,
    "warn": 0xD9A040,
    "timeout": 0x6B5CA5,
    "unban": 0x4F9D69,
    "success": 0x4F9D69,
    "info": 0x3F6C8F,  # фирменный акцент
    "error": 0x4A4A55,
}

ICONS = {
    "ban": "🔨",
    "kick": "👢",
    "warn": "⚠️",
    "timeout": "🔇",
    "unban": "✅",
    "success": "✅",
    "info": "ℹ️",
    "error": "❗",
}

LABELS = {
    "warn": "Варн",
    "timeout": "Мут",
    "kick": "Кик",
    "ban": "Бан",
    "unban": "Бан снят",
}

DONE_TITLES = {
    "warn": "Варн выдан",
    "timeout": "Мут выдан",
    "kick": "Кик выдан",
    "ban": "Бан выдан",
    "unban": "Бан снят",
}

DM_TITLES = {
    "warn": "Тебе вынесено предупреждение",
    "timeout": "Тебя замутили",
    "kick": "Тебя выгнали",
    "ban": "Ты забанен",
}

# «пустые» причины: старые записи в БД хранят их текстом
EMPTY_REASONS = {"", "Не указана", "Не указана (действие через Discord)"}

_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
_DURATION_RE = re.compile(r"^(\d+)\s*([smhd])$", re.IGNORECASE)


# ---------- хелперы ----------
def clean(text: str, limit: int = 400) -> str:
    """Обрезает текст и экранирует Markdown, упоминания и спецсимволы в начале строк."""
    text = re.sub(r"\n{3,}", "\n\n", text.strip())
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    text = disnake.utils.escape_markdown(text)
    text = disnake.utils.escape_mentions(text)
    # заголовки (#), цитаты (>), списки и подтекст (-#) в начале строки
    return re.sub(r"(?m)^([ \t]*)([#>\-])", r"\1\\\2", text)


def reason_text(raw: str | None, limit: int = 400) -> str | None:
    """Очищенная причина или None, если причины по сути нет."""
    if raw is None:
        return None
    raw = raw.strip()
    if raw in EMPTY_REASONS:
        return None
    return clean(raw, limit)


def quote(text: str) -> str:
    """Цитата: '>' нужен на каждой строке, иначе процитируется только первая."""
    return "\n".join(f"> {line}" if line.strip() else ">" for line in text.split("\n"))


def ts(value, style: str = "f") -> str:
    """Метка времени Discord (datetime с поясом или unix-секунды)."""
    if isinstance(value, datetime):
        value = value.timestamp()
    return f"<t:{int(value)}:{style}>"


def fmt_duration(seconds: int) -> str:
    parts = []
    for name, size in (("д", 86400), ("ч", 3600), ("мин", 60), ("с", 1)):
        n, seconds = divmod(seconds, size)
        if n:
            parts.append(f"{n} {name}")
    return " ".join(parts) or "0 с"


def human_extra(extra: str | None) -> str | None:
    """'2h' -> '2 ч'. Старый формат 'до <t:...>' возвращается как есть."""
    if not extra:
        return None
    match = _DURATION_RE.match(extra.strip())
    if match:
        return fmt_duration(int(match.group(1)) * _UNITS[match.group(2).lower()])
    return extra


def _term(duration, until) -> str | None:
    if isinstance(duration, timedelta):
        duration = int(duration.total_seconds())
    parts = []
    if duration:
        parts.append(fmt_duration(int(duration)))
    if until:
        parts.append(f"(до {ts(until)})" if duration else f"до {ts(until)}")
    return " ".join(parts) or None


def _get(row, key: str):
    return row[key] if key in row.keys() else None


def _created(row) -> datetime:
    return datetime.fromisoformat(row["created_at"]).replace(tzinfo=timezone.utc)


def _fit(text: str, limit: int = 4000) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _subject(action: str) -> str:
    return "Пользователь" if action == "unban" else "Нарушитель"


def _embed(kind: str, *, title=None, description=None, footer: str | None = FOOTER):
    embed = disnake.Embed(title=title, description=description, color=PALETTE[kind])
    if footer:
        embed.set_footer(text=footer)
    return embed


def _entry(row) -> str:
    """Запись истории в два уровня: что и когда / кто и почему."""
    action = row["action"]
    icon = ICONS.get(action, "•")
    label = LABELS.get(action, action)
    head = f"**{icon} {label}**"
    extra = human_extra(_get(row, "extra"))
    if extra:
        head += f" · {extra}"
    head += f" · `#{row['id']}` · {ts(_created(row), 'd')}"
    if action == "warn" and not row["active"]:
        head += " · *снято*"
    meta = f"<@{row['moderator_id']}>"
    reason = reason_text(row["reason"], 100)
    if reason:
        meta += " · " + " ".join(reason.split())
    return f"{head}\n-# {meta}"


# ---------- фабрики ----------
def case_log(
    action: str,
    case_id: int,
    user_id: int,
    moderator_id: int,
    reason: str | None = None,
    *,
    duration=None,
    until=None,
    active_warns: int | None = None,
    external: bool = False,
    when: datetime | None = None,
) -> disnake.Embed:
    """Компактная запись для канала логов."""
    lines = [
        f"**{_subject(action)}** {ARROW} <@{user_id}>",
        f"**Модератор** {ARROW} <@{moderator_id}>",
    ]
    term = _term(duration, until)
    if term:
        lines.append(f"**Срок** {ARROW} {term}")
    r = reason_text(reason)
    if r:
        lines.append(quote(r))
    meta = []
    if active_warns is not None:
        meta.append(f"Активных варнов: {active_warns}")
    meta.append(ts(when or disnake.utils.utcnow()))
    if external:
        meta.append("действие через Discord")
    meta.append(f"ID {user_id}")
    lines.append("-# " + " · ".join(meta))
    return _embed(
        action,
        title=f"{ICONS[action]} {LABELS[action]} · Кейс #{case_id}",
        description=_fit("\n".join(lines)),
    )


def case_card(row, user=None) -> disnake.Embed:
    """Полная карточка кейса для /case."""
    action = row["action"]
    created = _created(row)
    lines = [
        f"**{_subject(action)}** {ARROW} <@{row['user_id']}>",
        f"**Модератор** {ARROW} <@{row['moderator_id']}>",
        f"**Дата** {ARROW} {ts(created)} ({ts(created, 'R')})",
    ]
    term = human_extra(_get(row, "extra"))
    if term:
        lines.append(f"**Срок** {ARROW} {term}")
    if action == "warn":
        lines.append(f"**Статус** {ARROW} {'активен' if row['active'] else 'снят'}")
    r = reason_text(row["reason"], 1500)
    if r:
        lines.append(quote(r))
    lines.append(f"-# ID {row['user_id']}")
    embed = _embed(
        action,
        title=f"{ICONS.get(action, '•')} {LABELS.get(action, action)} · Кейс #{row['id']}",
        description=_fit("\n".join(lines)),
    )
    if user is not None:
        embed.set_author(name=str(user), icon_url=user.display_avatar.url)
    return embed


def mod_reply(
    action: str, user_id: int, case_id: int, *, detail: str | None = None, dm_ok: bool = True
) -> disnake.Embed:
    """Короткая плашка модератору после команды (видна только ему)."""
    text = f"**{ICONS[action]} {DONE_TITLES[action]}** → <@{user_id}>"
    if detail:
        text += f" · {detail}"
    text += f" · кейс `#{case_id}`"
    if not dm_ok:
        text += "\n-# ЛС закрыты, уведомление не доставлено"
    return _embed(action, description=text, footer=None)


def notice(text: str, kind: str = "success") -> disnake.Embed:
    return _embed(kind, description=f"**{ICONS[kind]} {text}**", footer=None)


def error(text: str) -> disnake.Embed:
    return _embed("error", description=f"{ICONS['error']} {text}", footer=None)


def dm_notice(
    action: str,
    guild_name: str,
    reason: str | None = None,
    *,
    duration=None,
    until=None,
    case_id: int | None = None,
    hint: str | None = None,
) -> disnake.Embed:
    """ЛС нарушителю: человеческий тон, без ID и ника модератора."""
    lines = []
    term = _term(duration, until)
    if term:
        lines.append(f"**Срок** {ARROW} {term}")
    r = reason_text(reason)
    if r:
        lines.append(quote(r))
    if hint:
        lines.append(hint)
    if case_id is not None:
        lines.append(f"**Кейс** {ARROW} `#{case_id}`")
    return _embed(
        action,
        title=f"{ICONS[action]} {DM_TITLES[action]} на сервере «{guild_name}»",
        description=_fit("\n".join(lines)) or None,
    )


def history_page(user, uid: int, rows, page: int, pages: int, total: int, stats: dict) -> disnake.Embed:
    """Страница /history. stats: {'ban': 1, 'kick': 3, ..., 'active_warns': 0}."""
    head = [f"**Всего {total}**"]
    for action in ("ban", "kick", "timeout", "warn"):
        if stats.get(action):
            head.append(f"{ICONS[action]} {stats[action]}")
    if stats.get("active_warns"):
        head.append(f"активных варнов: {stats['active_warns']}")
    body = "\n\n".join(_entry(r) for r in rows)
    footer = f"{FOOTER} · Страница {page}/{pages}" if pages > 1 else FOOTER
    embed = _embed(
        "info",
        title="История наказаний",
        description=_fit(" · ".join(head) + "\n\n" + body),
        footer=footer,
    )
    if user is not None:
        embed.set_author(name=str(user), icon_url=user.display_avatar.url)
    else:
        embed.set_author(name=f"ID {uid}")
    return embed


def warnings_list(user, rows, shown: int = 15) -> disnake.Embed:
    body = "\n\n".join(_entry(r) for r in rows[:shown])
    if len(rows) > shown:
        body += f"\n\n-# и ещё {len(rows) - shown}"
    embed = _embed("warn", title="Активные предупреждения", description=_fit(body))
    embed.set_author(name=str(user), icon_url=user.display_avatar.url)
    return embed


def event_log(title: str, description: str, kind: str = "info") -> disnake.Embed:
    """Общий шаблон лога для будущих модулей (очистка, вход/выход и т.д.)."""
    embed = _embed(kind, title=title, description=_fit(description))
    embed.timestamp = disnake.utils.utcnow()
    return embed