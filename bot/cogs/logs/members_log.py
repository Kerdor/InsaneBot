import logging
from datetime import timedelta

import disnake
from disnake.ext import commands

from bot.ui import embeds
from bot.utils import perms
from bot.utils.audit import find_audit_entry

log = logging.getLogger("insanebot.members_log")

NEW_ACCOUNT_DAYS = 7  # аккаунт моложе этого считается новым


class MembersLog(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot

    def _send(self, guild: disnake.Guild, embed: disnake.Embed, event: str | None = None) -> None:
        logs = getattr(self.bot, "logs", None)
        if logs is None:
            log.warning("Модуль логов не загружен, запись пропущена")
            return
        logs.send(guild, "members", embed, event=event)

    def _executor_id(self, entry) -> int | None:
        return entry.user.id if entry is not None and entry.user is not None else None

    # ---------- вход и выход ----------

    @commands.Cog.listener()
    async def on_member_join(self, member: disnake.Member):
        age = disnake.utils.utcnow() - member.created_at
        self._send(
            member.guild,
            embeds.member_join(
                member,
                new_account=age < timedelta(days=NEW_ACCOUNT_DAYS),
                member_count=member.guild.member_count,
            ),
        )

    @commands.Cog.listener()
    async def on_member_remove(self, member: disnake.Member):
        # выход, кик и бан приходят одним событием; тип определяем по аудиту
        entry = await find_audit_entry(
            member.guild,
            (disnake.AuditLogAction.kick, disnake.AuditLogAction.ban),
            member.id,
        )
        action = None
        if entry is not None:
            action = "kick" if entry.action == disnake.AuditLogAction.kick else "ban"
        role_ids = [r.id for r in reversed(member.roles) if not r.is_default()]
        self._send(
            member.guild,
            embeds.member_leave(
                member,
                role_ids=role_ids,
                joined_at=member.joined_at,
                action=action,
                moderator_id=self._executor_id(entry),
            ),
        )

    # ---------- ник и роли ----------

    @commands.Cog.listener()
    async def on_member_update(self, before: disnake.Member, after: disnake.Member):
        if before.nick != after.nick:
            await self._nick_changed(before, after)
        if before.roles != after.roles:
            await self._roles_changed(before, after)

    async def _nick_changed(self, before: disnake.Member, after: disnake.Member) -> None:
        entry = await find_audit_entry(
            after.guild,
            disnake.AuditLogAction.member_update,
            after.id,
            check=lambda e: hasattr(e.after, "nick"),
        )
        executor = self._executor_id(entry)
        if executor == self.bot.user.id:
            return
        # «Кем» показываем, только если ник менял не сам человек
        moderator_id = executor if executor != after.id else None
        self._send(
            after.guild,
            embeds.member_nick(after, before.nick, after.nick, moderator_id=moderator_id),
            event="members.profile",
        )

    async def _roles_changed(self, before: disnake.Member, after: disnake.Member) -> None:
        before_ids = {r.id for r in before.roles}
        after_ids = {r.id for r in after.roles}
        added = after_ids - before_ids
        removed = before_ids - after_ids
        if not added and not removed:
            return
        changed = added | removed

        def check(e) -> bool:
            got = {r.id for r in getattr(e.after, "roles", [])}
            got |= {r.id for r in getattr(e.before, "roles", [])}
            return bool(changed & got)

        entry = await find_audit_entry(
            after.guild, disnake.AuditLogAction.member_role_update, after.id, check=check
        )
        executor = self._executor_id(entry)
        if executor == self.bot.user.id:
            return

        def by_position(ids):
            def pos(rid):
                role = after.guild.get_role(rid)
                return role.position if role else -1
            return sorted(ids, key=pos, reverse=True)

        # роли под наблюдением и роли с опасными правами помечаем и красим эмбед
        settings = getattr(self.bot, "log_settings", None)
        watched = await settings.watched(after.guild.id) if settings else frozenset()
        dangerous = await settings.dangerous(after.guild.id) if settings else perms.DEFAULT_DANGEROUS
        flagged = set()
        for rid in changed:
            role = after.guild.get_role(rid)
            if rid in watched or (
                role is not None and any(p in dangerous for p in perms.granted(role.permissions))
            ):
                flagged.add(rid)

        self._send(
            after.guild,
            embeds.member_roles(
                after,
                by_position(added),
                by_position(removed),
                moderator_id=executor,
                flagged_ids=flagged,
            ),
        )

    # ---------- имя и аватар ----------

    @commands.Cog.listener()
    async def on_user_update(self, before: disnake.User, after: disnake.User):
        name = (before.name, after.name) if before.name != after.name else None
        old_display = getattr(before, "global_name", None)
        new_display = getattr(after, "global_name", None)
        display = (old_display, new_display) if old_display != new_display else None
        avatar_changed = before.avatar != after.avatar
        if not (name or display or avatar_changed):
            return
        old_avatar = before.display_avatar.url if avatar_changed else None
        for guild in self.bot.guilds:
            if guild.get_member(after.id) is None:
                continue
            self._send(
                guild,
                embeds.user_profile(
                    after,
                    name=name,
                    display_name=display,
                    avatar_changed=avatar_changed,
                    old_avatar_url=old_avatar,
                ),
                event="members.profile",
            )


def setup(bot: commands.InteractionBot):
    bot.add_cog(MembersLog(bot))