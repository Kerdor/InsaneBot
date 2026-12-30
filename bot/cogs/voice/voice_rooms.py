"""Голосовые комнаты: зашёл в «Создать комнату» -> получил свой канал, пустой удаляется.

Комната создаётся закрытой. Хозяин настраивает её кнопками в чате комнаты.
Прав на управление каналом хозяину не даём (только статус канала): всё идёт через бота,
и на каждое нажатие заново проверяется, что нажимает именно хозяин.
Удаляем только каналы, записанные в таблицу voice_rooms, то есть созданные ботом.
Канал «Создать комнату» выбирается в /settings -> Голос -> Комнаты.
"""
import asyncio
import logging
import time

import disnake
from disnake import ui
from disnake.ext import commands

from bot.ui import embeds
from bot.ui.rooms import PickView, PresetView, RoomModal, report, room_panel
from bot.ui.settings import NAV_ROW, SELECT_ROW, HandlerButton, HandlerChannelSelect, Page

log = logging.getLogger("insanebot.rooms")

CREATE_COOLDOWN = 10      # секунд между созданиями комнат одним человеком
RENAME_WAIT = 4           # сколько ждём Discord при смене названия
MAX_LIST = 25             # людей в одном списке комнаты
MAX_PRESETS = 5           # сохранённых наборов у одного человека
VOICE_STATUS = 1 << 48    # право «задавать статус голосового канала», disnake 2.12 его не знает

# права, с которыми человека нельзя выгнать, заблокировать или замутить в комнате
STAFF_PERMS = ("administrator", "manage_guild", "manage_channels", "move_members", "moderate_members")
# что нужно боту на сервере
BOT_PERMS = {
    "view_channel": "Просмотр каналов",
    "manage_channels": "Управление каналами",
    "manage_roles": "Управление ролями",
    "move_members": "Перемещать участников",
    "connect": "Подключаться",
    "speak": "Говорить",
    "send_messages": "Отправлять сообщения",
    "embed_links": "Встраивать ссылки",
}
PICKS = {
    "allow": "Кого пускать (сними отметку, чтобы убрать)",
    "block": "Кого не пускать (сними отметку, чтобы убрать)",
    "mute": "Кто не может говорить",
    "kick": "Кого выгнать",
    "give": "Кому передать комнату (он должен быть в ней)",
}


def is_staff(member: disnake.Member) -> bool:
    perms = member.guild_permissions
    return member.id == member.guild.owner_id or any(getattr(perms, p) for p in STAFF_PERMS)


def can_enter_category(member: disnake.Member, category) -> bool:
    """Мог бы человек заходить в голосовые этой категории без помощи хозяина комнаты."""
    perms = category.permissions_for(member) if category else member.guild_permissions
    return perms.view_channel and perms.connect


def build_overwrites(guild, category, owner: disnake.Member, locked: bool, lists: dict,
                     hidden: bool = False, inside=()) -> dict:
    """Все права комнаты с нуля: права категории + замок + скрытие + списки хозяина.

    inside: кто сейчас в комнате. В скрытой им оставляем видимость, иначе пропадёт чат.
    """
    result = {}
    for target, source in (category.overwrites if category else {}).items():
        result[target] = disnake.PermissionOverwrite(**{k: v for k, v in source if v is not None})

    def of(target) -> disnake.PermissionOverwrite:
        return result.setdefault(target, disnake.PermissionOverwrite())

    def deny(name: str) -> None:
        """Запрет для всех, кроме ролей персонала."""
        setattr(of(guild.default_role), name, False)
        # явное «можно» роли сильнее запрета для @everyone, поэтому убираем и его
        for target, overwrite in result.items():
            if target == guild.default_role or not getattr(overwrite, name):
                continue
            perms = getattr(target, "permissions", None)  # есть только у ролей
            if perms is not None and any(getattr(perms, p) for p in STAFF_PERMS):
                continue
            setattr(overwrite, name, False)

    if locked:
        deny("connect")
    if hidden:
        deny("view_channel")

    for user_id in lists.get("allow", ()):
        member = guild.get_member(user_id)
        # хозяин не может впустить того, кому категория недоступна
        if member is not None and can_enter_category(member, category):
            of(member).connect = True
            if hidden:
                of(member).view_channel = True
    for user_id in lists.get("block", ()):
        member = guild.get_member(user_id)
        if member is not None and not is_staff(member):
            of(member).connect = False
    for user_id in lists.get("mute", ()):
        member = guild.get_member(user_id)
        if member is not None and not is_staff(member):
            of(member).speak = False

    if hidden:
        blocked = lists.get("block", ())
        for member in inside:
            if member.id not in blocked or is_staff(member):
                of(member).view_channel = True

    of(owner).connect = True
    of(owner).view_channel = True
    me = of(guild.me)
    for name in ("view_channel", "connect", "manage_channels", "move_members",
                 "send_messages", "embed_links"):
        if getattr(guild.me.guild_permissions, name):
            setattr(me, name, True)
    return result


class RoomsPage(Page):
    key = "rooms"
    category = "voice"
    title = "Комнаты"
    icon = "➕"
    summary = "Личные голосовые комнаты по входу в канал"
    order = 30

    def __init__(self, cog: "VoiceRooms"):
        self.cog = cog

    async def render(self, panel) -> list[str]:
        channel_id = await self.cog.bot.db.get_room_trigger(panel.guild.id)
        lines = [
            "Зашёл в выбранный канал: бот создаёт закрытую комнату в той же категории "
            "и переносит туда. Пустая комната удаляется."
        ]
        value = f"<#{channel_id}>" if channel_id else "*не настроен*"
        lines.append(f"**Канал «Создать комнату»** {embeds.ARROW} {value}")
        missing = self.cog.missing_perms(panel.guild)
        if missing:
            lines.append(f"⚠️ Мне не хватает прав: {', '.join(missing)}")
        return lines

    async def items(self, panel) -> list[ui.Item]:
        async def on_pick(inter, values):
            channel = panel.guild.get_channel(values[0].id) if values else None
            note = await self.cog.set_trigger(panel.guild, channel, inter.author)
            await panel.go(inter, page=self, note=note)

        async def on_off(inter):
            note = await self.cog.set_trigger(panel.guild, None, inter.author)
            await panel.go(inter, page=self, note=note)

        return [
            HandlerChannelSelect(
                on_pick,
                placeholder="Выбрать канал «Создать комнату»",
                channel_types=[disnake.ChannelType.voice],
                min_values=1,
                max_values=1,
                row=SELECT_ROW,
            ),
            HandlerButton(on_off, label="Выключить", style=disnake.ButtonStyle.danger, row=NAV_ROW),
        ]


class VoiceRooms(commands.Cog):
    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot
        bot.room_triggers = {}  # guild_id -> id канала «Создать комнату» (читает лог голоса)
        bot.room_ids = set()    # id комнат за этот запуск, включая удалённые (читает лог голоса)
        self._locks: dict[int, asyncio.Lock] = {}
        self._created_at: dict[int, float] = {}
        self._creating: set[int] = set()
        bot.settings.register(RoomsPage(self))

    def _lock(self, key: int) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())

    # ---------- настройка ----------

    def missing_perms(self, guild: disnake.Guild) -> list[str]:
        perms = guild.me.guild_permissions
        return [title for name, title in BOT_PERMS.items() if not getattr(perms, name)]

    async def set_trigger(self, guild, channel, author) -> str:
        # бот будет создавать каналы, поэтому настраивающий должен уметь это сам
        if not author.guild_permissions.manage_channels:
            return "Нужно право «Управление каналами»."
        if channel is None:
            await self.bot.db.set_room_trigger(guild.id, None)
            self.bot.room_triggers.pop(guild.id, None)
            return "Комнаты выключены. Уже созданные удалятся, когда опустеют."
        if not isinstance(channel, disnake.VoiceChannel):
            return "Нужен голосовой канал."
        if await self.bot.db.get_voice_room(channel.id):
            return "Это чья-то комната, выбери другой канал."
        missing = self.missing_perms(guild)
        if missing:
            return "Мне не хватает прав: " + ", ".join(missing)
        await self.bot.db.set_room_trigger(guild.id, channel.id)
        self.bot.room_triggers[guild.id] = channel.id
        return f"Комнаты создаются при входе в {channel.mention}."

    # ---------- события ----------

    @commands.Cog.listener()
    async def on_ready(self):
        for guild in self.bot.guilds:
            trigger = await self.bot.db.get_room_trigger(guild.id)
            if trigger:
                self.bot.room_triggers[guild.id] = trigger
        # пока бот был выключен, комнаты могли опустеть или пропасть
        for room in await self.bot.db.get_voice_rooms():
            guild = self.bot.get_guild(room["guild_id"])
            if guild is None:
                continue
            self.bot.room_ids.add(room["channel_id"])
            channel = guild.get_channel(room["channel_id"])
            if channel is None:
                await self.bot.db.delete_voice_room(room["channel_id"])
            else:
                await self._delete_if_empty(channel)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if before.channel == after.channel:
            return
        if before.channel is not None:
            await self._delete_if_empty(before.channel)
        if (
            not member.bot
            and after.channel is not None
            and after.channel.id == self.bot.room_triggers.get(member.guild.id)
        ):
            await self._create(member, after.channel)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self.bot.db.delete_voice_room(channel.id)

    # ---------- создание и удаление ----------

    def _still_in(self, member, channel) -> bool:
        return member.voice is not None and member.voice.channel == channel

    async def _create(self, member: disnake.Member, trigger: disnake.VoiceChannel) -> None:
        guild = member.guild
        async with self._lock(member.id):
            if not self._still_in(member, trigger):
                return
            try:
                old = await self.bot.db.get_room_by_owner(guild.id, member.id)
                if old is not None:  # одна комната на человека
                    channel = guild.get_channel(old["channel_id"])
                    if channel is not None:
                        await member.move_to(channel)
                        return
                    await self.bot.db.delete_voice_room(old["channel_id"])

                wait = CREATE_COOLDOWN - (time.monotonic() - self._created_at.get(member.id, -CREATE_COOLDOWN))
                if wait > 0:
                    await asyncio.sleep(wait)
                    if not self._still_in(member, trigger):
                        return

                # основной набор хозяина; без него комната закрытая и пустая
                presets = await self.bot.db.get_presets(guild.id, member.id)
                main = next((p for p in presets if p["is_main"]), None)
                name = main["room_name"] if main else f"Комната {member.display_name}"[:100]
                locked = not (main and main["is_open"])
                hidden = bool(main and main["is_hidden"])
                limit = main["user_limit"] if main else 0
                lists = main["lists"] if main else {}
                channel = await guild.create_voice_channel(
                    name,
                    category=trigger.category,
                    user_limit=limit,
                    # права стоят с момента создания: щели, в которую можно зайти, нет
                    overwrites=build_overwrites(
                        guild, trigger.category, member, locked, lists, hidden
                    ),
                    reason=f"Голосовая комната для {member.id}",
                )
                self._created_at[member.id] = time.monotonic()
                self._creating.add(channel.id)
                try:
                    self.bot.room_ids.add(channel.id)
                    await self.bot.db.add_voice_room(channel.id, guild.id, member.id)
                    await self.bot.db.set_room_locked(channel.id, locked)
                    await self.bot.db.set_room_hidden(channel.id, hidden)
                    await self.bot.db.replace_room_lists(channel.id, lists)
                    try:
                        await member.move_to(channel)
                    except disnake.HTTPException:  # успел выйти
                        await channel.delete()
                        await self.bot.db.delete_voice_room(channel.id)
                        return
                finally:
                    self._creating.discard(channel.id)
                await self._grant_status(channel, member.id)
                message = await channel.send(
                    components=room_panel(member.id, locked, hidden, limit, lists),
                    # пингуем только хозяина, чтобы он увидел пульт
                    allowed_mentions=disnake.AllowedMentions(
                        everyone=False, roles=False, users=[member]
                    ),
                )
                await self.bot.db.set_room_message(channel.id, message.id)
            except disnake.NotFound:
                pass  # комнату уже удалили: хозяин вышел, пока мы её настраивали
            except disnake.HTTPException:
                log.exception("Не получилось создать комнату (права бота или лимит каналов)")

    async def _delete_if_empty(self, channel) -> None:
        if channel.id in self._creating or await self.bot.db.get_voice_room(channel.id) is None:
            return
        if any(not m.bot for m in channel.members):
            return
        try:
            await channel.delete(reason="Голосовая комната опустела")
        except disnake.NotFound:
            pass
        except disnake.HTTPException:
            log.warning("Не получилось удалить комнату %s", channel.id)
            return
        await self.bot.db.delete_voice_room(channel.id)

    async def _grant_status(self, channel, owner_id: int) -> None:
        """Право менять статус канала добавляем сырым запросом: disnake про этот бит не знает."""
        if not channel.guild.me.guild_permissions.value & VOICE_STATUS and not (
            channel.guild.me.guild_permissions.administrator
        ):
            return
        # запрос заменяет личные права хозяина целиком, поэтому перечисляем всё нужное:
        # без view_channel он перестал бы видеть свою скрытую комнату
        allow = disnake.Permissions(connect=True, view_channel=True).value | VOICE_STATUS
        try:
            await self.bot.http.edit_channel_permissions(channel.id, owner_id, allow, 0, 1)
        except disnake.HTTPException:
            log.warning("Не получилось выдать право на статус канала %s", channel.id)

    # ---------- применение настроек ----------

    async def _apply(self, channel, room, limit: int | None = None, leaving=()) -> None:
        """Права комнаты (и лимит, если передан) по данным из БД + обновление панели.

        leaving: кого сейчас выгоняют, им видимость скрытой комнаты не оставляем.
        """
        owner = channel.guild.get_member(room["owner_id"])
        lists = await self.bot.db.get_room_lists(channel.id)
        if owner is not None:
            changes = {} if limit is None else {"user_limit": limit}
            await channel.edit(
                overwrites=build_overwrites(
                    channel.guild, channel.category, owner, bool(room["locked"]), lists,
                    bool(room["hidden"]), [m for m in channel.members if m not in leaving],
                ),
                reason=f"Настройка комнаты хозяином {owner.id}",
                **changes,
            )
            await self._grant_status(channel, owner.id)
        await self._refresh_panel(channel, room, lists, channel.user_limit if limit is None else limit)

    async def _refresh_panel(self, channel, room, lists, limit: int) -> None:
        if not room["message_id"]:
            return
        try:
            await channel.get_partial_message(room["message_id"]).edit(
                content=None,  # у старой панели убираем пинг и эмбед, иначе Discord
                embeds=[],     # не даст заменить её на новые компоненты
                components=room_panel(
                    room["owner_id"], bool(room["locked"]), bool(room["hidden"]), limit, lists
                ),
                allowed_mentions=disnake.AllowedMentions.none(),
            )
        except disnake.HTTPException:
            pass  # сообщение удалили

    # ---------- кнопки ----------

    async def _room_of_owner(self, inter):
        """Запись комнаты, если нажал её хозяин. Иначе отвечает ошибкой и даёт None."""
        room = await self.bot.db.get_voice_room(inter.channel_id)
        if room is None:
            text = "Это не комната или её уже нет."
        elif room["owner_id"] != inter.author.id:
            text = "Настраивать комнату может только хозяин."
        else:
            return room
        await self._reply(inter, text, ok=False)
        return None

    async def _reply(self, inter, text: str, ok: bool = True) -> None:
        embed = embeds.notice(text) if ok else embeds.error(text)
        if inter.response.is_done():
            await inter.followup.send(embed=embed, ephemeral=True)
        else:
            await inter.response.send_message(embed=embed, ephemeral=True)

    @commands.Cog.listener()
    async def on_button_click(self, inter: disnake.MessageInteraction):
        # кнопки пульта; остальные кнопки бота сюда тоже прилетают, их пропускаем
        custom_id = inter.component.custom_id or ""
        if not custom_id.startswith("room:"):
            return
        try:
            await self.on_button(inter, custom_id.removeprefix("room:"))
        except Exception as error:
            await report(self, error, inter)

    async def on_button(self, inter: disnake.MessageInteraction, action: str) -> None:
        if action == "claim":
            await self._claim(inter)
            return
        if await self._room_of_owner(inter) is None:
            return
        if action == "presets":
            embed, view = await self._preset_menu(inter.guild.id, inter.author.id)
            await inter.response.send_message(embed=embed, view=view, ephemeral=True)
        elif action in ("name", "limit"):
            await inter.response.send_modal(RoomModal(self, action, f"room:{action}:{inter.id}"))
        elif action in PICKS:
            view = await self._picker(inter.channel_id, inter.guild, action)
            await inter.response.send_message(view=view, ephemeral=True)
        elif action in ("lock", "hide"):
            await self._toggle(inter, action)

    async def _toggle(self, inter: disnake.MessageInteraction, action: str) -> None:
        """Замок и скрытие: переключить в БД, применить права, при отказе вернуть назад."""
        if action == "lock":
            column, save = "locked", self.bot.db.set_room_locked
            texts = ("Комната открыта.", "Комната закрыта.")
        else:
            column, save = "hidden", self.bot.db.set_room_hidden
            texts = ("Комната снова видна.", "Комната скрыта.")
        await inter.response.defer(ephemeral=True)
        async with self._lock(inter.channel_id):
            room = await self._room_of_owner(inter)
            if room is None:
                return
            value = not room[column]
            await save(inter.channel_id, value)
            try:
                await self._apply(inter.channel, await self.bot.db.get_voice_room(inter.channel_id))
            except disnake.HTTPException:
                await save(inter.channel_id, not value)
                await self._reply(inter, "Discord не дал изменить права комнаты.", ok=False)
                return
        await self._reply(inter, texts[value])

    async def _change_owner(self, channel, user_id: int) -> None:
        await self.bot.db.set_room_owner(channel.id, user_id)
        for kind in ("block", "mute"):  # хозяин не может быть в запретах своей комнаты
            await self.bot.db.remove_room_member(channel.id, user_id, kind)
        await self._apply(channel, await self.bot.db.get_voice_room(channel.id))

    async def _give(self, inter: disnake.MessageInteraction, user_ids: list[int]) -> None:
        await inter.response.defer()
        channel = inter.channel
        async with self._lock(channel.id):
            room = await self._room_of_owner(inter)
            if room is None:
                return
            member = inter.guild.get_member(user_ids[0]) if user_ids else None
            problem = None
            if member is None or member.bot or member.id == inter.author.id:
                problem = "Выбери другого человека: не себя и не бота."
            elif member not in channel.members:
                problem = "Передать можно только тому, кто сейчас в комнате."
            elif await self.bot.db.get_room_by_owner(inter.guild.id, member.id):
                problem = "У этого человека уже есть своя комната."
            else:
                try:
                    await self._change_owner(channel, member.id)
                except disnake.HTTPException:
                    await self.bot.db.set_room_owner(channel.id, inter.author.id)
                    problem = "Discord не дал передать комнату."
        if problem:  # меню оставляем: можно сразу выбрать другого
            await self._reply(inter, problem, ok=False)
            return
        await inter.edit_original_message(
            embed=embeds.notice(f"Комната передана {member.mention}."), view=None
        )

    async def _claim(self, inter: disnake.MessageInteraction) -> None:
        await inter.response.defer(ephemeral=True)
        async with self._lock(inter.channel_id):
            room = await self.bot.db.get_voice_room(inter.channel_id)
            channel = inter.channel
            if room is None:
                await self._reply(inter, "Это не комната или её уже нет.", ok=False)
                return
            inside = {m.id for m in channel.members}
            if inter.author.id not in inside:
                await self._reply(inter, "Забрать комнату может только тот, кто в ней сидит.", ok=False)
                return
            if room["owner_id"] in inside:
                await self._reply(inter, "Хозяин ещё в комнате.", ok=False)
                return
            if await self.bot.db.get_room_by_owner(inter.guild.id, inter.author.id):
                await self._reply(inter, "У тебя уже есть своя комната.", ok=False)
                return
            await self._change_owner(channel, inter.author.id)
        await self._reply(inter, "Теперь комната твоя.")

    async def _picker(self, channel_id: int, guild, action: str) -> PickView:
        """Меню с отмеченными людьми из списка этой комнаты."""
        selected = []
        if action not in ("kick", "give"):
            lists = await self.bot.db.get_room_lists(channel_id)
            members = (guild.get_member(i) for i in sorted(lists.get(action, ())))
            selected = [
                disnake.SelectDefaultValue(m.id, disnake.SelectDefaultValueType.user)
                for m in members if m is not None
            ][:MAX_LIST]
        return PickView(self, action, PICKS[action], selected)

    async def on_pick(self, inter: disnake.MessageInteraction, action: str, user_ids: list[int]) -> None:
        """user_ids: для списков это весь новый список, для «Выгнать» и «Передать» выбранные."""
        if action == "give":
            await self._give(inter, user_ids)
            return
        if await self._room_of_owner(inter) is None:
            return
        await inter.response.defer()
        channel = inter.channel
        async with self._lock(channel.id):
            room = await self._room_of_owner(inter)
            if room is None:
                return
            current = (await self.bot.db.get_room_lists(channel.id)).get(action, set())
            present = {m.id for m in channel.members}
            done, skipped, to_disconnect = [], [], []
            rejoin = False  # запрет говорить меняется только после перезахода

            # сняли отметку: убираем из списка. Ушедших с сервера в меню не видно, их не трогаем
            for user_id in sorted(current - set(user_ids)):
                if inter.guild.get_member(user_id) is None:
                    continue
                await self.bot.db.remove_room_member(channel.id, user_id, action)
                current.discard(user_id)
                done.append(f"<@{user_id}> убран из списка")
                rejoin |= action == "mute" and user_id in present

            for user_id in user_ids:
                if user_id in current:
                    continue  # уже в списке
                member = inter.guild.get_member(user_id)
                mention = f"<@{user_id}>"
                if member is None or user_id == inter.author.id:
                    skipped.append(f"{mention}: себя и чужих серверу выбрать нельзя")
                    continue
                if action != "allow" and is_staff(member):
                    skipped.append(f"{mention}: это модератор")
                    continue
                if action == "kick":
                    await self.bot.db.remove_room_member(channel.id, user_id, "allow")
                    if user_id in present:
                        to_disconnect.append(member)
                        done.append(f"{mention} выгнан")
                    else:
                        skipped.append(f"{mention}: не в комнате")
                    continue
                if len(current) >= MAX_LIST:
                    skipped.append(f"{mention}: в списке уже {MAX_LIST}")
                    continue
                if action == "allow" and not can_enter_category(member, channel.category):
                    skipped.append(f"{mention}: ему недоступна эта категория")
                    continue
                await self.bot.db.add_room_member(channel.id, user_id, action)
                current.add(user_id)
                done.append(f"{mention} добавлен")
                rejoin |= action == "mute" and user_id in present
                if action == "allow":  # человек не может быть в обоих списках
                    await self.bot.db.remove_room_member(channel.id, user_id, "block")
                elif action == "block":
                    await self.bot.db.remove_room_member(channel.id, user_id, "allow")
                    if user_id in present:
                        to_disconnect.append(member)

            failed = False
            try:
                await self._apply(channel, room, leaving=to_disconnect)
                for member in to_disconnect:
                    await member.move_to(None)
            except disnake.HTTPException:
                failed = True

        if failed:
            embed = embeds.error("Discord не дал это сделать.")
        else:
            text = "\n".join(done + skipped) or "Ничего не изменилось."
            if rejoin:
                text += "\nКто уже в комнате, почувствует это после перезахода."
            embed = embeds.notice(text) if done else embeds.error(text)
        # то же сообщение: в меню сразу видно, что сохранилось
        await inter.edit_original_message(
            embed=embed, view=await self._picker(channel.id, inter.guild, action)
        )

    # ---------- наборы настроек ----------

    async def _preset_menu(self, guild_id: int, user_id: int, selected=None, note: str = ""):
        presets = await self.bot.db.get_presets(guild_id, user_id)
        embed = embeds.room_presets(presets, selected, MAX_PRESETS, note)
        return embed, PresetView(self, presets, selected)

    async def on_preset(self, inter: disnake.MessageInteraction, action: str, preset_id) -> None:
        if await self._room_of_owner(inter) is None:
            return
        if action == "save":
            await inter.response.send_modal(RoomModal(self, "preset", f"room:preset:{inter.id}"))
            return
        await inter.response.defer()
        guild_id, user_id = inter.guild.id, inter.author.id
        # набор ищем только среди своих
        presets = await self.bot.db.get_presets(guild_id, user_id)
        preset = next((p for p in presets if p["id"] == preset_id), None)
        note = ""
        if preset is None:
            note, preset_id = "Такого набора уже нет.", None
        elif action == "apply":
            note = await self._apply_preset(inter, preset)
        elif action == "main":
            main = None if preset["is_main"] else preset_id
            await self.bot.db.set_main_preset(guild_id, user_id, main)
            note = (
                "Теперь применяется при создании комнаты."
                if main
                else "Основного набора нет: новая комната будет закрытой."
            )
        elif action == "delete":
            await self.bot.db.delete_preset(guild_id, user_id, preset_id)
            note, preset_id = "Набор удалён.", None
        embed, view = await self._preset_menu(guild_id, user_id, preset_id, note)
        await inter.edit_original_message(embed=embed, view=view)

    async def _apply_preset(self, inter, preset: dict) -> str:
        channel = inter.channel
        async with self._lock(channel.id):
            room = await self._room_of_owner(inter)
            if room is None:
                return "Комната уже не твоя."
            await self.bot.db.set_room_locked(channel.id, not preset["is_open"])
            await self.bot.db.set_room_hidden(channel.id, bool(preset["is_hidden"]))
            await self.bot.db.replace_room_lists(channel.id, preset["lists"])
            room = await self.bot.db.get_voice_room(channel.id)
            try:
                await self._apply(channel, room, preset["user_limit"])
                blocked = preset["lists"].get("block", set())
                for member in list(channel.members):
                    if member.id in blocked and not is_staff(member):
                        await member.move_to(None)
            except disnake.HTTPException:
                return "Discord не дал применить набор."
        note = "Набор применён."
        if preset["lists"].get("mute"):
            note += " Запрет говорить для тех, кто уже внутри, заработает после перезахода."
        if channel.name != preset["room_name"]:
            problem = await self._rename(channel, inter.author, preset["room_name"])
            if problem:
                note += " " + problem
        return note

    async def _rename(self, channel, author, name: str) -> str | None:
        """Меняет название и пишет в лог. Возвращает текст ошибки или None."""
        old = channel.name
        try:
            # на частые переименования Discord не отвечает ошибкой, а заставляет ждать
            await asyncio.wait_for(channel.edit(name=name), RENAME_WAIT)
        except asyncio.TimeoutError:
            return "Название пока сменить нельзя, попробуй через несколько минут."
        except disnake.HTTPException:
            return "Discord не принял это название."
        logs = getattr(self.bot, "logs", None)
        if logs is not None:
            logs.send(channel.guild, "voice", embeds.voice_room_renamed(author, old, name))
        return None

    async def _save_preset(self, inter, channel, room, name: str) -> None:
        guild_id, user_id = inter.guild.id, inter.author.id
        if not name:
            await self._reply(inter, "Название не может быть пустым.", ok=False)
            return
        presets = await self.bot.db.get_presets(guild_id, user_id)
        if len(presets) >= MAX_PRESETS and all(p["name"] != name for p in presets):
            await self._reply(inter, f"Наборов уже {MAX_PRESETS}, сначала удали лишний.", ok=False)
            return
        await self.bot.db.save_preset(
            guild_id, user_id, name, channel.name, channel.user_limit,
            not room["locked"], await self.bot.db.get_room_lists(channel.id), bool(room["hidden"]),
        )
        saved = next(p for p in await self.bot.db.get_presets(guild_id, user_id) if p["name"] == name)
        embed, view = await self._preset_menu(guild_id, user_id, saved["id"], "Набор сохранён.")
        await inter.followup.send(embed=embed, view=view, ephemeral=True)

    async def on_modal(self, inter: disnake.ModalInteraction, action: str, value: str) -> None:
        room = await self._room_of_owner(inter)
        if room is None:
            return
        await inter.response.defer(ephemeral=True)
        channel = inter.channel
        value = value.strip()
        if action == "preset":
            await self._save_preset(inter, channel, room, value)
            return
        try:
            if action == "limit":
                if not value.isdecimal():
                    await self._reply(inter, "Нужно число от 0 до 99.", ok=False)
                    return
                limit = int(value)
                await channel.edit(user_limit=limit)
                await self._refresh_panel(
                    channel, room, await self.bot.db.get_room_lists(channel.id), limit
                )
                await self._reply(inter, f"Лимит: {limit}." if limit else "Лимит снят.")
                return
            if not value:
                await self._reply(inter, "Название не может быть пустым.", ok=False)
                return
        except disnake.HTTPException:
            await self._reply(inter, "Discord не принял это значение.", ok=False)
            return
        problem = await self._rename(channel, inter.author, value)
        await self._reply(inter, problem or "Название изменено.", ok=problem is None)


def setup(bot: commands.InteractionBot):
    bot.add_cog(VoiceRooms(bot))