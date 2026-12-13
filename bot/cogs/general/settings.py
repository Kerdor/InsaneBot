import disnake
from disnake.ext import commands

from bot.ui.settings import Panel

Inter = disnake.ApplicationCommandInteraction


class Settings(commands.Cog):
    """/settings: одна панель для всех настроек бота (страницы регистрируют cog'и)."""

    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot

    @commands.slash_command(name="settings", description="Настройки бота")
    @commands.default_member_permissions(manage_guild=True)
    @commands.has_permissions(manage_guild=True)
    @commands.guild_only()
    async def settings(self, inter: Inter):
        panel = Panel(self.bot, inter.author.id, inter.guild)
        panel.origin = inter
        embed = await panel.build()
        await inter.response.send_message(embed=embed, view=panel, ephemeral=True)


def setup(bot: commands.InteractionBot):
    bot.add_cog(Settings(bot))