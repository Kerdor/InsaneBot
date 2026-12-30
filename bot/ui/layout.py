"""Стиль сообщений на Components V2: цветной блок с текстом и кнопками внутри.

Всё оформление новых компонентов собрано здесь, цвета общие с эмбедами (embeds.PALETTE).
В таком сообщении не может быть content и embeds, а упоминания в тексте пингуют,
поэтому при отправке и правке всегда передавай allowed_mentions.
"""
import disnake
from disnake import ui

from bot.ui import embeds

ACCENT = 0xE0243F  # алая, как тень у значков


def block(*children, kind: str | None = None) -> ui.Container:
    """Блок с цветной полосой слева: фирменной или по смыслу из embeds.PALETTE."""
    colour = embeds.PALETTE[kind] if kind else ACCENT
    return ui.Container(*children, accent_colour=disnake.Colour(colour))


def title(text: str) -> ui.TextDisplay:
    return ui.TextDisplay(f"## {text}")


def text(*lines: str) -> ui.TextDisplay:
    return ui.TextDisplay("\n".join(lines))


def line() -> ui.Separator:
    return ui.Separator()