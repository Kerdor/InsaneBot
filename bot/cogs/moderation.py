import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone

import disnake
from disnake.ext import commands

from bot import embeds

log = logging.getLogger("insanebot.moderation")

Inter = disnake.ApplicationCommandInteraction

LABELS = {
    "warn": "Предупреждение",
    "timeout": "Мут",
    "kick": "Кик",
    "ban": "Бан",
    "unban": "Разбан",
}
COLORS = {
    "warn": disnake.Color.gold(),
    "timeout": disnake.Color.orange(),
    "kick": disnake.Color.red(),
    "ban": disnake.Color.dark_red(),
    "unban": disnake.Color.green(),
}

EXTERNAL_REASON = "Не указана (действие через Discord)"

DURATION_RE = re.compile(r"^(\d+)\s*([smhd])$", re.IGNORECASE)
UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
MAX_TIMEOUT = 28 * 86400  # лимит Discord


def parse_duration(text: str) -> timedelta | None:
    match = DURATION_RE.match(text.strip())
    if not match:
        return None
    seconds = int(match.group(1)) * UNITS[match.group(2).lower()]
    if not 0 < seconds <= MAX_TIMEOUT:
        return None
    return timedelta(seconds=seconds)


def reason_param():
    return commands.Param(None, description="Причина (необязательно)", max_length=400)


PER_PAGE = 8


class HistoryView(disnake.ui.View):
    """Кнопки листания для /history."""

    def __init__(self, cog, guild_id: int, uid: int, page: int, pages: int):
        super().__init__(timeout=120)
        self.cog = cog
        self.guild_id = guild_id
        self.uid = uid
        self.page = page
        self.pages = pages
        self.inter = None  # проставляется после отправки сообщения
        self._update_buttons()

    def _update_buttons(self) -> None:
        self.prev_button.disabled = self.page <= 1
        self.next_button.disabled = self.page >= self.pages

    async def _show(self, inter: disnake.MessageInteraction, page: int) -> None:
        embed, self.page, self.pages = await self.cog._history_embed(
            self.guild_id, self.uid, page
        )
        self._update_buttons()
        await inter.response.edit_message(embed=embed, view=self)

    @disnake.ui.button(label="◀", style=disnake.ButtonStyle.secondary)
    async def prev_button(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
        await self._show(inter, self.page - 1)

    @disnake.ui.button(label="▶", style=disnake.ButtonStyle.secondary)
    async def next_button(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
        await self._show(inter, self.page + 1)

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True
        if self.inter is not None:
            try:
                await self.inter.edit_original_response(view=self)
            except disnake.HTTPException:
                pass


class Moderation(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot

    # ---------- вспомогательное ----------

    def _check_hierarchy(self, inter: Inter, member: disnake.Member) -> str | None:
        guild = inter.guild
        if member.id == inter.author.id:
            return "Нельзя применить это к себе."
        if member.id == self.bot.user.id:
            return "Нельзя применить это ко мне."
        if member.id == guild.owner_id:
            return "Нельзя наказать владельца сервера."
        if inter.author.id != guild.owner_id and member.top_role >= inter.author.top_role:
            return "Высшая роль этого участника не ниже твоей."
        if member.top_role >= guild.me.top_role:
            return "Высшая роль этого участника не ниже моей. Подними мою роль выше."
        return None

    @staticmethod
    def _audit_reason(inter: Inter, reason: str | None) -> str:
        return f"{inter.author} ({inter.author.id}): {reason or 'без причины'}"

    async def _dm(
        self, user, guild, action: str, reason: str | None, duration=None, until=None
    ) -> bool:
        embed = embeds.dm_notice(
            action, guild.name, reason, duration=duration, until=until
        )
        try:
            await user.send(embed=embed)
            return True
        except disnake.HTTPException:
            return False

    async def _log(self, guild: disnake.Guild, embed: disnake.Embed) -> None:
        channel_id = await self.bot.db.get_log_channel(guild.id)
        if not channel_id:
            return
        channel = guild.get_channel(channel_id)
        if channel is None:
            return
        try:
            await channel.send(embed=embed)
        except disnake.HTTPException:
            log.warning("Не удалось отправить лог в канал %s", channel_id)

    async def _record_raw(
        self,
        guild: disnake.Guild,
        action: str,
        user_id: int,
        moderator_id: int,
        reason: str | None,
        extra: str | None = None,
        duration: timedelta | None = None,
        until=None,
        external: bool = False,
    ) -> int:
        case_id = await self.bot.db.add_case(
            guild.id, user_id, moderator_id, action, reason, extra
        )
        active_warns = None
        if action == "warn":
            active_warns = len(await self.bot.db.get_active_warns(guild.id, user_id))
        embed = embeds.case_log(
            action,
            case_id,
            user_id,
            moderator_id,
            reason,
            duration=duration,
            until=until,
            active_warns=active_warns,
            external=external,
        )
        await self._log(guild, embed)
        return case_id

    async def _record(
        self,
        inter: Inter,
        action: str,
        user_id: int,
        reason: str | None,
        extra: str | None = None,
        duration: timedelta | None = None,
        until=None,
    ) -> int:
        return await self._record_raw(
            inter.guild,
            action,
            user_id,
            inter.author.id,
            reason,
            extra,
            duration=duration,
            until=until,
        )

    async def _find_audit_entry(
        self, guild: disnake.Guild, action: disnake.AuditLogAction, target_id: int, check=None
    ):
        """Свежая запись журнала аудита про этого участника (не старше 15 секунд)."""
        await asyncio.sleep(1.5)  # запись в журнале появляется с небольшой задержкой
        try:
            async for entry in guild.audit_logs(limit=10, action=action):
                age = (disnake.utils.utcnow() - entry.created_at).total_seconds()
                if age > 15:
                    break
                if entry.target is None or entry.target.id != target_id:
                    continue
                if check is not None and not check(entry):
                    continue
                return entry
        except disnake.Forbidden:
            log.warning("Нет права View Audit Log, ручные наказания не записываются")
        except disnake.HTTPException:
            log.exception("Не удалось прочитать журнал аудита")
        return None

    def _is_external(self, entry) -> bool:
        """Действие сделал не наш бот (иначе кейс уже записан командой)."""
        return entry is not None and entry.user is not None and entry.user.id != self.bot.user.id

    @staticmethod
    def _case_line(row) -> str:
        ts = int(
            datetime.fromisoformat(row["created_at"])
            .replace(tzinfo=timezone.utc)
            .timestamp()
        )
        label = LABELS.get(row["action"], row["action"])
        if row["extra"]:
            label += f" ({row['extra']})"
        line = (
            f"`#{row['id']}` {label} · "
            f"<t:{ts}:d> · {row['reason']} (<@{row['moderator_id']}>)"
        )
        if row["action"] == "warn" and not row["active"]:
            line += " · *снято*"
        return line

    # ---------- команды ----------

    @commands.slash_command(description="Забанить пользователя")
    @commands.default_member_permissions(ban_members=True)
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def ban(
        self,
        inter: Inter,
        user: disnake.User = commands.Param(description="Кого забанить"),
        reason: str = reason_param(),
    ):
        member = inter.guild.get_member(user.id)
        if member:
            problem = self._check_hierarchy(inter, member)
            if problem:
                await inter.response.send_message(embed=embeds.error(problem), ephemeral=True)
                return
        elif user.id == inter.author.id:
            await inter.response.send_message(
                embed=embeds.error("Нельзя применить это к себе."), ephemeral=True
            )
            return

        await inter.response.defer(ephemeral=True)
        dm_ok = await self._dm(user, inter.guild, "ban", reason)
        try:
            await inter.guild.ban(user, reason=self._audit_reason(inter, reason))
        except disnake.Forbidden:
            await inter.edit_original_response(
                embed=embeds.error("Не хватает прав, чтобы забанить этого пользователя.")
            )
            return
        case_id = await self._record(inter, "ban", user.id, reason)
        await inter.edit_original_response(
            embed=embeds.mod_reply("ban", user.id, case_id, dm_ok=dm_ok)
        )

    @commands.slash_command(description="Разбанить пользователя по ID")
    @commands.default_member_permissions(ban_members=True)
    @commands.has_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def unban(
        self,
        inter: Inter,
        user_id: str = commands.Param(description="ID пользователя"),
        reason: str = reason_param(),
    ):
        if not (user_id.isascii() and user_id.isdigit()):
            await inter.response.send_message(
                embed=embeds.error("ID должен состоять только из цифр."), ephemeral=True
            )
            return
        uid = int(user_id)
        await inter.response.defer(ephemeral=True)
        try:
            await inter.guild.unban(disnake.Object(id=uid), reason=self._audit_reason(inter, reason))
        except disnake.NotFound:
            await inter.edit_original_response(
                embed=embeds.error("Этот пользователь не в бане.")
            )
            return
        case_id = await self._record(inter, "unban", uid, reason)
        await inter.edit_original_response(
            embed=embeds.mod_reply("unban", uid, case_id)
        )

    @commands.slash_command(description="Выгнать участника с сервера")
    @commands.default_member_permissions(kick_members=True)
    @commands.has_permissions(kick_members=True)
    @commands.bot_has_permissions(kick_members=True)
    async def kick(
        self,
        inter: Inter,
        member: disnake.Member = commands.Param(description="Кого выгнать"),
        reason: str = reason_param(),
    ):
        problem = self._check_hierarchy(inter, member)
        if problem:
            await inter.response.send_message(embed=embeds.error(problem), ephemeral=True)
            return

        await inter.response.defer(ephemeral=True)
        dm_ok = await self._dm(member, inter.guild, "kick", reason)
        try:
            await member.kick(reason=self._audit_reason(inter, reason))
        except disnake.Forbidden:
            await inter.edit_original_response(
                embed=embeds.error("Не хватает прав, чтобы выгнать этого участника.")
            )
            return
        case_id = await self._record(inter, "kick", member.id, reason)
        await inter.edit_original_response(
            embed=embeds.mod_reply("kick", member.id, case_id, dm_ok=dm_ok)
        )

    @commands.slash_command(description="Выдать мут (тайм-аут)")
    @commands.default_member_permissions(moderate_members=True)
    @commands.has_permissions(moderate_members=True)
    @commands.bot_has_permissions(moderate_members=True)
    async def timeout(
        self,
        inter: Inter,
        member: disnake.Member = commands.Param(description="Кого замутить"),
        duration: str = commands.Param(description="Срок: 30m, 2h, 7d (максимум 28d)"),
        reason: str = reason_param(),
    ):
        delta = parse_duration(duration)
        if delta is None:
            await inter.response.send_message(
                embed=embeds.error(
                    "Неверный срок. Формат: `30m`, `2h`, `7d` (s, m, h, d), максимум 28d."
                ),
                ephemeral=True,
            )
            return
        problem = self._check_hierarchy(inter, member)
        if problem:
            await inter.response.send_message(embed=embeds.error(problem), ephemeral=True)
            return

        await inter.response.defer(ephemeral=True)
        until = disnake.utils.utcnow() + delta
        dm_ok = await self._dm(
            member, inter.guild, "timeout", reason, duration=delta, until=until
        )
        try:
            await member.timeout(duration=delta, reason=self._audit_reason(inter, reason))
        except disnake.Forbidden:
            await inter.edit_original_response(
                embed=embeds.error("Не хватает прав. Администраторам мут выдать нельзя.")
            )
            return
        case_id = await self._record(
            inter, "timeout", member.id, reason,
            extra=duration, duration=delta, until=until,
        )
        await inter.edit_original_response(
            embed=embeds.mod_reply(
                "timeout", member.id, case_id,
                detail=embeds.fmt_duration(int(delta.total_seconds())), dm_ok=dm_ok,
            )
        )

    @commands.slash_command(description="Выдать предупреждение")
    @commands.default_member_permissions(moderate_members=True)
    @commands.has_permissions(moderate_members=True)
    async def warn(
        self,
        inter: Inter,
        member: disnake.Member = commands.Param(description="Кому выдать предупреждение"),
        reason: str = reason_param(),
    ):
        problem = self._check_hierarchy(inter, member)
        if problem:
            await inter.response.send_message(embed=embeds.error(problem), ephemeral=True)
            return

        await inter.response.defer(ephemeral=True)
        case_id = await self._record(inter, "warn", member.id, reason)
        dm_ok = await self._dm(member, inter.guild, "warn", reason)
        count = len(await self.bot.db.get_active_warns(inter.guild.id, member.id))
        await inter.edit_original_response(
            embed=embeds.mod_reply(
                "warn", member.id, case_id, detail=f"активных: {count}", dm_ok=dm_ok
            )
        )

    @commands.slash_command(description="Снять предупреждение по номеру кейса")
    @commands.default_member_permissions(moderate_members=True)
    @commands.has_permissions(moderate_members=True)
    async def unwarn(
        self,
        inter: Inter,
        case_id: int = commands.Param(ge=1, description="Номер кейса предупреждения"),
    ):
        ok = await self.bot.db.deactivate_warn(inter.guild.id, case_id)
        text = (
            f"Предупреждение #{case_id} снято."
            if ok
            else "Активное предупреждение с таким номером не найдено."
        )
        await inter.response.send_message(text, ephemeral=True)

    @commands.slash_command(description="Активные предупреждения пользователя")
    @commands.default_member_permissions(moderate_members=True)
    @commands.has_permissions(moderate_members=True)
    async def warnings(
        self,
        inter: Inter,
        user: disnake.User = commands.Param(description="Чьи предупреждения показать"),
    ):
        rows = await self.bot.db.get_active_warns(inter.guild.id, user.id)
        if not rows:
            await inter.response.send_message(
                f"У {user.mention} нет активных предупреждений.", ephemeral=True
            )
            return
        embed = disnake.Embed(
            title=f"Активные предупреждения: {user}",
            description="\n".join(self._case_line(r) for r in rows)[:4000],
            color=COLORS["warn"],
        )
        await inter.response.send_message(embed=embed, ephemeral=True)

    async def _history_embed(self, guild_id: int, uid: int, page: int):
        total = await self.bot.db.count_cases(guild_id, uid)
        pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
        page = min(max(page, 1), pages)
        rows = await self.bot.db.get_cases(
            guild_id, uid, limit=PER_PAGE, offset=(page - 1) * PER_PAGE
        )
        embed = disnake.Embed(
            title=f"История · ID {uid}",
            description="\n".join(self._case_line(r) for r in rows)[:4000],
            color=disnake.Color.blurple(),
        )
        embed.set_footer(text=f"Страница {page}/{pages} · всего записей: {total}")
        return embed, page, pages

    @commands.slash_command(description="История наказаний пользователя за всё время")
    @commands.default_member_permissions(moderate_members=True)
    @commands.has_permissions(moderate_members=True)
    async def history(
        self,
        inter: Inter,
        user: disnake.User = commands.Param(None, description="Участник"),
        user_id: str = commands.Param(None, description="ID, если человека нет на сервере"),
        page: int = commands.Param(1, ge=1, description="С какой страницы начать"),
    ):
        if user is not None:
            uid = user.id
        elif user_id and user_id.isascii() and user_id.isdigit():
            uid = int(user_id)
        else:
            await inter.response.send_message(
                "Укажи участника или его ID (только цифры).", ephemeral=True
            )
            return

        if await self.bot.db.count_cases(inter.guild.id, uid) == 0:
            await inter.response.send_message(
                f"У <@{uid}> нет записей в истории.", ephemeral=True
            )
            return

        embed, page, pages = await self._history_embed(inter.guild.id, uid, page)
        if pages == 1:
            await inter.response.send_message(embed=embed, ephemeral=True)
            return

        view = HistoryView(self, inter.guild.id, uid, page, pages)
        await inter.response.send_message(embed=embed, view=view, ephemeral=True)
        view.inter = inter

    @commands.slash_command(description="Удалить последние сообщения в этом канале")
    @commands.default_member_permissions(manage_messages=True)
    @commands.has_permissions(manage_messages=True)
    @commands.bot_has_permissions(manage_messages=True, read_message_history=True)
    async def clear(
        self,
        inter: Inter,
        amount: int = commands.Param(ge=1, le=100, description="Сколько сообщений удалить"),
    ):
        await inter.response.defer(ephemeral=True)
        deleted = await inter.channel.purge(limit=amount)
        await inter.edit_original_response(content=f"Удалено сообщений: {len(deleted)}.")

        embed = disnake.Embed(
            title="Очистка сообщений",
            description=f"{inter.author.mention} удалил(а) {len(deleted)} сообщ. в {inter.channel.mention}",
            color=disnake.Color.light_grey(),
            timestamp=disnake.utils.utcnow(),
        )
        await self._log(inter.guild, embed)

    @commands.slash_command(description="Задать канал логов модерации")
    @commands.default_member_permissions(manage_guild=True)
    @commands.has_permissions(manage_guild=True)
    async def setlogchannel(
        self,
        inter: Inter,
        channel: disnake.TextChannel = commands.Param(description="Канал для логов"),
    ):
        perms = channel.permissions_for(inter.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            await inter.response.send_message(
                "У бота нет прав в этом канале. Нужны: просмотр, отправка сообщений, встраивание ссылок.",
                ephemeral=True,
            )
            return
        await self.bot.db.set_log_channel(inter.guild.id, channel.id)
        await inter.response.send_message(f"Канал логов: {channel.mention}", ephemeral=True)

    # ---------- ручные наказания (через интерфейс Discord и других ботов) ----------

    @commands.Cog.listener()
    async def on_member_ban(self, guild: disnake.Guild, user: disnake.User):
        entry = await self._find_audit_entry(guild, disnake.AuditLogAction.ban, user.id)
        if self._is_external(entry):
            await self._record_raw(
                guild, "ban", user.id, entry.user.id, entry.reason or EXTERNAL_REASON
            )

    @commands.Cog.listener()
    async def on_member_unban(self, guild: disnake.Guild, user: disnake.User):
        entry = await self._find_audit_entry(guild, disnake.AuditLogAction.unban, user.id)
        if self._is_external(entry):
            await self._record_raw(
                guild, "unban", user.id, entry.user.id, entry.reason or EXTERNAL_REASON
            )

    @commands.Cog.listener()
    async def on_member_remove(self, member: disnake.Member):
        # событие приходит и при обычном выходе; кик определяем по журналу аудита
        entry = await self._find_audit_entry(
            member.guild, disnake.AuditLogAction.kick, member.id
        )
        if self._is_external(entry):
            await self._record_raw(
                member.guild, "kick", member.id, entry.user.id, entry.reason or EXTERNAL_REASON
            )

    @commands.Cog.listener()
    async def on_member_update(self, before: disnake.Member, after: disnake.Member):
        until = after.current_timeout
        if until is None or before.current_timeout == until:
            return
        entry = await self._find_audit_entry(
            after.guild,
            disnake.AuditLogAction.member_update,
            after.id,
            check=lambda e: getattr(e.after, "timeout", None) is not None,
        )
        if self._is_external(entry):
            await self._record_raw(
                after.guild,
                "timeout",
                after.id,
                entry.user.id,
                entry.reason or EXTERNAL_REASON,
                extra=f"до <t:{int(until.timestamp())}:f>",
            )


def setup(bot: commands.InteractionBot):
    bot.add_cog(Moderation(bot))