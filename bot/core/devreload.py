"""Автоперезапуск при разработке. Работает только при запуске через dev.py."""
import asyncio
import logging
from pathlib import Path

log = logging.getLogger("insanebot.dev")

ROOT = Path(__file__).resolve().parents[2]  # bot/core/devreload.py -> папка проекта
RESTART_CODE = 3  # с этим кодом выхода dev.py запускает бота заново


def snapshot() -> dict[Path, int]:
    """Время изменения всех файлов кода."""
    files = {}
    for path in [ROOT / "main.py", *(ROOT / "bot").rglob("*.py")]:
        try:
            files[path] = path.stat().st_mtime_ns
        except OSError:  # файл как раз переименовывают или сохраняют
            pass
    return files


def syntax_error(files) -> str | None:
    """Первая синтаксическая ошибка или None. Код при этом не выполняется."""
    for path in files:
        try:
            compile(path.read_bytes(), str(path), "exec")
        except SyntaxError as e:
            return f"{path.name}, строка {e.lineno}: {e.msg}"
        except (OSError, ValueError):
            return f"{path.name}: не читается"
    return None


async def watch(bot) -> None:
    """Ждёт изменений и штатно останавливает бота."""
    seen = snapshot()
    log.info("Автоперезапуск включён")
    while True:
        await asyncio.sleep(1)
        current = snapshot()
        if current == seen:
            continue
        # ждём, пока сохранения закончатся
        while True:
            seen = current
            await asyncio.sleep(1)
            current = snapshot()
            if current == seen:
                break
        error = syntax_error(current)
        if error:
            log.warning("Не перезапускаюсь, ошибка в коде: %s", error)
            continue
        log.info("Код изменился, перезапускаюсь")
        bot.restart_requested = True
        await bot.close()
        return