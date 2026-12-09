import disnake
from disnake.ext import commands

from bot import embeds

Inter = disnake.ApplicationCommandInteraction


class Preview(commands.Cog):
    """ВРЕМЕННО: показывает все карточки эмбедов. Удалить файл после проверки."""

    def __init__(self, bot: commands.InteractionBot):
        self.bot = bot

    @commands.slash_command(description="[dev] Показать все карточки эмбедов")
    @commands.default_member_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    async def preview(self, inter: Inter):
        uid = inter.author.id
        now = disnake.utils.utcnow()
        stamp = now.strftime("%Y-%m-%d %H:%M:%S")

        def row(i, action, reason, extra=None, active=1):
            return {
                "id": i, "user_id": uid, "moderator_id": uid, "action": action,
                "reason": reason, "active": active, "created_at": stamp, "extra": extra,
            }

        rows = [
            row(12, "timeout", "Флуд", "2h"),
            row(10, "kick", None),
            row(9, "warn", "Оскорбления в общем чате", None, 0),
            row(8, "kick", "Не указана"),
            row(4, "ban", "Очень длинная причина, которая обрезается. " * 6),
        ]
        stats = {"ban": 1, "kick": 2, "timeout": 1, "warn": 1, "active_warns": 0}

        tricky = "Спам ссылками\nв #общий\n@everyone **жирный** # заголовок"
        group1 = [
            embeds.case_log("ban", 214, uid, uid, tricky),
            embeds.case_log("warn", 215, uid, uid, "Оскорбления", active_warns=2),
            embeds.case_log("timeout", 216, uid, uid, "Флуд", duration=7200,
                            until=now + disnake.utils.utcnow().resolution * 0 + __import__("datetime").timedelta(hours=2)),
            embeds.case_log("unban", 217, uid, uid, None, external=True),
            embeds.case_card(row(214, "ban", tricky), user=inter.author),
        ]
        group2 = [
            embeds.mod_reply("timeout", uid, 216, detail="2 ч", dm_ok=False),
            embeds.dm_notice("timeout", inter.guild.name, "Флуд", duration=7200,
                             until=now + __import__("datetime").timedelta(hours=2), case_id=216),
            embeds.error("У тебя недостаточно прав для этой команды."),
            embeds.history_page(inter.author, uid, rows, 1, 2, 10, stats),
        ]
        await inter.response.send_message(embeds=group1, ephemeral=True)
        await inter.followup.send(embeds=group2, ephemeral=True)


def setup(bot: commands.InteractionBot):
    bot.add_cog(Preview(bot))