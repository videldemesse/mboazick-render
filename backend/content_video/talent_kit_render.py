"""MBOAZICK Talent : kit de vote d'un candidat (visuels « Votez pour moi » et images du clip vertical).

Pillow seul, aucune IA : utilisé par le site (visuels, mis en cache) et par la machine GitHub (clip).

spec : {artist, number ("047"), country, song, round_label ("Tour 1 · Qualifications"), season ("Saison 1"),
        short ("mboazick.com/talent/047"), sponsor: {enabled, name, text, address} | None}
photo : octets de la photo (ou None) ; sponsor_logo : octets du logo (ou None).
"""
from __future__ import annotations

import io
from typing import Optional

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from content_video.lyrics_render import _logo_rgba
from content_video.render import FONT_B, FONT_M, GOLD, GREEN, _clean, _font

W, H = 1080, 1920
WHITE = (255, 255, 255, 255)
SOFT = (225, 225, 225, 255)
GREY = (170, 170, 170, 255)
INK = (10, 10, 10, 255)
GREEN_A, GOLD_A = (*GREEN, 255), (*GOLD, 255)


# ------------------------------------------------------------------ outils
def _open(data: Optional[bytes]) -> Optional[Image.Image]:
    if not data:
        return None
    try:
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im)
        return im.convert("RGB")
    except Exception:  # noqa: BLE001 — image illisible : on fait sans
        return None


def _wrap(d, text, font, max_w, max_lines):
    words, rows, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if d.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            rows.append(cur)
            cur = w
    if cur:
        rows.append(cur)
    return rows if len(rows) <= max_lines and all(d.textlength(r, font=font) <= max_w for r in rows) else None


def _fit(d, text, path, max_w, size, minimum, max_lines=1):
    text = _clean(text)
    while size > minimum:
        f = _font(path, size)
        rows = _wrap(d, text, f, max_w, max_lines)
        if rows:
            return f, rows
        size -= 4
    f = _font(path, minimum)
    rows = _wrap(d, text, f, max_w, 99) or [text]
    rows = rows[:max_lines]
    while rows and d.textlength(rows[-1], font=f) > max_w and len(rows[-1]) > 4:   # coupe propre « … »
        rows[-1] = rows[-1][:-2].rstrip() + "…"
    return f, rows


def _text_c(d, rows, font, cx, y, fill, gap=1.16, stroke=0):
    lh = int(font.size * gap)
    for i, r in enumerate(rows):
        w = d.textlength(r, font=font)
        d.text((cx - w / 2, y + i * lh), r, font=font, fill=fill,
               stroke_width=stroke, stroke_fill=(0, 0, 0, 180))
    return y + len(rows) * lh


def _text_l(d, rows, font, x, y, fill, gap=1.14):
    lh = int(font.size * gap)
    for i, r in enumerate(rows):
        d.text((x, y + i * lh), r, font=font, fill=fill)
    return y + len(rows) * lh


def _pill(d, text, font, cx, y, fill, color, pad_x=30, pad_y=12, left=None):
    tw = d.textlength(text, font=font)
    h = int(font.size * 1.25) + 2 * pad_y
    x0 = left if left is not None else cx - tw / 2 - pad_x
    d.rounded_rectangle((x0, y, x0 + tw + 2 * pad_x, y + h), h // 2, fill=fill)
    d.text((x0 + pad_x, y + pad_y - font.size * 0.05), text, font=font, fill=color)
    return y + h


def _backdrop(photo: Optional[Image.Image], size) -> Image.Image:
    """Fond : la photo floutée et assombrie (ou un dégradé vert sombre)."""
    w, h = size
    if photo is not None:
        bg = ImageOps.fit(photo, (w // 4, h // 4), Image.LANCZOS).filter(ImageFilter.GaussianBlur(10))
        bg = bg.resize((w, h), Image.LANCZOS).convert("RGBA")
        bg.alpha_composite(Image.new("RGBA", (w, h), (0, 0, 0, 165)))
    else:
        bg = Image.new("RGBA", (w, h), (8, 14, 11, 255))
    # léger dégradé : plus sombre en bas pour la lisibilité
    grad = Image.linear_gradient("L").resize((w, h))
    bg.alpha_composite(Image.merge("RGBA", (Image.new("L", (w, h), 0),) * 3 + (grad.point(lambda v: int(v * 0.75)),)))
    return bg


def _rounded_photo(photo: Optional[Image.Image], side: int, radius: int, ring: int = 8) -> Image.Image:
    out = Image.new("RGBA", (side + 2 * ring, side + 2 * ring), (0, 0, 0, 0))
    d = ImageDraw.Draw(out)
    d.rounded_rectangle((0, 0, out.width - 1, out.height - 1), radius + ring, fill=GREEN_A)
    if photo is not None:
        im = ImageOps.fit(photo, (side, side), Image.LANCZOS).convert("RGBA")
    else:
        im = Image.new("RGBA", (side, side), (22, 22, 22, 255))
        lg = _logo_rgba(int(side * 0.7))
        im.alpha_composite(lg, ((side - lg.width) // 2, (side - lg.height) // 2))
    mask = Image.new("L", (side, side), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side - 1, side - 1), radius, fill=255)
    out.paste(im, (ring, ring), mask)
    return out


def _brand(d, canvas, cx, y, logo_w, season):
    lg = _logo_rgba(logo_w)
    canvas.alpha_composite(lg, (int(cx - lg.width / 2), y))
    y += lg.height + 6
    kicker = "TALENT" + (f"  ·  {season.upper()}" if season else "")
    f = _font(FONT_B, max(24, logo_w // 9))
    return _text_c(d, [kicker], f, cx, y, GOLD_A, gap=1.1)


def _sponsor_strip(canvas, d, sponsor, logo: Optional[Image.Image], cx, y, max_w, size=30):
    """Petite mention en pied : [logo] Sponsor de l'édition · Nom."""
    if not sponsor or not sponsor.get("enabled"):
        return y
    f = _font(FONT_M, size)
    label = f"Sponsor de l'édition · {_clean(sponsor.get('name') or '')}".rstrip(" ·")
    tw = d.textlength(label, font=f)
    lg = None
    if logo is not None:
        lh = int(size * 1.6)
        lg = _logo_card(logo, int(lh * 3.2), lh, pad=6)
    total = tw + ((lg.width + 16) if lg else 0)
    if total > max_w:
        f = _font(FONT_M, int(size * max_w / total))
        tw = d.textlength(label, font=f)
        total = tw + ((lg.width + 16) if lg else 0)
    x = cx - total / 2
    if lg:
        canvas.alpha_composite(lg, (int(x), int(y)))
        x += lg.width + 16
        d.text((x, y + (lg.height - f.size * 1.2) / 2), label, font=f, fill=SOFT)
        return y + lg.height
    d.text((x, y), label, font=f, fill=SOFT)
    return y + int(f.size * 1.3)


def _logo_card(logo: Image.Image, max_w: int, max_h: int, pad: int = 18) -> Image.Image:
    """Logo du sponsor posé sur une carte blanche arrondie (lisible quelles que soient ses couleurs)."""
    lg = logo.copy()
    lg.thumbnail((max_w - 2 * pad, max_h - 2 * pad), Image.LANCZOS)
    card = Image.new("RGBA", (lg.width + 2 * pad, lg.height + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(card).rounded_rectangle((0, 0, card.width - 1, card.height - 1), min(28, card.height // 3), fill=WHITE)
    card.alpha_composite(lg.convert("RGBA"), (pad, pad))
    return card


def _open_logo(data: Optional[bytes]) -> Optional[Image.Image]:
    if not data:
        return None
    try:
        return ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGBA")
    except Exception:  # noqa: BLE001
        return None


def _jpeg(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=88, optimize=True, progressive=True)
    return buf.getvalue()


# ------------------------------------------------------------------ visuels
def story(spec: dict, photo: Optional[bytes], sponsor_logo: Optional[bytes] = None) -> bytes:
    """Visuel 1080 × 1920 (statut WhatsApp, story)."""
    ph, slogo = _open(photo), _open_logo(sponsor_logo)
    c = _backdrop(ph, (W, H))
    d = ImageDraw.Draw(c)
    cx = W / 2
    y = _brand(d, c, cx, 70, 330, spec.get("season") or "")
    if spec.get("round_label"):
        y = _pill(d, spec["round_label"], _font(FONT_M, 32), cx, y + 22, (0, 0, 0, 150), WHITE)
    side = 700
    card = _rounded_photo(ph, side, 46)
    py = int(y + 40)
    c.alpha_composite(card, (int(cx - card.width / 2), py))
    # badge du numéro, à cheval sur le bas de la photo
    nf = _font(FONT_B, 76)
    label = f"N° {spec['number']}"
    tw = d.textlength(label, font=nf)
    by = py + card.height - 70
    d.rounded_rectangle((cx - tw / 2 - 40, by, cx + tw / 2 + 40, by + 118), 59, fill=GOLD_A, outline=INK, width=6)
    d.text((cx - tw / 2, by + 10), label, font=nf, fill=INK)
    y = by + 150
    f, rows = _fit(d, spec.get("artist") or "", FONT_B, W - 140, 92, 52, 2)
    y = _text_c(d, rows, f, cx, y, WHITE, gap=1.08)
    meta = " · ".join(x for x in (_clean(spec.get("country") or ""),) if x)
    if spec.get("song"):
        f, rows = _fit(d, f"« {spec['song']} »", FONT_M, W - 160, 44, 30, 1)
        y = _text_c(d, rows, f, cx, y + 8, GOLD_A)
    if meta:
        y = _text_c(d, [meta], _font(FONT_M, 36), cx, y + 4, GREY)
    # appel au vote
    y = max(y + 40, H - 470)
    d.rounded_rectangle((70, y, W - 70, y + 300), 44, fill=(0, 0, 0, 175), outline=GREEN_A, width=4)
    f, rows = _fit(d, f"VOTEZ {spec['number']}", FONT_B, W - 220, 120, 80, 1)
    yy = _text_c(d, rows, f, cx, y + 26, GREEN_A, gap=1.05)
    f, rows = _fit(d, f"sur {spec['short']}", FONT_B, W - 220, 50, 30, 1)
    yy = _text_c(d, rows, f, cx, yy + 2, WHITE)
    _text_c(d, ["1 vote gratuit par compte"], _font(FONT_M, 34), cx, yy + 10, SOFT)
    _sponsor_strip(c, d, spec.get("sponsor"), slogo, cx, H - 120, W - 160, 30)
    return _jpeg(c)


def square(spec: dict, photo: Optional[bytes], sponsor_logo: Optional[bytes] = None) -> bytes:
    """Visuel 1080 × 1080 (publication Facebook, Instagram)."""
    S = 1080
    ph, slogo = _open(photo), _open_logo(sponsor_logo)
    c = _backdrop(ph, (S, S))
    d = ImageDraw.Draw(c)
    lg = _logo_rgba(250)
    c.alpha_composite(lg, (70, 60))
    kicker = "TALENT" + (f"  ·  {(spec.get('season') or '').upper()}" if spec.get("season") else "")
    d.text((70, 60 + lg.height + 4), kicker, font=_font(FONT_B, 28), fill=GOLD_A)
    if spec.get("round_label"):
        f = _font(FONT_M, 28)
        tw = d.textlength(spec["round_label"], font=f)
        _pill(d, spec["round_label"], f, 0, 72, (0, 0, 0, 150), WHITE, pad_x=24, left=S - 70 - tw - 48)
    side = 430
    card = _rounded_photo(ph, side, 36, ring=7)
    px, py = 70, 250
    c.alpha_composite(card, (px, py))
    nf = _font(FONT_B, 54)
    label = f"N° {spec['number']}"
    tw = d.textlength(label, font=nf)
    bx, by = px + card.width / 2 - tw / 2 - 28, py + card.height - 50
    d.rounded_rectangle((bx, by, bx + tw + 56, by + 88), 44, fill=GOLD_A, outline=INK, width=5)
    d.text((bx + 28, by + 8), label, font=nf, fill=INK)
    # colonne de droite
    x0, maxw = px + card.width + 50, S - (px + card.width + 50) - 60
    f, rows = _fit(d, spec.get("artist") or "", FONT_B, maxw, 70, 40, 3)
    y = _text_l(d, rows, f, x0, py + 20, WHITE, gap=1.06)
    if spec.get("song"):
        f, rows = _fit(d, f"« {spec['song']} »", FONT_M, maxw, 36, 26, 2)
        y = _text_l(d, rows, f, x0, y + 14, GOLD_A)
    if spec.get("country"):
        f, rows = _fit(d, spec["country"], FONT_M, maxw, 32, 24, 1)
        y = _text_l(d, rows, f, x0, y + 10, GREY)
    # bandeau d'appel au vote
    y = 770
    d.rounded_rectangle((70, y, S - 70, y + 190), 36, fill=(0, 0, 0, 175), outline=GREEN_A, width=4)
    f, rows = _fit(d, f"VOTEZ {spec['number']} sur {spec['short']}", FONT_B, S - 200, 54, 30, 1)
    yy = _text_c(d, rows, f, S / 2, y + 34, GREEN_A)
    _text_c(d, ["1 vote gratuit par compte"], _font(FONT_M, 32), S / 2, yy + 14, SOFT)
    _sponsor_strip(c, d, spec.get("sponsor"), slogo, S / 2, S - 92, S - 160, 26)
    return _jpeg(c)


# ------------------------------------------------------------------ images du clip (1080 × 1920)
def clip_title_card(spec: dict) -> Image.Image:
    """0 → 2 s : « MBOAZICK Talent · Saison 1 »."""
    c = Image.new("RGBA", (W, H), (6, 10, 8, 255))
    d = ImageDraw.Draw(c)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((W * 0.1, H * 0.28, W * 0.9, H * 0.62), fill=(*GREEN, 70))
    c.alpha_composite(glow.filter(ImageFilter.GaussianBlur(120)))
    lg = _logo_rgba(620)
    y = int(H * 0.36)
    c.alpha_composite(lg, ((W - lg.width) // 2, y))
    y += lg.height + 20
    y = _text_c(d, ["TALENT"], _font(FONT_B, 92), W / 2, y, GOLD_A, gap=1.05)
    if spec.get("season"):
        y = _text_c(d, [spec["season"]], _font(FONT_M, 56), W / 2, y + 6, WHITE)
    if spec.get("round_label"):
        _pill(d, spec["round_label"], _font(FONT_M, 38), W / 2, y + 40, (24, 52, 38, 255), WHITE)
    return c


def clip_background(photo: Optional[bytes], scale: float = 1.0) -> Image.Image:
    """2 → 22 s : décor qui zoome lentement (photo nette au centre, floutée derrière)."""
    w, h = int(W * scale), int(H * scale)
    ph = _open(photo)
    c = _backdrop(ph, (w, h))
    side = int(860 * scale)
    card = _rounded_photo(ph, side, int(54 * scale), ring=int(8 * scale))
    c.alpha_composite(card, ((w - card.width) // 2, int(h * 0.2)))
    return c.convert("RGB")


def clip_overlay(spec: dict) -> Image.Image:
    """Calque fixe du 2 → 22 s : logo en haut, nom, numéro et pays en bas."""
    c = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    _brand(d, c, W / 2, 60, 280, spec.get("season") or "")
    shade = Image.linear_gradient("L").resize((W, 760)).point(lambda v: int(v * 0.9))
    band = Image.new("RGBA", (W, 760), (0, 0, 0, 255))
    band.putalpha(shade)
    c.alpha_composite(band, (0, H - 760))
    y = H - 560
    nf = _font(FONT_B, 70)
    label = f"N° {spec['number']}"
    tw = d.textlength(label, font=nf)
    d.rounded_rectangle((W / 2 - tw / 2 - 36, y, W / 2 + tw / 2 + 36, y + 108), 54, fill=GOLD_A)
    d.text((W / 2 - tw / 2, y + 10), label, font=nf, fill=INK)
    f, rows = _fit(d, spec.get("artist") or "", FONT_B, W - 120, 96, 56, 2)
    y = _text_c(d, rows, f, W / 2, y + 140, WHITE, gap=1.06, stroke=2)
    sub = " · ".join(x for x in (spec.get("country") or "", f"« {spec['song']} »" if spec.get("song") else "") if x)
    if sub:
        f, rows = _fit(d, sub, FONT_M, W - 140, 42, 28, 2)
        _text_c(d, rows, f, W / 2, y + 10, SOFT, stroke=2)
    return c


def clip_vote_card(spec: dict, photo: Optional[bytes]) -> Image.Image:
    """22 → 26 s : « Votez 047 », lien court, « 1 vote gratuit par compte »."""
    ph = _open(photo)
    c = _backdrop(ph, (W, H))
    c.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, 90)))
    d = ImageDraw.Draw(c)
    card = _rounded_photo(ph, 380, 40, ring=7)
    c.alpha_composite(card, ((W - card.width) // 2, 300))
    y = 300 + card.height + 40
    f, rows = _fit(d, spec.get("artist") or "", FONT_B, W - 140, 64, 40, 1)
    y = _text_c(d, rows, f, W / 2, y, WHITE)
    y += 70
    y = _text_c(d, ["VOTEZ"], _font(FONT_B, 110), W / 2, y, WHITE, gap=1.0)
    y = _text_c(d, [spec["number"]], _font(FONT_B, 300), W / 2, y - 30, GREEN_A, gap=1.0)
    f, rows = _fit(d, spec["short"], FONT_B, W - 140, 60, 34, 1)
    yy = y + 50
    tw = d.textlength(rows[0], font=f)
    d.rounded_rectangle((W / 2 - tw / 2 - 40, yy, W / 2 + tw / 2 + 40, yy + f.size * 1.25 + 36), 40, fill=WHITE)
    d.text((W / 2 - tw / 2, yy + 14), rows[0], font=f, fill=INK)
    yy += f.size * 1.25 + 80
    _text_c(d, ["1 vote gratuit par compte"], _font(FONT_M, 48), W / 2, yy, GOLD_A)
    return c


def clip_sponsor_card(spec: dict, sponsor_logo: Optional[bytes]) -> Image.Image:
    """26 → 30 s : carton du sponsor de l'édition."""
    sp = spec.get("sponsor") or {}
    c = Image.new("RGBA", (W, H), (12, 12, 12, 255))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((W * 0.05, H * 0.22, W * 0.95, H * 0.6), fill=(255, 255, 255, 26))
    c.alpha_composite(glow.filter(ImageFilter.GaussianBlur(140)))
    d = ImageDraw.Draw(c)
    y = int(H * 0.2)
    y = _text_c(d, ["SPONSOR DE L'ÉDITION"], _font(FONT_B, 40), W / 2, y, GOLD_A)
    y += 60
    logo = _open_logo(sponsor_logo)
    if logo is not None:
        card = _logo_card(logo, 760, 420, pad=40)
        c.alpha_composite(card, ((W - card.width) // 2, y))
        y += card.height + 60
    else:
        f, rows = _fit(d, sp.get("name") or "", FONT_B, W - 140, 120, 60, 2)
        y = _text_c(d, rows, f, W / 2, y, WHITE, gap=1.05) + 40
    if sp.get("text"):
        f, rows = _fit(d, sp["text"], FONT_M, W - 160, 50, 34, 5)
        y = _text_c(d, rows, f, W / 2, y, SOFT, gap=1.3) + 40
    if sp.get("address"):
        f, rows = _fit(d, sp["address"], FONT_B, W - 200, 58, 34, 1)
        tw = d.textlength(rows[0], font=f)
        d.rounded_rectangle((W / 2 - tw / 2 - 40, y, W / 2 + tw / 2 + 40, y + f.size * 1.25 + 36), 40, fill=GREEN_A)
        d.text((W / 2 - tw / 2, y + 14), rows[0], font=f, fill=INK)
    lg = _logo_rgba(240)
    c.alpha_composite(lg, ((W - lg.width) // 2, H - 220))
    return c
