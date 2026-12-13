import logging

import disnake
from disnake.ext import commands

from bot.ui import embeds
from bot.logsys.logmanager import CATEGORIES, LogManager
from bot.logsys.logsettings import LogSettings
from bot.logsys.settings_pages import register_log_pages

log = logging.getLogger("insanebot.logs")

Inter = disnake.ApplicationCommandInteraction

# права, без которых бот не сможет вести ветки в форуме
REQUIRED_PERMS = {
    "view_channel": "просмотр канала",
    "send_messages": "создание постов",
    "send_messages_in_threads": "сообщения в ветках",
    "embed_links": "встраивание ссылок",
    "read_message_history": "чтение истории",
}


class Logs(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        bot.logs = LogManager(bot)  # остальные cog'и пишут логи через bot.logs.send(...)
        bot.log_settings = LogSettings(bot)  # опасные права и отслеживаемые роли для акцентов
        register_log_pages(bot)  # страницы категории «Логи» в /settings

    def cog_unload(self) -> None:
        self.bot.logs.shutdown()

    @staticmethod
    def _private_overwrites(guild: disnake.Guild) -> dict:
        """Новый форум закрыт для всех, кроме бота (админы видят всё сами)."""
        return {
            guild.default_role: disnake.PermissionOverwrite(view_channel=False),
            guild.me: disnake.PermissionOverwrite(
                **{perm: True for perm in REQUIRED_PERMS}
            ),
        }

    @commands.slash_command(name="logs", description="Настройка логов сервера")
    @commands.default_member_permissions(manage_guild=True)
    @commands.has_permissions(manage_guild=True)
    async def logs_group(self, inter: Inter):
        pass

    @logs_group.sub_command(name="setup", description="Создать форум логов с ветками")
    @commands.has_permissions(manage_guild=True)
    async def setup_forum(
        self,
        inter: Inter,
        forum: disnake.ForumChannel = commands.Param(
            None, description="Готовый форум. Если не указать, создам новый закрытый"
        ),
    ):
        guild = inter.guild
        await inter.response.defer(ephemeral=True)

        if forum is None:
            try:
                forum = await guild.create_forum_channel(
                    "логи",
                    overwrites=self._private_overwrites(guild),
                    reason=f"/logs setup от {inter.author} ({inter.author.id})",
                )
            except disnake.HTTPException:
                log.exception("Не удалось создать форум логов")
                await inter.edit_original_response(
                    embed=embeds.error(
                        "Не удалось создать форум. Проверь, что у бота есть право "
                        "управлять каналами и что на сервере включено сообщество."
                    )
                )
                return
        else:
            perms = forum.permissions_for(guild.me)
            missing = [label for perm, label in REQUIRED_PERMS.items() if not getattr(perms, perm)]
            if missing:
                await inter.edit_original_response(
                    embed=embeds.error("В этом форуме боту не хватает прав: " + ", ".join(missing) + ".")
                )
                return

        # форум сменился: старые ветки принадлежат другому форуму
        if await self.bot.db.get_log_forum(guild.id) != forum.id:
            await self.bot.db.clear_log_threads(guild.id)
        await self.bot.db.set_log_forum(guild.id, forum.id)

        failed = []
        for category in CATEGORIES:
            try:
                await self.bot.logs.ensure_thread(guild, category)
            except disnake.HTTPException:
                log.exception("Не удалось создать ветку %s", category)
                failed.append(CATEGORIES[category][0])

        if failed:
            await inter.edit_original_response(
                embed=embeds.error(
                    f"Форум {forum.mention} задан, но не создались ветки: {', '.join(failed)}. "
                    "Проверь права бота и запусти команду ещё раз."
                )
            )
            return
        await inter.edit_original_response(
            embed=embeds.notice(f"Форум логов: {forum.mention}, веток: {len(CATEGORIES)}")
        )

    # ---------- кеш переключателей ----------

    @commands.Cog.listener()
    async def on_ready(self):
        # переключатели держим в памяти: LogManager проверяет их синхронно
        await self.bot.log_settings.preload([g.id for g in self.bot.guilds])

    @commands.Cog.listener()
    async def on_guild_join(self, guild: disnake.Guild):
        await self.bot.log_settings.load_disabled(guild.id)


def setup(bot: commands.InteractionBot):
    bot.add_cog(Logs(bot))