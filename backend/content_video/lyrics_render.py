"""Vidéo lyrics MBOAZICK : 16:9 complète pour YouTube, Short 9:16 du refrain, miniature.

Rendu léger (Pillow + ffmpeg) : le fond est une seule image qui zoome lentement, les paroles sont une suite
d'images transparentes (une par ligne, durée = calage) superposées par ffmpeg. Aucune image n'est dessinée
à chaque frame en Python.

render_lyrics(spec, out, ffmpeg, vertical=False) — spec :
  title, artist, lines [{text, start}], duration, audio (chemin), bg (chemin ou None), cover (chemin),
  start (début de l'extrait, pour le Short), length (durée de l'extrait)
render_thumbnail(spec, out)
"""
from __future__ import annotations

import os
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from content_video.render import FONT_B, FONT_M, GOLD, GREEN, LOGO, _clean, _font

WHITE, DIM = (255, 255, 255, 255), (220, 220, 220, 150)
FPS = 25


def _logo_rgba(width: int) -> Image.Image:
    """Le logo est sur fond noir : sa luminosité devient la transparence."""
    lg = Image.open(LOGO).convert("RGB")
    lg = lg.resize((width, int(lg.height * width / lg.width)), Image.LANCZOS)
    alpha = lg.convert("L").point(lambda v: min(255, int(v * 1.6)))
    out = lg.convert("RGBA")
    out.putalpha(alpha)
    return out


def _wrap(draw, text, font, max_w, max_lines=2):
    words, rows, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            rows.append(cur)
            cur = w
    if cur:
        rows.append(cur)
    if len(rows) > max_lines:   # trop long : on réduit la police
        return None
    return rows


def _fit_rows(draw, text, path, max_w, size, minimum, max_lines=2):
    while size >= minimum:
        f = _font(path, size)
        rows = _wrap(draw, text, f, max_w, max_lines)
        if rows:
            return f, rows
        size -= 4
    f = _font(path, minimum)
    return f, (_wrap(draw, text, f, max_w, 99) or [text])[:max_lines]


def _centered(draw, rows, font, cx, y, fill, stroke=3, gap=1.18):
    lh = int(font.size * gap)
    for i, r in enumerate(rows):
        w = draw.textlength(r, font=font)
        draw.text((cx - w / 2, y + i * lh), r, font=font, fill=fill, stroke_width=stroke, stroke_fill=(0, 0, 0, 200))
    return y + len(rows) * lh


def _background(spec, size, dark_bottom=True, cover_right=False):
    W, H = size
    if spec.get("bg") and os.path.exists(spec["bg"]):
        img = ImageOps.fit(Image.open(spec["bg"]).convert("RGB"), (int(W * 1.1), int(H * 1.1)), Image.LANCZOS)
    else:   # secours : pochette floutée en plein écran, pochette nette au centre
        cover = Image.open(spec["cover"]).convert("RGB")
        img = ImageOps.fit(cover, (int(W * 1.1), int(H * 1.1))).filter(ImageFilter.GaussianBlur(28))
        img = Image.blend(img, Image.new("RGB", img.size, (0, 0, 0)), 0.45)
        side = int(min(W, H) * (0.44 if W > H else 0.6))
        sharp = ImageOps.fit(cover, (side, side), Image.LANCZOS)
        if cover_right:
            img.paste(sharp, (int(img.width * 0.62), (img.height - side) // 2))
        else:
            img.paste(sharp, ((img.width - side) // 2, int(img.height * (0.1 if W > H else 0.17))))
    if not dark_bottom:
        return img
    # dégradé sombre en bas pour la lisibilité des paroles
    grad = Image.linear_gradient("L").resize(img.size).point(lambda v: int(max(0, v - 90) * 1.25))
    return Image.composite(Image.new("RGB", img.size, (0, 0, 0)), img, grad)


def _overlays(spec, size, tmp, vertical):
    """Images transparentes des paroles + liste concat ffmpeg (durées)."""
    W, H = size
    start = float(spec.get("start") or 0)
    length = float(spec.get("length") or spec["duration"])
    end = start + length
    lines = [ln for ln in spec["lines"] if ln.get("text")]
    title, artist = _clean(spec["title"]), _clean(spec["artist"])
    logo = _logo_rgba(int(W * (0.16 if not vertical else 0.3)))
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    max_w = W * (0.84 if not vertical else 0.86)
    big = (78, 46) if not vertical else (76, 48)
    y_cur = H * (0.66 if not vertical else 0.58)

    def base(header=True):
        im = Image.new("RGBA", size, (0, 0, 0, 0))
        im.alpha_composite(logo, (int(W * 0.035), int(H * 0.04)))
        if header:
            d = ImageDraw.Draw(im)
            f = _font(FONT_M, 30 if not vertical else 36)
            label = f"{artist} — {title}"
            if vertical:
                _centered(d, [label[:48]], f, W / 2, int(H * 0.04 + logo.height + 30), (255, 255, 255, 230), 2)
            else:
                w = d.textlength(label[:70], font=f)
                d.text((W * 0.965 - w, H * 0.055), label[:70], font=f, fill=(255, 255, 255, 220), stroke_width=2, stroke_fill=(0, 0, 0, 160))
        return im

    def card(kind, cur=None, nxt=None):
        im = base(header=kind not in ("intro", "outro"))
        d = ImageDraw.Draw(im)
        if kind == "intro":
            f, rows = _fit_rows(d, title, FONT_B, max_w, 110 if not vertical else 104, 56, 3)
            y0 = int(H * (0.64 if not vertical else 0.58))
            y = _centered(d, rows, f, W / 2, y0, WHITE)
            _centered(d, [artist], _font(FONT_M, 50), W / 2, y + 16, (255, 255, 255, 230), 2)
            pill_f = _font(FONT_B, 30)
            tw = d.textlength("LYRICS", font=pill_f)
            px, py = W / 2 - tw / 2 - 22, y0 - 70
            d.rounded_rectangle((px, py, px + tw + 44, py + 50), 25, fill=GOLD + (255,))
            d.text((px + 22, py + 6), "LYRICS", font=pill_f, fill=(10, 10, 10, 255))
        elif kind == "outro":
            f, rows = _fit_rows(d, f"Écoute « {title} »", FONT_B, max_w, 72, 44, 2)
            y = _centered(d, rows, f, W / 2, int(H * (0.58 if not vertical else 0.52)), WHITE)
            _centered(d, ["sur mboazick.com"], _font(FONT_B, 64), W / 2, y + 10, GREEN + (255,), 3)
        elif kind == "gap":
            _centered(d, ["♪"], _font(FONT_B, 90), W / 2, int(y_cur), (255, 255, 255, 200), 3)
        else:
            f, rows = _fit_rows(d, _clean(cur), FONT_B, max_w, big[0], big[1], 2)
            y = _centered(d, rows, f, W / 2, int(y_cur), WHITE)
            if nxt:
                f2, rows2 = _fit_rows(d, _clean(nxt), FONT_M, max_w, 44 if not vertical else 46, 32, 1)
                _centered(d, rows2, f2, W / 2, y + 22, DIM, 2)
        return im

    # segments [t0, t1, image] dans la fenêtre [start, end]
    segs = []
    first = lines[0]["start"] if lines else end
    if first - start > 1.0:
        segs.append((start, min(first, end), card("intro")))
    for i, ln in enumerate(lines):
        t0 = ln["start"]
        t1 = lines[i + 1]["start"] if i + 1 < len(lines) else min(end, t0 + 6.0)
        if t1 <= start or t0 >= end:
            continue
        # un long passage sans chant après la ligne : « ♪ » à partir de 6 s
        if t1 - t0 > 9.0:
            segs.append((max(t0, start), min(t0 + 6.0, end), card("line", ln["text"], lines[i + 1]["text"] if i + 1 < len(lines) else None)))
            segs.append((max(t0 + 6.0, start), min(t1, end), card("gap")))
        else:
            segs.append((max(t0, start), min(t1, end), card("line", ln["text"], lines[i + 1]["text"] if i + 1 < len(lines) else None)))
    last = segs[-1][1] if segs else start
    outro_len = 3.0 if vertical else 6.0
    if end - last > 0.2:
        segs.append((last, end, card("outro" if end - last <= outro_len + 8 else "gap")))
    if vertical and segs:   # le Short se termine toujours sur l'appel à écouter
        cut = end - outro_len
        segs = [(a, min(b, cut), im) for a, b, im in segs if a < cut] + [(cut, end, card("outro"))]
    listing = []
    for k, (a, b, im) in enumerate(segs):
        if b - a < 0.04:
            continue
        p = os.path.join(tmp, f"l{k:04d}.png")
        im.save(p)
        listing.append((p, b - a))
    lst = os.path.join(tmp, "lines.txt")
    with open(lst, "w") as f:
        for p, d in listing:
            f.write(f"file '{p}'\nduration {d:.3f}\n")
        if listing:
            f.write(f"file '{listing[-1][0]}'\n")   # le concat de ffmpeg ignore la durée de la dernière image sans ça
    return lst


def render_lyrics(spec: dict, out_path: str, ffmpeg: str = "ffmpeg", vertical: bool = False) -> str:
    size = (1080, 1920) if vertical else (1920, 1080)
    W, H = size
    start = float(spec.get("start") or 0)
    length = float(spec.get("length") or spec["duration"])
    with tempfile.TemporaryDirectory() as tmp:
        bg = os.path.join(tmp, "bg.jpg")
        _background(spec, size).save(bg, quality=92)
        lst = _overlays(spec, size, tmp, vertical)
        n = int(length * FPS) + FPS
        fade_out = max(0.0, length - 1.5)
        flt = (f"[0:v]zoompan=z='1+0.06*on/{n}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=1:s={W}x{H}:fps={FPS},"
               f"setsar=1[bgv];[1:v]fps={FPS},format=rgba[txt];[bgv][txt]overlay=0:0:format=auto,"
               f"fade=t=in:st=0:d=0.8,fade=t=out:st={fade_out:.2f}:d=1.5,format=yuv420p[v];"
               f"[2:a]afade=t=in:st=0:d={0.4 if start else 0.05},afade=t=out:st={fade_out:.2f}:d=1.5[a]")
        cmd = [ffmpeg, "-y", "-v", "error", "-loop", "1", "-framerate", str(FPS), "-t", f"{length:.2f}", "-i", bg,
               "-f", "concat", "-safe", "0", "-i", lst,
               "-ss", f"{start:.2f}", "-t", f"{length:.2f}", "-i", spec["audio"],
               "-filter_complex", flt, "-map", "[v]", "-map", "[a]",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-tune", "stillimage", "-r", str(FPS),
               "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", out_path]
        subprocess.run(cmd, check=True, timeout=3000)
    return out_path


def render_thumbnail(spec: dict, out_path: str) -> str:
    W, H = 1280, 720
    img = _background(spec, (W, H), dark_bottom=False, cover_right=True).resize((W, H)).convert("RGBA")
    shade = Image.linear_gradient("L").rotate(-90).resize((W, H)).point(lambda v: int(max(0, v - 60) * 1.1))
    img = Image.composite(Image.new("RGBA", (W, H), (0, 0, 0, 255)), img, shade)
    d = ImageDraw.Draw(img)
    img.alpha_composite(_logo_rgba(210), (44, 36))
    title, artist = _clean(spec["title"]), _clean(spec["artist"])
    f, rows = _fit_rows(d, title.upper(), FONT_B, 640, 96, 48, 3)
    y = 250
    for r in rows:
        d.text((60, y), r, font=f, fill=WHITE, stroke_width=4, stroke_fill=(0, 0, 0, 220))
        y += int(f.size * 1.1)
    d.text((60, y + 10), artist, font=_font(FONT_M, 48), fill=(255, 255, 255, 235), stroke_width=3, stroke_fill=(0, 0, 0, 200))
    pf = _font(FONT_B, 40)
    tw = d.textlength("LYRICS", font=pf)
    d.rounded_rectangle((60, 170, 60 + tw + 50, 230), 30, fill=GOLD + (255,))
    d.text((85, 175), "LYRICS", font=pf, fill=(10, 10, 10, 255))
    img.convert("RGB").save(out_path, quality=92)
    return out_path
