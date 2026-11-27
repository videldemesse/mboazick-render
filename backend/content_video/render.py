"""MBOAZICK promo video renderer (vertical 720x1280, 15/30/45 s — 50 s for beats, H.264 + AAC).

Pure Pillow + numpy + ffmpeg (imageio-ffmpeg's static binary on the server).
Three templates share the same layout:
- "release": NOUVELLE SORTIE / NOUVEL EP… — cover, title, artist, equalizer
  driven by the real audio, call to action.
- "presale": PRÉVENTE — same, with the release date and a pre-order call.
- "beat": NOUVEAU BEAT EXCLUSIF (MBOA BEAT) — gold accent, genre/BPM/price
  line and a « commande-le sur mboazick.com » call (tagged preview only).

render_video(spec, out_path, ffmpeg_exe) — spec keys:
  template, kicker, title, artist, meta, cover (path), audio (path),
  audio_start, url, cta_title, cta_sub, cta_note, date_line (presale),
  voice (optional path to a voice-over), duration (15, 30 or 45 s; 50 s for beats)

Timeline: logo (0-1.8 s) → the voice-over presents the artist and the track
over the music, kept low → the music comes up and plays on its own
(cover pulsing on the beat, progress bar) → call to action (last 4 s).
"""
from __future__ import annotations

import functools
import os
import re
import subprocess

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H, FPS = 1080, 1920, 25
DUR = 15.0           # default duration
VOICE_START = 1.6    # the voice starts right after the logo
CTA_LEN = 4.0        # call-to-action screen at the end
GREEN, GOLD, ORANGE = (0, 217, 126), (255, 190, 40), (255, 107, 53)
WHITE, GREY, BLACK = (244, 244, 244), (168, 168, 168), (5, 5, 5)
HERE = os.path.dirname(os.path.abspath(__file__))
FONT_B = os.path.join(HERE, "assets", "fonts", "Poppins-Bold.ttf")
FONT_M = os.path.join(HERE, "assets", "fonts", "Poppins-Medium.ttf")
LOGO = os.path.join(HERE, "assets", "logo.png")


# Emojis and pictographs: Poppins has no glyph for them (they would show as empty boxes).
_NO_GLYPH = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]")


def _clean(text: str) -> str:
    return " ".join(_NO_GLYPH.sub("", text or "").split())


@functools.lru_cache(maxsize=256)
def _font(path, size):
    return ImageFont.truetype(path, size)


def _ease(t):
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def _back(t, s=1.6):
    t = min(1.0, max(0.0, t)) - 1
    return t * t * ((s + 1) * t + s) + 1


def _p(t, start, length):
    return min(1.0, max(0.0, (t - start) / length))


def _fit(draw, text, path, max_w, start, minimum=36):
    size = start
    while size > minimum and draw.textlength(text, font=_font(path, size)) > max_w:
        size -= 2
    return _font(path, size)


def _dim(color, a):
    return tuple(int(c * a) for c in color)


_LOGO_CACHE: dict = {}


def _screen(base, logo, cx, cy, width, alpha=1.0):
    """Logo drawn on black, pasted with a 'screen' blend (black vanishes).
    Resized logos are cached (width rounded to 4 px, alpha to 5 %)."""
    lw = int(round(width / 4.0) * 4)
    if lw < 4 or alpha <= 0.02:
        return
    key = (id(logo), lw, round(min(1.0, alpha) * 20))
    lg = _LOGO_CACHE.get(key)
    if lg is None:
        lg = logo.resize((lw, int(logo.height * lw / logo.width)), Image.BILINEAR)
        if key[2] < 20:
            lg = Image.eval(lg, lambda v, a=key[2] / 20: int(v * a))
        if len(_LOGO_CACHE) > 400:
            _LOGO_CACHE.clear()
        _LOGO_CACHE[key] = lg
    x, y = int(cx - lg.width / 2), int(cy - lg.height / 2)
    region = base.crop((x, y, x + lg.width, y + lg.height))
    base.paste(ImageChops.screen(region, lg), (x, y))


def _decode(ffmpeg, path, start=0.0, dur=None):
    cmd = [ffmpeg, "-v", "error", "-ss", str(start)]
    if dur:
        cmd += ["-t", str(dur)]
    cmd += ["-i", path, "-ac", "1", "-ar", "22050", "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True, timeout=120).stdout
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768


def audio_length(ffmpeg, path) -> float:
    try:
        return len(_decode(ffmpeg, path)) / 22050
    except Exception:
        return 0.0


def best_start(ffmpeg, audio_path, length=DUR):
    """Start of the loudest `length`-second window (skips quiet intros)."""
    try:
        s = _decode(ffmpeg, audio_path)
    except Exception:
        return 0.0
    sr = 22050
    if len(s) <= length * sr:
        return 0.0
    hop = sr // 2
    energy = np.array([np.sqrt(np.mean(s[i:i + hop] ** 2)) for i in range(0, len(s) - hop, hop)])
    win = max(1, int(length * 2))
    sums = np.convolve(energy, np.ones(win), "valid")
    return float(np.argmax(sums) * 0.5) if len(sums) else 0.0


def plan_audio(ffmpeg, audio_path, duration, voice_len):
    """Where to cut the song so its strongest part starts right when the voice
    ends. Returns (audio_start, duration) — duration shrinks if the audio is short."""
    total = audio_length(ffmpeg, audio_path)
    if total <= 0:
        return 0.0, duration
    duration = max(10.0, min(duration, total))
    voice_end = VOICE_START + voice_len if voice_len else VOICE_START
    song_len = max(6.0, duration - voice_end - 1.0)
    hook = best_start(ffmpeg, audio_path, min(song_len, 20.0))
    start = hook - (voice_end - 0.6)          # the hook lands as the voice finishes
    start = min(max(0.0, start), max(0.0, total - duration))
    return start, duration


def _levels(samples, n_frames, n_bands=24):
    sr, win = 22050, 2048
    hop = sr / FPS
    out = np.zeros((n_frames, n_bands))
    edges = np.geomspace(40, 8000, n_bands + 1)
    freqs = np.fft.rfftfreq(win, 1 / sr)
    masks = [(freqs >= edges[b]) & (freqs < edges[b + 1]) for b in range(n_bands)]
    window = np.hanning(win)
    for f in range(n_frames):
        i = int(f * hop)
        chunk = samples[i:i + win]
        if len(chunk) < win:
            chunk = np.pad(chunk, (0, win - len(chunk)))
        spec = np.abs(np.fft.rfft(chunk * window))
        out[f] = [spec[m].mean() if m.any() else 0 for m in masks]
    out = np.log1p(out)
    out /= np.maximum(1e-6, np.percentile(out, 97, axis=0))
    out = out ** 1.6
    for f in range(1, n_frames):
        out[f] = np.maximum(out[f], out[f - 1] * 0.82)
    return out.clip(0, 1)


def _pill(draw, x, y, text, fnt, fill):
    tw = draw.textlength(text, font=fnt)
    h = fnt.size + 26
    draw.rounded_rectangle((x, y, x + tw + 48, y + h), radius=h // 2, fill=fill)
    draw.text((x + 24, y + 9), text, font=fnt, fill=BLACK)


def _rounded(img, size, radius):
    img = img.resize((size, size), Image.BILINEAR)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size, size), radius=max(1, radius), fill=255)
    return img, mask


class _CoverCache:
    """Rounded cover + its blurred shadow, computed once per size (sizes are
    rounded to 4 px). Resizing and blurring every frame made renders ~5x slower."""

    def __init__(self, cover):
        self.src = cover.resize((800, 800), Image.LANCZOS)
        self.cache = {}

    def get(self, size, radius_ratio, with_shadow):
        size = max(4, int(round(size / 4.0) * 4))
        key = (size, radius_ratio, with_shadow)
        if key not in self.cache:
            img, mask = _rounded(self.src, size, int(radius_ratio * size))
            shadow = None
            if with_shadow:
                small = max(8, (size + 80) // 4)  # blur at quarter size, then scale up
                sh = Image.new("L", (small, small), 0)
                pad = small * 40 // (size + 80)
                ImageDraw.Draw(sh).rounded_rectangle((pad, pad, small - pad, small - pad), radius=max(1, small // 20), fill=170)
                shadow = sh.filter(ImageFilter.GaussianBlur(7)).resize((size + 80, size + 80), Image.BILINEAR)
            if len(self.cache) > 300:
                self.cache.clear()
            self.cache[key] = (img, mask, shadow)
        return size, self.cache[key]


OUT_W, OUT_H = 720, 1280          # delivered size (TikTok / Reels standard); drawing is done at 1080x1920
S = OUT_W / W
EQ_BOX = (80, 1440, 1000, 1790)   # area of the live layer (equalizer + progress), in 1080 coordinates


def _watermark(path: str):
    """Filigrane de l'aperçu gratuit : « APERÇU » en diagonale + bandeau du haut.
    La vidéo complète (voix off, sans filigrane) se débloque sur le site."""
    big = Image.new("RGBA", (W * 2, H * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    f = _font(FONT_B, 120)
    for row, y in enumerate(range(0, H * 2, 420)):
        for x in range(-400 + (row % 2) * 300, W * 2, 760):
            d.text((x, y), "APERÇU", font=f, fill=(255, 255, 255, 46))
    big = big.rotate(28, resample=Image.BICUBIC)
    layer = big.crop((W // 2, H // 2, W // 2 + W, H // 2 + H))
    d = ImageDraw.Draw(layer)
    d.rectangle((0, 0, W, 118), fill=(0, 0, 0, 170))
    msg = "APERÇU · débloque ta vidéo HD sur mboazick.com"
    d.text((W / 2, 59), msg, font=_fit(d, msg, FONT_B, W - 80, 40), fill=(255, 210, 80, 255), anchor="mm")
    layer.resize((OUT_W, OUT_H), Image.BILINEAR).save(path)


def render_video(spec: dict, out_path: str, ffmpeg: str = "ffmpeg") -> str:
    """Hybrid render, ~3x lighter than drawing every frame:
    - Python draws only the animated moments (intro/entrance ~4 s, call-to-action ~2.6 s);
    - the steady part is two still images (during the voice, then « En écoute »);
    - the equalizer and progress bar are a small transparent layer drawn per
      frame and overlaid by ffmpeg."""
    import tempfile

    presale = spec.get("template") == "presale"
    beat = spec.get("template") == "beat"   # MBOA BEAT: instrumental for sale
    battle = spec.get("template") == "battle"   # Battle du soir : annonce du duel
    accent = ORANGE if presale or battle else GOLD if beat else GREEN
    dur = float(spec.get("duration") or DUR)
    cta = dur - CTA_LEN
    voice = spec.get("voice")
    voice_len = audio_length(ffmpeg, voice) if voice else 0.0
    voice_len = max(0.0, min(voice_len, cta - 0.5 - VOICE_START))
    voice_end = VOICE_START + voice_len if voice else VOICE_START

    logo_src = Image.open(LOGO).convert("RGB")
    cover = ImageOps.fit(Image.open(spec["cover"]).convert("RGB"), (1200, 1200))
    bg = cover.resize((300, 300)).filter(ImageFilter.GaussianBlur(16))
    bg = ImageOps.fit(bg, (W // 3, H // 3)).resize((W, H), Image.BILINEAR)
    bg = Image.blend(bg, Image.new("RGB", bg.size, BLACK), 0.58)
    grad = Image.linear_gradient("L").resize((W, H)).point(lambda v: int(v * 0.85))
    bg = Image.composite(Image.new("RGB", bg.size, BLACK), bg, grad)
    covers = _CoverCache(cover)
    black = Image.new("RGB", (W, H), BLACK)

    start = float(spec.get("audio_start") or 0)
    n_frames = int(round(dur * FPS))
    levels = _levels(_decode(ffmpeg, spec["audio"], start, dur), n_frames)

    title, artist = _clean(spec["title"]), _clean(spec["artist"])
    meta = _clean(spec.get("meta"))
    url = spec.get("url") or "mboazick.com"
    kicker = spec.get("kicker") or ("PRÉVENTE" if presale else "NOUVEAU BEAT" if beat else "NOUVELLE SORTIE")
    date_line = spec.get("date_line") or ""
    cta_title = spec.get("cta_title") or (f"Précommande « {title} »" if presale else f"Soutiens {artist}")
    cta_sub = spec.get("cta_sub") or ("Reçois-le le jour de la sortie" if presale else "Achète le titre · offre un cadeau")
    cta_note = spec.get("cta_note") or "Paiement Mobile Money · MTN · Orange"
    f_kick, f_meta, f_small = _font(FONT_B, 34), _font(FONT_M, 36), _font(FONT_M, 34)
    f_url = _font(FONT_B, 64)

    def compose(t: float) -> Image.Image:
        """Full 1080x1920 frame at time t, without the live layer."""
        frame = black.copy()
        if t > 1.2:
            fade = _ease(_p(t, 1.2, 0.8))
            frame = bg.copy() if fade >= 1 else Image.blend(frame, bg, fade)
        d = ImageDraw.Draw(frame)
        if t < 1.8:  # logo intro
            pr = _back(_p(t, 0.1, 0.9), 1.2)
            _screen(frame, logo_src, W / 2, H / 2, 860 * (0.55 + 0.45 * pr), max(0.0, 1 - _p(t, 1.35, 0.4)))
            sw = _ease(_p(t, 0.5, 0.8))
            d.line((W / 2 - 420 * sw, H / 2 + 230, W / 2 + 420 * sw, H / 2 + 230), fill=GOLD, width=4)
        out2 = _ease(_p(t, cta, 0.5))
        if 1.6 <= t < cta + 0.6:  # release scene
            _screen(frame, logo_src, W / 2, 150, 330, _ease(_p(t, 1.7, 0.5)) * (1 - out2))
            kp = _ease(_p(t, 1.8, 0.5))
            if kp > 0:
                _pill(d, int(-460 + 550 * kp), 300, kicker, f_kick, accent)
            cp = _back(_p(t, 2.0, 0.7))
            if cp > 0:
                size = max(4, int(760 * cp * (1 - 0.35 * out2)))
                size, (img, mask, shadow) = covers.get(size, 36 / 760, True)
                x, y = W // 2 - size // 2, 420 + (760 - size) // 2
                frame.paste(BLACK, (x - 40, y - 10), shadow)
                frame.paste(img, (x, y), mask)
                d = ImageDraw.Draw(frame)
            ty = 1240
            a = _ease(_p(t, 2.6, 0.6)) * (1 - out2)
            if a > 0:
                d.text((W / 2, ty + 60 * (1 - a)), title, font=_fit(d, title, FONT_B, W - 160, 92), fill=_dim(WHITE, a), anchor="mm")
            a = _ease(_p(t, 3.0, 0.6)) * (1 - out2)
            if a > 0:
                d.text((W / 2, ty + 105 + 50 * (1 - a)), artist, font=_fit(d, artist, FONT_B, W - 200, 62), fill=_dim(GOLD, a), anchor="mm")
            a = _ease(_p(t, 3.4, 0.6)) * (1 - out2)
            line = date_line if presale and date_line else meta
            if a > 0 and line:
                d.text((W / 2, ty + 190), line, font=f_meta, fill=_dim(ORANGE if presale else GREY, a), anchor="mm")
            a = (1 - out2) * _ease(_p(t, 3.6, 0.5))
            if a > 0:
                if voice and t < voice_end:
                    d.text((W / 2, 1745), "Présenté par MBOAZICK", font=f_small, fill=_dim(GREY, a), anchor="mm")
                else:
                    label = f"En écoute : « {title} »"
                    d.text((W / 2, 1720), label, font=_fit(d, label, FONT_M, W - 200, 34), fill=_dim(WHITE, a), anchor="mm")
                    d.rounded_rectangle((190, 1772, W - 190, 1780), radius=4, fill=_dim((60, 60, 60), a))
        if t >= cta + 0.2:  # call to action
            frame = Image.blend(frame, black, 0.78 * _ease(_p(t, cta + 0.2, 0.6)))
            d = ImageDraw.Draw(frame)
            size = int(420 * _back(_p(t, cta + 0.3, 0.6)))
            if size > 4:
                size, (img, mask, _sh) = covers.get(size, 28 / 420, False)
                frame.paste(img, (W // 2 - size // 2, 360 + (420 - size) // 2), mask)
                d = ImageDraw.Draw(frame)
            q = _ease(_p(t, cta + 0.7, 0.6))
            if q > 0:
                d.text((W / 2, 900 + 40 * (1 - q)), cta_title, font=_fit(d, cta_title, FONT_B, W - 140, 66), fill=_dim(WHITE, q), anchor="mm")
                d.text((W / 2, 990 + 40 * (1 - q)), cta_sub, font=_fit(d, cta_sub, FONT_M, W - 160, 36), fill=_dim(GREY, q), anchor="mm")
            r = _ease(_p(t, cta + 1.2, 0.6))
            if r > 0:
                fu = f_url if d.textlength(url, font=f_url) < W - 220 else _fit(d, url, FONT_B, W - 220, 64)
                bw = d.textlength(url, font=fu) + 90
                d.rounded_rectangle((W / 2 - bw / 2, 1110, W / 2 + bw / 2, 1220), radius=55, fill=_dim(accent, r))
                d.text((W / 2, 1165), url, font=fu, fill=BLACK, anchor="mm")
            m = _ease(_p(t, cta + 1.7, 0.5))
            if m > 0:
                d.text((W / 2, 1290), cta_note, font=f_small, fill=_dim(GOLD, m), anchor="mm")
            g = _ease(_p(t, cta + 1.9, 0.6))
            _screen(frame, logo_src, W / 2, 1600, 560 * (0.8 + 0.2 * g), g)
        return frame

    def save(img: Image.Image, path: str):
        img.resize((OUT_W, OUT_H), Image.BILINEAR).save(path, quality=92)

    # ---------- timeline in frames
    fA = min(n_frames, int(round(min(4.2, cta) * FPS)))           # intro + entrance (animated)
    fV = max(fA, min(int(round(voice_end * FPS)), int(round(cta * FPS))))
    fC = int(round(cta * FPS))                                      # CTA starts
    fD = min(n_frames, fC + int(round(2.6 * FPS)))                  # CTA animated until here
    segs = []  # (kind, value, n_frames)

    tmp = tempfile.mkdtemp(prefix="mbz_")
    try:
        for fi in range(fA):
            save(compose(fi / FPS), os.path.join(tmp, f"a_{fi:04d}.jpg"))
        segs.append(("seq", os.path.join(tmp, "a_%04d.jpg"), fA))
        if fV > fA:  # steady, voice speaking
            save(compose((fA + fV) / 2 / FPS), os.path.join(tmp, "b.jpg"))
            segs.append(("still", os.path.join(tmp, "b.jpg"), fV - fA))
        if fC > fV:  # steady, song playing
            save(compose(max(fV / FPS + 0.01, 4.3) if fC - fV > 0 else fV / FPS), os.path.join(tmp, "c.jpg"))
            segs.append(("still", os.path.join(tmp, "c.jpg"), fC - fV))
        for k, fi in enumerate(range(fC, fD)):
            save(compose(fi / FPS), os.path.join(tmp, f"d_{k:04d}.jpg"))
        if fD > fC:
            segs.append(("seq", os.path.join(tmp, "d_%04d.jpg"), fD - fC))
        if n_frames > fD:
            save(compose((n_frames - 1) / FPS), os.path.join(tmp, "e.jpg"))
            segs.append(("still", os.path.join(tmp, "e.jpg"), n_frames - fD))

        # ---------- ffmpeg: concat the segments, overlay the live layer, mix the audio
        cmd = [ffmpeg, "-v", "error", "-y"]
        for kind, path, n in segs:
            cmd += ["-framerate", str(FPS), "-i", path]  # a still is decoded once, then repeated by the loop filter
        nseg = len(segs)
        bx0, by0, bx1, by1 = EQ_BOX
        lw, lh = int((bx1 - bx0) * S) // 2 * 2, int((by1 - by0) * S) // 2 * 2
        cmd += ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{lw}x{lh}", "-r", str(FPS), "-i", "-"]
        i_layer, i_music = nseg, nseg + 1
        cmd += ["-ss", str(start), "-t", str(dur), "-i", spec["audio"]]
        if voice:
            cmd += ["-i", voice]
        wm = bool(spec.get("watermark"))
        i_wm = i_music + (2 if voice else 1)
        if wm:
            wm_path = os.path.join(tmp, "wm.png")
            _watermark(wm_path)
            cmd += ["-loop", "1", "-framerate", str(FPS), "-i", wm_path]
        parts = [(f"[{i}:v]format=yuv420p,loop=loop={n - 1}:size=1:start=0,setpts=N/{FPS}/TB,setsar=1[s{i}]"
                  if kind == "still" else f"[{i}:v]trim=end_frame={n},setpts=PTS-STARTPTS,format=yuv420p,setsar=1[s{i}]")
                 for i, (kind, _, n) in enumerate(segs)]
        graph = ";".join(parts) + ";" + "".join(f"[s{i}]" for i in range(nseg)) + f"concat=n={nseg}:v=1:a=0[base];"
        graph += (f"[base][{i_layer}:v]overlay=x={int(bx0 * S)}:y={int(by0 * S)}:format=yuv420,"
                  f"fade=t=out:st={dur - 0.5}:d=0.5,format=yuv420p" + ("[v0];" if wm else "[v];"))
        if wm:
            graph += f"[v0][{i_wm}:v]overlay=0:0:shortest=1:format=auto,format=yuv420p[v];"
        music_fx = ("loudnorm=I=-14:TP=-1.5:LRA=11,aresample=44100,"
                    f"afade=t=in:d=0.4,afade=t=out:st={dur - 1.5}:d=1.5,aformat=channel_layouts=stereo")
        if voice:
            rise = voice_end + 0.2
            bed = f"volume='if(lt(t,{VOICE_START - 0.2}),1,if(lt(t,{rise}),0.3,min(1,0.3+0.7*(t-{rise})/1.2)))':eval=frame"
            graph += (f"[{i_music}:a]{music_fx},{bed}[m];"
                      f"[{i_music + 1}:a]aformat=channel_layouts=stereo,atrim=0:{voice_len:.2f},"
                      f"afade=t=out:st={max(0.0, voice_len - 0.3):.2f}:d=0.3,"
                      "loudnorm=I=-15:TP=-1.5:LRA=7,aresample=44100,"
                      f"adelay={int(VOICE_START * 1000)}:all=1,apad=whole_dur={dur}[vo];"
                      "[m][vo]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]")
        else:
            graph += f"[{i_music}:a]{music_fx}[a]"
        cmd += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-frames:v", str(n_frames),
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "22",
                "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_path]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

        # ---------- live layer: equalizer driven by the audio + playback progress
        bw, gap = 26, 12
        n_b = levels.shape[1]
        x0 = (W - (n_b * bw + (n_b - 1) * gap)) / 2
        try:
            for fi in range(n_frames):
                t = fi / FPS
                layer = Image.new("RGBA", (lw, lh), (0, 0, 0, 0))
                out2 = _ease(_p(t, cta, 0.5))
                a = _ease(_p(t, 2.2, 0.6)) * (1 - out2)
                if a > 0.01:
                    dl = ImageDraw.Draw(layer)
                    song_on = _ease(_p(t, voice_end, 1.0)) if voice else 1.0
                    amp = 70 + 110 * song_on
                    alpha = int(255 * a)
                    for b, v in enumerate(levels[fi]):
                        h = 14 + amp * v * a
                        x = x0 + b * (bw + gap)
                        col = (accent if b < n_b * 0.55 else GOLD) + (alpha,)
                        dl.rounded_rectangle(((x - bx0) * S, (1640 - h - by0) * S, (x + bw - bx0) * S, (1640 - by0) * S),
                                             radius=5, fill=col)
                    if t >= voice_end and t < cta:
                        prog = _p(t, voice_end, max(0.5, cta - voice_end))
                        dl.rounded_rectangle(((190 - bx0) * S, (1772 - by0) * S, (190 + (W - 380) * prog - bx0) * S,
                                              (1780 - by0) * S), radius=3, fill=accent + (alpha,))
                proc.stdin.write(layer.tobytes())
            proc.stdin.close()
            err = proc.stderr.read().decode(errors="ignore")
            if proc.wait() != 0:
                raise RuntimeError(f"ffmpeg: {err[-400:]}")
        except Exception:
            proc.kill()
            raise
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    return out_path
