import logging
import sys

import disnake
from disnake.ext import commands

from bot.core import config
from bot.core.database import Database
from bot.ui import emojis
from bot.ui.settings import SettingsRegistry
from bot.ui.top import TopRegistry

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("insanebot")
# шум disnake: огромная служебная строка о подключении к шлюзу (ошибки остаются)
logging.getLogger("disnake.gateway").setLevel(logging.WARNING)
# боту не нужно играть звук, поэтому предупреждение про PyNaCl и dave.py лишнее
disnake.VoiceClient.warn_nacl = disnake.VoiceClient.warn_dave = False


class InsaneBot(commands.InteractionBot):
    def __init__(self):
        intents = disnake.Intents.default()
        intents.members = True  # привилегированный, включается в Developer Portal
        intents.message_content = True  # привилегированный: текст сообщений для логов чата
        # кеш сообщений: из него берём текст удалённых и изменённых сообщений
        super().__init__(
            intents=intents,
            test_guilds=config.GUILD_IDS or None,
            max_messages=5000,
        )
        self.db = Database(config.DB_PATH)
        self.settings = SettingsRegistry()  # страницы /settings: cog'и регистрируют их в __init__
        self.tops = TopRegistry()  # разделы /top: cog'и регистрируют их в __init__
        self.load_extensions("bot/cogs")

    async def start(self, *args, **kwargs):
        await self.db.connect()
        await super().start(*args, **kwargs)

    async def close(self):
        # запись об остановке уходит до закрытия БД и соединения: ей нужны оба
        system_log = self.get_cog("SystemLog")
        if system_log is not None:
            await system_log.log_shutdown()
        await self.db.close()
        await super().close()

    async def on_error(self, event_method, *args, **kwargs):
        # стандартное поведение: трейсбэк в консоль
        await super().on_error(event_method, *args, **kwargs)
        exc = sys.exc_info()[1]
        # ошибку самого обработчика system_error не пересылаем: получится бесконечный круг
        if exc is not None and event_method != "on_system_error":
            self.dispatch("system_error", f"событие {event_method}", exc, None)

    async def on_ready(self):
        log.info("Бот запущен как %s (id=%s)", self.user, self.user.id)
        await emojis.load(self)