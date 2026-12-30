"""Стиль сообщений на Components V2: цветной блок с текстом и кнопками внутри.

Всё оформление новых компонентов собрано здесь, цвета общие с эмбедами (embeds.PALETTE).
В таком сообщении не может быть content и embeds, а упоминания в тексте пингуют,
поэтому при отправке и правке всегда передавай allowed_mentions.
"""
import disnake
from disnake import ui

from bot.ui import embeds


def block(*children, kind: str = "info") -> ui.Container:
    """Блок с цветной полосой слева."""
    return ui.Container(*children, accent_colour=disnake.Colour(embeds.PALETTE[kind]))


def title(text: str) -> ui.TextDisplay:
    return ui.TextDisplay(f"## {text}")


def text(*lines: str) -> ui.TextDisplay:
    return ui.TextDisplay("\n".join(lines))


def line() -> ui.Separator:
    return ui.Separator()