"""Счётчик сообщений и эмодзи: только количество по дням и каналам, тексты не хранятся.

Эмодзи берём из текста (обычные и свои эмодзи этого сервера), каждый не больше раза
за сообщение. Реакции не считаются.

Не считаются боты, вебхуки, системные сообщения, ветки тикетов и каналы из игнора
рейтинга (/settings → Голос → Игнор рейтинга; игнор категории действует внутри).
XP за сообщение начисляет cogs/levels (там же ограничение против спама).
"""
import re

import disnake
from disnake.ext import commands

from bot.cogs.voice.voice_rating import period_starts

COUNTED_TYPES = (disnake.MessageType.default, disnake.MessageType.reply)
MAX_EMOJIS = 10  # разных эмодзи с одного сообщения

CUSTOM_EMOJI = re.compile(r"<a?:\w+:(\d+)>")
_ONE = (
    r"(?:[\U0001F300-\U0001F3FA\U0001F400-\U0001FAFF]"
    r"|[\u2600-\u2BFF]\uFE0F"
    r"|[⭐⚡✅❌❗❓⛔✨⭕☕⚽])"
    r"\uFE0F?[\U0001F3FB-\U0001F3FF]?"
)
UNICODE_EMOJI = re.compile(rf"[\U0001F1E6-\U0001F1FF]{{2}}|{_ONE}(?:\u200D{_ONE})*")
SKIN_TONE = re.compile(r"[\U0001F3FB-\U0001F3FF]")


def find_emojis(text: str, own_ids: set[int]) -> list[str]:
    """Свои эмодзи сервера как их ID строкой, обычные как символ. Без повторов."""
    found = [i for i in CUSTOM_EMOJI.findall(text) if int(i) in own_ids]
    plain = CUSTOM_EMOJI.sub(" ", text)
    found += [SKIN_TONE.sub("", e) for e in UNICODE_EMOJI.findall(plain)]  # 👍🏽 это тоже 👍
    return list(dict.fromkeys(found))[:MAX_EMOJIS]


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
        channel = message.channel
        channel_id = channel.parent_id if isinstance(channel, disnake.Thread) else channel.id
        if await self.bot.db.get_voice_room(channel_id) is not None:
            channel_id = 0  # чаты личных комнат складываем вместе
        await self.bot.db.add_message_count(
            message.guild.id,
            message.author.id,
            period_starts()["today"],
            channel_id,
            find_emojis(message.content, {e.id for e in message.guild.emojis}),
        )
        levels = self.bot.get_cog("Levels")
        if levels is not None:
            await levels.add_message(message.guild.id, message.author.id)


def setup(bot: commands.InteractionBot):
    bot.add_cog(MessageCounter(bot))
