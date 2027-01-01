"""MBOAZICK Talent : images des vidéos automatiques « Classement du jour » et « Les candidats de [pays] » (1080 × 1920).

Pillow seul. Toutes les images portent la mention « provisoire » pour le classement (décision du 1er déc. 2026).
spec « ranking » : {round_label, day_n, days_left, top: [row], gate: [row], qualify, riser: row|None, short, sponsor}
spec « country » : {label (« du Cameroun »), ep_index, ep_total, candidates: [row], short, sponsor}
row : {entry_id, rank, number, name, country, city, move (int|None), gain}
photos : {entry_id: octets|None}
"""
from __future__ import annotations

from typing import Optional

from PIL import Image, ImageDraw, ImageFilter

from content_video import talent_kit_render as K
from content_video.lyrics_render import _logo_rgba
from content_video.render import FONT_B, FONT_M, _font

W, H = K.W, K.H
WHITE, SOFT, GREY, INK = K.WHITE, K.SOFT, K.GREY, K.INK
GREEN_A, GOLD_A = K.GREEN_A, K.GOLD_A
RED_A = (255, 77, 109, 255)
BG = (7, 11, 9, 255)


def _base(glow=(0, 217, 126)) -> Image.Image:
    c = Image.new("RGBA", (W, H), BG)
    g = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(g).ellipse((-200, -300, W + 200, 700), fill=(*glow, 60))
    c.alpha_composite(g.filter(ImageFilter.GaussianBlur(160)))
    return c


def _header(c: Image.Image, d: ImageDraw.ImageDraw, kicker: str, provisional: bool) -> int:
    """Logo + « TALENT » + bandeau « CLASSEMENT PROVISOIRE » (toujours visible)."""
    lg = _logo_rgba(230)
    c.alpha_composite(lg, (60, 50))
    d.text((60, 50 + lg.height + 2), "TALENT", font=_font(FONT_B, 30), fill=GOLD_A)
    if provisional:
        f = _font(FONT_B, 30)
        t = "CLASSEMENT PROVISOIRE"
        tw = d.textlength(t, font=f)
        d.rounded_rectangle((W - 60 - tw - 44, 62, W - 60, 62 + 58), 29, fill=RED_A)  # opaque : peint directement
        d.text((W - 60 - tw - 22, 70), t, font=f, fill=WHITE)
    if kicker:
        f = _font(FONT_M, 30)
        tw = d.textlength(kicker, font=f)
        d.text((W - 60 - tw, 140), kicker, font=f, fill=SOFT)
    return 50 + lg.height + 60


def _panel(c: Image.Image, box, radius, fill, outline=None, width=0):
    """Rectangle arrondi translucide (composé, pas peint : sinon la transparence devient du blanc)."""
    layer = Image.new("RGBA", c.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(box, radius, fill=fill, outline=outline, width=width)
    c.alpha_composite(layer)


def _tri(d, x, y, size, up, color):
    if up:
        d.polygon([(x, y + size), (x + size, y + size), (x + size / 2, y)], fill=color)
    else:
        d.polygon([(x, y), (x + size, y), (x + size / 2, y + size)], fill=color)


def _avatar(photo: Optional[bytes], side: int, ring: int = 4) -> Image.Image:
    ph = K._open(photo)
    return K._rounded_photo(ph, side, side // 2, ring=ring)


def _move_badge(d, x, y, move, size=34):
    """Progression depuis la veille, alignée à droite sur x : triangle + nombre, ou « = »."""
    if move is None:
        return
    f = _font(FONT_B, size)
    if move == 0:
        tw = d.textlength("=", font=f)
        d.text((x - tw, y), "=", font=f, fill=GREY)
        return
    col = GREEN_A if move > 0 else RED_A
    txt = str(abs(move))
    tw = d.textlength(txt, font=f)
    d.text((x - tw, y), txt, font=f, fill=col)
    t = int(size * 0.62)
    _tri(d, x - tw - t - 10, y + size * 0.32, t, move > 0, col)


def _row(c, d, y, r: dict, photo: Optional[bytes], h=132, highlight=False, dim=False, show_move=True):
    x0, x1 = 50, W - 50
    fill = (255, 200, 61, 46) if highlight else (255, 255, 255, 16)
    _panel(c, (x0, y, x1, y + h - 14), 28, fill, outline=GOLD_A if highlight else None, width=3)
    rank_f = _font(FONT_B, 58)
    rk = str(r.get("rank") or "")
    col = GOLD_A if (r.get("rank") or 99) <= 3 else WHITE
    d.text((x0 + 26, y + (h - 14) / 2 - 38), rk, font=rank_f, fill=col if not dim else GREY)
    av = _avatar(photo, h - 44, ring=3)
    c.alpha_composite(av, (x0 + 120, y + 8))
    tx = x0 + 120 + av.width + 22
    maxw = x1 - tx - 140
    nf, rows = K._fit(d, r.get("name") or "", FONT_B, maxw, 44, 28, 1)
    d.text((tx, y + 14), rows[0], font=nf, fill=WHITE if not dim else SOFT)
    sub = " · ".join(x for x in (f"N° {r['number']}" if r.get("number") else "", r.get("country") or "") if x)
    sf, srows = K._fit(d, sub, FONT_M, maxw, 30, 22, 1)
    d.text((tx, y + 14 + nf.size * 1.2), srows[0], font=sf, fill=GREY)
    if show_move:
        _move_badge(d, x1 - 24, y + (h - 14) / 2 - 22, r.get("move"))


# ------------------------------------------------------------------ classement du jour
def ranking_title(spec: dict) -> Image.Image:
    c = _base()
    d = ImageDraw.Draw(c)
    _header(c, d, "", True)
    lg = _logo_rgba(560)
    y = int(H * 0.3)
    c.alpha_composite(lg, ((W - lg.width) // 2, y))
    y += lg.height + 30
    y = K._text_c(d, ["CLASSEMENT"], _font(FONT_B, 110), W / 2, y, WHITE, gap=1.0)
    y = K._text_c(d, ["PROVISOIRE"], _font(FONT_B, 110), W / 2, y, RED_A, gap=1.0)
    sub = " · ".join(x for x in (spec.get("round_label") or "", f"Jour {spec['day_n']}" if spec.get("day_n") else "") if x)
    K._pill(d, sub, _font(FONT_M, 44), W / 2, y + 40, (24, 52, 38, 255), WHITE)
    return c


def ranking_top(spec: dict, photos: dict, shown: int) -> Image.Image:
    """Top 10 révélé du 10e au 1er : `shown` lignes visibles en partant du bas (la dernière révélée est en surbrillance)."""
    c = _base((255, 190, 40))
    d = ImageDraw.Draw(c)
    y = _header(c, d, spec.get("round_label") or "", True)
    d.text((60, y), "TOP 10", font=_font(FONT_B, 72), fill=WHITE)
    y += 110
    top = sorted(spec.get("top") or [], key=lambda r: (r.get("rank") or 99, str(r.get("number") or "")))[:10]
    n = len(top)
    rh = min(140, (H - y - 70) // max(1, n))
    for i, r in enumerate(top):
        yy = y + i * rh
        if i >= n - shown:
            _row(c, d, yy, r, photos.get(r["entry_id"]), h=rh, highlight=(i == n - shown))
        else:
            _panel(c, (50, yy, W - 50, yy + rh - 14), 28, (255, 255, 255, 10))
            d.text((76, yy + (rh - 14) / 2 - 30), "?", font=_font(FONT_B, 48), fill=GREY)
    return c


def ranking_gate(spec: dict, photos: dict) -> Image.Image:
    """« Aux portes du Top 32 » : rangs autour de la qualification, avec la ligne."""
    q = int(spec.get("qualify") or 32)
    c = _base((0, 192, 255))
    d = ImageDraw.Draw(c)
    y = _header(c, d, spec.get("round_label") or "", True)
    d.text((60, y), f"AUX PORTES DU TOP {q}", font=_font(FONT_B, 62), fill=WHITE)
    y += 120
    rows = sorted(spec.get("gate") or [], key=lambda r: (r.get("rank") or 99, str(r.get("number") or "")))
    rh = 150
    for r in rows:
        _row(c, d, y, r, photos.get(r["entry_id"]), h=rh, dim=(r.get("rank") or 0) > q)
        y += rh
        nxt = rows[rows.index(r) + 1] if rows.index(r) + 1 < len(rows) else None
        if nxt and (r.get("rank") or 0) <= q < (nxt.get("rank") or 0):
            d.line((50, y - 2, W - 50, y - 2), fill=GOLD_A, width=6)
            f = _font(FONT_B, 30)
            t = f"LIGNE DE QUALIFICATION · TOP {q}"
            tw = d.textlength(t, font=f)
            d.rounded_rectangle((W / 2 - tw / 2 - 24, y - 28, W / 2 + tw / 2 + 24, y + 26), 27, fill=GOLD_A)
            d.text((W / 2 - tw / 2, y - 22), t, font=f, fill=INK)
            y += 40
    return c


def ranking_riser(spec: dict, photos: dict) -> Image.Image:
    r = spec.get("riser") or {}
    c = _base((0, 217, 126))
    d = ImageDraw.Draw(c)
    y = _header(c, d, spec.get("round_label") or "", True)
    y = K._text_c(d, ["LA REMONTÉE", "DU JOUR"], _font(FONT_B, 96), W / 2, y + 40, WHITE, gap=1.02)
    card = K._rounded_photo(K._open(photos.get(r.get("entry_id"))), 560, 50, ring=8)
    c.alpha_composite(card, ((W - card.width) // 2, y + 40))
    y += 40 + card.height + 40
    f, rows = K._fit(d, r.get("name") or "", FONT_B, W - 140, 84, 48, 2)
    y = K._text_c(d, rows, f, W / 2, y, WHITE, gap=1.05)
    sub = " · ".join(x for x in (f"N° {r['number']}" if r.get("number") else "", r.get("country") or "") if x)
    y = K._text_c(d, [sub], _font(FONT_M, 40), W / 2, y + 6, GREY)
    f = _font(FONT_B, 56)
    txt = f"+{r.get('gain')} places · {r.get('rank')}e"
    tw = d.textlength(txt, font=f)
    t = 40
    bw = tw + t + 20 + 80
    d.rounded_rectangle((W / 2 - bw / 2, y + 40, W / 2 + bw / 2, y + 40 + 100), 50, fill=GREEN_A)
    _tri(d, W / 2 - bw / 2 + 40, y + 40 + 30, t, True, INK)
    d.text((W / 2 - bw / 2 + 40 + t + 20, y + 40 + 14), txt, font=f, fill=INK)
    return c


def outro(spec: dict, line1: str, line2: str) -> Image.Image:
    c = _base()
    d = ImageDraw.Draw(c)
    _header(c, d, "", bool(spec.get("provisional")))
    y = int(H * 0.32)
    f, rows = K._fit(d, line1, FONT_B, W - 140, 104, 60, 2)
    y = K._text_c(d, rows, f, W / 2, y, WHITE, gap=1.05)
    y += 70
    y = K._text_c(d, [line2], _font(FONT_M, 56), W / 2, y, SOFT)
    short = spec.get("short") or "mboazick.com/talent"
    f, rows = K._fit(d, short, FONT_B, W - 200, 70, 40, 1)
    tw = d.textlength(rows[0], font=f)
    y += 60
    d.rounded_rectangle((W / 2 - tw / 2 - 44, y, W / 2 + tw / 2 + 44, y + f.size * 1.25 + 40), 46, fill=GREEN_A)
    d.text((W / 2 - tw / 2, y + 16), rows[0], font=f, fill=INK)
    y += f.size * 1.25 + 90
    K._text_c(d, ["1 vote gratuit par compte"], _font(FONT_M, 46), W / 2, y, GOLD_A)
    return c


def sponsor(spec: dict, logo: Optional[bytes]) -> Image.Image:
    return K.clip_sponsor_card({"sponsor": spec.get("sponsor")}, logo)


# ------------------------------------------------------------------ épisode « Les candidats de [pays] »
def country_title(spec: dict) -> Image.Image:
    c = _base()
    d = ImageDraw.Draw(c)
    lg = _logo_rgba(560)
    y = int(H * 0.24)
    c.alpha_composite(lg, ((W - lg.width) // 2, y))
    y += lg.height + 10
    y = K._text_c(d, ["TALENT"], _font(FONT_B, 80), W / 2, y, GOLD_A, gap=1.05)
    y += 60
    y = K._text_c(d, ["Les candidats"], _font(FONT_M, 76), W / 2, y, WHITE)
    f, rows = K._fit(d, spec.get("label") or "", FONT_B, W - 120, 120, 64, 2)
    y = K._text_c(d, rows, f, W / 2, y, GREEN_A, gap=1.05)
    if spec.get("ep_total", 1) > 1:
        K._pill(d, f"Épisode {spec['ep_index']} sur {spec['ep_total']}", _font(FONT_M, 44), W / 2, y + 50, (24, 52, 38, 255), WHITE)
    return c


def candidate_background(photo: Optional[bytes]) -> Image.Image:
    return K.clip_background(photo, 2.0)


def candidate_overlay(spec: dict, r: dict, i: int, n: int) -> Image.Image:
    # pas de titre de chanson (souvent mal saisi, ou nom de fichier) : nom, ville et pays seulement
    c = K.clip_overlay({"season": spec.get("season") or "", "number": r.get("number") or "", "artist": r.get("name") or "",
                        "country": place(r), "song": ""})
    d = ImageDraw.Draw(c)
    f = _font(FONT_M, 32)
    t = f"{i}/{n}"
    tw = d.textlength(t, font=f)
    _panel(c, (W - 60 - tw - 36, 70, W - 60, 70 + 56), 28, (0, 0, 0, 150))
    d.text((W - 60 - tw - 18, 78), t, font=f, fill=WHITE)
    return c


def place(r: dict) -> str:
    """« Douala, Cameroun » (ville seulement si elle est renseignée et différente du pays)."""
    city = " ".join((r.get("city") or "").split()).strip(" ,.-")
    country = (r.get("country") or "").strip()
    if city and city.lower() != country.lower() and len(city) <= 40:
        city = city[:1].upper() + city[1:]
        return f"{city}, {country}" if country else city
    return country


# ------------------------------------------------------------------ « Nouveau Top 3 »
MEDALS = {1: (255, 200, 61, 255), 2: (205, 214, 224, 255), 3: (214, 139, 74, 255)}


def top3_title(spec: dict, photos: dict) -> Image.Image:
    c = _base((255, 190, 40))
    d = ImageDraw.Draw(c)
    win = bool(spec.get("winners"))
    _header(c, d, "" if win else spec.get("round_label") or "", not win)
    y = 300
    if win:     # annonce officielle des vainqueurs
        y = K._text_c(d, ["LES"], _font(FONT_B, 110), W / 2, y, WHITE, gap=1.0)
        y = K._text_c(d, ["VAINQUEURS"], _font(FONT_B, 150), W / 2, y - 10, GOLD_A, gap=1.0)
        y = K._text_c(d, [f"MBOAZICK Talent · {spec.get('season') or 'Saison 1'}"], _font(FONT_M, 52), W / 2, y + 10, WHITE)
    else:
        y = K._text_c(d, ["NOUVEAU"], _font(FONT_B, 120), W / 2, y, WHITE, gap=1.0)
        y = K._text_c(d, ["TOP 3"], _font(FONT_B, 230), W / 2, y - 20, GOLD_A, gap=1.0)
        y = K._text_c(d, ["MBOAZICK Talent"], _font(FONT_M, 56), W / 2, y, WHITE)
    # trois médaillons
    rows = sorted(spec.get("rows") or [], key=lambda r: r.get("rank") or 9)
    side, gap = 250, 40
    x0 = (W - (3 * side + 2 * gap)) / 2
    for i, r in enumerate(rows[:3]):
        av = K._rounded_photo(K._open(photos.get(r["entry_id"])), side, side // 2, ring=8)
        c.alpha_composite(av, (int(x0 + i * (side + gap)), y + 60))
        f = _font(FONT_B, 44)
        lbl = f"{r.get('rank')}"
        cx = x0 + i * (side + gap) + av.width / 2
        d.ellipse((cx - 36, y + 60 + av.height - 50, cx + 36, y + 60 + av.height + 22), fill=MEDALS.get(r.get("rank"), GOLD_A))
        d.text((cx - d.textlength(lbl, font=f) / 2, y + 60 + av.height - 42), lbl, font=f, fill=INK)
    y += 60 + side + 80
    if win:
        K._text_c(d, ["Votes du public + notes du jury"], _font(FONT_M, 44), W / 2, y, SOFT)
        return c
    prize = spec.get("prizes") or ""
    if prize:
        y = K._text_c(d, ["EN JEU POUR LE CHAMPION"], _font(FONT_B, 38), W / 2, y, GOLD_A)
        f, rows_t = K._fit(d, prize, FONT_M, W - 140, 46, 30, 3)
        K._text_c(d, rows_t, f, W / 2, y + 10, WHITE, gap=1.25)
    return c


def top3_overlay(spec: dict, r: dict) -> Image.Image:
    """Calque d'un candidat du Top 3 : grand rang, nom, ville et pays."""
    c = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    win = bool(spec.get("winners"))
    _header(c, d, "", not win)
    shade = Image.linear_gradient("L").resize((W, 820)).point(lambda v: int(v * 0.92))
    band = Image.new("RGBA", (W, 820), (0, 0, 0, 255))
    band.putalpha(shade)
    c.alpha_composite(band, (0, H - 820))
    rank = int(r.get("rank") or 0)
    col = MEDALS.get(rank, GOLD_A)
    y = H - 640
    lbl = "1er" if rank == 1 else f"{rank}e"
    f = _font(FONT_B, 150)
    if win:
        lbl = "CHAMPION" if rank == 1 else f"{rank}e PLACE"
        f = _font(FONT_B, 120 if rank == 1 else 110)
        if rank == 1:
            K._text_c(d, [spec.get("season_upper") or "SAISON 1"], _font(FONT_B, 44), W / 2, y - 70, GOLD_A, stroke=2)
    tw = d.textlength(lbl, font=f)
    d.rounded_rectangle((W / 2 - tw / 2 - 50, y, W / 2 + tw / 2 + 50, y + 190), 95, fill=col)
    d.text((W / 2 - tw / 2, y + 6), lbl, font=f, fill=INK)
    y += 230
    nf, rows = K._fit(d, r.get("name") or "", FONT_B, W - 120, 100, 56, 2)
    y = K._text_c(d, rows, nf, W / 2, y, WHITE, gap=1.05, stroke=2)
    pl = place(r)
    if pl:
        pf, prow = K._fit(d, pl, FONT_M, W - 140, 50, 32, 1)
        y = K._text_c(d, prow, pf, W / 2, y + 10, SOFT, stroke=2)
    if r.get("number"):
        K._text_c(d, [f"N° {r['number']}"], _font(FONT_B, 40), W / 2, y + 16, GOLD_A, stroke=2)
    return c


def winners_outro(spec: dict) -> Image.Image:
    c = _base((255, 190, 40))
    d = ImageDraw.Draw(c)
    _header(c, d, "", False)
    y = int(H * 0.2)
    y = K._text_c(d, ["FÉLICITATIONS !"], _font(FONT_B, 116), W / 2, y, GOLD_A, gap=1.0)
    f, rows = K._fit(d, "Bravo à tous les finalistes", FONT_B, W - 160, 64, 40, 2)
    y = K._text_c(d, rows, f, W / 2, y + 20, WHITE, gap=1.1)
    y += 70
    _panel(c, (110, y, W - 110, y + 200), 34, (24, 52, 38, 255))
    f, rows = K._fit(d, "Prix spéciaux du jury annoncés cette semaine", FONT_B, W - 300, 54, 34, 2)
    K._text_c(d, rows, f, W / 2, y + 100 - len(rows) * f.size * 0.6, WHITE, gap=1.15)
    y += 280
    y = K._text_c(d, ["Réécoute les finalistes sur"], _font(FONT_M, 46), W / 2, y, SOFT)
    short = spec.get("short") or "mboazick.com/talent"
    f, rows = K._fit(d, short, FONT_B, W - 200, 70, 40, 1)
    tw = d.textlength(rows[0], font=f)
    y += 30
    d.rounded_rectangle((W / 2 - tw / 2 - 44, y, W / 2 + tw / 2 + 44, y + f.size * 1.25 + 40), 46, fill=GREEN_A)
    d.text((W / 2 - tw / 2, y + 16), rows[0], font=f, fill=INK)
    y += f.size * 1.25 + 120
    thanks = "Merci aux artistes, aux fans, au jury" + (f" et à notre sponsor {spec['sponsor_name']}" if spec.get("sponsor_name") else "") + " !"
    f, rows = K._fit(d, thanks, FONT_M, W - 160, 44, 30, 3)
    K._text_c(d, rows, f, W / 2, y, WHITE, gap=1.2)
    return c


def top3_outro(spec: dict) -> Image.Image:
    if spec.get("winners"):
        return winners_outro(spec)
    c = _base()
    d = ImageDraw.Draw(c)
    _header(c, d, "", True)
    y = int(H * 0.27)
    y = K._text_c(d, ["Les votes", "continuent"], _font(FONT_B, 110), W / 2, y, WHITE, gap=1.02)
    short = spec.get("short") or "mboazick.com/talent"
    f, rows = K._fit(d, short, FONT_B, W - 200, 70, 40, 1)
    tw = d.textlength(rows[0], font=f)
    y += 50
    d.rounded_rectangle((W / 2 - tw / 2 - 44, y, W / 2 + tw / 2 + 44, y + f.size * 1.25 + 40), 46, fill=GREEN_A)
    d.text((W / 2 - tw / 2, y + 16), rows[0], font=f, fill=INK)
    y += f.size * 1.25 + 110
    f, rows = K._fit(d, "Viens donner de la force au talent de chez nous !", FONT_B, W - 160, 64, 40, 3)
    y = K._text_c(d, rows, f, W / 2, y, GOLD_A, gap=1.15)
    K._text_c(d, ["1 vote gratuit par compte"], _font(FONT_M, 44), W / 2, y + 40, SOFT)
    return c


# ------------------------------------------------------------------ « Les qualifiés » (fin d'un tour)
def qualified_title(spec: dict) -> Image.Image:
    c = _base(glow=(212, 175, 55))
    d = ImageDraw.Draw(c)
    _header(c, d, "", False)
    y = int(H * 0.27)
    lg = _logo_rgba(520)
    c.alpha_composite(lg, ((W - lg.width) // 2, y))
    y += lg.height + 40
    y = K._text_c(d, [f"LES {spec['count']}"], _font(FONT_B, 170), W / 2, y, GOLD_A, gap=1.0)
    y = K._text_c(d, ["QUALIFIÉS"], _font(FONT_B, 120), W / 2, y, WHITE, gap=1.0)
    K._pill(d, f"pour les {spec['round_label'].lower()}", _font(FONT_M, 46), W / 2, y + 40, (24, 52, 38, 255), WHITE)
    return c


def qualified_page(spec: dict, photos: dict, page: list, k: int, n: int) -> Image.Image:
    """8 qualifiés par page : photo ronde, numéro, nom, pays (2 colonnes × 4 lignes)."""
    c = _base()
    d = ImageDraw.Draw(c)
    top = _header(c, d, f"{spec['round_label']} · {k}/{n}", False)
    col_w = (W - 120) // 2
    cell_h = (H - top - 220) // 4
    for i, r in enumerate(page):
        cx = 60 + (i % 2) * col_w + col_w // 2
        cy = top + 20 + (i // 2) * cell_h
        side = min(250, cell_h - 160)
        av = _avatar(photos.get(r["entry_id"]), side, ring=5)
        c.alpha_composite(av, (cx - side // 2, cy))
        d.rounded_rectangle((cx - 70, cy + side - 28, cx + 70, cy + side + 22), 25, fill=GOLD_A)
        num = f"N° {r['number']}"
        f = _font(FONT_B, 32)
        d.text((cx - d.textlength(num, font=f) / 2, cy + side - 22), num, font=f, fill=INK)
        nf, rows = K._fit(d, r["name"], FONT_B, col_w - 40, 44, 26, 1)
        K._text_c(d, rows, nf, cx, cy + side + 36, WHITE)
        if r.get("country"):
            K._text_c(d, [r["country"]], _font(FONT_M, 30), cx, cy + side + 36 + nf.size * 1.25, GREY)
    K._text_c(d, [spec.get("short") or "mboazick.com/talent"], _font(FONT_B, 44), W / 2, H - 150, GREEN_A)
    return c


def qualified_outro(spec: dict) -> Image.Image:
    c = _base()
    d = ImageDraw.Draw(c)
    _header(c, d, "", False)
    y = int(H * 0.25)
    for line, size, col in (("PROCHAINE ÉTAPE", 60, GOLD_A), (spec.get("next_line") or "Vidéo playback", 92, WHITE),
                            ("+ jury en direct", 70, SOFT)):
        f, rows = K._fit(d, line, FONT_B, W - 140, size, 40, 2)
        y = K._text_c(d, rows, f, W / 2, y, col, gap=1.05) + 30
    y += 50
    K._text_c(d, ["Les votes repartent à zéro"], _font(FONT_M, 50), W / 2, y, SOFT)
    short = spec.get("short") or "mboazick.com/talent"
    f = _font(FONT_B, 66)
    tw = d.textlength(short, font=f)
    y += 120
    d.rounded_rectangle((W / 2 - tw / 2 - 44, y, W / 2 + tw / 2 + 44, y + f.size * 1.25 + 40), 46, fill=GREEN_A)
    d.text((W / 2 - tw / 2, y + 16), short, font=f, fill=INK)
    return c


# ------------------------------------------------------------------ finalistes : un extrait par candidat
def finalists_title(spec: dict) -> Image.Image:
    c = _base(glow=(212, 175, 55))
    d = ImageDraw.Draw(c)
    _header(c, d, "", False)
    y = int(H * 0.25)
    lg = _logo_rgba(520)
    c.alpha_composite(lg, ((W - lg.width) // 2, y))
    y += lg.height + 40
    big = "FINALISTES" if spec.get("final") else "QUALIFIÉS"
    y = K._text_c(d, [f"LES {spec['count']}"], _font(FONT_B, 170), W / 2, y, GOLD_A, gap=1.0)
    f, rows = K._fit(d, big, FONT_B, W - 120, 130, 70, 1)
    y = K._text_c(d, rows, f, W / 2, y, WHITE, gap=1.0)
    K._pill(d, spec.get("kicker") or spec.get("round_label") or "", _font(FONT_M, 46), W / 2, y + 40, (24, 52, 38, 255), WHITE)
    y += 200
    K._text_c(d, ["Écoute-les, puis vote pour ton favori"], _font(FONT_M, 44), W / 2, y, SOFT)
    return c


def finalist_overlay(spec: dict, r: dict, i: int, n: int) -> Image.Image:
    """Nom, N°, pays (comme les épisodes par pays), « FINALISTE i/n » et le lien de vote du candidat."""
    c = K.clip_overlay({"season": spec.get("season") or "", "number": r.get("number") or "", "artist": r.get("name") or "",
                        "country": place(r), "song": ""})
    d = ImageDraw.Draw(c)
    f = _font(FONT_B, 30)
    t = f"{'FINALISTE' if spec.get('final') else 'QUALIFIÉ'} {i}/{n}"
    tw = d.textlength(t, font=f)
    _panel(c, (W - 60 - tw - 40, 70, W - 60, 70 + 58), 29, GOLD_A)
    d.text((W - 60 - tw - 20, 80), t, font=f, fill=INK)
    link = f"{spec.get('short_base') or 'mboazick.com/talent'}/{r.get('number') or ''}"
    f, rows = K._fit(d, f"Vote : {link}", FONT_B, W - 200, 46, 30, 1)
    tw = d.textlength(rows[0], font=f)
    y = H - 210
    d.rounded_rectangle((W / 2 - tw / 2 - 36, y, W / 2 + tw / 2 + 36, y + f.size * 1.25 + 30), 40, fill=GREEN_A)
    d.text((W / 2 - tw / 2, y + 12), rows[0], font=f, fill=INK)
    return c


def finalists_outro(spec: dict, photos: dict) -> Image.Image:
    """Mosaïque des finalistes (N° sous chaque photo), appel au vote, lien, enjeu."""
    c = _base(glow=(212, 175, 55))
    d = ImageDraw.Draw(c)
    _header(c, d, "", False)
    rows_ = spec.get("candidates") or []
    n = len(rows_)
    cols = 4 if n > 9 else 3
    side = 190 if cols == 4 else 230
    gap_x, gap_y = 40, 70
    x0 = (W - (cols * side + (cols - 1) * gap_x)) / 2
    y0 = 230
    fn = _font(FONT_B, 30)
    for k, r in enumerate(rows_):
        cx, cy = x0 + (k % cols) * (side + gap_x), y0 + (k // cols) * (side + gap_y)
        av = K._rounded_photo(K._open(photos.get(r["entry_id"])), side, side // 2, ring=5)
        c.alpha_composite(av, (int(cx), int(cy)))
        lbl = f"N° {r.get('number')}"
        d.text((cx + av.width / 2 - d.textlength(lbl, font=fn) / 2, cy + av.height + 6), lbl, font=fn, fill=GOLD_A)
    y = y0 + ((n + cols - 1) // cols) * (side + gap_y) + 40
    f, rows = K._fit(d, spec.get("cta") or "À TOI DE CHOISIR !", FONT_B, W - 140, 96, 56, 2)
    y = K._text_c(d, rows, f, W / 2, y, WHITE, gap=1.02)
    short = spec.get("short") or "mboazick.com/talent"
    f, rows = K._fit(d, short, FONT_B, W - 200, 66, 40, 1)
    tw = d.textlength(rows[0], font=f)
    y += 40
    d.rounded_rectangle((W / 2 - tw / 2 - 44, y, W / 2 + tw / 2 + 44, y + f.size * 1.25 + 40), 46, fill=GREEN_A)
    d.text((W / 2 - tw / 2, y + 16), rows[0], font=f, fill=INK)
    y += f.size * 1.25 + 80
    if spec.get("prizes"):
        y = K._text_c(d, ["EN JEU POUR LE CHAMPION"], _font(FONT_B, 36), W / 2, y, GOLD_A)
        f, rows = K._fit(d, spec["prizes"], FONT_M, W - 140, 40, 28, 3)
        K._text_c(d, rows, f, W / 2, y + 6, WHITE, gap=1.2)
    else:
        K._text_c(d, ["1 vote gratuit par compte"], _font(FONT_M, 44), W / 2, y, GOLD_A)
    return c
