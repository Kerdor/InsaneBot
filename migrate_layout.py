"""Разовый перенос файлов InsaneBot по папкам + правка импортов.

Запуск из корня проекта (там, где main.py), внутри .venv:
    python migrate_layout.py

Что делает: переносит файлы (через git mv, если есть git), создаёт пустые
__init__.py, правит строки импортов и PROJECT_ROOT в system_log.py.
Ничего не удаляет и не трогает .env, data/, .git, .venv.
Если что-то пошло не так: git checkout . && git clean -fd bot
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path.cwd()

MOVES = {
    # каркас
    "bot/client.py": "bot/core/client.py",
    "bot/config.py": "bot/core/config.py",
    "bot/database.py": "bot/core/database.py",
    # общие помощники
    "bot/embeds.py": "bot/ui/embeds.py",
    "bot/audit.py": "bot/utils/audit.py",
    "bot/perms.py": "bot/utils/perms.py",
    # инфраструктура логов (не cog'и)
    "bot/logmanager.py": "bot/logsys/logmanager.py",
    "bot/logsettings.py": "bot/logsys/logsettings.py",
    # cog'и по областям
    "bot/cogs/core.py": "bot/cogs/general/core.py",
    "bot/cogs/moderation.py": "bot/cogs/moderation/moderation.py",
    "bot/cogs/voice_tracker.py": "bot/cogs/voice/voice_tracker.py",
    "bot/cogs/logs.py": "bot/cogs/logs/logs.py",
    "bot/cogs/members_log.py": "bot/cogs/logs/members_log.py",
    "bot/cogs/names.py": "bot/cogs/logs/names.py",
    "bot/cogs/chat_log.py": "bot/cogs/logs/chat_log.py",
    "bot/cogs/voice_log.py": "bot/cogs/logs/voice_log.py",
    "bot/cogs/server_log.py": "bot/cogs/logs/server_log.py",
    "bot/cogs/guild_log.py": "bot/cogs/logs/guild_log.py",
    "bot/cogs/system_log.py": "bot/cogs/logs/system_log.py",
}

# порядок важен: составная строка раньше одиночных
IMPORT_FIXES = [
    ("from bot import embeds, perms", "from bot.ui import embeds\nfrom bot.utils import perms"),
    ("from bot import embeds", "from bot.ui import embeds"),
    ("from bot import perms", "from bot.utils import perms"),
    ("from bot import config", "from bot.core import config"),
    ("from bot.database import", "from bot.core.database import"),
    ("from bot.client import", "from bot.core.client import"),
    ("from bot.audit import", "from bot.utils.audit import"),
    ("from bot.logmanager import", "from bot.logsys.logmanager import"),
    ("from bot.logsettings import", "from bot.logsys.logsettings import"),
    ("from bot.cogs.voice_tracker import", "from bot.cogs.voice.voice_tracker import"),
]

SYSTEM_LOG_OLD = "PROJECT_ROOT = Path(__file__).resolve().parents[2]  # bot/cogs/system_log.py -> папка проекта"
SYSTEM_LOG_NEW = "PROJECT_ROOT = Path(__file__).resolve().parents[3]  # bot/cogs/logs/system_log.py -> папка проекта"

NEW_PACKAGES = [
    "bot/core", "bot/ui", "bot/utils", "bot/logsys",
    "bot/cogs/general", "bot/cogs/moderation", "bot/cogs/logs", "bot/cogs/voice",
]


def move(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["git", "mv", str(src), str(dst)], capture_output=True)
    if r.returncode != 0:
        src.rename(dst)


def fix_text(text: str) -> str:
    crlf = "\r\n" in text
    text = text.replace("\r\n", "\n")
    for old, new in IMPORT_FIXES:
        text = text.replace(old, new)
    text = text.replace(SYSTEM_LOG_OLD, SYSTEM_LOG_NEW)
    return text.replace("\n", "\r\n") if crlf else text


def main() -> int:
    if not (ROOT / "main.py").exists() or not (ROOT / "bot").is_dir():
        print("Запусти из корня проекта (рядом с main.py).")
        return 1
    if (ROOT / "bot/core").exists():
        print("bot/core уже есть: похоже, перенос уже делали. Стоп.")
        return 1
    missing = [s for s in MOVES if not (ROOT / s).exists()]
    if missing:
        print("Не найдены файлы:", *missing, sep="\n  ")
        return 1

    for src, dst in MOVES.items():
        move(ROOT / src, ROOT / dst)
        print(f"перенёс {src} -> {dst}")

    for pkg in NEW_PACKAGES:
        init = ROOT / pkg / "__init__.py"
        init.parent.mkdir(parents=True, exist_ok=True)
        init.touch(exist_ok=True)

    targets = [ROOT / "main.py"] + list((ROOT / "bot").rglob("*.py"))
    changed = 0
    for path in targets:
        if ".venv" in path.parts:
            continue
        raw = path.read_bytes().decode("utf-8")
        new = fix_text(raw)
        if new != raw:
            path.write_bytes(new.encode("utf-8"))
            changed += 1
            print(f"поправил импорты: {path.relative_to(ROOT)}")
    print(f"\nГотово: перенесено {len(MOVES)}, изменено файлов {changed}.")
    print("Дальше: python main.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())