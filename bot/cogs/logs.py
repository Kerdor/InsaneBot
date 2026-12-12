import logging

import disnake
from disnake.ext import commands

from bot import embeds, perms
from bot.logmanager import CATEGORIES, LogManager
from bot.logsettings import MAX_WATCHED_ROLES, LogSettings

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


def _perm_choices(keys, string: str) -> dict[str, str]:
    """Подсказки для выбора права: {русское название: ключ}, не больше 25 штук."""
    needle = string.strip().lower()
    choices = {}
    for key in keys:
        label = perms.perm_name(key)
        if needle in label.lower() or needle in key:
            choices[label[:100]] = key
        if len(choices) >= 25:
            break
    return choices


async def _perm_all_autocomplete(inter: Inter, string: str):
    return _perm_choices(sorted(perms.PERM_NAMES, key=perms.perm_name), string)


async def _perm_current_autocomplete(inter: Inter, string: str):
    current = await inter.bot.log_settings.dangerous(inter.guild.id)
    return _perm_choices(sorted(current, key=perms.perm_name), string)


class Logs(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        bot.logs = LogManager(bot)  # остальные cog'и пишут логи через bot.logs.send(...)
        bot.log_settings = LogSettings(bot)  # опасные права и отслеживаемые роли для акцентов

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

    @logs_group.sub_command(name="status", description="Где сейчас лежат логи")
    @commands.has_permissions(manage_guild=True)
    async def status(self, inter: Inter):
        forum_id = await self.bot.db.get_log_forum(inter.guild.id)
        if forum_id is None:
            await inter.response.send_message(
                embed=embeds.notice("Форум логов не настроен. Запусти `/logs setup`", "info"),
                ephemeral=True,
            )
            return
        threads = await self.bot.db.get_log_threads(inter.guild.id)
        lines = [f"**Форум** {embeds.ARROW} <#{forum_id}>"]
        for key, (title, icon) in CATEGORIES.items():
            tid = threads.get(key)
            lines.append(f"**{icon} {title}** {embeds.ARROW} " + (f"<#{tid}>" if tid else "не создана"))
        await inter.response.send_message(
            embed=embeds.event_log("🗂️ Логи", "\n".join(lines)), ephemeral=True
        )

    # ---------- акценты: опасные права ----------

    @logs_group.sub_command_group(name="danger", description="Какие права считать опасными в логах")
    async def danger_group(self, inter: Inter):
        pass

    @danger_group.sub_command(name="list", description="Текущий список опасных прав")
    @commands.has_permissions(manage_guild=True)
    async def danger_list(self, inter: Inter):
        current = await self.bot.log_settings.dangerous(inter.guild.id)
        names = ", ".join(perms.perm_name(p) for p in sorted(current, key=perms.perm_name))
        lines = [f"**Сейчас** {embeds.ARROW} {names or '*пусто*'}"]
        added = current - perms.DEFAULT_DANGEROUS
        removed = perms.DEFAULT_DANGEROUS - current
        if added:
            lines.append("-# добавлено: " + ", ".join(perms.perm_name(p) for p in sorted(added)))
        if removed:
            lines.append("-# убрано из списка по умолчанию: " + ", ".join(perms.perm_name(p) for p in sorted(removed)))
        await inter.response.send_message(
            embed=embeds.event_log("🛡️ Опасные права", "\n".join(lines)), ephemeral=True
        )

    @danger_group.sub_command(name="add", description="Добавить право в список опасных")
    @commands.has_permissions(manage_guild=True)
    async def danger_add(
        self,
        inter: Inter,
        perm: str = commands.Param(description="Право", autocomplete=_perm_all_autocomplete),
    ):
        # значение приходит текстом и может быть любым: проверяем по словарю прав
        if perm not in perms.PERM_NAMES:
            await inter.response.send_message(
                embed=embeds.error("Не нашёл такое право. Выбери его из подсказок."), ephemeral=True
            )
            return
        settings = self.bot.log_settings
        if perm in await settings.dangerous(inter.guild.id):
            text = f"«{perms.perm_name(perm)}» уже в списке опасных"
            await inter.response.send_message(embed=embeds.notice(text, "info"), ephemeral=True)
            return
        await settings.set_dangerous(inter.guild.id, perm, True)
        await inter.response.send_message(
            embed=embeds.notice(f"Опасное право: {perms.perm_name(perm)}"), ephemeral=True
        )

    @danger_group.sub_command(name="remove", description="Убрать право из списка опасных")
    @commands.has_permissions(manage_guild=True)
    async def danger_remove(
        self,
        inter: Inter,
        perm: str = commands.Param(description="Право", autocomplete=_perm_current_autocomplete),
    ):
        if perm not in perms.PERM_NAMES:
            await inter.response.send_message(
                embed=embeds.error("Не нашёл такое право. Выбери его из подсказок."), ephemeral=True
            )
            return
        settings = self.bot.log_settings
        if perm not in await settings.dangerous(inter.guild.id):
            text = f"«{perms.perm_name(perm)}» и так не в списке опасных"
            await inter.response.send_message(embed=embeds.notice(text, "info"), ephemeral=True)
            return
        await settings.set_dangerous(inter.guild.id, perm, False)
        await inter.response.send_message(
            embed=embeds.notice(f"Больше не опасное: {perms.perm_name(perm)}"), ephemeral=True
        )

    @danger_group.sub_command(name="reset", description="Вернуть список опасных прав по умолчанию")
    @commands.has_permissions(manage_guild=True)
    async def danger_reset(self, inter: Inter):
        await self.bot.log_settings.reset_dangerous(inter.guild.id)
        await inter.response.send_message(
            embed=embeds.notice("Список опасных прав сброшен к стандартному"), ephemeral=True
        )

    # ---------- акценты: отслеживаемые роли ----------

    @logs_group.sub_command_group(name="watch", description="Роли под наблюдением в логах")
    async def watch_group(self, inter: Inter):
        pass

    @watch_group.sub_command(name="add", description="Взять роль под наблюдение")
    @commands.has_permissions(manage_guild=True)
    async def watch_add(self, inter: Inter, role: disnake.Role = commands.Param(description="Роль")):
        if role.is_default():
            await inter.response.send_message(
                embed=embeds.error("Роль @everyone под наблюдение не берём."), ephemeral=True
            )
            return
        settings = self.bot.log_settings
        watched = await settings.watched(inter.guild.id)
        if role.id not in watched and len(watched) >= MAX_WATCHED_ROLES:
            await inter.response.send_message(
                embed=embeds.error(f"Под наблюдением уже {MAX_WATCHED_ROLES} ролей, это максимум."),
                ephemeral=True,
            )
            return
        if await settings.watch_role(inter.guild.id, role.id):
            embed = embeds.notice(f"Под наблюдением: {role.mention}")
        else:
            embed = embeds.notice(f"{role.mention} уже под наблюдением", "info")
        await inter.response.send_message(embed=embed, ephemeral=True)

    @watch_group.sub_command(name="remove", description="Снять роль с наблюдения")
    @commands.has_permissions(manage_guild=True)
    async def watch_remove(self, inter: Inter, role: disnake.Role = commands.Param(description="Роль")):
        if await self.bot.log_settings.unwatch_role(inter.guild.id, role.id):
            embed = embeds.notice(f"Снята с наблюдения: {role.mention}")
        else:
            embed = embeds.notice(f"{role.mention} и так не под наблюдением", "info")
        await inter.response.send_message(embed=embed, ephemeral=True)

    @watch_group.sub_command(name="list", description="Какие роли сейчас под наблюдением")
    @commands.has_permissions(manage_guild=True)
    async def watch_list(self, inter: Inter):
        watched = await self.bot.log_settings.watched(inter.guild.id)
        if not watched:
            text = "Пока ни одной роли. Добавить: `/logs watch add`"
        else:
            parts = []
            for rid in sorted(watched):
                role = inter.guild.get_role(rid)
                parts.append(role.mention if role else f"удалённая роль `{rid}`")
            text = f"**Роли** {embeds.ARROW} " + " ".join(parts)
        await inter.response.send_message(
            embed=embeds.event_log("🛡️ Роли под наблюдением", text), ephemeral=True
        )


def setup(bot: commands.InteractionBot):
    bot.add_cog(Logs(bot))