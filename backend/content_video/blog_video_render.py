"""Vidéos 16:9 tirées des articles du blog (1920 × 1080, 30 i/s). Pillow seul, aucune IA.

Une scène = un gabarit selon son `type` (title, point, list, figure, steps, compare, quote, cta).
Mise en page : texte à gauche, image à droite, sous-titres en bas. Apparitions en fondu avec léger déplacement ;
léger zoom sur les décors. Chaque scène est décrite par un fond et une liste d'éléments (image RGBA, position,
instant d'apparition) : `Scene.frame(t)` compose l'image à l'instant t.

library : dossier local `library/` du dépôt de rendu (library.json + images).
"""
from __future__ import annotations

import io
import json
import math
import os
import re
from functools import lru_cache
from typing import List, Optional

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from content_video import talent_kit_render as K
from content_video.lyrics_render import _logo_rgba
from content_video.render import FONT_B, FONT_M, _font

FONT_D = os.path.join(os.path.dirname(FONT_B), "Anton-Regular.ttf")          # gros titres condensés
FONT_I = os.path.join(os.path.dirname(FONT_B), "Montserrat-Italic-VF.ttf")   # sous-titres en italique


@lru_cache(maxsize=64)
def _font_i(size: int):
    f = _font(FONT_I, size)
    try:
        f.set_variation_by_name("SemiBold Italic")
    except Exception:  # noqa: BLE001
        pass
    return f


W, H = 1920, 1080
FPS = 30
WHITE = (255, 255, 255, 255)
SOFT = (222, 226, 224, 255)
GREY = (160, 168, 164, 255)
GREEN = (0, 217, 126, 255)
GOLD = (212, 175, 55, 255)
RED = (255, 92, 112, 255)
INK = (8, 12, 10, 255)
BG = (7, 11, 9)

X0 = 120                          # marge gauche du texte
TEXT_W_IMG, TEXT_W_FULL = 840, 1680
IMG_BOX = (1060, 150, 1810, 880)  # zone image à droite
SUB_Y = 942                       # bande des sous-titres


# ------------------------------------------------------------------ outils
def _clean(s: str) -> str:
    return " ".join(str(s or "").split())


_GLUE = re.compile(r" (?=[!?:;»%])|(?<=«) ")   # espaces qu'on ne coupe jamais (« ! » seul en début de ligne)


def _tokens(text: str) -> List[str]:
    """Mots à placer, avec la ponctuation française collée au mot précédent (« étape ! », « « Voter » »)."""
    return [t.replace("\u0001", " ") for t in _GLUE.sub("\u0001", _clean(text)).split(" ") if t]


def _wrap(d, text, font, max_w, max_lines):
    rows, cur = [], ""
    for w in _tokens(text):
        trial = f"{cur} {w}".strip()
        if d.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            rows.append(cur)
            cur = w
    if cur:
        rows.append(cur)
    return rows if len(rows) <= max_lines and all(d.textlength(r, font=font) <= max_w for r in rows) else None


def _wrap_fit(text, path, max_w, size, minimum, max_lines):
    d = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    while size > minimum:
        f = _font(path, size)
        rows = _wrap(d, text, f, max_w, max_lines)
        if rows:
            return f, rows
        size -= 4
    f = _font(path, minimum)
    rows = (_wrap(d, text, f, max_w, 99) or [_clean(text)])[:max_lines]
    while rows and d.textlength(rows[-1], font=f) > max_w and len(rows[-1]) > 4:
        rows[-1] = rows[-1][:-2].rstrip() + "…"
    return f, rows


# ------------------------------------------------------------------ texte : mise en page mot à mot (mots clés en *astérisques*)
def _emph_tokens(text: str) -> List[tuple]:
    """[(mot, en_valeur)] : « *mot* » ou « *deux mots* » sont mis en valeur (or, plus grand)."""
    out, on = [], False
    for t in _tokens(text):
        start = t.startswith("*")
        w = t.strip("*")
        if not w:
            continue
        out.append((w, on or start))
        if start and not t.endswith("*"):
            on = True
        elif t.endswith("*") and len(t) > 1:
            on = False
    return out


def _auto_emph(text: str) -> str:
    """Sans mot mis en valeur par le script, le mot le plus long (5 lettres au moins) passe en or et plus gros."""
    if "*" in (text or ""):
        return text
    words = [w for w in re.findall(r"[\wÀ-ÿ'’-]+", text or "") if len(w) >= 5]
    if not words:
        return text
    best = max(words, key=len)
    return re.sub(rf"(?<![\wÀ-ÿ]){re.escape(best)}(?![\wÀ-ÿ])", f"*{best}*", text, count=1)


def _gfont(path, size):
    return _font_i(size) if path == FONT_I else _font(path, size)


class Block:
    """Bloc de texte mis en page : chaque mot a sa police, sa couleur et sa place (pour les animations)."""

    def __init__(self, text, path, max_w, size, minimum, max_lines, fill=WHITE, gap=1.14, align="left", big=1.0,
                 accent=GOLD):
        toks = _emph_tokens(text)
        d = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        while True:
            f, fe = _gfont(path, size), _gfont(path, int(size * big))
            sp = d.textlength(" ", font=f)
            rows, cur, cw = [], [], 0.0
            for w, e in toks:
                ww = d.textlength(w, font=fe if e else f)
                if cur and cw + sp + ww > max_w:
                    rows.append((cur, cw))
                    cur, cw = [], 0.0
                cur.append((w, e, ww))
                cw += (sp if len(cur) > 1 else 0) + ww
            if cur:
                rows.append((cur, cw))
            if (len(rows) <= max_lines and all(c <= max_w for _r, c in rows)) or size <= minimum:
                break
            size = max(minimum, size - 4)
        rows = rows[:max_lines]
        self.font, self.fe = f, fe
        top_pad = int(fe.size * 0.05)
        asc = max(f.getmetrics()[0], fe.getmetrics()[0] if any(e for r, _c in rows for _w, e, _x in r) else 0)
        lh = int(max(f.size, fe.size if any(e for r, _c in rows for _w, e, _x in r) else f.size) * gap)
        self.w = int(max((c for _r, c in rows), default=1)) + 8
        self.h = lh * len(rows) + int(f.size * 0.35) + top_pad
        self.words = []   # (mot, police, couleur, x, ligne de base)
        for i, (r, c) in enumerate(rows):
            x = (self.w - c) / 2 if align == "center" else 0
            base = top_pad + i * lh + asc
            for w, e, ww in r:
                self.words.append((w, fe if e else f, accent if e else fill, x, base))
                x += ww + sp
        self.nchars = sum(len(w[0]) for w in self.words)

    def render(self, upto_chars=None, colors=None) -> Image.Image:
        im = Image.new("RGBA", (max(self.w, 1), max(self.h, 1)), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        left = upto_chars if upto_chars is not None else 10 ** 9
        for i, (w, f, col, x, base) in enumerate(self.words):
            if left <= 0:
                break
            part = w[:left]
            d.text((x, base), part, font=f, fill=(colors[i] if colors else col), anchor="ls")
            left -= len(w)
            if 0 <= left < 1 and upto_chars is not None and len(part) < len(w):
                break
        return im

    def word_img(self, i) -> tuple:
        """(image du mot, x, y) dans le bloc."""
        w, f, col, x, base = self.words[i]
        l, t, r, b = f.getbbox(w, anchor="ls")
        im = Image.new("RGBA", (int(r - l) + 6, int(b - t) + 6), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((3 - l, 3 - t), w, font=f, fill=col, anchor="ls")
        return im, int(x + l - 3), int(base + t - 3)


def _text_img(text, path, max_w, size, minimum, max_lines, fill=WHITE, gap=1.14, align="left", big=1.0):
    """Bloc de texte sur calque transparent, à la taille juste (mots en *astérisques* en or)."""
    return Block(text, path, max_w, size, minimum, max_lines, fill, gap, align, big).render()


def _pill_img(text, size=30, fill=GREEN, color=INK, pad_x=26, pad_y=10):
    f = _font(FONT_B, size)
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = d0.textlength(text, font=f)
    h = int(f.size * 1.25) + 2 * pad_y
    im = Image.new("RGBA", (int(tw + 2 * pad_x) + 2, h + 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, tw + 2 * pad_x, h), h // 2, fill=fill)
    d.text((pad_x, pad_y - f.size * 0.05), text, font=f, fill=color)
    return im


def _bar(w=120, h=8, color=GOLD):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, w - 1, h - 1), h // 2, fill=color)
    return im


@lru_cache(maxsize=1)
def _base_bg() -> Image.Image:
    """Fond sombre vert et or : lueur verte en haut à gauche, dorée en bas à droite."""
    c = Image.new("RGB", (W, H), BG)
    g = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(g)
    d.ellipse((-500, -520, 1100, 640), fill=(0, 217, 126, 60))
    d.ellipse((1150, 520, 2500, 1500), fill=(212, 175, 55, 46))
    g = g.filter(ImageFilter.GaussianBlur(190))
    c = c.convert("RGBA")
    c.alpha_composite(g)
    # grain très léger pour éviter les aplats (meilleure compression aussi)
    return c.convert("RGB")


@lru_cache(maxsize=1)
def _logo(width=210) -> Image.Image:
    return _logo_rgba(width)


def _chrome(c: Image.Image, kicker: str):
    """Logo en haut à gauche, rubrique en haut à droite."""
    c.alpha_composite(_logo(), (X0, 48))
    if kicker:
        f = _font(FONT_M, 26)
        d = ImageDraw.Draw(c)
        tw = d.textlength(kicker, font=f)
        d.text((W - 110 - tw, 60), kicker, font=f, fill=GOLD)


def _shadow(im: Image.Image, radius=26, opacity=150, offset=(0, 18)) -> Image.Image:
    """Image + ombre portée douce (calque agrandi)."""
    pad = radius * 2
    out = Image.new("RGBA", (im.width + 2 * pad, im.height + 2 * pad), (0, 0, 0, 0))
    a = im.getchannel("A").point(lambda v: v * opacity // 255)
    sh = Image.new("RGBA", im.size, (0, 0, 0, 255))
    sh.putalpha(a)
    out.alpha_composite(sh, (pad + offset[0], pad + offset[1]))
    out = out.filter(ImageFilter.GaussianBlur(radius))
    out.alpha_composite(im, (pad, pad))
    return out


# ------------------------------------------------------------------ bibliothèque
class Library:
    def __init__(self, folder: str):
        self.folder = folder
        try:
            data = json.load(open(os.path.join(folder, "library.json"), encoding="utf-8"))
        except Exception:  # noqa: BLE001
            data = {}
        self.items = {i["id"]: i for i in data.get("items") or [] if i.get("id")}
        self.music = {m.get("role"): os.path.join(folder, m["file"]) for m in data.get("music") or [] if m.get("file")}

    def add_photos(self, photos: dict):
        """Photos d'un artiste (portraits) : identifiants photo1, photo2…"""
        self.photos = dict(photos or {})

    def image(self, item_id: str) -> Optional[Image.Image]:
        if item_id in getattr(self, "photos", {}):
            return self.photos[item_id]
        it = self.items.get(item_id)
        if not it:
            return None
        try:
            im = Image.open(os.path.join(self.folder, it["file"]))
            im.load()
            return im
        except Exception:  # noqa: BLE001
            return None

    def kind(self, item_id: str) -> str:
        if item_id in getattr(self, "photos", {}):
            return "photo"
        return (self.items.get(item_id) or {}).get("kind", "")


def _contain(im: Image.Image, box_w: int, box_h: int) -> Image.Image:
    im = im.convert("RGBA")
    s = min(box_w / im.width, box_h / im.height)
    return im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)


def _cover_card(im: Image.Image, w: int, h: int, radius=34, ring=6, whole=False) -> Image.Image:
    """Image en carte : coins arrondis, liseré or. `whole` : l'image entière, jamais recadrée (couverture avec texte)."""
    if whole:
        s_ = min((w - 2 * ring) / im.width, (h - 2 * ring) / im.height)
        w, h = int(im.width * s_) + 2 * ring, int(im.height * s_) + 2 * ring
    im = ImageOps.fit(im.convert("RGB"), (w - 2 * ring, h - 2 * ring), Image.LANCZOS)
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius, fill=GOLD)
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius - ring, fill=255)
    card.paste(im, (ring, ring), mask)
    return card


# ------------------------------------------------------------------ scène
class El:
    """Élément animé : apparition (fondu + glissement), disparition éventuelle (t1), léger flottement."""
    __slots__ = ("img", "x", "y", "t0", "dx", "dy", "fade", "t1", "role", "amp", "period", "_cache")

    def __init__(self, img, x, y, t0=0.0, dx=0, dy=26, fade=0.45, t1=None, role="text", amp=0, period=3.2):
        self.img, self.x, self.y, self.t0, self.dx, self.dy, self.fade = img, int(x), int(y), t0, dx, dy, fade
        self.t1, self.role, self.amp, self.period = t1, role, amp, period
        self._cache = {}

    def at(self, t):
        """(image, x, y) à l'instant t, ou None si invisible."""
        if t < self.t0 or (self.t1 is not None and t >= self.t1):
            return None
        k = min(1.0, (t - self.t0) / self.fade) if self.fade else 1.0
        e = 1 - (1 - k) ** 3   # décélération
        fy = int(round(self.amp * math.sin(2 * math.pi * (t - self.t0) / self.period))) if self.amp else 0
        step = round(e * 12)
        if step >= 12:
            return self.img, self.x, self.y + fy
        im = self._cache.get(step)
        if im is None:
            im = self.img.copy()
            a = step / 12
            im.putalpha(im.getchannel("A").point(lambda v, a=a: int(v * a)))
            self._cache[step] = im
        return im, int(self.x + self.dx * (1 - e)), int(self.y + self.dy * (1 - e)) + fy

    def settled(self, t):
        return t >= self.t0 + self.fade


def screen_key(path, tap=None) -> str:
    return f"{path}|{tap or ''}"


class Scroll(El):
    """Capture d'écran dans un cadre de téléphone : défilement lent, ou défilement jusqu'à un bouton
    puis « appui » dessus (cadre or + onde), pour montrer une action sur le site."""
    __slots__ = ("shot", "win", "frame_img", "inner", "box")

    def __init__(self, shot, frame_img, inner, x, y, t0, duration, box=None):
        super().__init__(frame_img, x, y, t0, dx=40, dy=0, fade=0.6, role="visual")
        self.shot, self.frame_img, self.inner = shot, frame_img, inner   # inner = (x, y, w, h) de l'écran dans le cadre
        self.win, self.box = duration, box   # box = (x, y, w, h) du bouton dans la capture redimensionnée

    def at(self, t):
        r = super().at(t)
        if r is None:
            return None
        ix, iy, iw, ih = self.inner
        travel = max(0, self.shot.height - ih)
        if self.box:
            bx, by, bw, bh = self.box
            target = int(min(travel, max(0, by + bh / 2 - ih * 0.55)))
            k = min(1.0, max(0.0, (t - self.t0 - 0.6) / 1.6))
            off = int(target * (0.5 - 0.5 * math.cos(math.pi * k)))
        else:
            k = min(1.0, max(0.0, (t - self.t0 - 0.8) / max(1.0, self.win - 1.6)))
            off = int(travel * (0.5 - 0.5 * math.cos(math.pi * k)))   # départ et arrivée en douceur
        view = self.shot.crop((0, off, iw, off + ih)).convert("RGBA")
        t_tap = self.t0 + 2.4
        if self.box and t >= t_tap:   # appui : cadre or autour du bouton, onde qui s'élargit, point du doigt
            bx, by, bw, bh = self.box
            y0 = by - off
            d = ImageDraw.Draw(view)
            d.rounded_rectangle((bx - 6, y0 - 6, bx + bw + 6, y0 + bh + 6), 14, outline=(212, 175, 55, 255), width=4)
            cx, cy = bx + bw * 0.5, y0 + bh * 0.5
            ph = ((t - t_tap) % 1.3) / 1.3
            rad = 14 + 46 * ph
            ov = Image.new("RGBA", view.size, (0, 0, 0, 0))
            ImageDraw.Draw(ov).ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=(255, 255, 255, int(220 * (1 - ph))), width=5)
            press = 1.0 if ph < 0.25 else 0.0
            r0 = 16 - 4 * press
            ImageDraw.Draw(ov).ellipse((cx - r0, cy - r0, cx + r0, cy + r0), fill=(255, 255, 255, 200))
            view.alpha_composite(ov)
        im = r[0].copy()
        im.paste(view, (ix, iy), self._mask())
        return im, r[1], r[2]

    def _mask(self):
        m = self._cache.get("mask")
        if m is None:
            ix, iy, iw, ih = self.inner
            m = Image.new("L", (iw, ih), 0)
            ImageDraw.Draw(m).rounded_rectangle((0, 0, iw - 1, ih - 1), 34, fill=255)
            self._cache["mask"] = m
        return m


def phone_scroll(sc: "Scene", cap: dict, cx: int, top: int, t0: float, height=730) -> "Scroll":
    """Téléphone centré sur cx, avec la capture `cap` ({img, box})."""
    fr, inner = phone_frame(height)
    ix, iy, iw, ih = inner
    shot = cap["img"].convert("RGB")
    k = iw / shot.width
    sh = shot.resize((iw, max(ih, int(shot.height * k))), Image.LANCZOS)
    box = tuple(int(v * k) for v in cap["box"]) if cap.get("box") else None
    fr_sh = _shadow(fr, 26, 150)
    pad = (fr_sh.width - fr.width) // 2
    return sc.add(Scroll(sh, fr_sh, (ix + pad, iy + pad, iw, ih), cx - fr.width // 2 - pad, top - pad, t0, sc.duration, box=box))


class Typing(El):
    """Texte qui s'écrit tout seul, avec un curseur or."""
    __slots__ = ("block", "cps")

    def __init__(self, block: "Block", x, y, t0, cps=26.0, role="text"):
        super().__init__(block.render(), x, y, t0, dx=0, dy=0, fade=0.0, role=role)
        self.block, self.cps = block, cps

    def at(self, t):
        if t < self.t0 or (self.t1 is not None and t >= self.t1):
            return None
        n = int((t - self.t0) * self.cps)
        if n >= self.block.nchars:
            return self.img, self.x, self.y
        im = self._cache.get(n)
        if im is None:
            im = self.block.render(upto_chars=n)
            # curseur après le dernier caractère écrit
            left = n
            for w, f, _c, x, base in self.block.words:
                if left <= len(w):
                    cx = x + ImageDraw.Draw(im).textlength(w[:left], font=f) + 4
                    ImageDraw.Draw(im).rectangle((cx, base - f.size * 0.78, cx + max(4, f.size // 14), base + f.size * 0.08), fill=GOLD)
                    break
                left -= len(w)
            self._cache[n] = im
        return im, self.x, self.y

    def settled(self, t):
        return t >= self.t0 + self.block.nchars / self.cps


class Pop(El):
    """Mots qui arrivent un à un : léger rebond de taille et fondu (les mots en valeur arrivent plus gros)."""
    __slots__ = ("block", "step", "wimgs")

    def __init__(self, block: "Block", x, y, t0, step=0.11, role="text"):
        super().__init__(block.render(), x, y, t0, dx=0, dy=0, fade=0.0, role=role)
        self.block, self.step = block, step
        self.wimgs = [block.word_img(i) for i in range(len(block.words))]

    def at(self, t):
        if t < self.t0 or (self.t1 is not None and t >= self.t1):
            return None
        p = t - self.t0
        if p >= len(self.wimgs) * self.step + 0.3:
            return self.img, self.x, self.y
        c = Image.new("RGBA", self.img.size, (0, 0, 0, 0))
        for i, (wi, wx, wy) in enumerate(self.wimgs):
            k = (p - i * self.step) / 0.3
            if k <= 0:
                break
            if k >= 1:
                c.alpha_composite(wi, (max(0, wx), max(0, wy)))
                continue
            e = 1 - (1 - k) ** 3
            z = 1.0 + (0.55 if self.block.words[i][2] == GOLD else 0.3) * (1 - e)
            im = wi.resize((max(1, int(wi.width * z)), max(1, int(wi.height * z))), Image.BILINEAR)
            im.putalpha(im.getchannel("A").point(lambda v, e=e: int(v * e)))
            px, py = wx - (im.width - wi.width) // 2, wy - (im.height - wi.height) // 2 + int(14 * (1 - e))
            c.alpha_composite(im, (max(0, px), max(0, py)))
        return c, self.x, self.y

    def settled(self, t):
        return t >= self.t0 + len(self.wimgs) * self.step + 0.3


class Counter(El):
    """Chiffre qui défile de 0 à sa valeur (« 70 % », « 1 500 F »)."""
    __slots__ = ("pre", "num", "post", "make", "center_w", "dur")

    def __init__(self, value: str, make, x, y, t0, center_w=0, dur=1.1, role="text"):
        m = re.search(r"\d[\d\s\u00a0\u202f]*(?:[.,]\d+)?", value)
        super().__init__(make(value), x, y, t0, dx=0, dy=0, fade=0.0, role=role)
        self.make, self.center_w, self.dur = make, center_w, dur
        if m:
            self.pre, self.post = value[:m.start()], value[m.end():]
            self.num = m.group(0)
        else:
            self.pre = self.post = self.num = None

    def at(self, t):
        if t < self.t0 or (self.t1 is not None and t >= self.t1):
            return None
        if self.num is None or t >= self.t0 + self.dur:
            im = self.img
        else:
            k = (t - self.t0) / self.dur
            e = 1 - (1 - k) ** 3
            raw = self.num.strip()
            dec = re.search(r"[.,](\d+)$", raw)
            target = float(re.sub(r"[\s\u00a0\u202f]", "", raw).replace(",", "."))
            v = target * e
            if dec:
                txt = f"{v:.{len(dec.group(1))}f}".replace(".", raw[dec.start()])
            else:
                txt = f"{int(round(v)):,}".replace(",", " ") if re.search(r"\s", raw) else str(int(round(v)))
            key = txt
            im = self._cache.get(key)
            if im is None:
                im = self.make(f"{self.pre}{txt}{' ' if self.num.endswith(' ') else ''}{self.post}")
                self._cache[key] = im
        x = self.x + (self.center_w - im.width) // 2 if self.center_w else self.x
        return im, x, self.y

    def settled(self, t):
        return t >= self.t0 + self.dur


class Grow(El):
    """Trait qui se dessine de gauche à droite."""
    __slots__ = ("dur",)

    def __init__(self, img, x, y, t0, dur=0.45, role="text"):
        super().__init__(img, x, y, t0, dx=0, dy=0, fade=0.0, role=role)
        self.dur = dur

    def at(self, t):
        if t < self.t0 or (self.t1 is not None and t >= self.t1):
            return None
        k = min(1.0, (t - self.t0) / self.dur)
        if k >= 1:
            return self.img, self.x, self.y
        w = max(1, int(self.img.width * (1 - (1 - k) ** 3)))
        return self.img.crop((0, 0, w, self.img.height)), self.x, self.y


class Scene:
    def __init__(self, duration: float, bg: Image.Image, zoom: bool = False, cam: int = 0):
        self.duration, self.bg, self.zoom, self.cam = duration, bg, zoom, cam
        self.els: List[El] = []
        self.subs: List[tuple] = []   # (début, fin, image)
        self.cuts: List[float] = []   # changements de plan (la caméra repart)

    def add(self, el: El):
        self.els.append(el)
        return el

    def _background(self, t):
        if not self.zoom:
            return self.bg
        z = 1 + 0.06 * min(1.0, t / max(self.duration, 0.1))
        w, h = int(W / z), int(H / z)
        x, y = (W - w) // 2, (H - h) // 2
        return self.bg.crop((x, y, x + w, y + h)).resize((W, H), Image.BILINEAR)

    def key(self, t):
        return None   # caméra et flottement : chaque image est différente

    def _camera(self, c: Image.Image, t: float) -> Image.Image:
        """Lent travelling avant (4 %) avec dérive latérale, relancé à chaque changement de plan."""
        start = max([0.0] + [x for x in self.cuts if x <= t])
        nxt = min([self.duration] + [x for x in self.cuts if x > t])
        k = (t - start) / max(0.5, nxt - start)
        z = 1.0 + 0.04 * k
        w, h = W / z, H / z
        drift = (W - w) * (0.5 + 0.35 * (k - 0.5) * (1 if self.cam % 2 == 0 else -1))
        y = (H - h) * (0.5 - 0.15 * (k - 0.5))
        return c.resize((W, H), Image.BILINEAR, box=(drift, y, drift + w, y + h))

    def frame(self, t) -> Image.Image:
        c = self._background(t).convert("RGBA")
        for e in self.els:
            r = e.at(t)
            if r:
                c.alpha_composite(r[0], (r[1], r[2]))
        c = self._camera(c, t)
        for a, b, sub in self.subs:   # les sous-titres restent fixes
            if a <= t < b:
                im = sub.at(t - a)
                c.alpha_composite(im, ((W - im.width) // 2, SUB_Y + (100 - im.height) // 2))
                break
        return c.convert("RGB")


# ------------------------------------------------------------------ sous-titres
def _chunks(text: str, max_chars=88) -> List[str]:
    """Découpe la voix en morceaux d'une ligne et demie au plus, aux ponctuations si possible."""
    parts = re.split(r"(?<=[.!?…;:,])\s+", _clean(text))
    out, cur = [], ""
    for p in parts:
        if len(p) > max_chars:   # phrase trop longue : coupe aux mots
            words = p.split()
            for w in words:
                if len(cur) + len(w) + 1 > max_chars and cur:
                    out.append(cur)
                    cur = w
                else:
                    cur = f"{cur} {w}".strip()
            continue
        if len(cur) + len(p) + 1 > max_chars and cur:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur} {p}".strip()
    if cur:
        out.append(cur)
    return out


class Sub:
    """Sous-titre « karaoké » : le mot dit est en or, ceux qui suivent en gris clair."""

    def __init__(self, text: str, spoken: float):
        self.block = Block(text, FONT_M, 1560, 40, 30, 2, fill=WHITE, gap=1.22, align="center")
        self.spoken = max(0.3, spoken)
        lens = [len(w[0]) + 1 for w in self.block.words]
        tot = float(sum(lens)) or 1.0
        acc, self.starts = 0.0, []
        for n in lens:   # instant où chaque mot commence, au prorata des lettres
            self.starts.append(acc / tot)
            acc += n
        self._cache = {}
        self.width, self.height = self.block.w + 64, self.block.h + 18

    def at(self, t_rel: float) -> Image.Image:
        k = t_rel / self.spoken
        cur = max([i for i, st in enumerate(self.starts) if st <= k] or [0]) if k < 1 else len(self.starts)
        im = self._cache.get(cur)
        if im is None:
            cols = [WHITE if i < cur else GOLD if i == cur else (190, 196, 192, 255) for i in range(len(self.block.words))]
            txt = self.block.render(colors=cols)
            im = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
            ImageDraw.Draw(im).rounded_rectangle((0, 0, self.width - 1, self.height - 1), 18, fill=(0, 0, 0, 165))
            im.alpha_composite(txt, (32, 6))
            self._cache[cur] = im
        return im


def add_subtitles(sc: Scene, voice_text: str, v_start: float, v_dur: float, hold: bool = True):
    """Sous-titres calés au prorata des caractères sur la durée de la voix de la scène."""
    chunks = _chunks(voice_text)
    total = sum(len(c) for c in chunks) or 1
    t = v_start
    for i, c in enumerate(chunks):
        d = v_dur * len(c) / total
        end = t + d if i < len(chunks) - 1 else (max(t + d, sc.duration - 0.15) if hold else t + d + 0.4)
        sc.subs.append((t, end, Sub(c, d)))
        t += d


# ------------------------------------------------------------------ gabarits
def phone_frame(h=760) -> tuple:
    """Cadre de téléphone (image RGBA) et rectangle de l'écran (x, y, w, h)."""
    w = int(h * 0.49)
    fr = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(fr)
    d.rounded_rectangle((0, 0, w - 1, h - 1), 56, fill=(16, 18, 17, 255), outline=(212, 175, 55, 255), width=4)
    b = 16
    d.rounded_rectangle((b, b, w - b - 1, h - b - 1), 40, fill=(0, 0, 0, 255))
    d.rounded_rectangle((w // 2 - 54, b + 12, w // 2 + 54, b + 38), 13, fill=(16, 18, 17, 255))   # encoche
    return fr, (b, b, w - 2 * b, h - 2 * b)


def _visual(sc: Scene, s: dict, lib: Library, cover: Optional[Image.Image], screens: dict, t0=0.25) -> bool:
    """Image de droite (personnage, objet, couverture ou capture du site). True si la colonne droite est occupée."""
    img_id = s.get("image")
    bx0, by0, bx1, by1 = IMG_BOX
    bw, bh = bx1 - bx0, by1 - by0
    cap = screens.get(screen_key(s.get("screen"), s.get("tap"))) if s.get("screen") else None
    if cap is not None:
        phone_scroll(sc, cap, bx0 + bw // 2, 175, t0)
        return True
    if img_id and lib.kind(img_id) == "photo":
        ph = lib.image(img_id)
        cw = int(bh * 0.8) if ph.height >= ph.width else bw
        ch = bh if ph.height >= ph.width else int(bw * ph.height / ph.width)
        card = _shadow(_cover_card(ph, cw, ch))
        sc.add(El(card, bx0 + (bw - cw) // 2 - 52, by0 + (bh - ch) // 2 - 52, t0, dx=40, dy=0, fade=0.6, role="visual",
                  amp=5, period=5.0))
        return True
    if img_id == "cover" and cover is not None:   # couverture entière (son texte reste lisible), dans la colonne de droite
        card = _cover_card(cover, bw, bh - 60, whole=True)
        cw, ch = card.size
        sc.add(El(_shadow(card), bx0 + (bw - cw) // 2 - 52, by0 + (bh - ch) // 2 - 52, t0, dx=40, dy=0, fade=0.6,
                  role="visual", amp=5, period=5.0))
        return True
    if img_id and lib.kind(img_id) in ("personnage", "objet"):
        im = lib.image(img_id)
        if im is None:
            return False
        kind = lib.kind(img_id)
        im = _contain(im, bw, bh if kind == "personnage" else int(bh * 0.86))
        halo = Image.new("RGBA", (bw + 200, bh + 200), (0, 0, 0, 0))   # halo doré derrière le sujet
        ImageDraw.Draw(halo).ellipse((140, 160, bw + 60, bh + 60), fill=(212, 175, 55, 70))
        halo = halo.filter(ImageFilter.GaussianBlur(70))
        sc.add(El(halo, bx0 - 100, by0 - 100, t0, dy=0, fade=0.8, role="visual"))
        x = bx0 + (bw - im.width) // 2
        y = by1 - im.height if kind == "personnage" else by0 + (bh - im.height) // 2
        sc.add(El(_shadow(im, 22, 120), x - 44, y - 44, t0 + 0.1, dx=36, dy=0, fade=0.55, role="visual",
                  amp=7 if kind == "personnage" else 12, period=3.4 if kind == "personnage" else 2.6))
        return True
    return False


def _closeup(s: dict, lib: Library, cover: Optional[Image.Image]) -> Optional[Image.Image]:
    """Gros plan du second plan : buste du personnage, objet en grand, ou couverture."""
    img_id = s.get("image")
    if img_id == "cover" and cover is not None:
        return _shadow(_cover_card(cover, 1500, 800, whole=True), 26, 150)
    kind = lib.kind(img_id or "")
    if kind == "photo":
        ph = lib.image(img_id)
        return _shadow(_cover_card(ph, 640, 820) if ph.height >= ph.width else _cover_card(ph, 900, 620), 26, 150)
    im = lib.image(img_id) if kind in ("personnage", "objet") else None
    if im is None:
        return None
    im = im.convert("RGBA")
    if kind == "personnage":   # haut du corps
        bbox = im.getchannel("A").getbbox() or (0, 0, im.width, im.height)
        top, hgt = bbox[1], bbox[3] - bbox[1]
        im = im.crop((bbox[0], top, bbox[2], top + int(hgt * 0.56)))
        im = _contain(im, 760, 900)
    else:
        im = _contain(im, 720, 720)
    return _shadow(im, 26, 130)


def _split_key(text: str) -> tuple:
    """(avant, mot clé, après) : le mot clé est celui en *astérisques* (sinon le plus long)."""
    toks = _emph_tokens(_auto_emph(text))
    idx = [i for i, (_w, e) in enumerate(toks) if e]
    if not idx:
        return "", " ".join(w for w, _e in toks), ""
    a, b = idx[0], idx[-1] + 1
    return (" ".join(w for w, _e in toks[:a]), " ".join(w for w, _e in toks[a:b]), " ".join(w for w, _e in toks[b:]))


def _tracked(text: str, size: int, fill, track: int = 5) -> Image.Image:
    """Petite ligne en capitales espacées (Poppins Medium)."""
    f = _font(FONT_M, size)
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    w = int(sum(d0.textlength(ch, font=f) + track for ch in text)) + 4
    im = Image.new("RGBA", (max(w, 1), int(size * 1.4)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x = 0.0
    for ch in text:
        d.text((x, 0), ch, font=f, fill=fill)
        x += d.textlength(ch, font=f) + track
    return im


def _fit_line(text: str, path_or_font, max_w: int, size: int, minimum: int, fill, upper=False) -> Image.Image:
    """Une ligne à la plus grande taille qui tient dans max_w."""
    t = text.upper() if upper else text
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    while True:
        f = path_or_font(size) if callable(path_or_font) else _font(path_or_font, size)
        if d0.textlength(t, font=f) <= max_w or size <= minimum:
            break
        size -= 4
    l, tp, r, b = f.getbbox(t)
    im = Image.new("RGBA", (int(r - l) + 10, int(b - tp) + 10), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((5 - l, 5 - tp), t, font=f, fill=fill)
    return im


class Punch(El):
    """Mot clé qui arrive en « coup de poing » : très grand puis se pose, avec fondu."""
    __slots__ = ("dur",)

    def __init__(self, img, x, y, t0, dur=0.32, role="text"):
        super().__init__(img, x, y, t0, dx=0, dy=0, fade=0.0, role=role)
        self.dur = dur

    def at(self, t):
        if t < self.t0 or (self.t1 is not None and t >= self.t1):
            return None
        k = min(1.0, (t - self.t0) / self.dur)
        if k >= 1:
            return self.img, self.x, self.y
        e = 1 - (1 - k) ** 3
        z = 1.0 + 0.7 * (1 - e)
        im = self.img.resize((max(1, int(self.img.width * z)), max(1, int(self.img.height * z))), Image.BILINEAR)
        im.putalpha(im.getchannel("A").point(lambda v, e=e: int(v * e)))
        return im, self.x - (im.width - self.img.width) // 2, self.y - (im.height - self.img.height) // 2

    def settled(self, t):
        return t >= self.t0 + self.dur


def kinetic_stack(sc: Scene, text: str, x: int, y: int, max_w: int, t0: float, role="text", right=False,
                  key_size=190, key_max_h=None) -> int:
    """Typographie cinétique en escalier : petite ligne en capitales espacées, mot clé géant (Anton, or),
    fin de phrase en italique. Chaque ligne a sa police, sa taille, sa position et son entrée. Renvoie la hauteur."""
    lead, key, tail = _split_key(text)
    lines = []
    if lead:
        im = _tracked(lead.upper(), 40, SOFT)
        if im.width > max_w:
            im = _fit_line(lead, FONT_M, max_w, 40, 26, SOFT, upper=True)
        lines.append(("lead", im))
    kim = _fit_line(key, FONT_D, max_w, key_size, 70, GOLD, upper=True)
    if key_max_h and kim.height > key_max_h:
        kim = kim.resize((int(kim.width * key_max_h / kim.height), key_max_h), Image.LANCZOS)
    lines.append(("key", kim))
    if tail:
        lines.append(("tail", Block(tail, FONT_I, max_w - 90, 60, 34, 2, gap=1.1).render()))
    yy, steps = y, [0, 40, 90]
    for i, (kind, im) in enumerate(lines):
        off = steps[min(i, 2)] if kind != "key" else steps[min(i, 2)] // 2
        lx = (x + max_w - im.width - off) if right else (x + off)
        if kind == "lead":
            sc.add(El(im, lx, yy, t0, dx=-70 if not right else 70, dy=0, fade=0.4, role=role))
            sc.add(Grow(_bar(90, 6), lx, yy + im.height + 2, t0 + 0.15, role=role))
            yy += im.height + 14
        elif kind == "key":
            sc.add(Punch(im, lx, yy, t0 + 0.3, role=role))
            yy += im.height + 8
        else:
            sc.add(El(im, lx, yy, t0 + 0.65, dx=0, dy=40, fade=0.45, role=role))
            yy += im.height
    return yy - y


def _shot_b(sc: Scene, s: dict, lib: Library, cover, t_cut: float, side_right: bool) -> bool:
    """Second plan au milieu de la scène : gros plan de l'image d'un côté, typographie cinétique de l'autre.
    La couverture de l'article passe seule en grand (son texte reste lisible, rien ne la recouvre)."""
    big = _closeup(s, lib, cover)
    key = {"title": s.get("title"), "point": s.get("title"), "quote": s.get("text"), "figure": s.get("value")}.get(s["type"])
    if big is None or not key:
        return False
    for e in sc.els:
        if e.role in ("text", "visual"):
            e.t1 = t_cut
    sc.cuts.append(t_cut)
    if s.get("image") == "cover":   # plan large sur la couverture entière, centrée
        sc.add(El(big, (W - big.width) // 2, max(60, (SUB_Y - 30 - big.height) // 2 + 20), t_cut, dx=0, dy=30, fade=0.4,
                  role="shotb", amp=4, period=5.0))
        return True
    is_char = lib.kind(s.get("image") or "") == "personnage"
    pad = 52   # marge d'ombre autour de l'image
    if side_right:   # le gros plan va à gauche, le texte à droite
        bx = 60
        tx = bx + big.width - pad + 60
        tw_ = W - 100 - tx
    else:
        bx = W - big.width - 40
        tx = 110
        tw_ = bx + pad - 60 - tx
    by = H - big.height + 40 if is_char else max(90, (SUB_Y - big.height) // 2 + 20)
    sc.add(El(big, bx, by, t_cut, dx=-50 if side_right else 50, dy=0, fade=0.35, role="shotb", amp=6, period=3.6))
    tw_ = max(420, tw_)
    if s["type"] == "figure":
        blk = Block(key, FONT_D, tw_, 230, 100, 1, fill=GOLD, gap=1.0)
        sc.add(Punch(blk.render(), tx, max(200, (SUB_Y - blk.h) // 2), t_cut + 0.1, role="shotb"))
    elif s["type"] == "quote":
        blk = Block(f"« {_auto_emph(key)} »", FONT_B, tw_, 64, 40, 5, gap=1.18, big=1.2)
        ty = max(200, (SUB_Y - blk.h) // 2)
        pop = sc.add(Pop(blk, tx, ty, t_cut + 0.1, step=0.12, role="shotb"))
        sc.add(Grow(_bar(160), tx, ty + blk.h + 16, t_cut + 0.1 + len(pop.wimgs) * 0.12 + 0.2, role="shotb"))
    else:   # typographie cinétique en escalier
        h_est = 380
        kinetic_stack(sc, key, tx, max(170, (SUB_Y - h_est) // 2), tw_, t_cut + 0.05, role="shotb", right=not side_right,
                      key_max_h=300)
    return True


def _mirror(sc: Scene):
    """Image à gauche, texte à droite (une scène sur deux)."""
    for e in sc.els:
        if e.role == "text":
            e.x += IMG_BOX[0] - X0 - 80
            e.dx = -e.dx
        elif e.role == "visual":
            e.x -= IMG_BOX[0] - 60
            e.dx = -e.dx


def _bg_for(s: dict, lib: Library) -> tuple:
    """Fond de la scène : décor de la bibliothèque (assombri, zoom lent) ou dégradé maison."""
    img_id = s.get("image")
    if img_id and lib.kind(img_id) == "photo":   # portrait : la photo floutée et assombrie en fond
        im = ImageOps.fit(lib.image(img_id).convert("RGB"), (W // 4, H // 4), Image.LANCZOS)
        im = im.filter(ImageFilter.GaussianBlur(6)).resize((W, H), Image.BILINEAR).convert("RGBA")
        im.alpha_composite(Image.new("RGBA", (W, H), (5, 9, 7, 185)))
        return im.convert("RGB"), False
    if img_id and lib.kind(img_id) == "decor":
        im = lib.image(img_id)
        if im is not None:
            im = ImageOps.fit(im.convert("RGB"), (W, H), Image.LANCZOS)
            shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(shade)
            for x in range(0, W, 8):   # dégradé : très sombre à gauche (texte), plus clair à droite
                a = int(225 - 120 * max(0.0, (x - 500) / (W - 500)))
                d.rectangle((x, 0, x + 8, H), fill=(5, 9, 7, a))
            out = im.convert("RGBA")
            out.alpha_composite(shade)
            return out.convert("RGB"), True
    return _base_bg(), False


class Equalizer(El):
    """Barres d'égaliseur animées (la musique joue)."""
    __slots__ = ("n", "bw", "bh", "seed")

    def __init__(self, x, y, t0, n=24, bw=12, bh=90, role="text", seed=0):
        super().__init__(Image.new("RGBA", (n * (bw + 6), bh), (0, 0, 0, 0)), x, y, t0, dx=0, dy=0, fade=0.0, role=role)
        self.n, self.bw, self.bh, self.seed = n, bw, bh, seed

    def at(self, t):
        if t < self.t0 or (self.t1 is not None and t >= self.t1):
            return None
        im = Image.new("RGBA", self.img.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        k = min(1.0, (t - self.t0) / 0.5)
        for i in range(self.n):
            v = 0.5 + 0.5 * math.sin(t * (5.0 + (i * 7 + self.seed) % 5) + i * 1.7) * math.sin(t * 2.3 + i * 0.6 + self.seed)
            h = max(6, int(self.bh * k * (0.25 + 0.75 * abs(v))))
            x = i * (self.bw + 6)
            d.rounded_rectangle((x, self.bh - h, x + self.bw, self.bh), 4, fill=GOLD if i % 3 else GREEN)
        return im, self.x, self.y

    def settled(self, t):
        return False


def _track_scene(sc: Scene, s: dict, lib: "Library", idx: int, v_start: float, v_dur: float):
    """Une nouveauté : grande pochette, numéro, artiste en très grand, titre en italique, égaliseur."""
    cov = lib.image(s.get("image") or "")
    side = 640
    left = idx % 2 == 1   # pochette à gauche une fois sur deux
    cx = 150 if left else W - 150 - side
    if cov is not None:
        card = _shadow(_cover_card(cov, side, side, radius=28, ring=6), 30, 170)
        sc.add(Punch(card, cx - 60, 200 - 60, 0.15, dur=0.4, role="visual"))
    tx = cx + side + 90 if left else 120
    tw_ = W - 120 - tx if left else cx - 90 - tx
    y = 230
    lead = _tracked(f"BRAND NEW · N° {s.get('rank') or idx}", 34, GREEN)
    sc.add(El(lead, tx, y, 0.2, dx=-60, dy=0, fade=0.35))
    sc.add(Grow(_bar(110, 6), tx, y + lead.height + 2, 0.35))
    y += lead.height + 26
    art = _fit_line(s.get("artist") or "", FONT_D, tw_, 170, 64, GOLD, upper=True)
    sc.add(Punch(art, tx, y, 0.45))
    y += art.height + 16
    ttl = Block(f"« {s.get('title') or ''} »", FONT_I, tw_, 64, 36, 2, gap=1.1)
    sc.add(El(ttl.render(), tx, y, 0.8, dy=36, fade=0.45))
    y += ttl.h + 24
    if s.get("genre"):
        sc.add(El(_pill_img(s["genre"][:28], 28, fill=(255, 255, 255, 28), color=WHITE), tx, y, 1.0, dx=-30, dy=0))
        y += 80
    sc.add(Equalizer(tx, max(y + 10, 700), v_start + v_dur, n=min(30, max(12, tw_ // 18)), role="text", seed=idx * 3))


def build_scene(s: dict, idx: int, n: int, duration: float, v_start: float, v_dur: float,
                lib: Library, cover: Optional[Image.Image], meta: dict, screens: Optional[dict] = None) -> Scene:
    bg, decor = _bg_for(s, lib)
    sc = Scene(duration, bg.copy(), zoom=decor, cam=idx)
    chrome = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _chrome(chrome, meta.get("kicker") or "")
    sc.add(El(chrome.crop(chrome.getbbox() or (0, 0, 1, 1)), *(chrome.getbbox() or (0, 0))[:2], 0, dy=0,
              fade=0.0 if idx else 0.5, role="chrome"))
    t = s["type"]
    if t == "track":   # Brand New : pochette, artiste, titre, égaliseur, pendant que l'extrait joue
        _track_scene(sc, s, lib, idx, v_start, v_dur)
        add_subtitles(sc, s.get("voice") or "", v_start, v_dur, hold=False)   # l'extrait joue ensuite sans sous-titre
        return sc
    right = _visual(sc, s, lib, cover, screens or {}) if t not in ("compare", "cta") and not decor else False
    tw = TEXT_W_IMG if right else TEXT_W_FULL
    y = 230

    if t == "title":
        k = sc.add(El(_pill_img(meta.get("label") or "MBOAZICK · CONSEILS", 28), X0, y, 0.15))
        y += k.img.height + 34
        h = kinetic_stack(sc, s["title"], X0, y, tw, 0.35, key_size=170, key_max_h=260)
        y += h + 30
        if s.get("subtitle"):
            sc.add(El(_text_img(s["subtitle"], FONT_M, tw, 40, 28, 2, fill=SOFT), X0, y, 1.2))

    elif t == "point":
        k = sc.add(El(_pill_img("À RETENIR", 26, fill=GOLD), X0, y, 0.1))
        y += k.img.height + 30
        ti = sc.add(Pop(Block(_auto_emph(s["title"]), FONT_B, tw, 66, 42, 3, big=1.15), X0, y, 0.3))
        y += ti.img.height + 26
        sc.add(El(_text_img(s["text"], FONT_M, tw, 42, 30, 6, fill=SOFT, gap=1.24), X0, y, 0.7))

    elif t in ("list", "steps"):
        ti = sc.add(Typing(Block(s["title"], FONT_B, tw, 60, 40, 2, big=1.12), X0, y, 0.15, cps=32))
        y += ti.img.height + 34
        items = s["items"]
        span = max(0.6, min(duration * 0.75, v_dur * 0.9) - 0.6)
        size = 42 if len(items) <= 4 else 36
        for i, it in enumerate(items):
            row = Image.new("RGBA", (tw, 200), (0, 0, 0, 0))
            d = ImageDraw.Draw(row)
            if t == "steps":
                d.ellipse((0, 0, 62, 62), fill=GREEN)
                f = _font(FONT_B, 32)
                num = str(i + 1)
                d.text((31 - d.textlength(num, font=f) / 2, 8), num, font=f, fill=INK)
                off = 88
            else:
                d.rounded_rectangle((6, 22, 26, 42), 6, fill=GOLD)
                off = 54
            txt = _text_img(it, FONT_M, tw - off, size, 28, 2, gap=1.18)
            row.alpha_composite(txt, (off, 6 if t == "steps" else 2))
            row = row.crop((0, 0, tw, max(66, txt.height + 8)))
            sc.add(El(row, X0, y, 0.6 + i * span / max(1, len(items)), dx=-24, dy=0))
            y += row.height + (22 if len(items) <= 4 else 12)

    elif t == "figure":
        center = not right
        cx_w = tw
        if s.get("title"):
            ti = _text_img(s["title"], FONT_B, cx_w, 50, 36, 2, fill=SOFT, align="center" if center else "left")
            sc.add(El(ti, X0 + (cx_w - ti.width) // 2 if center else X0, y, 0.15))
            y += ti.height + 20
        make = lambda v: _text_img(v, FONT_B, cx_w, 230, 110, 1, fill=GOLD, align="center" if center else "left", gap=1.0)  # noqa: E731
        val = sc.add(Counter(s["value"], make, X0, y, 0.45, center_w=cx_w if center else 0))
        y += val.img.height + 10
        lab = _text_img(s["label"], FONT_M, cx_w, 52, 34, 2, align="center" if center else "left")
        sc.add(El(lab, X0 + (cx_w - lab.width) // 2 if center else X0, y, 0.9))

    elif t == "compare":
        if s.get("title"):
            ti = _text_img(s["title"], FONT_B, 1600, 56, 38, 1, align="center")
            sc.add(El(ti, (W - ti.width) // 2, 200, 0.1))
        pw = 800
        built = []
        for side in ("left", "right"):
            txts = [_text_img(it, FONT_M, pw - 150, 38, 28, 2, fill=SOFT, gap=1.16) for it in s[side]["items"]]
            built.append((s[side], txts, 120 + sum(max(70, x.height + 18) for x in txts) + 30))
        ph = max(320, max(b[2] for b in built))
        top = max(300, (SUB_Y - 30 + 260 - ph) // 2)
        for j, (b, txts, _h) in enumerate(built):
            col = RED if j == 0 else GREEN
            p = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
            d = ImageDraw.Draw(p)
            d.rounded_rectangle((0, 0, pw - 1, ph - 1), 30, fill=(18, 24, 21, 225), outline=col, width=4)
            d.text((44, 34), b["title"], font=_font(FONT_B, 46), fill=col)
            yy = 120
            for txt in txts:
                if j == 0:
                    d.line((48, yy + 20, 72, yy + 44), fill=col, width=6)
                    d.line((72, yy + 20, 48, yy + 44), fill=col, width=6)
                else:
                    d.line((46, yy + 32, 58, yy + 44), fill=col, width=6)
                    d.line((58, yy + 44, 80, yy + 18), fill=col, width=6)
                p.alpha_composite(txt, (104, yy + 4))
                yy += max(70, txt.height + 18)
            x = 120 + j * (pw + 80)
            sc.add(El(p, x, top, 0.3 if j == 0 else max(1.2, v_start + v_dur * 0.45), dy=30))

    elif t == "quote":
        q = _text_img("“", FONT_B, 300, 240, 240, 1, fill=GOLD, gap=1.0)
        sc.add(El(q, X0 - 10, y - 90, 0.1, dy=0))
        tx = sc.add(Pop(Block(_auto_emph(s["text"]), FONT_M, tw, 56, 36, 5, gap=1.24, big=1.12), X0, y + 120, 0.35, step=0.09))
        if s.get("author"):
            sc.add(El(_text_img(f"— {s['author']}", FONT_B, tw, 36, 28, 1, fill=GOLD), X0, y + 140 + tx.img.height, 0.9))

    elif t == "cta":
        lg = _logo_rgba(420)
        sc.add(El(lg, X0, 210, 0.1))
        y = 210 + lg.height + 40
        ti = sc.add(Typing(Block(s["title"], FONT_B, 980, 72, 44, 2, big=1.1), X0, y, 0.35))
        y += ti.img.height + 30
        url = s["url"]
        d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
        size = 34
        while size > 22 and d0.textlength(url, font=_font(FONT_B, size)) > 1060:
            size -= 2
        if d0.textlength(url, font=_font(FONT_B, size)) > 1060:   # adresse trop longue : le QR code porte l'adresse exacte
            url = re.sub(r"^(mboazick\.com/blog).*", r"\1", url)
            size = 34
        sc.add(El(_pill_img(url, size, fill=GOLD, color=INK, pad_x=30, pad_y=14), X0, y, 0.6))
        y += 110
        sc.add(El(_pill_img("Abonne-toi à MBOAZICK", 32, fill=(255, 255, 255, 30), color=WHITE), X0, y, 1.0))
        listen = "/artistes/" in s["url"] or "/playlists/" in s["url"]
        cap = (screens or {}).get(screen_key(s.get("screen"), s.get("tap"))) if s.get("screen") else None
        if cap is not None:   # la vraie page (article, profil, playlist) dans un téléphone, QR plus petit à gauche
            phone_scroll(sc, cap, 1480, 150, 0.4, height=760)
            qr = qr_card(s["url"], 200, "Scanne-moi")
            if qr is not None:   # à côté du logo, loin des sous-titres
                sc.add(El(_shadow(qr, 18, 120), 600 - 36, 140 - 36, 0.9, dx=0, dy=30, fade=0.5))
        else:
            qr = qr_card(s["url"], 400, "Scanne pour écouter" if listen else "Scanne pour lire l'article")
            if qr is not None:
                sc.add(El(_shadow(qr, 24, 140), 1340 - 48, 230 - 48, 0.5, dx=40, dy=0, fade=0.6))
    else:   # type inconnu : texte seul
        sc.add(El(_text_img(s.get("title") or s.get("text") or "", FONT_B, tw, 60, 36, 5), X0, y, 0.2))

    mirrored = right and idx % 2 == 1 and t in ("point", "quote", "list", "steps", "figure")
    if mirrored:
        _mirror(sc)
    # second plan au milieu des scènes longues (pas sur les captures d'écran : on les laisse défiler)
    add_subtitles(sc, s.get("voice") or "", v_start, v_dur)
    if right and not s.get("screen") and t in ("title", "point", "quote", "figure") and duration > 5.5:
        # coupe sur un changement de sous-titre, le plus près des 55 % de la voix
        target = v_start + v_dur * 0.55
        bounds = [a for a, _b, _im in sc.subs[1:]] or [target]
        cut = min(bounds, key=lambda b: abs(b - target))
        if 2.2 <= cut <= duration - 1.8:
            _shot_b(sc, s, lib, cover, cut, side_right=not mirrored)
    return sc


def qr_card(url: str, side: int, caption: str = "Scanne pour lire l'article") -> Optional[Image.Image]:
    """QR code vers l'article, sur carte blanche avec légende."""
    try:
        import segno
    except ImportError:
        return None
    full = url if url.startswith("http") else f"https://{url}"
    buf = io.BytesIO()
    segno.make(full, error="m").save(buf, kind="png", scale=10, border=2)
    q = Image.open(io.BytesIO(buf.getvalue())).convert("RGBA").resize((side - 60, side - 60), Image.NEAREST)
    card = Image.new("RGBA", (side, side + 70), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((0, 0, side - 1, side + 69), 28, fill=WHITE)
    card.alpha_composite(q, (30, 30))
    f = _font(FONT_M, 26)
    t = caption
    d.text(((side - d.textlength(t, font=f)) / 2, side - 6), t, font=f, fill=INK)
    return card


# ------------------------------------------------------------------ miniature YouTube
def thumbnail(title: str, cover: Optional[Image.Image], lib: Library, fallback_img: Optional[str] = None) -> Image.Image:
    tw_, th_ = 1280, 720
    c = Image.new("RGBA", (tw_, th_), BG + (255,))
    c.alpha_composite(_base_bg().resize((tw_, th_)).convert("RGBA"))
    if cover is not None:
        im = ImageOps.fit(cover.convert("RGB"), (640, 720), Image.LANCZOS).convert("RGBA")
        fade = Image.new("L", (640, 720), 255)
        d = ImageDraw.Draw(fade)
        for x in range(0, 220):
            d.line((x, 0, x, 720), fill=int(255 * x / 220))
        im.putalpha(fade)
        c.alpha_composite(im, (640, 0))
    elif fallback_img and lib.image(fallback_img) is not None:
        im = _contain(lib.image(fallback_img), 560, 640)
        c.alpha_composite(im, (1280 - im.width - 40, 720 - im.height))
    d = ImageDraw.Draw(c)
    lg = _logo_rgba(190)
    c.alpha_composite(lg, (56, 44))
    f, rows = _wrap_fit(title.replace("*", "").upper(), FONT_B, 700, 92, 50, 4)
    lh = int(f.size * 1.08)
    y = 44 + lg.height + max(30, (720 - 44 - lg.height - lh * len(rows) - 60) // 2)
    for i, r in enumerate(rows):
        d.text((56, y + i * lh), r, font=f, fill=GOLD if i == 0 else WHITE, stroke_width=4, stroke_fill=(0, 0, 0, 255))
    d.rounded_rectangle((56, y + lh * len(rows) + 16, 56 + 160, y + lh * len(rows) + 28), 6, fill=GREEN)
    return c.convert("RGB")
