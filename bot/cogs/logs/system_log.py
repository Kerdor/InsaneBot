"""Логи категории «Система»: запуск и остановка бота, потеря связи, ошибки.

Что логируем:
  запуск бота (версии, задержка, число серверов);
  остановку (через client.close(), см. log_shutdown): сколько проработал;
  потерю связи с Discord: одной записью, когда связь вернулась и пауза была >= MIN_DOWNTIME с;
  неожиданные ошибки: команд (core.py) и событий (client.on_error).
  Ожидаемые ошибки вроде «нет прав» сюда не попадают, их видит только пользователь.

Ошибки приходят через событие: bot.dispatch("system_error", источник, исключение, inter=None).
Трейсбэк уходит файлом .txt, урезанный до последних кадров и очищенный от токенов
и путей к папкам на твоём компьютере. Одинаковая ошибка пишется не чаще раза в минуту,
остальные повторы считаются и выходят одной сводкой.

Аварийное падение процесса залогировать нельзя: в этот момент писать уже некому.
"""
import asyncio
import logging
import math
import os
import platform
import re
import sysconfig
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import disnake
from disnake.ext import commands, tasks

from bot.ui import embeds

log = logging.getLogger("insanebot.system")

PROJECT_ROOT = Path(__file__).resolve().parents[3]  # bot/cogs/logs/system_log.py -> папка проекта

MIN_DOWNTIME = 5          # потерю связи короче этого (в секундах) не пишем
DEDUP_WINDOW = 60         # одинаковая ошибка не чаще раза в столько секунд
FORGET_AFTER = 600        # столько секунд тишины, и ошибку забываем
TRACE_FRAMES = 8          # сколько последних кадров трейсбэка оставляем
MAX_FILE_CHARS = 30_000   # потолок размера файла с трейсбэком
SHUTDOWN_TIMEOUT = 5      # сколько ждём отправки записи об остановке

SECRET_NAME = re.compile(r"token|secret|passw|key", re.IGNORECASE)
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{23,28}\.[A-Za-z0-9_-]{6,7}\.[A-Za-z0-9_-]{27,}")
HOME_RE = re.compile(r"[A-Za-z]:[\\/]Users[\\/][^\\/\s\"']+")


def _path_labels() -> list[tuple[str, str]]:
    """Что на что заменять в путях: от самого конкретного к самому общему."""
    labels = []
    purelib = sysconfig.get_paths().get("purelib")
    if purelib:
        labels.append((purelib, "<библиотеки>"))
    labels.append((str(PROJECT_ROOT), "<проект>"))
    labels.append((str(Path.home()), "~"))
    return labels


def redact(text: str, secrets=()) -> str:
    """Убирает из текста токены, значения секретных переменных и пути к папкам."""
    for secret in secrets:
        if secret and len(secret) >= 8:
            text = text.replace(secret, "<скрыто>")
    text = TOKEN_RE.sub("<токен>", text)
    for path, label in _path_labels():
        for variant in {path, path.replace("\\", "/")}:
            text = re.sub(re.escape(variant), lambda _m, lbl=label: lbl, text, flags=re.IGNORECASE)
    return HOME_RE.sub("~", text)


@dataclass
class _ErrorState:
    source: str
    name: str
    last_report: float
    last_seen: float
    suppressed: int = 0
    guild_ids: set[int] = field(default_factory=set)


class SystemLog(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        self._started_at = time.monotonic()
        self._ready_seen = False
        self._down_since: float | None = None
        self._stopping = False
        self._errors: dict[str, _ErrorState] = {}

    def cog_unload(self) -> None:
        self._repeats_loop.cancel()

    # ---------- служебное ----------

    def _logs(self):
        logs = getattr(self.bot, "logs", None)
        if logs is None:
            log.warning("Модуль логов не загружен, запись пропущена")
        return logs

    def _broadcast(self, embed: disnake.Embed, guilds=None) -> None:
        """Запись во все серверы бота (бот для одного сервера, так что обычно он один)."""
        logs = self._logs()
        if logs is None:
            return
        for guild in guilds if guilds is not None else self.bot.guilds:
            logs.send(guild, "system", embed)

    def _secrets(self) -> list[str]:
        values = [v for k, v in os.environ.items() if SECRET_NAME.search(k) and len(v) >= 8]
        token = getattr(getattr(self.bot, "http", None), "token", None)
        if token:
            values.append(token)
        return values

    # ---------- запуск, связь ----------

    @commands.Cog.listener()
    async def on_ready(self):
        # фоновая задача стартует, когда цикл событий уже работает
        if not self._repeats_loop.is_running():
            self._repeats_loop.start()
        if self._ready_seen:  # on_ready приходит и после переподключения с новой сессией
            self._connection_restored()
            return
        self._ready_seen = True
        latency = self.bot.latency
        latency_ms = round(latency * 1000) if math.isfinite(latency) else None
        self._broadcast(
            embeds.bot_started(disnake.__version__, platform.python_version(), latency_ms, len(self.bot.guilds))
        )

    @commands.Cog.listener()
    async def on_disconnect(self):
        if self._down_since is None:
            self._down_since = time.monotonic()

    @commands.Cog.listener()
    async def on_resumed(self):
        self._connection_restored()

    def _connection_restored(self) -> None:
        if self._down_since is None:
            return
        seconds = int(time.monotonic() - self._down_since)
        self._down_since = None
        if seconds >= MIN_DOWNTIME:
            self._broadcast(embeds.connection_restored(seconds))

    # ---------- остановка ----------

    async def log_shutdown(self) -> None:
        """Вызывается из InsaneBot.close() до закрытия соединения.

        Пишет в ветку напрямую, мимо очереди: пока очередь дойдёт до отправки,
        соединение уже закроется.
        """
        if self._stopping:
            return
        self._stopping = True
        logs = self._logs()
        if logs is None:
            return
        embed = embeds.bot_stopped(int(time.monotonic() - self._started_at))

        settings = getattr(self.bot, "log_settings", None)

        async def send_now(guild: disnake.Guild) -> None:
            if settings is not None and settings.is_disabled(guild.id, "system"):
                return  # категорию «Система» выключили командой /logs disable
            try:
                thread = await logs.ensure_thread(guild, "system")
                if thread is None:
                    return
                if thread.archived:
                    await thread.edit(archived=False)
                await thread.send(embed=embed)
            except Exception:
                log.exception("Не удалось записать остановку бота")

        try:
            await asyncio.wait_for(
                asyncio.gather(*(send_now(g) for g in self.bot.guilds)), SHUTDOWN_TIMEOUT
            )
        except asyncio.TimeoutError:
            log.warning("Запись об остановке не успела уйти за %s с", SHUTDOWN_TIMEOUT)

    # ---------- ошибки ----------

    @commands.Cog.listener()
    async def on_system_error(self, source: str, exc: BaseException, inter=None):
        try:
            self._report(source, exc, inter)
        except Exception:
            # сама запись ошибки не должна порождать новые
            log.exception("Не удалось записать ошибку в лог")

    def _report(self, source: str, exc: BaseException, inter=None) -> None:
        logs = self._logs()
        if logs is None:
            return
        name = type(exc).__name__
        frames = traceback.extract_tb(exc.__traceback__)
        where = f"{Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else "?"
        key = f"{source}|{name}|{where}"
        now = time.monotonic()

        guild = getattr(inter, "guild", None)
        guilds = [guild] if guild is not None else list(self.bot.guilds)

        state = self._errors.get(key)
        if state is None:
            state = self._errors[key] = _ErrorState(source, name, last_report=0.0, last_seen=now)
        state.last_seen = now
        state.guild_ids = {g.id for g in guilds}
        if state.last_report and now - state.last_report < DEDUP_WINDOW:
            state.suppressed += 1  # повтор: считаем, а сводку отправит _repeats_tick
            return
        repeats, state.suppressed = state.suppressed, 0
        state.last_report = now

        secrets = self._secrets()
        text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__, limit=-TRACE_FRAMES))
        stamp = datetime.now(timezone.utc)
        header = f"{stamp:%Y-%m-%d %H:%M:%S} UTC | {source}\n\n"
        body = redact(header + text, secrets)
        if len(body) > MAX_FILE_CHARS:
            body = body[:MAX_FILE_CHARS] + "\n... обрезано"
        embed = embeds.system_error(
            source,
            name,
            redact(str(exc), secrets),
            user_id=inter.author.id if inter is not None else None,
            channel_id=inter.channel_id if inter is not None else None,
            repeats=repeats,
        )
        filename = f"error-{stamp:%Y%m%d-%H%M%S}.txt"
        for g in guilds:
            logs.send_file(g, "system", embed, filename, body.encode("utf-8"))

    # ---------- сводка повторов ----------

    @tasks.loop(seconds=60)
    async def _repeats_loop(self):
        self._repeats_tick()

    def _repeats_tick(self) -> None:
        now = time.monotonic()
        for key, state in list(self._errors.items()):
            if state.suppressed and now - state.last_report >= DEDUP_WINDOW:
                guilds = [g for g in self.bot.guilds if g.id in state.guild_ids]
                self._broadcast(
                    embeds.system_error_repeats(
                        state.source, state.name, state.suppressed, int(now - state.last_report)
                    ),
                    guilds,
                )
                state.suppressed = 0
                state.last_report = now
            elif not state.suppressed and now - state.last_seen > FORGET_AFTER:
                del self._errors[key]


def setup(bot: commands.InteractionBot):
    bot.add_cog(SystemLog(bot))