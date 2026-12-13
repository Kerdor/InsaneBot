import logging

import disnake
from disnake.ext import commands

from bot.ui import embeds

log = logging.getLogger("insanebot.names")

Inter = disnake.ApplicationCommandInteraction

LIST_LIMIT = 10  # сколько последних значений каждого типа показывать


class Names(commands.Cog):
    """История ников и имён: бот записывает каждую смену, /names её показывает."""

    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot

    # ---------- запись ----------

    async def _note(self, guild_id: int, user_id: int, kind: str, value: str | None) -> None:
        """Записать значение, если оно отличается от последнего известного."""
        last = await self.bot.db.get_last_name(guild_id, user_id, kind)
        if last is None or last["value"] != value:
            await self.bot.db.add_name(guild_id, user_id, kind, value)

    async def _change(
        self, guild_id: int, user_id: int, kind: str, old: str | None, new: str | None
    ) -> None:
        last = await self.bot.db.get_last_name(guild_id, user_id, kind)
        if last is not None and last["value"] == new:
            return  # дубль события
        if last is None:
            # первая замеченная смена: сохраняем и прежнее значение, у него даты нет
            await self.bot.db.add_name(guild_id, user_id, kind, old, seed=True)
        await self.bot.db.add_name(guild_id, user_id, kind, new)

    @commands.Cog.listener()
    async def on_member_join(self, member: disnake.Member):
        await self._note(member.guild.id, member.id, "username", member.name)
        await self._note(
            member.guild.id, member.id, "display", getattr(member, "global_name", None)
        )

    @commands.Cog.listener()
    async def on_member_update(self, before: disnake.Member, after: disnake.Member):
        if before.nick != after.nick:
            await self._change(after.guild.id, after.id, "nick", before.nick, after.nick)

    @commands.Cog.listener()
    async def on_user_update(self, before: disnake.User, after: disnake.User):
        changes = []
        if before.name != after.name:
            changes.append(("username", before.name, after.name))
        old_display = getattr(before, "global_name", None)
        new_display = getattr(after, "global_name", None)
        if old_display != new_display:
            changes.append(("display", old_display, new_display))
        if not changes:
            return
        for guild in self.bot.guilds:
            if guild.get_member(after.id) is None:
                continue
            for kind, old, new in changes:
                await self._change(guild.id, after.id, kind, old, new)

    # ---------- команда ----------

    @commands.slash_command(description="Прежние ники и имена пользователя")
    @commands.default_member_permissions(moderate_members=True)
    @commands.has_permissions(moderate_members=True)
    async def names(
        self,
        inter: Inter,
        user: disnake.User = commands.Param(None, description="Участник"),
        user_id: str = commands.Param(
            None, description="ID, если человека нет на сервере", max_length=20
        ),
    ):
        if user is not None:
            uid = user.id
        elif user_id and user_id.isascii() and user_id.isdigit():
            uid = int(user_id)
            user = self.bot.get_user(uid)  # только из кеша, для аватара
        else:
            await inter.response.send_message(
                embed=embeds.error("Укажи участника или его ID (только цифры)."),
                ephemeral=True,
            )
            return

        groups = {}
        for kind in ("nick", "display", "username"):
            groups[kind] = await self.bot.db.get_names(
                inter.guild.id, uid, kind, LIST_LIMIT
            )
        if not any(groups.values()):
            await inter.response.send_message(
                embed=embeds.notice(
                    f"Записей об именах <@{uid}> нет. История ведётся с запуска бота.", "info"
                ),
                ephemeral=True,
            )
            return
        await inter.response.send_message(
            embed=embeds.names_history(user, uid, groups), ephemeral=True
        )


def setup(bot: commands.InteractionBot):
    bot.add_cog(Names(bot))