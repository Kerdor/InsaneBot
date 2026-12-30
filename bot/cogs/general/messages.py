"""Счётчик сообщений: только количество по дням, тексты здесь не хранятся.

Не считаются боты, вебхуки, системные сообщения, ветки тикетов и каналы из игнора
рейтинга (/settings → Голос → Игнор рейтинга; игнор категории действует внутри).
Защиты от накрутки тут нет: она появится вместе с уровнями.
"""
import disnake
from disnake.ext import commands

from bot.cogs.voice.voice_rating import period_starts

COUNTED_TYPES = (disnake.MessageType.default, disnake.MessageType.reply)


class MessageCounter(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot

    async def _skipped(self, message: disnake.Message) -> bool:
        rating = self.bot.get_cog("VoiceRating")
        if rating is None:  # без списка игнора лучше не считать вовсе
            return True
        ignored = await rating.ignored(message.guild.id)
        channel = message.channel
        ids = {channel.id, getattr(channel, "category_id", None)}
        if isinstance(channel, disnake.Thread):
            if await self.bot.db.get_ticket_by_thread(channel.id) is not None:
                return True
            ids.add(channel.parent_id)
            ids.add(getattr(channel.parent, "category_id", None))
        return not ids.isdisjoint(ignored)

    @commands.Cog.listener()
    async def on_message(self, message: disnake.Message):
        if message.guild is None or message.author.bot or message.webhook_id is not None:
            return
        if message.type not in COUNTED_TYPES or await self._skipped(message):
            return
        await self.bot.db.add_message_count(
            message.guild.id, message.author.id, period_starts()["today"]
        )


def setup(bot: commands.InteractionBot):
    bot.add_cog(MessageCounter(bot))
