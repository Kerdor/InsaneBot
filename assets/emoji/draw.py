"""Значки InsaneBot: белый знак, тёмный контур, алая тень со сдвигом.

Новый значок: добавить в icons и запустить (нужны cairosvg и pillow).
"""
import cairosvg, zipfile
from PIL import Image, ImageDraw, ImageFont

RED, WHITE, INK = "#e0243f", "#f6f3f4", "#15121a"

def S(d, w=15):   # линия
    return ("s", d, w)
def F(d):         # заливка
    return ("f", d, 0)
def circ(x, y, r):
    return f"M{x-r} {y}a{r} {r} 0 1 0 {2*r} 0a{r} {r} 0 1 0 {-2*r} 0Z"

body = F("M26 58H92Q100 58 100 66V104Q100 112 92 112H26Q18 112 18 104V66Q18 58 26 58Z")
eye = S("M10 62Q62 10 114 62Q62 114 10 62Z", 13)
person = lambda x: [F(circ(x, 36, 19)), F(f"M{x-32} 108C{x-32} 56 {x+32} 56 {x+32} 108Z")]
icons = {
    "lock":    [S("M37 62V42C37 8 81 8 81 42V62"), body],
    "unlock":  [S("M37 62V36C37 2 81 2 81 36"), body],
    "show":    [eye, F(circ(62, 62, 17))],
    "hide":    [eye, F(circ(62, 62, 17)), S("M22 106L102 18", 15)],
    "rename":  [F("M82 12L110 40L48 102L14 110L22 74Z")],
    "limit":   [F(circ(80, 36, 15)), F("M66 96C62 62 112 52 114 96Z"), *person(44)],
    "allow":   [*person(46), S("M78 46L91 59L112 30", 14)],
    "block":   [S(circ(62, 62, 48), 15), S("M29 29L95 95", 15)],
    "kick":    [S("M52 20H22V104H52", 14), S("M46 62H104M80 36L108 62L80 88", 15)],
    "mute":    [F("M14 46H34L64 18V106L34 78H14Z"), S("M78 44L112 80M112 44L78 80", 13)],
    "give":    [S("M16 40H100M78 18L104 40L78 62", 14), S("M108 86H24M46 64L20 86L46 108", 14)],
    "claim":   [F("M12 34L40 62L62 18L84 62L112 34L100 92H24Z"), S("M26 108H98", 12)],
    "presets": [F("M30 12H94Q102 12 102 20V112L62 86L22 112V20Q22 12 30 12Z")],
}

def layer(parts, color, dx=0, extra=0):
    out = []
    for kind, d, w in parts:
        if kind == "f":
            out.append(f'<path d="{d}" fill="{color}" stroke="{color}" stroke-width="{4+extra}"/>')
        else:
            out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w+extra}"/>')
    return f'<g transform="translate({dx} {dx})" stroke-linecap="round" stroke-linejoin="round">{"".join(out)}</g>'

for name, p in icons.items():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 132 132">'
           + layer(p, RED, 8) + layer(p, INK, 0, 7) + layer(p, WHITE) + "</svg>")
    cairosvg.svg2png(bytestring=svg.encode(), write_to=f"ib_{name}.png", output_width=128, output_height=128)

# превью: крупно и в размере кнопки, на тёмной и светлой теме
names = list(icons)
img = Image.new("RGB", (7*150, 2*170 + 2*110), "#242429")
d = ImageDraw.Draw(img); font = ImageFont.load_default(size=18)
for i, n in enumerate(names):
    x, y = i % 7 * 150, i // 7 * 170
    im = Image.open(f"ib_{n}.png")
    img.paste(im, (x+11, y+10), im)
    d.text((x+75, y+155), n, fill="#bbb", font=font, anchor="mm")
for row, (bg, btn) in enumerate((("#242429", "#36363d"), ("#ffffff", "#e6e6e9"))):
    top = 340 + row*110
    d.rectangle((0, top, 1050, top+110), fill=bg)
    for i, n in enumerate(names):
        x = 12 + i*79
        d.rounded_rectangle((x, top+33, x+68, top+77), 9, fill=btn)
        im = Image.open(f"ib_{n}.png").resize((26, 26), Image.LANCZOS)
        img.paste(im, (x+21, top+42), im)
img.save("preview.png")
with zipfile.ZipFile("ib_emoji.zip", "w") as z:
    for n in names: z.write(f"ib_{n}.png")