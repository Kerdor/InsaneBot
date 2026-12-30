import disnake
from disnake.ext import commands

from bot.ui import embeds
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
        components = await panel.build()
        await inter.response.send_message(
            components=components,
            allowed_mentions=disnake.AllowedMentions.none(),
            ephemeral=True,
        )
        panel.open()

    @commands.Cog.listener()
    async def on_message_interaction(self, inter: disnake.MessageInteraction):
        """Передаёт нажатия открытым панелям. Чужие кнопки и меню пропускает."""
        custom_id = inter.component.custom_id or ""
        if not custom_id.startswith("set:"):
            return
        panel = self.bot.settings.panels.get(custom_id.split(":")[1])
        if panel is None:  # закрылась по времени или бот перезапускался
            await inter.response.send_message(
                embed=embeds.error("Панель устарела, открой /settings заново."), ephemeral=True
            )
            return
        await panel.handle(inter)


def setup(bot: commands.InteractionBot):
    bot.add_cog(Settings(bot))