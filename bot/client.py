import logging

import disnake
from disnake.ext import commands

from bot import config
from bot.database import Database

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("insanebot")


class InsaneBot(commands.InteractionBot):
    def __init__(self):
        intents = disnake.Intents.default()
        intents.members = True  # привилегированный, включается в Developer Portal
        super().__init__(intents=intents, test_guilds=config.GUILD_IDS or None)
        self.db = Database(config.DB_PATH)
        self.load_extensions("bot/cogs")

    async def start(self, *args, **kwargs):
        await self.db.connect()
        await super().start(*args, **kwargs)

    async def close(self):
        await self.db.close()
        await super().close()

    async def on_ready(self):
        log.info("Бот запущен как %s (id=%s)", self.user, self.user.id)