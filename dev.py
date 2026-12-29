"""Запуск для разработки: python dev.py. Бот сам перезапускается после сохранения файлов."""
import os
import subprocess
import sys
import time

from bot.core.devreload import RESTART_CODE, ROOT, snapshot


def run_bot() -> int:
    process = subprocess.Popen(
        [sys.executable, "main.py"], cwd=ROOT, env={**os.environ, "DEV_RELOAD": "1"}
    )
    try:
        return process.wait()
    except KeyboardInterrupt:
        # Ctrl+C получил и бот: даём ему спокойно закрыться
        process.wait()
        raise


def main() -> None:
    while True:
        before = snapshot()
        code = run_bot()
        if code == 0:
            return
        if code != RESTART_CODE:
            print(f"Бот упал (код {code}). Исправь и сохрани файл, запущу снова.")
            while snapshot() == before:
                time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass