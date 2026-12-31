"""Карточка профиля картинкой (Pillow). Только рисование: данные приходят готовыми.

Три стиля (постер, панель, минимализм) и набор цветов. Шрифты лежат в assets/fonts,
чтобы карточка выглядела одинаково на любом компьютере и хостинге.
"""
import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = Path(__file__).resolve().parents[2] / "assets" / "fonts"
W, H = 1000, 420

STYLES = {"poster": "Постер", "panel": "Панель", "minimal": "Минимализм"}
COLORS = {  # ключ: (название, цвет)
    "red": ("Алый", (224, 32, 58)),
    "violet": ("Фиолетовый", (124, 77, 230)),
    "blue": ("Синий", (38, 112, 224)),
    "green": ("Зелёный", (24, 145, 92)),
    "gold": ("Золотой", (190, 134, 18)),
    "pink": ("Розовый", (214, 56, 140)),
}
DEFAULT_STYLE, DEFAULT_COLOR = "poster", "red"

WHITE, GREY, TRACK = (245, 245, 247), (152, 152, 164), (58, 58, 66)
BG, BLOCK = (18, 18, 22), (34, 34, 40)


@dataclass
class CardData:
    name: str
    joined: str  # "с января 2025" или пусто
    level: int
    have: int  # XP на этом уровне
    need: int  # XP до следующего
    voice: str  # "42 ч"
    messages: str  # "1 284"
    rank: str  # "#3" или "—"


def font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")), size)


def clean_name(name: str, fallback: str) -> str:
    """Убирает символы, которых нет в шрифте: иначе вместо них квадратики."""
    probe = font(32)
    missing = bytes(probe.getmask("\U000FFFFD"))

    def known(char: str) -> bool:
        if char == " ":
            return True
        mask = probe.getmask(char)
        return mask.getbbox() is not None and bytes(mask) != missing

    return " ".join("".join(c for c in name if known(c)).split()) or fallback


def _fit(d, text: str, size: int, width: int) -> tuple[str, ImageFont.FreeTypeFont]:
    """Уменьшает шрифт, а если не помогло, обрезает текст."""
    while size > 26 and d.textlength(text, font(size)) > width:
        size -= 2
    f = font(size)
    if d.textlength(text, f) > width:
        while text and d.textlength(text + "…", f) > width:
            text = text[:-1]
        text += "…"
    return text, f


def _name(d, xy, text, size, width, accent, anchor="la"):
    text, f = _fit(d, text, size, width)
    d.text((xy[0] + 3, xy[1] + 3), text, font=f, fill=accent, anchor=anchor)
    d.text(xy, text, font=f, fill=WHITE, anchor=anchor)


def _bar(d, x, y, w, h, data: CardData, accent):
    d.rounded_rectangle((x, y, x + w, y + h), h // 2, fill=TRACK)
    filled = int(w * min(1, data.have / data.need))
    if filled:
        d.rounded_rectangle((x, y, x + max(filled, h), y + h), h // 2, fill=accent)


def _avatar(img, avatar, x, y, size, accent, circle=True):
    d = ImageDraw.Draw(img)

    def shape(draw, box, fill):
        if circle:
            draw.ellipse(box, fill=fill)
        else:
            draw.rounded_rectangle(box, 26, fill=fill)

    shape(d, (x + 3, y + 3, x + size + 10, y + size + 10), accent)
    shape(d, (x - 4, y - 4, x + size + 3, y + size + 3), WHITE)
    mask = Image.new("L", (size * 4, size * 4), 0)  # в 4 раза крупнее: гладкий край
    shape(ImageDraw.Draw(mask), (0, 0, size * 4 - 1, size * 4 - 1), 255)
    img.paste(avatar.resize((size, size), Image.LANCZOS), (x, y), mask.resize((size, size), Image.LANCZOS))


def _poster(data, avatar, accent):
    img = Image.new("RGB", (W, H), (14, 14, 17))
    d = ImageDraw.Draw(img)
    dark = tuple(c // 2 for c in accent)
    d.polygon([(640, 0), (W, 0), (W, H), (500, H)], fill=dark)
    d.polygon([(690, 0), (W, 0), (W, H), (550, H)], fill=accent)
    d.text((800, 70), "УРОВЕНЬ", font=font(30), fill=WHITE, anchor="mm")
    big = font(170 if data.level < 100 else 130)
    d.text((808, 208), str(data.level), font=big, fill=tuple(c // 3 for c in accent), anchor="mm")
    d.text((800, 200), str(data.level), font=big, fill=WHITE, anchor="mm")
    d.text((800, 340), f"{data.rank} в топе", font=font(34), fill=WHITE, anchor="mm")
    _avatar(img, avatar, 45, 40, 130, accent, circle=False)
    _name(d, (205, 60), data.name, 48, 370, accent)
    d.text((205, 128), data.joined, font=font(24, False), fill=GREY)
    for x, value, label in ((45, data.voice, "В голосе"), (275, data.messages, "Сообщений")):
        value, f = _fit(d, value, 48, 215)
        d.text((x, 210), value, font=f, fill=WHITE)
        d.text((x, 275), label, font=font(23, False), fill=GREY)
    _bar(d, 45, 340, 500, 20, data, accent)
    d.text((45, 375), f"{data.have} / {data.need} XP", font=font(22, False), fill=GREY)
    return img


def _panel(data, avatar, accent):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    _avatar(img, avatar, 45, 45, 180, accent)
    _name(d, (270, 55), data.name, 54, 680, accent)
    d.text((270, 130), data.joined, font=font(26, False), fill=GREY)
    d.text((270, 180), f"Уровень {data.level}", font=font(32), fill=WHITE)
    d.text((950, 184), f"{data.have} / {data.need} XP", font=font(26, False), fill=GREY, anchor="ra")
    _bar(d, 270, 230, 680, 24, data, accent)
    stats = ((data.voice, "В голосе"), (data.messages, "Сообщений"), (data.rank, "Место в топе"))
    for i, (value, label) in enumerate(stats):
        x = 45 + i * 308
        d.rounded_rectangle((x, 285, x + 290, 385), 18, fill=BLOCK)
        value, f = _fit(d, value, 36, 270)
        d.text((x + 145, 315), value, font=f, fill=WHITE, anchor="mm")
        d.text((x + 145, 360), label, font=font(22, False), fill=GREY, anchor="mm")
    return img


def _minimal(data, avatar, accent):
    back = avatar.resize((W, W), Image.LANCZOS).crop((0, 290, W, 290 + H))
    img = Image.blend(back.filter(ImageFilter.GaussianBlur(18)), Image.new("RGB", (W, H), (8, 8, 10)), 0.72)
    d = ImageDraw.Draw(img)
    _avatar(img, avatar, 420, 30, 150, accent)
    _name(d, (500, 225), data.name, 46, 900, accent, anchor="mm")
    d.text((500, 275), f"уровень {data.level}  ·  {data.rank} в топе", font=font(27, False),
           fill=(205, 205, 212), anchor="mm")
    _bar(d, 200, 310, 600, 14, data, accent)
    d.text((500, 370), f"{data.voice} в голосе   ·   сообщений: {data.messages}", font=font(30),
           fill=WHITE, anchor="mm")
    return img


def render(data: CardData, avatar_bytes: bytes, style: str, color: str) -> io.BytesIO:
    """PNG в памяти. Вызывать через asyncio.to_thread: рисование занимает время."""
    avatar = Image.open(io.BytesIO(avatar_bytes)).convert("RGB")
    draw = {"poster": _poster, "panel": _panel, "minimal": _minimal}.get(style, _poster)
    accent = COLORS.get(color, COLORS[DEFAULT_COLOR])[1]
    buffer = io.BytesIO()
    draw(data, avatar, accent).save(buffer, "PNG")
    buffer.seek(0)
    return buffer
