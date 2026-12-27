"""Тикеты: кнопка в канале → окошко с вопросом → приватная ветка для автора и поддержки.

Переписка при закрытии уходит .txt в ветку логов «Тикеты», сама ветка блокируется
и архивируется (не удаляется). Кнопки живут после перезапуска (persistent view).
Настраивается в /settings → Тикеты.
"""
import asyncio
import io
import logging
import time
from collections import defaultdict

import disnake
from disnake import ui
from disnake.ext import commands

from bot.ui import embeds
from bot.ui.settings import (
    EXTRA_ROW,
    SELECT_ROW,
    SWITCH_ROW,
    HandlerButton,
    HandlerChannelSelect,
    HandlerRoleSelect,
    Page,
)

log = logging.getLogger("insanebot.tickets")

COOLDOWN = 300            # секунд между созданием тикетов одним человеком
HISTORY_LIMIT = 2000      # сколько сообщений берём в .txt
MAX_FILE_CHARS = 500_000
CHANNEL_NAME = "🎫・поддержка"

# права бота в канале с кнопкой
PANEL_PERMS = ("view_channel", "send_messages", "embed_links", "read_message_history")

# права бота в канале, где создаются ветки (и в канале, который создаёт бот)
NEED_PERMS = {
    "view_channel": "видеть канал",
    "send_messages": "писать",
    "embed_links": "встраивать ссылки",
    "read_message_history": "читать историю",
    "create_private_threads": "создавать приватные ветки",
    "send_messages_in_threads": "писать в ветках",
    "manage_threads": "управлять ветками",
}


async def _report(bot, where: str, error: Exception, inter) -> None:
    """Неожиданная ошибка кнопки или окошка: в лог «Система», человеку без деталей."""
    log.exception("Ошибка: %s", where, exc_info=error)
    bot.dispatch("system_error", where, error, inter)
    embed = embeds.error("Что-то пошло не так. Я уже записал ошибку в лог.")
    try:
        if inter.response.is_done():
            await inter.followup.send(embed=embed, ephemeral=True)
        else:
            await inter.response.send_message(embed=embed, ephemeral=True)
    except disnake.HTTPException:
        pass


class ButtonView(ui.View):
    """Одна кнопка. timeout=None и постоянный custom_id: переживает перезапуск."""

    def __init__(self, bot, handler, *, timeout=None, **button):
        super().__init__(timeout=timeout)
        self.bot = bot
        self.add_item(HandlerButton(handler, **button))

    async def on_error(self, error, item, inter):
        await _report(self.bot, "кнопка тикетов", error, inter)


class TopicModal(ui.Modal):
    def __init__(self, cog: "Tickets", custom_id: str):
        self.cog = cog
        super().__init__(
            title="Новый тикет",
            custom_id=custom_id,
            timeout=600,
            components=[
                ui.TextInput(
                    label="Что случилось?",
                    custom_id="topic",
                    style=disnake.TextInputStyle.paragraph,
                    min_length=10,
                    max_length=1000,
                )
            ],
        )

    async def callback(self, inter: disnake.ModalInteraction):
        await self.cog.create_ticket(inter, inter.text_values["topic"])

    async def on_error(self, error, inter):
        await _report(self.cog.bot, "окошко тикета", error, inter)


class TicketPage(Page):
    key = "tickets"
    category = "tickets"
    title = "Тикеты"
    icon = "🎫"
    summary = "Канал с кнопкой и роль поддержки"

    def __init__(self, cog: "Tickets"):
        self.cog = cog

    async def render(self, panel) -> list[str]:
        cfg = await self.cog.bot.db.get_ticket_config(panel.guild.id)
        channel_id = cfg["channel_id"] if cfg else None
        role_id = cfg["role_id"] if cfg else None
        threads_id = cfg["threads_channel_id"] if cfg else None
        channel = f"<#{channel_id}>" if channel_id else "*не настроен*"
        threads = f"<#{threads_id}>" if threads_id else "там же, где кнопка"
        role = f"<@&{role_id}>" if role_id else "*не выбрана*"
        lines = [
            "Под сообщением в канале кнопка «Открыть тикет». Бот создаёт приватную ветку и "
            "пингует роль поддержки.",
            f"**Канал с кнопкой** {embeds.ARROW} {channel}",
            f"**Канал для веток** {embeds.ARROW} {threads}",
            f"**Роль поддержки** {embeds.ARROW} {role}",
        ]
        lines += [f"⚠️ {text}" for text in self.cog.problems(panel.guild, cfg)]
        lines.append("-# Выбери канал ещё раз, если сообщение с кнопкой удалили.")
        return lines

    async def items(self, panel) -> list[ui.Item]:
        async def on_channel(inter, values):
            channel = panel.guild.get_channel(values[0].id) if values else None
            note = await self.cog.place_panel(panel.guild, channel, inter.author)
            await panel.go(inter, page=self, note=note)

        async def on_threads(inter, values):
            channel = panel.guild.get_channel(values[0].id) if values else None
            note = await self.cog.set_threads_channel(panel.guild, channel, inter.author)
            await panel.go(inter, page=self, note=note)

        async def on_role(inter, values):
            note = await self.cog.set_role(panel.guild, values[0], inter.author)
            await panel.go(inter, page=self, note=note)

        async def on_create(inter):
            note = await self.cog.create_channel(panel.guild, inter.author)
            await panel.go(inter, page=self, note=note)

        async def on_remove(inter):
            note = await self.cog.remove_panel(panel.guild)
            await panel.go(inter, page=self, note=note)

        return [
            HandlerChannelSelect(
                on_channel,
                placeholder="Канал с кнопкой",
                channel_types=[disnake.ChannelType.text],
                min_values=1,
                max_values=1,
                row=SELECT_ROW,
            ),
            HandlerChannelSelect(
                on_threads,
                placeholder="Канал для веток тикетов",
                channel_types=[disnake.ChannelType.text],
                min_values=1,
                max_values=1,
                row=EXTRA_ROW,
            ),
            HandlerRoleSelect(
                on_role, placeholder="Роль поддержки", min_values=1, max_values=1, row=SWITCH_ROW
            ),
            HandlerButton(on_create, label="Создать канал", emoji="➕", style=disnake.ButtonStyle.success, row=3),
            HandlerButton(on_remove, label="Убрать кнопку", emoji="🗑️", style=disnake.ButtonStyle.danger, row=3),
        ]


class Tickets(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        self._locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._last_created: dict[int, float] = {}
        self._views_added = False
        bot.settings.register(TicketPage(self))

    @commands.Cog.listener()
    async def on_ready(self):
        if not self._views_added:  # on_ready приходит и при переподключении
            self.bot.add_view(self._open_view())
            self.bot.add_view(self._close_view())
            self._views_added = True

    def _open_view(self) -> ButtonView:
        return ButtonView(
            self.bot, self.on_open, label="Открыть тикет", emoji="🎫",
            style=disnake.ButtonStyle.primary, custom_id="ticket:open",
        )

    def _close_view(self) -> ButtonView:
        return ButtonView(
            self.bot, self.on_close, label="Закрыть тикет", emoji="🔒",
            style=disnake.ButtonStyle.secondary, custom_id="ticket:close",
        )

    # ---------- настройка ----------

    def problems(self, guild, cfg) -> list[str]:
        """Чего не хватает, чтобы тикеты работали. Пустой список: всё в порядке."""
        if not cfg:
            return []
        panel_id, role_id = cfg["channel_id"], cfg["role_id"]
        threads_id = cfg["threads_channel_id"] or panel_id
        panel = guild.get_channel(panel_id) if panel_id else None
        threads = guild.get_channel(threads_id) if threads_id else None
        role = guild.get_role(role_id) if role_id else None
        found = []
        if panel_id and panel is None:
            found.append("Канал с кнопкой удалён, выбери другой.")
        if threads_id and threads is None:
            found.append("Канал для веток удалён, выбери другой.")
        if role_id and role is None:
            found.append("Роль поддержки удалена, выбери другую.")
        if panel is not None:
            perms = panel.permissions_for(guild.me)
            if not all(getattr(perms, name) for name in PANEL_PERMS):
                found.append(f"Мне не хватает прав в {panel.mention} (видеть, писать, ссылки, история).")
            if not panel.permissions_for(guild.default_role).view_channel:
                found.append(f"@everyone не видит {panel.mention}.")
        if threads is None:
            return found
        perms = threads.permissions_for(guild.me)
        missing = [label for name, label in NEED_PERMS.items() if not getattr(perms, name)]
        if missing:
            found.append(f"Мне не хватает прав в {threads.mention}: " + ", ".join(missing) + ".")
        everyone = threads.permissions_for(guild.default_role)
        if not (everyone.view_channel and everyone.send_messages_in_threads):
            found.append(
                f"@everyone должен видеть {threads.mention} и писать в ветках, "
                "иначе автор не попадёт в свой тикет."
            )
        if role is not None:
            if not threads.permissions_for(role).view_channel:
                found.append(f"Роль поддержки не видит {threads.mention}.")
            if not role.mentionable and not perms.mention_everyone:
                found.append(
                    "Я не смогу позвать роль: включи у неё «Разрешить всем упоминать» "
                    f"или дай мне «Упоминание всех ролей» в {threads.mention}."
                )
        return found

    async def set_threads_channel(self, guild, channel, author) -> str:
        if not isinstance(channel, disnake.TextChannel):
            return "Нужен обычный текстовый канал."
        # выбор канала решает, кто с «Управлением ветками» увидит тикеты
        if not channel.permissions_for(author).manage_threads:
            return f"Нужно право «Управление ветками» в {channel.mention}."
        await self.bot.db.set_ticket_threads_channel(guild.id, channel.id)
        return f"Ветки тикетов будут создаваться в {channel.mention}."

    async def place_panel(self, guild, channel, author) -> str:
        if not isinstance(channel, disnake.TextChannel):
            return "Нужен обычный текстовый канал."
        # бот не должен делать то, чего не мог бы сам нажавший
        if not channel.permissions_for(author).send_messages:
            return f"У тебя нет права писать в {channel.mention}."
        cfg = await self.bot.db.get_ticket_config(guild.id)
        try:
            message = await channel.send(embed=embeds.ticket_panel(), view=self._open_view())
        except disnake.HTTPException:
            return "Не получилось отправить сообщение в этот канал."
        await self.bot.db.set_ticket_panel(guild.id, channel.id, message.id)
        await self._delete_panel_message(guild, cfg)
        return f"Кнопка отправлена в {channel.mention}."

    async def create_channel(self, guild, author) -> str:
        if not (author.guild_permissions.manage_channels and guild.me.guild_permissions.manage_channels):
            return "Для создания канала нужно право «Управление каналами» у тебя и у меня."
        overwrites = {
            guild.default_role: disnake.PermissionOverwrite(
                view_channel=True,
                send_messages=False,
                add_reactions=False,
                create_public_threads=False,
                create_private_threads=False,
                send_messages_in_threads=True,
            ),
            guild.me: disnake.PermissionOverwrite(**{name: True for name in NEED_PERMS}),
        }
        try:
            channel = await guild.create_text_channel(
                CHANNEL_NAME, overwrites=overwrites, reason=f"Тикеты InsaneBot, создал {author.id}"
            )
        except disnake.HTTPException:
            return "Не получилось создать канал. Проверь права моей роли."
        return await self.place_panel(guild, channel, author)

    async def set_role(self, guild, role, author) -> str:
        if role.id == guild.id:
            return "@everyone не может быть поддержкой."
        # назначить поддержку значит открыть ей чужие тикеты
        if not author.guild_permissions.manage_threads:
            return "Чтобы назначить поддержку, нужно право «Управление ветками»."
        await self.bot.db.set_ticket_role(guild.id, role.id)
        return f"Роль поддержки: {role.mention}"

    async def remove_panel(self, guild) -> str:
        cfg = await self.bot.db.get_ticket_config(guild.id)
        if not cfg or not cfg["channel_id"]:
            return "Кнопка и не была настроена."
        await self.bot.db.set_ticket_panel(guild.id, None, None)
        await self._delete_panel_message(guild, cfg)
        return "Кнопка убрана. Открытые тикеты остаются, их можно закрыть."

    async def _delete_panel_message(self, guild, cfg) -> None:
        if not cfg or not cfg["channel_id"]:
            return
        channel = guild.get_channel(cfg["channel_id"])
        if channel is None:
            return
        try:
            await channel.get_partial_message(cfg["message_id"]).delete()
        except disnake.HTTPException:
            pass  # уже удалено

    # ---------- открытие ----------

    async def _existing_thread(self, guild, user_id: int):
        """Ветка открытого тикета или None. Если ветку удалили руками, закрываем запись."""
        ticket = await self.bot.db.get_open_ticket(guild.id, user_id)
        if ticket is None:
            return None
        if ticket["thread_id"]:
            thread = guild.get_thread(ticket["thread_id"])
            if thread is not None:
                return thread
            try:
                return await self.bot.fetch_channel(ticket["thread_id"])  # архивная
            except disnake.NotFound:
                pass
        await self.bot.db.close_ticket(ticket["id"], self.bot.user.id)
        return None

    async def _refusal(self, guild, member):
        """Почему тикет открыть нельзя: текст для человека или None."""
        thread = await self._existing_thread(guild, member.id)
        if thread is not None:
            try:
                await thread.add_user(member)  # если человек вышел из ветки
            except disnake.HTTPException:
                pass
            return f"У тебя уже есть открытый тикет: {thread.mention}"
        last = self._last_created.get(member.id)
        if last is not None and time.monotonic() - last < COOLDOWN:
            return "Ты недавно открывал тикет, подожди несколько минут."
        return None

    async def on_open(self, inter: disnake.MessageInteraction):
        refusal = await self._refusal(inter.guild, inter.author)
        if refusal:
            await inter.response.send_message(embed=embeds.error(refusal), ephemeral=True)
            return
        await inter.response.send_modal(TopicModal(self, f"ticket:modal:{inter.id}"))

    async def create_ticket(self, inter: disnake.ModalInteraction, topic: str):
        await inter.response.defer(ephemeral=True)

        async def fail(text):
            await inter.edit_original_response(embed=embeds.error(text))

        guild, member = inter.guild, inter.author
        # замок: два окошка одного человека не создадут два тикета
        async with self._locks[member.id]:
            refusal = await self._refusal(guild, member)
            if refusal:
                return await fail(refusal)
            cfg = await self.bot.db.get_ticket_config(guild.id)
            channel_id = (cfg["threads_channel_id"] or cfg["channel_id"]) if cfg else None
            channel = guild.get_channel(channel_id) if channel_id else None
            role = guild.get_role(cfg["role_id"]) if cfg and cfg["role_id"] else None
            if channel is None or role is None:
                return await fail("Тикеты ещё не настроены, напиши администрации.")

            number = await self.bot.db.add_ticket(guild.id, member.id, topic)
            thread = None
            try:
                thread = await channel.create_thread(
                    name=f"тикет-{number:04d}-{member.name}"[:100],
                    type=disnake.ChannelType.private_thread,
                    invitable=False,  # участники не зовут посторонних
                    auto_archive_duration=10080,
                    reason=f"Тикет #{number}",
                )
                await self.bot.db.set_ticket_thread(number, thread.id)
                await thread.add_user(member)
                await thread.send(
                    content=f"{role.mention} {member.mention}",
                    embed=embeds.ticket_opened(number, member.id, topic),
                    view=self._close_view(),
                    allowed_mentions=disnake.AllowedMentions(
                        everyone=False, roles=[role], users=[member]
                    ),
                )
            except disnake.HTTPException:
                log.exception("Не удалось создать тикет")
                await self.bot.db.delete_ticket(number)
                if thread is not None:
                    try:
                        await thread.delete()
                    except disnake.HTTPException:
                        pass
                return await fail("Не получилось создать тикет, напиши администрации.")

            self._last_created[member.id] = time.monotonic()
            self.bot.logs.send(guild, "tickets", embeds.ticket_log_opened(number, member.id, thread.id, topic))
            await inter.edit_original_response(embed=embeds.notice(f"Тикет создан: {thread.mention}"))

    # ---------- закрытие ----------

    async def _closable(self, inter):
        """(тикет, None), если нажавший вправе закрыть тикет этой ветки, иначе (None, причина)."""
        ticket = await self.bot.db.get_ticket_by_thread(inter.channel.id)
        if ticket is None or ticket["status"] != "open":
            return None, "Этот тикет уже закрыт."
        cfg = await self.bot.db.get_ticket_config(inter.guild.id)
        role_id = cfg["role_id"] if cfg else None
        allowed = (
            inter.author.id == ticket["user_id"]
            or (role_id and inter.author.get_role(role_id) is not None)
            or inter.permissions.manage_threads
        )
        if not allowed:
            return None, "Закрыть тикет может автор или поддержка."
        return ticket, None

    async def on_close(self, inter: disnake.MessageInteraction):
        ticket, refusal = await self._closable(inter)
        if ticket is None:
            await inter.response.send_message(embed=embeds.error(refusal), ephemeral=True)
            return
        confirm = ButtonView(
            self.bot, self.close_ticket, timeout=60,
            label="Да, закрыть", style=disnake.ButtonStyle.danger,
        )
        await inter.response.send_message(
            embed=embeds.notice("Точно закрыть тикет?", "info"), view=confirm, ephemeral=True
        )

    async def close_ticket(self, inter: disnake.MessageInteraction):
        await inter.response.defer(ephemeral=True)

        async def answer(embed):
            await inter.followup.send(embed=embed, ephemeral=True)

        ticket, refusal = await self._closable(inter)  # за минуту права могли измениться
        if ticket is None:
            return await answer(embeds.error(refusal))
        # статус меняется одним запросом: двойное нажатие не закроет дважды
        if not await self.bot.db.close_ticket(ticket["id"], inter.author.id):
            return await answer(embeds.error("Этот тикет уже закрыт."))
        thread = inter.channel
        try:
            data, count = await self._transcript(thread, ticket)
            await thread.send(embed=embeds.ticket_closed(ticket["id"], inter.author.id))
            await answer(embeds.notice("Тикет закрыт."))  # до архивации ветки
            await thread.edit(archived=True, locked=True, reason=f"Тикет #{ticket['id']} закрыт")
        except disnake.HTTPException:
            log.exception("Не удалось закрыть тикет")
            await self.bot.db.reopen_ticket(ticket["id"])
            return await answer(embeds.error("Не получилось закрыть тикет. Проверь мои права в канале."))
        self.bot.logs.send_file(
            inter.guild,
            "tickets",
            embeds.ticket_log_closed(ticket["id"], ticket["user_id"], inter.author.id, thread.id, count),
            f"ticket-{ticket['id']:04d}.txt",
            data,
        )

    async def _transcript(self, thread, ticket) -> tuple[bytes, int]:
        lines = [f"Тикет #{ticket['id']}, автор {ticket['user_id']}", f"Обращение: {ticket['topic']}", "-" * 40]
        size = count = 0
        async for message in thread.history(limit=HISTORY_LIMIT, oldest_first=True):
            if message.author.bot:
                continue
            text = message.content.replace("\n", "\n    ")
            if message.attachments:
                text += " [вложения: " + ", ".join(a.filename for a in message.attachments) + "]"
            line = f"[{message.created_at:%Y-%m-%d %H:%M:%S} UTC] {message.author} ({message.author.id}): {text}"
            size += len(line)
            if size > MAX_FILE_CHARS:
                lines.append("... дальше не поместилось")
                break
            lines.append(line)
            count += 1
        return "\n".join(lines).encode("utf-8"), count

    @commands.Cog.listener()
    async def on_raw_thread_delete(self, payload):
        ticket = await self.bot.db.get_ticket_by_thread(payload.thread_id)
        if ticket is not None and ticket["status"] == "open":
            await self.bot.db.close_ticket(ticket["id"], self.bot.user.id)


def setup(bot: commands.InteractionBot):
    bot.add_cog(Tickets(bot))