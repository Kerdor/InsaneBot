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

from bot.utils import perms

# ---------- стиль ----------
FOOTER = None  # подпись внизу эмбедов; строка вернёт её везде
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
    "join": 0x4F9D69,    # вход
    "leave": 0x7A7F8C,   # обычный выход, нейтральный серый
    "change": 0x3F6C8F,  # ник, роли, профиль
    "delete": 0x9C5B4A,  # удаление сообщений
    "danger": 0xC2453A,  # опасные права роли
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
    "join": "📥",
    "leave": "📤",
    "nick": "✏️",
    "roles": "🎭",
    "profile": "🪪",
    "delete": "🗑️",
    "edit": "📝",
    "voice": "🔊",
    "move": "🔀",
    "mute": "🎙️",
    "deaf": "🎧",
    "channel": "📁",
    "role": "🏷️",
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
    footer = f"Страница {page}/{pages}" if pages > 1 else None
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


# ---------- логи участников ----------
def _event(kind: str, title: str, lines: list[str], user=None) -> disnake.Embed:
    embed = _embed(kind, title=title, description=_fit("\n".join(lines)))
    embed.timestamp = disnake.utils.utcnow()
    if user is not None:
        embed.set_author(name=str(user), icon_url=user.display_avatar.url)
    return embed


def _role_mentions(role_ids, limit: int = 15, flagged=()) -> str:
    """flagged: ID ролей, которые помечаются значком ⚠️ (под наблюдением или с опасными правами)."""
    shown = " ".join(
        (f"{ICONS['warn']} " if rid in flagged else "") + f"<@&{rid}>" for rid in role_ids[:limit]
    )
    if len(role_ids) > limit:
        shown += f" и ещё {len(role_ids) - limit}"
    return shown


def _val(text: str | None, limit: int = 100) -> str:
    return clean(text, limit) if text else "*нет*"


def member_join(member, *, new_account: bool, member_count: int | None = None) -> disnake.Embed:
    created = member.created_at
    lines = [
        f"**{'Бот' if member.bot else 'Участник'}** {ARROW} {member.mention}",
        f"**Аккаунт создан** {ARROW} {ts(created, 'D')} ({ts(created, 'R')})",
    ]
    if new_account:
        lines.append(f"{ICONS['warn']} **Новый аккаунт**")
    meta = [f"ID {member.id}"]
    if member_count:
        meta.append(f"участников: {member_count}")
    lines.append("-# " + " · ".join(meta))
    title = "Добавлен бот" if member.bot else "Вход на сервер"
    return _event("warn" if new_account else "join", f"{ICONS['join']} {title}", lines, member)


def member_leave(user, *, role_ids=(), joined_at=None, action=None, moderator_id=None) -> disnake.Embed:
    """action: None (сам вышел), 'kick' или 'ban'."""
    titles = {None: "Покинул сервер", "kick": "Выгнан с сервера", "ban": "Забанен"}
    lines = [f"**Участник** {ARROW} {user.mention}"]
    if joined_at:
        lines.append(f"**На сервере с** {ARROW} {ts(joined_at, 'D')} ({ts(joined_at, 'R')})")
    if role_ids:
        lines.append(f"**Роли** {ARROW} {_role_mentions(list(role_ids))}")
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    meta = [f"ID {user.id}"]
    if action:
        meta.insert(0, "подробности в ветке «Модерация»")
    lines.append("-# " + " · ".join(meta))
    icon = ICONS[action] if action else ICONS["leave"]
    return _event(action or "leave", f"{icon} {titles[action]}", lines, user)


def member_nick(member, old: str | None, new: str | None, *, moderator_id=None) -> disnake.Embed:
    lines = [
        f"**Участник** {ARROW} {member.mention}",
        f"**Было** {ARROW} {_val(old)}",
        f"**Стало** {ARROW} {_val(new)}",
    ]
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    lines.append(f"-# ID {member.id}")
    return _event("change", f"{ICONS['nick']} Смена ника", lines, member)


def member_roles(member, added_ids, removed_ids, *, moderator_id=None, flagged_ids=()) -> disnake.Embed:
    """flagged_ids: роли под наблюдением или с опасными правами: получают ⚠️, эмбед получает акцент."""
    flagged = set(flagged_ids)
    lines = [f"**Участник** {ARROW} {member.mention}"]
    if added_ids:
        lines.append(f"**Выданы** {ARROW} {_role_mentions(list(added_ids), flagged=flagged)}")
    if removed_ids:
        lines.append(f"**Сняты** {ARROW} {_role_mentions(list(removed_ids), flagged=flagged)}")
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    lines.append(f"-# ID {member.id}")
    title = f"{ICONS['roles']} Изменены роли" + (" · под наблюдением" if flagged else "")
    return _event("danger" if flagged else "change", title, lines, member)


def user_profile(
    user, *, name=None, display_name=None, avatar_changed: bool = False, old_avatar_url=None
) -> disnake.Embed:
    """name и display_name: кортежи (было, стало) или None."""
    lines = [f"**Участник** {ARROW} {user.mention}"]
    if name:
        lines.append(f"**Имя пользователя** {ARROW} {_val(name[0])} → {_val(name[1])}")
    if display_name:
        lines.append(f"**Отображаемое имя** {ARROW} {_val(display_name[0])} → {_val(display_name[1])}")
    if avatar_changed:
        old = f" ([прежний]({old_avatar_url}))" if old_avatar_url else ""
        lines.append(f"**Аватар** {ARROW} изменён{old}")
    lines.append(f"-# ID {user.id}")
    embed = _event("change", f"{ICONS['profile']} Изменён профиль", lines, user)
    if avatar_changed:
        embed.set_thumbnail(url=user.display_avatar.url)
    return embed

NAME_KINDS = (
    ("nick", "Серверные ники"),
    ("display", "Отображаемые имена"),
    ("username", "Имена пользователя"),
)


def names_history(user, uid: int, groups: dict) -> disnake.Embed:
    """/names: groups = {'nick': [строки БД], 'display': [...], 'username': [...]}."""
    blocks = []
    for kind, title in NAME_KINDS:
        rows = groups.get(kind) or []
        if not rows:
            continue
        lines = [f"**{title}**"]
        for row in rows:
            if row["created_at"] is None:
                when = "раньше"  # первое значение до наблюдения, даты нет
            else:
                created = _created(row)
                when = f"{ts(created, 'd')} {ts(created, 't')}"
            value = row["value"]
            if value:
                text = clean(value, 60)
            else:
                text = "*без ника*" if kind == "nick" else "*нет*"
            lines.append(f"{when} {ARROW} {text}")
        blocks.append("\n".join(lines))
    blocks.append(f"-# ID {uid}")
    embed = _embed(
        "info",
        title=f"{ICONS['profile']} Прежние имена",
        description=_fit("\n\n".join(blocks)),
    )
    if user is not None:
        embed.set_author(name=str(user), icon_url=user.display_avatar.url)
    else:
        embed.set_author(name=f"ID {uid}")
    return embed


# ---------- логи чата ----------
def message_deleted(
    *,
    author=None,
    author_id: int | None = None,
    channel_id: int,
    message_id: int,
    content: str | None,
    attachment_names=(),
    sent_at=None,
    moderator_id=None,
) -> disnake.Embed:
    """content=None: текст недоступен (не было ни в кеше, ни в хранилище)."""
    if author is not None:
        author_id = author.id
    lines = [
        f"**Автор** {ARROW} " + (f"<@{author_id}>" if author_id else "*неизвестен*"),
        f"**Канал** {ARROW} <#{channel_id}>",
    ]
    if sent_at:
        lines.append(f"**Отправлено** {ARROW} {ts(sent_at)} ({ts(sent_at, 'R')})")
    if moderator_id:
        lines.append(f"**Удалил** {ARROW} <@{moderator_id}> (по журналу аудита)")
    names = list(attachment_names)
    if names:
        shown = ", ".join(clean(n, 40) for n in names[:5])
        if len(names) > 5:
            shown += f" и ещё {len(names) - 5}"
        lines.append(f"**Вложения** {ARROW} {shown}")
    if content is None:
        lines.append("*Текст недоступен: сообщение слишком старое или написано, пока бот был выключен.*")
    elif content.strip():
        lines.append(quote(clean(content, 1000)))
    meta = [f"ID сообщения {message_id}"]
    if author_id:
        meta.append(f"автор {author_id}")
    lines.append("-# " + " · ".join(meta))
    return _event("delete", f"{ICONS['delete']} Сообщение удалено", lines, author)

def message_edited(author, channel_id: int, jump_url: str, before: str, after: str) -> disnake.Embed:
    def block(text: str) -> str:
        return quote(clean(text, 900)) if text.strip() else "> *пусто*"

    lines = [
        f"**Автор** {ARROW} {author.mention}",
        f"**Канал** {ARROW} <#{channel_id}> · [к сообщению]({jump_url})",
        "**Было**",
        block(before),
        "**Стало**",
        block(after),
        f"-# ID {author.id}",
    ]
    return _event("change", f"{ICONS['edit']} Сообщение изменено", lines, author)


def messages_bulk_deleted(channel_id: int, count: int, in_file: int = 0) -> disnake.Embed:
    lines = [
        f"**Канал** {ARROW} <#{channel_id}>",
        f"**Удалено** {ARROW} {count}",
    ]
    if in_file:
        lines.append(f"-# тексты в файле ниже: {in_file} из {count}")
    else:
        lines.append("-# текстов нет: сообщения старые, от ботов или написаны, пока бот был выключен")
    return _event("delete", f"{ICONS['delete']} Массовое удаление", lines)

# ---------- логи голоса ----------
def voice_join(member, channel) -> disnake.Embed:
    lines = [
        f"**Участник** {ARROW} {member.mention}",
        f"**Канал** {ARROW} {channel.mention}",
        f"-# ID {member.id}",
    ]
    return _event("join", f"{ICONS['voice']} Вход в голосовой канал", lines, member)


def voice_leave(member, channel, spent: int | None = None) -> disnake.Embed:
    lines = [
        f"**Участник** {ARROW} {member.mention}",
        f"**Канал** {ARROW} {channel.mention}",
    ]
    if spent is not None:
        lines.append(f"**Был в канале** {ARROW} {fmt_duration(spent)}")
    lines.append(f"-# ID {member.id}")
    return _event("leave", f"{ICONS['voice']} Выход из голосового канала", lines, member)


def voice_move(member, before, after, spent: int | None = None) -> disnake.Embed:
    lines = [
        f"**Участник** {ARROW} {member.mention}",
        f"**Канал** {ARROW} {before.mention} → {after.mention}",
    ]
    if spent is not None:
        lines.append(f"**Был в прежнем** {ARROW} {fmt_duration(spent)}")
    lines.append(f"-# ID {member.id}")
    return _event("change", f"{ICONS['move']} Перемещение между каналами", lines, member)


def voice_restrict(member, what: str, enabled: bool, channel=None, *, moderator_id=None) -> disnake.Embed:
    """what: 'mute' (микрофон) или 'deaf' (звук). enabled: включено или снято."""
    name = {"mute": "мут", "deaf": "деафен"}[what]
    title = f"Серверный {name}" if enabled else f"Серверный {name} снят"
    lines = [f"**Участник** {ARROW} {member.mention}"]
    if channel is not None:
        lines.append(f"**Канал** {ARROW} {channel.mention}")
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    lines.append(f"-# ID {member.id}")
    return _event("timeout" if enabled else "change", f"{ICONS[what]} {title}", lines, member)


# ---------- логи сервера: каналы и роли ----------
CHANNEL_KINDS = {
    "text": "текстовый",
    "voice": "голосовой",
    "category": "категория",
    "news": "новостной",
    "stage_voice": "трибуна",
    "forum": "форум",
    "media": "медиа",
}

CHANGE_LABELS = {
    "name": "Название",
    "topic": "Тема",
    "slowmode": "Медленный режим",
    "nsfw": "Возрастное ограничение",
    "category": "Категория",
    "color": "Цвет",
    "hoist": "Отдельное отображение",
    "mentionable": "Упоминаемость",
}


def _yes_no(value) -> str:
    return "да" if value else "нет"


def _color_text(value: int | None) -> str:
    return f"#{value:06X}" if value else "без цвета"


def _fmt_change(key: str, value) -> str:
    """Значение изменения для строки «Было → Стало»."""
    if key == "color":
        return _color_text(value)
    if key in ("hoist", "mentionable", "nsfw"):
        return _yes_no(value)
    if key == "slowmode":
        return fmt_duration(int(value)) if value else "выключен"
    return _val(value, 100)


def _change_lines(changes: dict) -> list[str]:
    """changes: {ключ: (было, стало)}. Порядок строк фиксированный, как в CHANGE_LABELS."""
    lines = []
    for key, label in CHANGE_LABELS.items():
        if key in changes:
            old, new = changes[key]
            lines.append(f"**{label}** {ARROW} {_fmt_change(key, old)} → {_fmt_change(key, new)}")
    return lines


def _kind_text(kind: str) -> str:
    return CHANNEL_KINDS.get(kind, "канал")


def channel_created(channel_id: int, kind: str, *, category=None, moderator_id=None) -> disnake.Embed:
    lines = [
        f"**Канал** {ARROW} <#{channel_id}>",
        f"**Тип** {ARROW} {_kind_text(kind)}",
    ]
    if category:
        lines.append(f"**Категория** {ARROW} {clean(category, 100)}")
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    lines.append(f"-# ID {channel_id}")
    return _event("join", f"{ICONS['channel']} Канал создан", lines)


def channel_deleted(channel_id: int, name: str, kind: str, *, category=None, moderator_id=None) -> disnake.Embed:
    lines = [
        f"**Канал** {ARROW} {clean(name, 100)}",
        f"**Тип** {ARROW} {_kind_text(kind)}",
    ]
    if category:
        lines.append(f"**Категория** {ARROW} {clean(category, 100)}")
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    lines.append(f"-# ID {channel_id}")
    return _event("delete", f"{ICONS['channel']} Канал удалён", lines)


def channel_updated(channel_id: int, changes: dict, *, overwrites: bool = False, moderator_id=None) -> disnake.Embed:
    """changes: {'name'|'topic'|'slowmode'|'nsfw'|'category': (было, стало)}."""
    lines = [f"**Канал** {ARROW} <#{channel_id}>"]
    lines += _change_lines(changes)
    if overwrites:
        lines.append(f"**Права доступа** {ARROW} изменены")
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    lines.append(f"-# ID {channel_id}")
    return _event("change", f"{ICONS['channel']} Канал изменён", lines)


def _danger_line(label: str, dangerous) -> str:
    return f"{ICONS['warn']} **{label}** {ARROW} {perms.format_perms(dangerous, set(dangerous))}"


def role_created(role_id: int, *, color: int = 0, dangerous=(), moderator_id=None) -> disnake.Embed:
    """dangerous: имена опасных прав, с которыми создана роль."""
    lines = [f"**Роль** {ARROW} <@&{role_id}>"]
    if color:
        lines.append(f"**Цвет** {ARROW} {_color_text(color)}")
    if dangerous:
        lines.append(_danger_line("Опасные права", dangerous))
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    lines.append(f"-# ID {role_id}")
    title = f"{ICONS['role']} Роль создана" + (" · опасные права" if dangerous else "")
    return _event("danger" if dangerous else "join", title, lines)


def role_deleted(
    role_id: int, name: str, *, color: int = 0, dangerous=(), watched: bool = False, moderator_id=None
) -> disnake.Embed:
    lines = [f"**Роль** {ARROW} {clean(name, 100)}"]
    if color:
        lines.append(f"**Цвет** {ARROW} {_color_text(color)}")
    if dangerous:
        lines.append(_danger_line("Были опасные права", dangerous))
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    lines.append(f"-# ID {role_id}")
    title = f"{ICONS['role']} Роль удалена" + (" · под наблюдением" if watched else "")
    return _event("danger" if watched else "delete", title, lines)


def role_updated(
    role_id: int,
    changes: dict,
    added=(),
    removed=(),
    dangerous=frozenset(),
    watched: bool = False,
    *,
    moderator_id=None,
) -> disnake.Embed:
    """changes: {'name'|'color'|'hoist'|'mentionable': (было, стало)}.

    added / removed: имена добавленных и убранных прав. dangerous: набор опасных прав
    (из него жирным выделяются права в списках). Если добавлено опасное право,
    эмбед получает акцентный цвет и пометку в заголовке.
    """
    lines = [f"**Роль** {ARROW} <@&{role_id}>"]
    lines += _change_lines(changes)
    if added:
        lines.append(f"**Права добавлены** {ARROW} {perms.format_perms(added, dangerous)}")
    if removed:
        lines.append(f"**Права убраны** {ARROW} {perms.format_perms(removed, dangerous)}")
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    lines.append(f"-# ID {role_id}")
    danger = any(p in dangerous for p in added)
    tail = " · опасные права" if danger else (" · под наблюдением" if watched else "")
    title = f"{ICONS['role']} Роль изменена" + tail
    return _event("danger" if danger or watched else "change", title, lines)

# ---------- логи сервера, часть 2: эмодзи, стикеры, настройки, инвайты, вебхуки ----------
# иконки добавлены сюда, чтобы не править словарь ICONS; при желании перенеси их в него
ICONS.update({"emoji": "🙂", "sticker": "🖼️", "guild": "⚙️", "invite": "✉️", "webhook": "🪝"})

VERIFICATION_LEVELS = {
    "none": "нет",
    "low": "низкий",
    "medium": "средний",
    "high": "высокий",
    "highest": "самый высокий",
}
CONTENT_FILTERS = {
    "disabled": "выключен",
    "no_role": "для участников без ролей",
    "all_members": "для всех участников",
}
NOTIFICATION_LEVELS = {
    "all_messages": "все сообщения",
    "only_mentions": "только упоминания",
}
GUILD_LABELS = {
    "name": "Название",
    "icon": "Иконка",
    "verification": "Уровень проверки",
    "content_filter": "Фильтр контента",
    "notifications": "Уведомления по умолчанию",
    "afk_channel": "AFK-канал",
    "afk_timeout": "AFK-таймаут",
    "system_channel": "Системный канал",
    "owner": "Владелец",
}


def _guild_value(key: str, value) -> str:
    if key == "verification":
        return VERIFICATION_LEVELS.get(value, str(value))
    if key == "content_filter":
        return CONTENT_FILTERS.get(value, str(value))
    if key == "notifications":
        return NOTIFICATION_LEVELS.get(value, str(value))
    if key in ("afk_channel", "system_channel"):
        return f"<#{value}>" if value else "*нет*"
    if key == "afk_timeout":
        return fmt_duration(int(value))
    if key == "owner":
        return f"<@{value}>" if value else "*неизвестен*"
    return _val(value, 100)


def guild_updated(changes: dict, *, icon_urls=None, moderator_id=None) -> disnake.Embed:
    """changes: {ключ из GUILD_LABELS: (было, стало)}.

    Для 'verification', 'content_filter' и 'notifications' значения: имена enum disnake.
    Для каналов и владельца: ID или None. icon_urls: (прежняя, новая) ссылки на иконку.
    """
    lines = []
    for key, label in GUILD_LABELS.items():
        if key == "icon":
            continue
        if key in changes:
            old, new = changes[key]
            lines.append(f"**{label}** {ARROW} {_guild_value(key, old)} → {_guild_value(key, new)}")
    if "icon" in changes:
        old_url, new_url = icon_urls or (None, None)
        if not new_url:
            text = "удалена"
        elif old_url:
            text = f"изменена ([прежняя]({old_url}))"
        else:
            text = "установлена"
        lines.insert(0 if "name" not in changes else 1, f"**{GUILD_LABELS['icon']}** {ARROW} {text}")
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    owner = "owner" in changes
    title = f"{ICONS['guild']} Изменены настройки сервера" + (" · смена владельца" if owner else "")
    embed = _event("danger" if owner else "change", title, lines)
    if icon_urls and icon_urls[1]:
        embed.set_thumbnail(url=icon_urls[1])
    return embed


def _emoji_code(name: str) -> str:
    return f"`:{name.replace('`', '')}:`"


def emoji_changed(
    kind: str, emoji_id: int, name: str, *, animated: bool = False, old_name=None, moderator_id=None
) -> disnake.Embed:
    """kind: 'create' | 'rename' | 'delete'."""
    titles = {"create": "Эмодзи добавлен", "rename": "Эмодзи переименован", "delete": "Эмодзи удалён"}
    colors = {"create": "join", "rename": "change", "delete": "delete"}
    lines = []
    if kind == "delete":
        lines.append(f"**Эмодзи** {ARROW} {_emoji_code(name)}")
    else:
        shown = f"<{'a' if animated else ''}:{name}:{emoji_id}>"
        lines.append(f"**Эмодзи** {ARROW} {shown} {_emoji_code(name)}")
    if kind == "rename" and old_name:
        lines.append(f"**Было** {ARROW} {_emoji_code(old_name)}")
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    lines.append(f"-# ID {emoji_id}")
    return _event(colors[kind], f"{ICONS['emoji']} {titles[kind]}", lines)


STICKER_LABELS = {"name": "Название", "description": "Описание", "emoji": "Эмодзи-тег"}


def sticker_changed(
    kind: str, sticker_id: int, name: str, *, changes=None, description=None, emoji=None, moderator_id=None
) -> disnake.Embed:
    """kind: 'create' | 'update' | 'delete'. changes (для update): {'name'|'description'|'emoji': (было, стало)}."""
    titles = {"create": "Стикер добавлен", "update": "Стикер изменён", "delete": "Стикер удалён"}
    colors = {"create": "join", "update": "change", "delete": "delete"}
    lines = [f"**Стикер** {ARROW} {clean(name, 100)}"]
    if kind == "create":
        if description:
            lines.append(f"**Описание** {ARROW} {_val(description, 100)}")
        if emoji:
            lines.append(f"**Эмодзи-тег** {ARROW} {_val(emoji, 20)}")
    for key, label in STICKER_LABELS.items():
        if changes and key in changes:
            old, new = changes[key]
            lines.append(f"**{label}** {ARROW} {_val(old, 100)} → {_val(new, 100)}")
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    lines.append(f"-# ID {sticker_id}")
    return _event(colors[kind], f"{ICONS['sticker']} {titles[kind]}", lines)


def _invite_code(code: str) -> str:
    return f"`{code.replace('`', '')}`"


def invite_created(
    code: str, channel_id, inviter_id, max_age: int, max_uses: int, temporary: bool = False
) -> disnake.Embed:
    lines = [f"**Ссылка** {ARROW} {_invite_code(code)}"]
    if channel_id:
        lines.append(f"**Канал** {ARROW} <#{channel_id}>")
    if inviter_id:
        lines.append(f"**Создал** {ARROW} <@{inviter_id}>")
    lines.append(f"**Срок** {ARROW} {fmt_duration(max_age) if max_age else 'бессрочно'}")
    lines.append(f"**Лимит** {ARROW} {f'{max_uses} исп.' if max_uses else 'без лимита'}")
    if temporary:
        lines.append(f"**Временное членство** {ARROW} да")
    return _event("info", f"{ICONS['invite']} Создано приглашение", lines)


def invite_deleted(code: str, channel_id, *, moderator_id=None) -> disnake.Embed:
    lines = [f"**Ссылка** {ARROW} {_invite_code(code)}"]
    if channel_id:
        lines.append(f"**Канал** {ARROW} <#{channel_id}>")
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    else:
        lines.append("-# «Кем» не определено: у ссылки мог выйти срок или лимит использований")
    return _event("delete", f"{ICONS['invite']} Приглашение удалено", lines)


def webhook_changed(
    kind: str,
    webhook_id: int,
    name: str | None,
    channel_id=None,
    *,
    old_channel_id=None,
    old_name=None,
    avatar_changed: bool = False,
    moderator_id=None,
) -> disnake.Embed:
    """kind: 'create' | 'update' | 'delete'. Создание выделяем акцентом: вебхук даёт доступ писать в канал."""
    titles = {"create": "Вебхук создан", "update": "Вебхук изменён", "delete": "Вебхук удалён"}
    colors = {"create": "warn", "update": "change", "delete": "delete"}
    lines = []
    if old_name and name and old_name != name:
        lines.append(f"**Название** {ARROW} {_val(old_name, 100)} → {_val(name, 100)}")
    else:
        lines.append(f"**Вебхук** {ARROW} {_val(name, 100)}")
    if old_channel_id and channel_id and old_channel_id != channel_id:
        lines.append(f"**Канал** {ARROW} <#{old_channel_id}> → <#{channel_id}>")
    elif channel_id:
        lines.append(f"**Канал** {ARROW} <#{channel_id}>")
    if avatar_changed:
        lines.append(f"**Аватар** {ARROW} изменён")
    if moderator_id:
        lines.append(f"**Кем** {ARROW} <@{moderator_id}>")
    lines.append(f"-# ID {webhook_id}")
    return _event(colors[kind], f"{ICONS['webhook']} {titles[kind]}", lines)

# ---------- логи «Система» ----------
# иконка добавлена сюда, чтобы не править словарь ICONS; при желании перенеси её в него
ICONS.update({"system": "🤖"})


def bot_started(disnake_version: str, python_version: str, latency_ms: int | None, guilds: int) -> disnake.Embed:
    lines = [
        f"**Версия disnake** {ARROW} {disnake_version}",
        f"**Python** {ARROW} {python_version}",
    ]
    if latency_ms is not None:
        lines.append(f"**Задержка** {ARROW} {latency_ms} мс")
    lines.append(f"**Серверов** {ARROW} {guilds}")
    return _event("join", f"{ICONS['system']} Бот запущен", lines)


def bot_stopped(uptime_seconds: int) -> disnake.Embed:
    lines = [f"**Проработал** {ARROW} {fmt_duration(uptime_seconds)}"]
    return _event("leave", f"{ICONS['system']} Бот остановлен", lines)


def connection_restored(down_seconds: int) -> disnake.Embed:
    lines = [f"**Связи не было** {ARROW} {fmt_duration(down_seconds)}"]
    return _event("info", f"{ICONS['system']} Соединение восстановлено", lines)


def system_error(
    source: str, error_name: str, message: str, *, user_id=None, channel_id=None, repeats: int = 0
) -> disnake.Embed:
    """Ошибка бота. Трейсбэк прикладывается файлом отдельно (LogManager.send_file)."""
    lines = [
        f"**Где** {ARROW} {clean(source, 100)}",
        f"**Ошибка** {ARROW} {clean(error_name, 100)}",
    ]
    if message and message.strip():
        lines.append(quote(clean(message, 300)))
    if user_id:
        lines.append(f"**Вызвал** {ARROW} <@{user_id}>")
    if channel_id:
        lines.append(f"**Канал** {ARROW} <#{channel_id}>")
    if repeats:
        lines.append(f"-# с прошлой записи повторилась ещё {repeats} раз")
    return _event("danger", f"{ICONS['warn']} Ошибка бота", lines)


def system_error_repeats(source: str, error_name: str, count: int, seconds: int) -> disnake.Embed:
    lines = [
        f"**Где** {ARROW} {clean(source, 100)}",
        f"**Ошибка** {ARROW} {clean(error_name, 100)}",
        f"**Повторов** {ARROW} {count} за {fmt_duration(seconds)}",
    ]
    return _event("warn", f"{ICONS['warn']} Ошибка повторяется", lines)


# ---------- панель /settings ----------
def settings_panel(title: str, lines: list[str], *, icon: str = "⚙️", note: str | None = None) -> disnake.Embed:
    """Экран панели настроек. note: результат последнего действия, цитатой сверху."""
    body = list(lines)
    if note:
        body = [quote(note), ""] + body
    return _embed("info", title=f"{icon} {title}", description=_fit("\n".join(body)))



# ---------- профиль ----------
def _minutes(total: int) -> str:
    """Минуты в виде '1 ч 30 мин' (fmt_duration для нуля даёт '0 с', нам нужно '0 мин')."""
    return fmt_duration(total * 60) if total else "0 мин"


def profile_card(member, *, voice: dict) -> disnake.Embed:
    """/profile: voice = {'today', 'week', 'month', 'total'} в минутах."""
    lines = [f"### {member.mention}"]
    if member.joined_at:
        lines.append(f"-# на сервере с {ts(member.joined_at, 'D')}")
    lines += [
        "",
        f"-# {ICONS['voice']} В голосе всего",
        f"### {_minutes(voice['total'])}",
        "```",
    ]
    for label, key in (("Сегодня", "today"), ("7 дней", "week"), ("30 дней", "month")):
        lines.append(f"{label:<10}{_minutes(voice[key])}")
    lines.append("```")
    embed = _embed("info", description=_fit("\n".join(lines)))
    embed.set_thumbnail(url=member.display_avatar.url)
    return embed



# ---------- топ ----------
_MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


def _rank_lines(rows) -> list[str]:
    if not rows:
        return ["*За этот период пока никого.*"]
    return [
        f"{_MEDALS.get(place, f'**{place}.**')} <@{uid}> — **{value}**"
        for place, uid, value in rows
    ]


def top_board(title: str, icon: str, period: str, rows, me=None) -> disnake.Embed:
    """/top: rows = [(место, user_id, значение_текстом)], me = (место, значение_текстом) или None."""
    lines = [f"-# за {period.lower()}", "", *_rank_lines(rows), ""]
    if me is not None:
        lines.append(f"-# Ты на {me[0]} месте · {me[1]}")
    else:
        lines.append("-# Тебя нет в рейтинге за этот период.")
    return _embed("info", title=f"{icon} Топ · {title}", description=_fit("\n".join(lines)))



# ---------- витрина рейтинга ----------
def top_panel(title: str, icon: str, period: str, rows, updated) -> disnake.Embed:
    """Публичная витрина в канале: rows = [(место, user_id, значение_текстом)]."""
    lines = [
        f"-# за {period.lower()}",
        "",
        *_rank_lines(rows),
        "",
        f"-# Обновлено {ts(updated, 'R')}",
    ]
    return _embed("info", title=f"{icon} Топ · {title}", description=_fit("\n".join(lines)))


# ---------- тикеты ----------
ICONS.update({"ticket": "🎫"})


def ticket_panel() -> disnake.Embed:
    lines = [
        "Есть вопрос или жалоба? Нажми кнопку и опиши, что случилось.",
        "-# Откроется отдельная ветка: её видят только ты и поддержка.",
    ]
    return _embed("info", title=f"{ICONS['ticket']} Поддержка", description="\n".join(lines))


def ticket_opened(number: int, user_id: int, topic: str) -> disnake.Embed:
    lines = [
        f"**Автор** {ARROW} <@{user_id}>",
        quote(clean(topic, 1000)),
        "-# Переписка сохраняется при закрытии тикета.",
    ]
    return _embed("info", title=f"{ICONS['ticket']} Тикет #{number}", description=_fit("\n".join(lines)))


def ticket_closed(number: int, closer_id: int) -> disnake.Embed:
    return _embed("leave", description=f"🔒 Тикет #{number} закрыл <@{closer_id}>")


def ticket_log_opened(number: int, user_id: int, thread_id: int, topic: str) -> disnake.Embed:
    lines = [
        f"**Автор** {ARROW} <@{user_id}>",
        f"**Ветка** {ARROW} <#{thread_id}>",
        quote(clean(topic, 500)),
    ]
    return _event("join", f"{ICONS['ticket']} Тикет #{number} открыт", lines)


def ticket_log_closed(number: int, user_id: int, closer_id: int, thread_id: int, count: int) -> disnake.Embed:
    lines = [
        f"**Автор** {ARROW} <@{user_id}>",
        f"**Закрыл** {ARROW} <@{closer_id}>",
        f"**Ветка** {ARROW} <#{thread_id}>",
        f"**Сообщений** {ARROW} {count}",
    ]
    return _event("leave", f"{ICONS['ticket']} Тикет #{number} закрыт", lines)

# ---------- апелляции ----------
_APPEAL_ACTIONS = {"ban": "Бан", "timeout": "Тайм-аут", "warn": "Предупреждение"}


def appeal_card(case, text: str, decision=None) -> disnake.Embed:
    """decision: None или (id админа, что получилось, комментарий)."""
    lines = [
        f"**Кто** {ARROW} <@{case['user_id']}> `{case['user_id']}`",
        f"**Наказание** {ARROW} {_APPEAL_ACTIONS.get(case['action'], case['action'])}",
        f"**Выдал** {ARROW} <@{case['moderator_id']}>",
    ]
    if case["reason"]:
        lines.append(f"**Причина** {ARROW} {clean(case['reason'], 400)}")
    lines.append(quote(clean(text, 1000)))
    if decision:
        admin_id, outcome, comment = decision
        lines.append(f"**Решил** {ARROW} <@{admin_id}>: {outcome}")
        if comment:
            lines.append(quote(clean(comment, 400)))
    return _event("info", f"⚖️ Апелляция по кейсу #{case['id']}", lines)


def appeal_answer(guild_name: str, case_id: int, accepted: bool, comment: str) -> disnake.Embed:
    verdict = "принята, наказание снято" if accepted else "отклонена"
    lines = [f"Апелляция по кейсу `#{case_id}` {verdict}."]
    if comment:
        lines.append(quote(clean(comment, 400)))
    return _embed(
        "join" if accepted else "leave",
        title=f"⚖️ Ответ от сервера «{guild_name}»",
        description=_fit("\n".join(lines)),
    )


def appeal_log(case_id: int, user_id: int, admin_id: int, accepted: bool) -> disnake.Embed:
    lines = [f"**Кто** {ARROW} <@{user_id}>", f"**Решил** {ARROW} <@{admin_id}>"]
    title = f"⚖️ Апелляция по кейсу #{case_id} {'принята' if accepted else 'отклонена'}"
    return _event("join" if accepted else "leave", title, lines)

# ---------- голосовые комнаты ----------
def room_panel(owner_id: int, locked: bool, limit: int, lists: dict) -> disnake.Embed:
    """Панель в чате комнаты. lists: {'allow' | 'block' | 'mute': {user_id}}."""
    state = (
        "🔒 **Закрыта** · заходят только из списка «Пускать»"
        if locked
        else "🔓 **Открыта** · заходят все, кроме списка «Не пускать»"
    )
    lines = [f"Хозяин: <@{owner_id}>", "", state, f"👥 Лимит: **{limit or 'без лимита'}**"]
    for kind, label in (("allow", "✅ Пускать"), ("block", "⛔ Не пускать"), ("mute", "🔇 Не говорят")):
        ids = sorted(lists.get(kind, ()))
        if ids:
            lines.append(f"{label}: " + " ".join(f"<@{i}>" for i in ids))
    lines += ["", "-# Настраивает только хозяин. Пустая комната удаляется."]
    return _embed("info", title=f"{ICONS['voice']} Твоя комната", description=_fit("\n".join(lines)), footer=None)


def voice_room_renamed(member, old: str, new: str) -> disnake.Embed:
    lines = [
        f"**Кем** {ARROW} {member.mention}",
        f"**Было** {ARROW} {clean(old, 100)}",
        f"**Стало** {ARROW} {clean(new, 100)}",
        f"-# ID {member.id}",
    ]
    return _event("change", f"{ICONS['voice']} Комната переименована", lines, member)

def room_presets(presets: list[dict], selected, limit: int, note: str = "") -> disnake.Embed:
    """Список наборов настроек комнаты (видит только хозяин)."""
    lines = []
    for p in presets:
        mark = "⭐" if p["is_main"] else "•"
        name = f"**{clean(p['name'], 30)}**"
        lines.append(f"{'▸ ' if p['id'] == selected else ''}{mark} {name} · «{clean(p['room_name'], 100)}»")
        state = "открыта" if p["is_open"] else "закрыта"
        cap = f"лимит {p['user_limit']}" if p["user_limit"] else "без лимита"
        lines.append(f"-# {state} · {cap} · людей в списках: {sum(map(len, p['lists'].values()))}")
    if not presets:
        lines.append("*Пока пусто. Настрой комнату и нажми «Сохранить текущие».*")
    lines += ["", f"-# ⭐ основной применяется при создании комнаты. Всего до {limit}."]
    if note:
        lines += ["", note]
    return _embed("info", title="💾 Наборы настроек", description=_fit("\n".join(lines)), footer=None)