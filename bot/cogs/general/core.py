import logging

import disnake
from disnake.ext import commands

from bot.ui import embeds

log = logging.getLogger("insanebot.core")


class Core(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot

    @commands.slash_command(description="Проверить задержку бота")
    async def ping(self, inter: disnake.ApplicationCommandInteraction):
        await inter.response.send_message(
            f"Pong! {round(self.bot.latency * 1000)} мс", ephemeral=True
        )

    @commands.Cog.listener()
    async def on_slash_command_error(
        self, inter: disnake.ApplicationCommandInteraction, error: Exception
    ):
        if isinstance(error, commands.MissingPermissions):
            text = "У тебя недостаточно прав для этой команды."
        elif isinstance(error, commands.BotMissingPermissions):
            text = "У бота не хватает прав для этой команды. Проверь его роль."
        elif isinstance(error, commands.CommandOnCooldown):
            text = f"Подожди {error.retry_after:.0f} с перед повтором."
        else:
            log.exception(
                "Ошибка в команде %s", inter.application_command.name, exc_info=error
            )
            # в логи «Система»: в error обёртка CommandInvokeError, настоящая ошибка в .original
            self.bot.dispatch(
                "system_error",
                f"команда /{inter.application_command.qualified_name}",
                getattr(error, "original", error),
                inter,
            )
            text = "Что-то пошло не так. Я уже записал ошибку в лог."

        embed = embeds.error(text)
        if inter.response.is_done():
            await inter.followup.send(embed=embed, ephemeral=True)
        else:
            await inter.response.send_message(embed=embed, ephemeral=True)


def setup(bot: commands.InteractionBot):
    bot.add_cog(Core(bot))