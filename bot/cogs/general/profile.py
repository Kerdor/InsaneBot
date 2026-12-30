import disnake
from disnake.ext import commands

from bot.cogs.levels.levels import level_progress
from bot.cogs.voice.voice_rating import period_starts
from bot.ui import embeds

Inter = disnake.ApplicationCommandInteraction


class Profile(commands.Cog):
    """/profile: карточка участника. Блоки «Уровень», «Голос» и «Сообщения»."""

    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot

    @commands.slash_command(description="Профиль участника")
    @commands.guild_only()
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def profile(
        self,
        inter: Inter,
        user: disnake.Member = commands.Param(None, description="Участник (по умолчанию ты)"),
    ):
        member = user or inter.author
        if member.bot:
            await inter.response.send_message(
                embed=embeds.error("У ботов профиля нет."), ephemeral=True
            )
            return
        starts = period_starts()
        voice = await self.bot.db.get_voice_totals(
            inter.guild.id, member.id, starts["today"], starts["week"], starts["month"]
        )
        messages = await self.bot.db.get_message_totals(
            inter.guild.id, member.id, starts["today"], starts["week"], starts["month"]
        )
        xp = await self.bot.db.get_xp(inter.guild.id, member.id)
        await inter.response.send_message(
            embed=embeds.profile_card(
                member, voice=voice, messages=messages, level=level_progress(xp)
            )
        )


def setup(bot: commands.InteractionBot):
    bot.add_cog(Profile(bot))