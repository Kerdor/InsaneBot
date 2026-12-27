"""Апелляции: «Оспорить» в ЛС о наказании → окошко → карточка в закрытый канал админов.

Решают только администраторы. Одна апелляция на кейс. Канал настраивается в
/settings → Модерация; пока он не выбран, кнопки в ЛС нет.
"""
import logging

import disnake
from disnake import ui
from disnake.ext import commands

from bot.ui import embeds
from bot.ui.settings import EXTRA_ROW, SELECT_ROW, HandlerButton, HandlerChannelSelect, Page

log = logging.getLogger("insanebot.appeals")

APPEALABLE = ("ban", "timeout", "warn")
CHANNEL_NAME = "⚖️・апелляции"
BOT_PERMS = ("view_channel", "send_messages", "embed_links", "read_message_history")


async def _say(inter, embed) -> None:
    if inter.response.is_done():
        await inter.followup.send(embed=embed, ephemeral=True)
    else:
        await inter.response.send_message(embed=embed, ephemeral=True)


async def _report(bot, where: str, error: Exception, inter) -> None:
    log.exception("Ошибка: %s", where, exc_info=error)
    bot.dispatch("system_error", where, error, inter)
    try:
        await _say(inter, embeds.error("Что-то пошло не так. Я уже записал ошибку в лог."))
    except disnake.HTTPException:
        pass


class TextModal(ui.Modal):
    """Окошко с одним полем; результат отдаётся в handler(inter, текст)."""

    def __init__(self, bot, handler, *, custom_id: str, title: str, label: str, required: bool):
        self.bot = bot
        self.handler = handler
        super().__init__(
            title=title,
            custom_id=custom_id,
            timeout=900,
            components=[
                ui.TextInput(
                    label=label,
                    custom_id="text",
                    style=disnake.TextInputStyle.paragraph,
                    required=required,
                    min_length=10 if required else None,
                    max_length=1000 if required else 400,
                )
            ],
        )

    async def callback(self, inter: disnake.ModalInteraction):
        await self.handler(inter, inter.text_values["text"].strip())

    async def on_error(self, error, inter):
        await _report(self.bot, "окошко апелляции", error, inter)


class AppealPage(Page):
    key = "appeals"
    category = "moderation"
    title = "Апелляции"
    icon = "⚖️"
    summary = "Закрытый канал, куда приходят апелляции"

    def __init__(self, cog: "Appeals"):
        self.cog = cog

    async def render(self, panel) -> list[str]:
        channel_id = await self.cog.bot.db.get_appeal_channel(panel.guild.id)
        lines = [
            "В ЛС о бане, тайм-ауте и предупреждении появляется кнопка «Оспорить». "
            "Апелляция приходит в этот канал, решают только администраторы.",
            f"**Канал** {embeds.ARROW} " + (f"<#{channel_id}>" if channel_id else "*выключены*"),
        ]
        if channel_id:
            lines += [f"⚠️ {text}" for text in self.cog.problems(panel.guild, channel_id)]
        return lines

    async def items(self, panel) -> list[ui.Item]:
        async def on_channel(inter, values):
            channel = panel.guild.get_channel(values[0].id) if values else None
            note = await self.cog.set_channel(panel.guild, channel, inter.author)
            await panel.go(inter, page=self, note=note)

        async def on_create(inter):
            note = await self.cog.create_channel(panel.guild, inter.author)
            await panel.go(inter, page=self, note=note)

        async def on_disable(inter):
            note = await self.cog.disable(panel.guild, inter.author)
            await panel.go(inter, page=self, note=note)

        return [
            HandlerChannelSelect(
                on_channel,
                placeholder="Канал апелляций",
                channel_types=[disnake.ChannelType.text],
                min_values=1,
                max_values=1,
                row=SELECT_ROW,
            ),
            HandlerButton(on_create, label="Создать канал", emoji="➕", style=disnake.ButtonStyle.success, row=EXTRA_ROW),
            HandlerButton(on_disable, label="Выключить", style=disnake.ButtonStyle.danger, row=EXTRA_ROW),
        ]


class Appeals(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        bot.settings.register(AppealPage(self))

    # ---------- настройка ----------

    def problems(self, guild, channel_id: int) -> list[str]:
        channel = guild.get_channel(channel_id)
        if channel is None:
            return ["Канал удалён, выбери другой."]
        found = []
        mine = channel.permissions_for(guild.me)
        if not all(getattr(mine, name) for name in BOT_PERMS):
            found.append("Мне не хватает прав в канале (видеть, писать, ссылки, история).")
        viewers = [
            role.mention
            for role in guild.roles
            if not role.managed
            and not role.permissions.administrator
            and channel.permissions_for(role).view_channel
        ]
        if viewers:
            found.append("Канал видят не только администраторы: " + ", ".join(viewers[:10]))
        return found

    async def set_channel(self, guild, channel, author) -> str:
        if not author.guild_permissions.administrator:
            return "Настраивать апелляции может только администратор."
        if not isinstance(channel, disnake.TextChannel):
            return "Нужен обычный текстовый канал."
        if channel.permissions_for(guild.default_role).view_channel:
            return "Этот канал видят все. Выбери закрытый."
        await self.bot.db.set_appeal_channel(guild.id, channel.id)
        return f"Апелляции будут приходить в {channel.mention}."

    async def create_channel(self, guild, author) -> str:
        if not author.guild_permissions.administrator:
            return "Настраивать апелляции может только администратор."
        overwrites = {
            guild.default_role: disnake.PermissionOverwrite(view_channel=False),
            guild.me: disnake.PermissionOverwrite(**{name: True for name in BOT_PERMS}),
        }
        try:
            channel = await guild.create_text_channel(
                CHANNEL_NAME, overwrites=overwrites, reason=f"Апелляции InsaneBot, создал {author.id}"
            )
        except disnake.HTTPException:
            return "Не получилось создать канал. Проверь права моей роли."
        return await self.set_channel(guild, channel, author)

    async def disable(self, guild, author) -> str:
        if not author.guild_permissions.administrator:
            return "Настраивать апелляции может только администратор."
        await self.bot.db.set_appeal_channel(guild.id, None)
        return "Апелляции выключены. Уже присланные можно разобрать."

    # ---------- кнопки ----------

    async def dm_components(self, guild_id: int, action: str, case_id: int | None):
        """Кнопка «Оспорить» для ЛС о наказании или None."""
        if action not in APPEALABLE or case_id is None:
            return None
        if not await self.bot.db.get_appeal_channel(guild_id):
            return None
        send = ui.Button(label="Оспорить", emoji="⚖️", custom_id=f"appeal:send:{guild_id}:{case_id}")
        if action != "ban":
            return [send]
        # без общего сервера кнопка работает, только если человек добавил бота себе
        send.label = "2. Оспорить"
        url = (
            "https://discord.com/oauth2/authorize"
            f"?client_id={self.bot.application_id}&integration_type=1&scope=applications.commands"
        )
        return [ui.Button(label="1. Добавить бота себе", url=url), send]

    @commands.Cog.listener("on_button_click")
    async def on_appeal_button(self, inter: disnake.MessageInteraction):
        # custom_id хранит номер кейса, поэтому кнопки живут после перезапуска
        parts = inter.component.custom_id.split(":")
        if parts[0] != "appeal":
            return
        try:
            if parts[1] == "send":
                await self.on_send(inter, int(parts[2]), int(parts[3]))
            else:
                await self.on_decide(inter, int(parts[2]), parts[1] == "accept")
        except Exception as error:
            await _report(self.bot, "кнопка апелляции", error, inter)

    # ---------- подача ----------

    async def _can_send(self, guild_id: int, case_id: int, user_id: int):
        """(гильдия, кейс, канал, None) или (None, None, None, причина отказа)."""
        guild = self.bot.get_guild(guild_id)
        case = await self.bot.db.get_case(guild_id, case_id) if guild else None
        if case is None or case["user_id"] != user_id or case["action"] not in APPEALABLE:
            return None, None, None, "Это наказание не найдено."
        if await self.bot.db.get_appeal(guild_id, case_id):
            return None, None, None, "Апелляция по этому кейсу уже подана."
        channel_id = await self.bot.db.get_appeal_channel(guild_id)
        channel = guild.get_channel(channel_id) if channel_id else None
        if channel is None:
            return None, None, None, "Сейчас апелляции не принимаются."
        return guild, case, channel, None

    async def on_send(self, inter, guild_id: int, case_id: int):
        *_, refusal = await self._can_send(guild_id, case_id, inter.author.id)
        if refusal:
            return await _say(inter, embeds.error(refusal))

        async def submit(modal_inter, text):
            await self.submit(modal_inter, guild_id, case_id, text)

        await inter.response.send_modal(
            TextModal(
                self.bot, submit, custom_id=f"appeal-form:{inter.id}",
                title="Апелляция", label="Почему наказание несправедливо?", required=True,
            )
        )

    async def submit(self, inter, guild_id: int, case_id: int, text: str):
        await inter.response.defer(ephemeral=True)
        guild, case, channel, refusal = await self._can_send(guild_id, case_id, inter.author.id)
        if refusal:
            return await _say(inter, embeds.error(refusal))
        dm_message_id = inter.message.id if inter.message else None
        if not await self.bot.db.add_appeal(guild_id, case_id, inter.author.id, text, dm_message_id):
            return await _say(inter, embeds.error("Апелляция по этому кейсу уже подана."))
        try:
            await channel.send(
                embed=embeds.appeal_card(case, text),
                components=[
                    ui.Button(label="Снять наказание", style=disnake.ButtonStyle.success,
                              custom_id=f"appeal:accept:{case_id}"),
                    ui.Button(label="Отклонить", style=disnake.ButtonStyle.danger,
                              custom_id=f"appeal:reject:{case_id}"),
                ],
            )
        except disnake.HTTPException:
            log.exception("Не удалось отправить апелляцию")
            await self.bot.db.delete_appeal(guild_id, case_id)
            return await _say(inter, embeds.error("Не получилось отправить, попробуй позже."))
        if inter.message:
            try:
                await inter.message.edit(components=[])
            except disnake.HTTPException:
                pass
        await _say(inter, embeds.notice("Апелляция отправлена. Ответ придёт сюда."))

    # ---------- решение ----------

    async def _can_decide(self, inter, case_id: int, accept: bool):
        """(апелляция, кейс, None) или (None, None, причина отказа)."""
        guild, admin = inter.guild, inter.author
        if guild is None or not admin.guild_permissions.administrator:
            return None, None, "Апелляции разбирают только администраторы."
        appeal = await self.bot.db.get_appeal(guild.id, case_id)
        case = await self.bot.db.get_case(guild.id, case_id)
        if appeal is None or case is None:
            return None, None, "Апелляция не найдена."
        if appeal["status"] != "pending":
            return None, None, "Эта апелляция уже разобрана."
        if accept and case["action"] != "warn":
            # иначе старая апелляция сняла бы новое наказание
            if await self.bot.db.has_newer_case(guild.id, case["user_id"], case["action"], case_id):
                return None, None, "У человека есть более новое такое же наказание. Разбери вручную."
            member = guild.get_member(case["user_id"])
            if (case["action"] == "timeout" and member and admin.id != guild.owner_id
                    and member.top_role >= admin.top_role):
                return None, None, "Высшая роль этого участника не ниже твоей."
        return appeal, case, None

    async def on_decide(self, inter, case_id: int, accept: bool):
        appeal, _, refusal = await self._can_decide(inter, case_id, accept)
        if appeal is None:
            return await _say(inter, embeds.error(refusal))

        async def decide(modal_inter, comment):
            await self.decide(modal_inter, case_id, accept, comment)

        await inter.response.send_modal(
            TextModal(
                self.bot, decide, custom_id=f"appeal-answer:{inter.id}",
                title="Снять наказание" if accept else "Отклонить апелляцию",
                label="Комментарий для человека", required=False,
            )
        )

    async def _lift(self, guild, case, admin) -> str:
        """Снимает наказание. Возвращает, что получилось. Ошибки Discord летят наружу."""
        uid, reason = case["user_id"], f"{admin.id}: апелляция по кейсу #{case['id']}"
        if case["action"] == "warn":
            removed = await self.bot.db.deactivate_warn(guild.id, case["id"])
            return "предупреждение снято" if removed else "предупреждение уже было снято"
        if case["action"] == "ban":
            try:
                await guild.unban(disnake.Object(id=uid), reason=reason)
            except disnake.NotFound:
                return "бана уже нет"
            moderation = self.bot.get_cog("Moderation")
            if moderation:
                await moderation._record_raw(
                    guild, "unban", uid, admin.id, f"Апелляция по кейсу #{case['id']}"
                )
            return "разбанен"
        member = guild.get_member(uid)
        if member is None or member.current_timeout is None:
            return "тайм-аут снимать не с кого или он уже истёк"
        await member.timeout(duration=None, reason=reason)
        return "тайм-аут снят"

    async def decide(self, inter, case_id: int, accept: bool, comment: str):
        await inter.response.defer(ephemeral=True)
        appeal, case, refusal = await self._can_decide(inter, case_id, accept)  # перепроверка
        if appeal is None:
            return await _say(inter, embeds.error(refusal))
        guild, admin = inter.guild, inter.author
        status = "accepted" if accept else "rejected"
        # один запрос: два админа не решат одну апелляцию дважды
        if not await self.bot.db.decide_appeal(guild.id, case_id, status, admin.id, comment or None):
            return await _say(inter, embeds.error("Эта апелляция уже разобрана."))
        outcome = "отклонена"
        if accept:
            try:
                outcome = await self._lift(guild, case, admin)
            except disnake.HTTPException:
                log.exception("Не удалось снять наказание")
                await self.bot.db.reopen_appeal(guild.id, case_id)
                return await _say(inter, embeds.error("Не получилось снять наказание. Проверь мои права."))

        delivered = await self._notify(guild, appeal, accept, comment)
        if inter.message:
            try:
                await inter.message.edit(
                    embed=embeds.appeal_card(case, appeal["text"], decision=(admin.id, outcome, comment)),
                    components=[],
                )
            except disnake.HTTPException:
                pass
        # в лог модерации только факт: текст апелляции модераторам не показываем
        self.bot.logs.send(guild, "moderation", embeds.appeal_log(case_id, case["user_id"], admin.id, accept))
        tail = {
            "sent": "Человек получил ответ в ЛС.",
            "edited": "Новое ЛС не дошло, ответ дописан в старое сообщение.",
            "failed": "Ответ доставить не удалось.",
        }[delivered]
        await _say(inter, embeds.notice(f"Готово: {outcome}. {tail}"))

    async def _notify(self, guild, appeal, accept: bool, comment: str) -> str:
        embed = embeds.appeal_answer(guild.name, appeal["case_id"], accept, comment)
        try:
            user = await self.bot.get_or_fetch_user(appeal["user_id"])
            await user.send(embed=embed)
            return "sent"
        except (disnake.HTTPException, AttributeError):
            pass
        # забаненному новое ЛС может не уйти, тогда дописываем ответ в старое
        try:
            dm = await user.create_dm()
            message = await dm.fetch_message(appeal["dm_message_id"])
            await message.edit(embeds=[*message.embeds, embed])
            return "edited"
        except (disnake.HTTPException, AttributeError, UnboundLocalError, TypeError):
            return "failed"


def setup(bot: commands.InteractionBot):
    bot.add_cog(Appeals(bot))