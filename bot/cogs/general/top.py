import disnake
from disnake.ext import commands

from bot.ui import embeds
from bot.ui.top import DEFAULT_PERIOD, TopView

Inter = disnake.ApplicationCommandInteraction

# True: окно видит только открывший. False: видят все, но нажимать может только открывший.
EPHEMERAL = True


class Top(commands.Cog):
    """/top: рейтинги участников. Разделы (голос и другие) регистрируют свои cog'и."""

    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot

    @commands.slash_command(description="Рейтинги участников")
    @commands.guild_only()
    @commands.cooldown(1, 3, commands.BucketType.user)
    async def top(self, inter: Inter):
        boards = self.bot.tops.boards()
        if not boards:
            await inter.response.send_message(
                embed=embeds.error("Рейтингов пока нет."), ephemeral=True
            )
            return
        view = TopView(self.bot, inter.author.id, inter.guild, boards[0].key, DEFAULT_PERIOD)
        embed = await view.build()
        await inter.response.send_message(embed=embed, view=view, ephemeral=EPHEMERAL)
        view.origin = inter


def setup(bot: commands.InteractionBot):
    bot.add_cog(Top(bot))