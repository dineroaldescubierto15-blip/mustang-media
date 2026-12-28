"""Genera un carrusel de notícies (1080x1350) a partir d'un JSON.

Ús: python scripts/news_carousel.py carousels/<nom>.json [--out out/carousels/<nom>]

Format del JSON (veure carousels/gtd-555.json):
{
  "slug": "gtd-555",
  "photo": "assets/photos/x.jpg" (opcional, portada), "photo_credit": "...",
  "source": "Ford sales data via Ford Authority (Dec 2026)",
  "slides": [
    {"type": "cover", "kicker": "NEWS", "title": "**555** Mustang GTDs ...", "sub": "..."},
    {"type": "big", "number": "555", "label": "...", "sub": "..."},
    {"type": "bars", "title": "...", "bars": [{"label": "2025", "value": 271}], "highlight": 1, "note": "..."},
    {"type": "text", "title": "...", "body": "..."},
    {"type": "specs", "title": "...", "items": [["815", "hp"], ...]},
    {"type": "cta", "question": "...", "cta": "...", "sources": ["..."]}
  ]
}
**paraula** ressalta en el color d'accent.
"""
import argparse
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "assets" / "fonts"
W, H = 1080, 1350
M = 84  # marge
BG = (12, 12, 14)
FG = (245, 245, 242)
MUTED = (150, 150, 155)
ACCENT = (230, 32, 40)
HANDLE = "@mustangemotion"


def font(name, size):
    return ImageFont.truetype(str(FONTS / name), size)


ANTON = lambda s: font("Anton-Regular.ttf", s)
BOLD = lambda s: font("Inter-Bold.otf", s)
BLACK = lambda s: font("Inter-Black.otf", s)
REG = lambda s: font("Inter-Regular.otf", s)


def tokens(text):
    """Separa en paraules amb marca d'accent segons **...**."""
    out, on = [], False
    for w in text.split():
        starts = w.startswith("**")
        hi = on or starts
        if w.count("**") % 2:
            on = not on
        out.append((w.replace("**", ""), hi))
    return out


def wrap(draw, text, f, width):
    lines, line = [], []
    for w, hi in tokens(text):
        test = " ".join(x for x, _ in line + [(w, hi)])
        if line and draw.textlength(test, font=f) > width:
            lines.append(line)
            line = []
        line.append((w, hi))
    if line:
        lines.append(line)
    return lines


def draw_rich(draw, xy, text, f, width, fill=FG, accent=ACCENT, spacing=1.08, upper=False):
    if upper:
        text = re.sub(r"(\*\*.+?\*\*)|([^*]+)", lambda m: (m.group(0)).upper(), text)
    x0, y = xy
    asc, desc = f.getmetrics()
    lh = int((asc + desc) * spacing) if f.path.find("Anton") < 0 else int(f.size * spacing * 1.18)
    space = draw.textlength(" ", font=f)
    for line in wrap(draw, text, f, width):
        x = x0
        for w, hi in line:
            draw.text((x, y), w, font=f, fill=accent if hi else fill)
            x += draw.textlength(w, font=f) + space
        y += lh
    return y


def fit_font(draw, text, maker, width, max_lines, start, minimum=40):
    size = start
    while size > minimum:
        f = maker(size)
        if len(wrap(draw, text, f, width)) <= max_lines:
            return f
        size -= 4
    return maker(minimum)


def chrome(img, idx, total, kicker="MUSTANG NEWS"):
    d = ImageDraw.Draw(img)
    # etiqueta
    f = BLACK(26)
    tw = d.textlength(kicker, font=f)
    d.rounded_rectangle((M, 70, M + tw + 36, 118), radius=6, fill=ACCENT)
    d.text((M + 18, 79), kicker, font=f, fill=FG)
    # comptador
    c = f"{idx}/{total}"
    d.text((W - M - d.textlength(c, font=BOLD(28)), 78), c, font=BOLD(28), fill=MUTED)
    # peu
    d.line((M, H - 120, W - M, H - 120), fill=(40, 40, 44), width=2)
    d.text((M, H - 92), HANDLE, font=BOLD(30), fill=FG)
    if idx < total:
        s = "SWIPE  →"
        d.text((W - M - d.textlength(s, font=BLACK(28)), H - 90), s, font=BLACK(28), fill=ACCENT)
    return d


def base():
    return Image.new("RGB", (W, H), BG)


def cover(s, spec, idx, total):
    img = base()
    photo = spec.get("photo")
    if photo:
        # foto a la meitat de dalt (les fotos de cotxes solen ser horitzontals) i fos cap al fons
        ph = int(spec.get("photo_height", 640))
        p = Image.open(ROOT / photo).convert("RGB")
        r = max(W / p.width, ph / p.height)
        p = p.resize((int(p.width * r), int(p.height * r)), Image.LANCZOS)
        fx = float(spec.get("photo_focus_x", 0.5))
        left = int(min(max(0, p.width * fx - W / 2), p.width - W))
        top = (p.height - ph) // 2
        img.paste(p.crop((left, top, left + W, top + ph)))
        fade = 340
        mask = Image.new("L", (W, H), 0)
        md = ImageDraw.Draw(mask)
        for y in range(ph - fade, H):
            md.line((0, y, W, y), fill=255 if y >= ph else int(255 * ((y - ph + fade) / fade) ** 1.6))
        md.rectangle((0, 0, W, 170), fill=110)  # una mica de fosc a dalt per a l'etiqueta
        img = Image.composite(Image.new("RGB", (W, H), BG), img, mask)
    else:
        d = ImageDraw.Draw(img)
        # franges de cursa de fons
        for i, x in enumerate((W - 330, W - 250)):
            d.polygon([(x, 0), (x + 56, 0), (x - 380, H), (x - 436, H)], fill=(28, 28, 32) if i else (22, 22, 26))
    d = chrome(img, idx, total, s.get("kicker", "MUSTANG NEWS"))
    f = fit_font(d, s["title"].upper(), ANTON, W - 2 * M, 4, 160 if photo else 148)
    lines = len(wrap(d, s["title"], f, W - 2 * M))
    title_h = int(f.size * 1.02 * 1.18) * lines
    sub_f = REG(38)
    sub_h = 0
    if s.get("sub"):
        sub_h = int(sum(sub_f.getmetrics()) * 1.25) * len(wrap(d, s["sub"], sub_f, W - 2 * M)) + 30
    y = H - 170 - title_h - sub_h
    if s.get("date") and not photo:
        d.text((M, y - 56), s["date"].upper(), font=BOLD(28), fill=MUTED)
    y = draw_rich(d, (M, y), s["title"], f, W - 2 * M, spacing=1.02, upper=True)
    if s.get("sub"):
        draw_rich(d, (M, y + 22), s["sub"], sub_f, W - 2 * M, fill=(210, 210, 210), spacing=1.25)
    if spec.get("photo_credit"):
        cf = REG(20)
        t = "Photo: " + spec["photo_credit"]
        d.text((W - M - d.textlength(t, font=cf), 132), t, font=cf, fill=(225, 225, 225))
    return img


def big(s, spec, idx, total):
    img = base()
    d = chrome(img, idx, total, s.get("kicker", "MUSTANG NEWS"))
    f = ANTON(420)
    num = s["number"]
    while d.textlength(num, font=f) > W - 2 * M:
        f = ANTON(f.size - 20)
    bb = d.textbbox((0, 0), num, font=f)
    y = 300
    d.text((M - bb[0], y - bb[1]), num, font=f, fill=ACCENT)
    y += bb[3] - bb[1] + 50
    y = draw_rich(d, (M, y), s["label"], BLACK(62), W - 2 * M, spacing=1.1)
    if s.get("sub"):
        draw_rich(d, (M, y + 24), s["sub"], REG(38), W - 2 * M, fill=(200, 200, 200), spacing=1.3)
    return img


def bars(s, spec, idx, total):
    img = base()
    d = chrome(img, idx, total, s.get("kicker", "MUSTANG NEWS"))
    y = draw_rich(d, (M, 190), s["title"], BLACK(58), W - 2 * M, spacing=1.1)
    data = s["bars"]
    hi = s.get("highlight", len(data) - 1)
    top, bottom = y + 190, H - 300
    vmax = max(b["value"] for b in data)
    n = len(data)
    gap = 60
    bw = (W - 2 * M - gap * (n - 1)) / n
    for i, b in enumerate(data):
        x = M + i * (bw + gap)
        h = (bottom - top) * b["value"] / vmax
        col = ACCENT if i == hi else (70, 70, 76)
        d.rectangle((x, bottom - h, x + bw, bottom), fill=col)
        v = f'{b["value"]:,}' if isinstance(b["value"], int) else str(b["value"])
        vf = ANTON(96)
        d.text((x + (bw - d.textlength(v, font=vf)) / 2, bottom - h - 130), v, font=vf, fill=FG)
        lf = BOLD(34)
        d.text((x + (bw - d.textlength(b["label"], font=lf)) / 2, bottom + 22), b["label"], font=lf, fill=MUTED)
    if s.get("note"):
        draw_rich(d, (M, bottom + 90), s["note"], REG(32), W - 2 * M, fill=(200, 200, 200), spacing=1.25)
    return img


def text(s, spec, idx, total):
    img = base()
    d = chrome(img, idx, total, s.get("kicker", "MUSTANG NEWS"))
    y = draw_rich(d, (M, 230), s["title"], ANTON(110), W - 2 * M, spacing=1.02, upper=True)
    d.rectangle((M, y + 40, M + 120, y + 50), fill=ACCENT)
    y += 100
    for para in s["body"].split("\n"):
        y = draw_rich(d, (M, y), para, REG(42), W - 2 * M, fill=(220, 220, 220), spacing=1.35) + 26
    return img


def specs(s, spec, idx, total):
    img = base()
    d = chrome(img, idx, total, s.get("kicker", "MUSTANG NEWS"))
    y = draw_rich(d, (M, 190), s["title"], BLACK(58), W - 2 * M, spacing=1.1) + 50
    items = s["items"]
    cols = 2
    cw = (W - 2 * M - 40) / cols
    rows = (len(items) + 1) // cols
    ch = min(300, (H - 200 - y) / rows)
    for i, (v, l) in enumerate(items):
        x = M + (i % cols) * (cw + 40)
        yy = y + (i // cols) * ch
        d.rounded_rectangle((x, yy, x + cw, yy + ch - 30), radius=18, fill=(24, 24, 28))
        lab_y = yy + min(172, ch - 30 - 50)  # amb moltes caselles, l'etiqueta puja perquè quedi dins
        vf = ANTON(min(104, int((lab_y - yy - 30) / 1.2)))
        while d.textlength(v, font=vf) > cw - 60:
            vf = ANTON(vf.size - 6)
        d.text((x + 30, yy + 18), v, font=vf, fill=ACCENT if i == 0 else FG)
        draw_rich(d, (x + 30, lab_y), l, BOLD(28), cw - 60, fill=MUTED, spacing=1.15)
    return img


def cta(s, spec, idx, total):
    img = base()
    d = chrome(img, idx, total, s.get("kicker", "MUSTANG NEWS"))
    y = draw_rich(d, (M, 220), s["question"], ANTON(116), W - 2 * M, spacing=1.02, upper=True)
    y += 50
    if s.get("cta"):
        y = draw_rich(d, (M, y), s["cta"], BOLD(44), W - 2 * M, spacing=1.3) + 20
    src = s.get("sources") or [spec.get("source")]
    sf = REG(26)
    yy = H - 170 - 40 * len(src)
    d.text((M, yy - 44), "SOURCES", font=BLACK(24), fill=MUTED)
    for line in src:
        d.text((M, yy), line, font=sf, fill=MUTED)
        yy += 40
    return img


RENDER = {"cover": cover, "big": big, "bars": bars, "text": text, "specs": specs, "cta": cta}


def build(spec_path, out_dir=None):
    spec = json.loads(Path(spec_path).read_text())
    out = Path(out_dir or ROOT / "out" / "carousels" / spec["slug"])
    out.mkdir(parents=True, exist_ok=True)
    total = len(spec["slides"])
    paths = []
    for i, s in enumerate(spec["slides"], 1):
        img = RENDER[s["type"]](s, spec, i, total)
        p = out / f"{i:02d}.jpg"
        img.save(p, quality=93, subsampling=0)
        paths.append(p)
    return paths


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--out")
    a = ap.parse_args()
    for p in build(a.spec, a.out):
        print(p)
