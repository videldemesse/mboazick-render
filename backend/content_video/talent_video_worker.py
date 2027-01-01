"""Machine GitHub : vidéos automatiques MBOAZICK Talent (« Classement du jour », « Les candidats de [pays] »).

Le site prépare la fiche, la voix d'Hugo et la liste des fichiers ; ici on fabrique la vidéo 1080 × 1920 (Pillow + ffmpeg),
on la renvoie au site, et on la range dans OUT_DIR pour le dépôt sur la branche `talent-videos` (Vidéothèque).

    cd backend && python -m content_video.talent_video_worker          # file d'attente du site
    cd backend && python -m content_video.talent_video_worker test     # essai sans le site
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from content_video import talent_video_render as R
from content_video.highlight import best_start
from content_video.lyrics_worker import call
from content_video.remote_worker import ffmpeg_path

FPS = 25
VCODEC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "25", "-maxrate", "2200k", "-bufsize", "4400k",
          "-pix_fmt", "yuv420p", "-r", str(FPS)]


def _run(cmd, timeout=600):
    subprocess.run(cmd, check=True, timeout=timeout, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def duration_of(ffmpeg: str, path: str) -> float:
    """Durée réelle, en décodant tout le fichier. L'en-tête des MP3 d'ElevenLabs (morceaux assemblés) peut annoncer
    une durée trop courte : la musique démarrait alors pendant que Hugo parlait encore (2 déc. 2026)."""
    try:
        raw = subprocess.run([ffmpeg, "-v", "error", "-i", path, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                             capture_output=True, timeout=120).stdout
        if raw:
            return len(raw) / 16000.0
    except Exception:  # noqa: BLE001
        pass
    r = subprocess.run([ffmpeg, "-i", path], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", r.stderr)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0


class Segments:
    """Suite de plans vidéo muets, assemblés à la fin (concat sans réencodage)."""

    def __init__(self, ffmpeg, tmp):
        self.ffmpeg, self.tmp, self.files, self.t = ffmpeg, tmp, [], 0.0

    def _path(self, ext):
        return os.path.join(self.tmp, f"s{len(self.files):03d}.{ext}")

    def still(self, img, dur, fade=True):
        png = self._path("png")
        img.convert("RGB").save(png)
        out = self._path("mp4")
        vf = f"fps={FPS},format=yuv420p" + (",fade=t=in:st=0:d=0.2" if fade else "")
        _run([self.ffmpeg, "-y", "-v", "error", "-loop", "1", "-t", f"{dur:.2f}", "-i", png, "-vf", vf, *VCODEC, out])
        self.files.append(out)
        self.t += dur

    def zoom(self, bg, overlay, dur):
        jpg, png = self._path("jpg"), self._path("ovl.png")
        bg.save(jpg, quality=92)
        overlay.save(png)
        frames = int(round(dur * FPS))
        out = self._path("mp4")
        flt = (f"[0:v]zoompan=z='1+0.08*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={R.W}x{R.H}:fps={FPS},"
               f"setsar=1[b];[b][1:v]overlay=0:0:shortest=1,format=yuv420p,fade=t=in:st=0:d=0.25[v]")
        _run([self.ffmpeg, "-y", "-v", "error", "-i", jpg, "-loop", "1", "-t", f"{dur:.2f}", "-i", png,
              "-filter_complex", flt, "-map", "[v]", "-frames:v", str(frames), *VCODEC, out])
        self.files.append(out)
        self.t += dur

    def join(self, out):
        lst = os.path.join(self.tmp, "list.txt")
        with open(lst, "w") as f:
            for p in self.files:
                f.write(f"file '{p}'\n")
        _run([self.ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", out])
        return out


def mux(ffmpeg, video, audio_inputs, filters, out, total):
    """audio_inputs : [(arguments ffmpeg avant -i, chemin)] ; filters : graphe qui produit [a]."""
    cmd = [ffmpeg, "-y", "-v", "error", "-i", video]
    for pre, path in audio_inputs:
        cmd += [*pre, "-i", path]
    if not audio_inputs:
        cmd += ["-f", "lavfi", "-t", f"{total:.2f}", "-i", "anullsrc=r=44100:cl=stereo"]
        filters = "[1:a]anull[a]"
    cmd += ["-filter_complex", filters, "-map", "0:v", "-map", "[a]", "-t", f"{total:.2f}", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", out]
    _run(cmd, timeout=900)


# ------------------------------------------------------------------ classement du jour
def render_ranking(spec, files, out, ffmpeg):
    photos = {k[len("photo-"):]: open(v, "rb").read() for k, v in files.items() if k.startswith("photo-")}
    logo = open(files["sponsor_logo"], "rb").read() if files.get("sponsor_logo") else None
    with tempfile.TemporaryDirectory() as tmp:
        s = Segments(ffmpeg, tmp)
        s.still(R.ranking_title(spec), 3.0, fade=False)
        n = len((spec.get("top") or [])[:10])
        for k in range(1, n + 1):
            s.still(R.ranking_top(spec, photos, k), 3.0 if k == n else 0.95, fade=(k == 1))
        if spec.get("gate"):
            s.still(R.ranking_gate(spec, photos), 6.0)
        if spec.get("riser"):
            s.still(R.ranking_riser(spec, photos), 4.0)
        line1 = "C'est le dernier jour !" if spec.get("days_left") == 0 else \
            (f"Plus que {spec['days_left']} jour{'s' if spec['days_left'] > 1 else ''}" if spec.get("days_left") else "Rien n'est joué")
        s.still(R.outro(spec, line1, "Vote sur"), 5.0)
        if (spec.get("sponsor") or {}).get("enabled"):
            s.still(R.sponsor(spec, logo), 4.0)
        total = s.t
        video = s.join(os.path.join(tmp, "v.mp4"))
        ins, parts, idx = [], [], 1
        voice = files.get("voice")
        music = files.get("music")
        if music:
            m_start = float(spec.get("music_start") or 0)
            if not spec.get("music_manual"):     # passage le plus animé de la chanson du 1er
                m_start = best_start(ffmpeg, music, min(total, 30.0)) or m_start
            ins.append((["-ss", f"{m_start:.2f}", "-t", f"{total + 1:.2f}"], music))
            parts.append(f"[{idx}:a]aresample=44100,apad,atrim=duration={total:.2f},volume={0.55 if not voice else 0.45},"
                         f"afade=t=in:st=0:d=1,afade=t=out:st={total - 1.5:.2f}:d=1.5[m]")
            idx += 1
        if voice:
            ins.append(([], voice))
            parts.append(f"[{idx}:a]aresample=44100,adelay=400|400,apad,atrim=duration={total:.2f},volume=1.6[vo]")
            idx += 1
        if music and voice:
            parts.append("[vo]asplit=2[vo1][vo2];[m][vo1]sidechaincompress=threshold=0.03:ratio=10:attack=20:release=400[md];"
                         "[md][vo2]amix=inputs=2:duration=first:normalize=0[a]")
        elif music:
            parts.append("[m]anull[a]")
        elif voice:
            parts.append("[vo]anull[a]")
        mux(ffmpeg, video, ins, ";".join(parts), out, total)
    return total


# ------------------------------------------------------------------ « Les qualifiés »
def render_qualified(spec, files, out, ffmpeg):
    if spec.get("mode") == "cards":
        return render_finalists(spec, files, out, ffmpeg)
    photos = {k[len("photo-"):]: open(v, "rb").read() for k, v in files.items() if k.startswith("photo-")}
    logo = open(files["sponsor_logo"], "rb").read() if files.get("sponsor_logo") else None
    pages = spec["pages"]
    with tempfile.TemporaryDirectory() as tmp:
        s = Segments(ffmpeg, tmp)
        s.still(R.qualified_title(spec), 3.5, fade=False)
        for k, page in enumerate(pages, 1):
            s.still(R.qualified_page(spec, photos, page, k, len(pages)), 4.0, fade=True)
        s.still(R.qualified_outro(spec), 5.0)
        if (spec.get("sponsor") or {}).get("enabled"):
            s.still(R.sponsor(spec, logo), 4.0)
        total = s.t
        video = s.join(os.path.join(tmp, "v.mp4"))
        ins, parts, idx = [], [], 1
        voice, music = files.get("voice"), files.get("music")
        if music:
            m_start = float(spec.get("music_start") or 0)
            if not spec.get("music_manual"):
                m_start = best_start(ffmpeg, music, min(total, 30.0)) or m_start
            ins.append((["-ss", f"{m_start:.2f}", "-t", f"{total + 1:.2f}"], music))
            parts.append(f"[{idx}:a]aresample=44100,apad,atrim=duration={total:.2f},volume=0.5,"
                         f"afade=t=in:st=0:d=1,afade=t=out:st={total - 1.5:.2f}:d=1.5[m]")
            idx += 1
        if voice:
            ins.append(([], voice))
            parts.append(f"[{idx}:a]aresample=44100,adelay=400|400,apad,atrim=duration={total:.2f},volume=1.6[vo]")
            idx += 1
        if music and voice:
            parts.append("[vo]asplit=2[vo1][vo2];[m][vo1]sidechaincompress=threshold=0.03:ratio=10:attack=20:release=400[md];"
                         "[md][vo2]amix=inputs=2:duration=first:normalize=0[a]")
        elif music:
            parts.append("[m]anull[a]")
        elif voice:
            parts.append("[vo]anull[a]")
        mux(ffmpeg, video, ins, ";".join(parts), out, total)
    return total


# ------------------------------------------------------------------ finalistes : extrait de chaque chanson + nom par Hugo
FINALIST_SECONDS = 6.0


def render_finalists(spec, files, out, ffmpeg):
    """Titre (voix d'intro), puis pour chaque candidat ≈ 6 s de sa chanson avec son N°, son nom et son pays dits par Hugo
    (la chanson baisse pendant qu'il parle), puis la mosaïque des finalistes et l'appel au vote (2e voix), puis le sponsor."""
    cands = spec.get("candidates") or []
    photos = {r["entry_id"]: open(files[f"photo-{r['entry_id']}"], "rb").read() for r in cands if files.get(f"photo-{r['entry_id']}")}
    logo = open(files["sponsor_logo"], "rb").read() if files.get("sponsor_logo") else None
    voice, voice2, music = files.get("voice"), files.get("voice2"), files.get("music")
    title_d = min(12.0, max(4.0, duration_of(ffmpeg, voice) + 0.9)) if voice else 4.0
    outro_d = min(16.0, max(6.0, duration_of(ffmpeg, voice2) + 1.6)) if voice2 else 6.0
    auto = {}
    with tempfile.TemporaryDirectory() as tmp:
        s = Segments(ffmpeg, tmp)
        s.still(R.finalists_title(spec), title_d, fade=False)
        starts = []
        for i, r in enumerate(cands, 1):
            starts.append(s.t)
            s.zoom(R.candidate_background(photos.get(r["entry_id"])), R.finalist_overlay(spec, r, i, len(cands)), FINALIST_SECONDS)
        outro_at = s.t
        s.still(R.finalists_outro(spec, photos), outro_d)
        if (spec.get("sponsor") or {}).get("enabled"):
            s.still(R.sponsor(spec, logo), 4.0)
        total = s.t
        video = s.join(os.path.join(tmp, "v.mp4"))
        ins, songs, voices, parts, idx = [], [], [], [], 1

        def add(pre, path, chain, bucket):
            nonlocal idx
            ins.append((pre, path))
            parts.append(f"[{idx}:a]aresample=44100,{chain}[x{idx}]")
            bucket.append(f"[x{idx}]")
            idx += 1
        if music:     # fond musical sous le titre et sous l'appel au vote
            m0 = float(spec.get("music_start") or 0)
            for t0, d in ((0.0, title_d), (outro_at, total - outro_at)):
                ms = int(t0 * 1000)
                add(["-ss", f"{m0:.2f}", "-t", f"{d + 0.5:.2f}"], music,
                    f"apad,atrim=duration={d:.2f},afade=t=in:st=0:d=0.6,afade=t=out:st={max(0.0, d - 1.2):.2f}:d=1.2,"
                    f"volume=0.45,adelay={ms}|{ms}", songs)
        for r, t0 in zip(cands, starts):
            song = files.get(f"song-{r['entry_id']}")
            if song:
                st = float(r.get("start") or 0)
                if not r.get("start_manual"):
                    found = best_start(ffmpeg, song, FINALIST_SECONDS)
                    if found is not None:
                        st, auto[r["entry_id"]] = found, found
                ms = int(t0 * 1000)
                add(["-ss", f"{st:.2f}", "-t", f"{FINALIST_SECONDS + 0.5:.2f}"], song,
                    f"apad,atrim=duration={FINALIST_SECONDS:.2f},afade=t=in:st=0:d=0.3,"
                    f"afade=t=out:st={FINALIST_SECONDS - 0.5:.2f}:d=0.5,volume=0.9,adelay={ms}|{ms}", songs)
            vo = files.get(f"vo-{r['entry_id']}")
            if vo:
                ms = int((t0 + 0.25) * 1000)
                add([], vo, f"volume=1.7,adelay={ms}|{ms}", voices)
        for v, at in ((voice, 0.3), (voice2, outro_at + 0.5)):
            if v:
                ms = int(at * 1000)
                add([], v, f"volume=1.6,adelay={ms}|{ms}", voices)
        pad = f"apad,atrim=duration={total:.2f}"
        if songs:
            parts.append(f"{''.join(songs)}amix=inputs={len(songs)}:duration=longest:normalize=0,{pad}[sg]")
        if voices:
            parts.append(f"{''.join(voices)}amix=inputs={len(voices)}:duration=longest:normalize=0,{pad}[vo]")
        if songs and voices:
            parts.append("[vo]asplit=2[vo1][vo2];[sg][vo1]sidechaincompress=threshold=0.03:ratio=8:attack=15:release=350[sgd];"
                         "[sgd][vo2]amix=inputs=2:duration=first:normalize=0[a]")
        elif songs:
            parts.append("[sg]anull[a]")
        elif voices:
            parts.append("[vo]anull[a]")
        else:
            parts.append(f"anullsrc=r=44100:cl=stereo,atrim=duration={total:.2f}[a]")
        mux(ffmpeg, video, ins, ";".join(parts), out, total)
    spec["_auto_starts"] = auto
    return total


# ------------------------------------------------------------------ épisode par pays
CANDIDATE_SECONDS = 5.5


def render_country(spec, files, out, ffmpeg):
    logo = open(files["sponsor_logo"], "rb").read() if files.get("sponsor_logo") else None
    cands = spec.get("candidates") or []
    voice = files.get("voice")
    title_d = min(12.0, max(4.0, (duration_of(ffmpeg, voice) + 0.7) if voice else 4.0))   # voix d'Hugo ≈ 6 s
    with tempfile.TemporaryDirectory() as tmp:
        s = Segments(ffmpeg, tmp)
        s.still(R.country_title(spec), title_d, fade=False)
        starts = []
        for i, r in enumerate(cands, 1):
            ph = files.get(f"photo-{r['entry_id']}")
            photo = open(ph, "rb").read() if ph else None
            starts.append(s.t)
            s.zoom(R.candidate_background(photo), R.candidate_overlay(spec, r, i, len(cands)), CANDIDATE_SECONDS)
        s.still(R.outro(spec, "Vote pour ton favori", "sur"), 4.0)
        if (spec.get("sponsor") or {}).get("enabled"):
            s.still(R.sponsor(spec, logo), 4.0)
        total = s.t
        video = s.join(os.path.join(tmp, "v.mp4"))
        ins, parts, labels, idx = [], [], [], 1
        auto = {}
        if voice:
            ins.append(([], voice))
            parts.append(f"[{idx}:a]aresample=44100,adelay=300|300,volume=1.6[x{idx}]")
            labels.append(f"[x{idx}]")
            idx += 1
        for r, t0 in zip(cands, starts):
            song = files.get(f"song-{r['entry_id']}")
            if not song:
                continue
            st = float(r.get("start") or 0)
            if not r.get("start_manual"):        # pas de point de départ choisi dans l'admin : passage le plus animé
                found = best_start(ffmpeg, song, CANDIDATE_SECONDS)
                if found is not None:
                    st = found
                    auto[r["entry_id"]] = found
            ins.append((["-ss", f"{st:.2f}", "-t", f"{CANDIDATE_SECONDS + 0.5:.2f}"], song))
            ms = int(t0 * 1000)
            parts.append(f"[{idx}:a]aresample=44100,apad,atrim=duration={CANDIDATE_SECONDS:.2f},afade=t=in:st=0:d=0.25,"
                         f"afade=t=out:st={CANDIDATE_SECONDS - 0.4:.2f}:d=0.4,volume=0.8,adelay={ms}|{ms}[x{idx}]")
            labels.append(f"[x{idx}]")
            idx += 1
        if labels:
            parts.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,apad,atrim=duration={total:.2f}[a]")
        mux(ffmpeg, video, ins, ";".join(parts), out, total)
    spec["_auto_starts"] = auto
    return total


# ------------------------------------------------------------------ « Nouveau Top 3 » (transitions façon DJ)
TOP3_XF = 0.6           # fondu vidéo entre deux plans
TRANSITIONS = ["slideleft", "circleopen", "slideright", "fadeblack", "fade"]


def join_xfade(ffmpeg, files, durs, out, tmp):
    """Assemble des plans avec des transitions animées ; renvoie (durée totale, début de chaque plan)."""
    starts, t = [0.0], durs[0]
    for d in durs[1:]:
        starts.append(t - TOP3_XF)
        t = t - TOP3_XF + d
    cmd = [ffmpeg, "-y", "-v", "error"]
    for f in files:
        cmd += ["-i", f]
    parts, prev = [], "[0:v]"
    for i in range(1, len(files)):
        lab = f"[x{i}]" if i < len(files) - 1 else "[v]"
        parts.append(f"{prev}[{i}:v]xfade=transition={TRANSITIONS[(i - 1) % len(TRANSITIONS)]}:duration={TOP3_XF}:offset={starts[i]:.3f}{lab}")
        prev = lab
    cmd += ["-filter_complex", ";".join(parts), "-map", "[v]", *VCODEC, out]
    _run(cmd, timeout=900)
    return t, starts


TOP3_BREATH = 1.5        # silence après la voix d'Hugo avant la première chanson
TOP3_GAP = 1.0           # silence au début et à la fin de chaque extrait (≈ 2 s entre deux chansons, plus les fondus)
TOP3_FADE_IN = 1.5
TOP3_FADE_OUT = 2.0
TOP3_OUTRO_BED = 0.12    # musique du 1er sous la voix de fin : très bas


def render_top3(spec, files, out, ffmpeg):
    """Intro : voix d'Hugo seule, puis une respiration. Chaque candidat : son extrait, avec fondu d'entrée et de sortie,
    sans chevauchement. Fin : voix d'Hugo sur la chanson du 1er, très bas."""
    photos = {k[len("photo-"):]: open(v, "rb").read() for k, v in files.items() if k.startswith("photo-")}
    logo = open(files["sponsor_logo"], "rb").read() if files.get("sponsor_logo") else None
    rows = sorted(spec.get("rows") or [], key=lambda r: -(r.get("rank") or 0))     # 3e, 2e puis 1er
    seg_d = float(spec.get("seconds") or 11.0) + 1.5 + 2 * TOP3_GAP   # place pour les fondus et les silences
    if spec.get("winners"):
        seg_d += 2.5    # l'annonce d'Hugo (« … est … ! ») passe avant que la chanson ne monte
    voice, voice2 = files.get("voice"), files.get("voice2")
    v1 = duration_of(ffmpeg, voice) if voice else 0.0
    v2 = duration_of(ffmpeg, voice2) if voice2 else 0.0
    intro_d = min(20.0, max(5.0, 0.4 + v1 + TOP3_BREATH + TOP3_XF)) if voice else 5.0
    outro_d = min(16.0, max(5.0, 0.6 + v2 + 1.0)) if voice2 else 5.0
    auto = {}
    with tempfile.TemporaryDirectory() as tmp:
        s = Segments(ffmpeg, tmp)
        s.still(R.top3_title(spec, photos), intro_d, fade=False)
        for r in rows:
            ph = files.get(f"photo-{r['entry_id']}")
            s.zoom(R.candidate_background(open(ph, "rb").read() if ph else None), R.top3_overlay(spec, r), seg_d)
        s.still(R.top3_outro(spec), outro_d, fade=False)
        if (spec.get("sponsor") or {}).get("enabled"):
            s.still(R.sponsor(spec, logo), 4.0, fade=False)
        durs = [intro_d] + [seg_d] * len(rows) + [outro_d] + ([4.0] if len(s.files) > len(rows) + 2 else [])
        video = os.path.join(tmp, "v.mp4")
        total, starts = join_xfade(ffmpeg, s.files, durs, video, tmp)
        ins, parts, labels, idx = [], [], [], 1
        vlabels = []      # annonces par candidat (mode vainqueurs) : la chanson baisse pendant qu'Hugo parle
        n = len(rows)
        outro_at = starts[1 + n] if len(starts) > 1 + n else total
        lead_song, lead_end = None, 0.0
        for i, r in enumerate(rows):
            song = files.get(f"song-{r['entry_id']}")
            if not song:
                continue
            st = float(r.get("start") or 0)
            if not r.get("start_manual"):
                found = best_start(ffmpeg, song, seg_d)
                if found is not None:
                    st = found
                    auto[r["entry_id"]] = found
            # l'extrait occupe le plan du candidat, sans déborder sur le plan suivant (pas de chevauchement)
            t0 = starts[1 + i] + TOP3_GAP
            t1 = (starts[2 + i] if 2 + i < len(starts) else total) - TOP3_GAP
            length = max(3.0, t1 - t0)
            ins.append((["-ss", f"{st:.2f}", "-t", f"{length + 0.5:.2f}"], song))
            ms = int(t0 * 1000)
            parts.append(f"[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,apad,atrim=duration={length:.2f},"
                         f"volume=0.8,afade=t=in:st=0:d={TOP3_FADE_IN},afade=t=out:st={length - TOP3_FADE_OUT:.2f}:d={TOP3_FADE_OUT},"
                         f"adelay={ms}|{ms}[x{idx}]")
            labels.append(f"[x{idx}]")
            idx += 1
            if i == n - 1:
                lead_song, lead_end = song, st + length
        for i, r in enumerate(rows):
            vo = files.get(f"vo-{r['entry_id']}")
            if vo:
                ins.append(([], vo))
                ms = int((starts[1 + i] + 0.5) * 1000)
                parts.append(f"[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,volume=1.7,adelay={ms}|{ms}[x{idx}]")
                vlabels.append(f"[x{idx}]")
                idx += 1
        if lead_song and outro_at < total:
            # fond sonore de la fin : la chanson du 1er reprend très bas sous la voix, puis s'éteint
            bed = total - outro_at
            ins.append((["-ss", f"{lead_end:.2f}", "-t", f"{bed + 0.5:.2f}"], lead_song))
            ms = int(outro_at * 1000)
            parts.append(f"[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,apad,atrim=duration={bed:.2f},volume={TOP3_OUTRO_BED},"
                         f"afade=t=in:st=0:d=1.0,afade=t=out:st={max(0.0, bed - 2.5):.2f}:d=2.5,adelay={ms}|{ms}[x{idx}]")
            labels.append(f"[x{idx}]")
            idx += 1
        for v, at in ((voice, 0.4), (voice2, outro_at + 0.6 if outro_at < total else None)):
            if v and at is not None:
                ins.append(([], v))
                ms = int(at * 1000)
                parts.append(f"[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,volume=1.5,adelay={ms}|{ms}[x{idx}]")
                labels.append(f"[x{idx}]")
                idx += 1
        if labels and vlabels:
            pad = f"apad,atrim=duration={total:.2f}"
            parts.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,{pad}[mx]")
            parts.append(f"{''.join(vlabels)}amix=inputs={len(vlabels)}:duration=longest:normalize=0,{pad}[vo]")
            parts.append("[vo]asplit=2[vo1][vo2];[mx][vo1]sidechaincompress=threshold=0.03:ratio=8:attack=15:release=400[mxd];"
                         "[mxd][vo2]amix=inputs=2:duration=first:normalize=0[a]")
        elif labels or vlabels:
            lab = labels + vlabels
            parts.append(f"{''.join(lab)}amix=inputs={len(lab)}:duration=longest:normalize=0,apad,atrim=duration={total:.2f}[a]")
        mux(ffmpeg, video, ins, ";".join(parts), out, total)
    spec["_auto_starts"] = auto
    return total


# ------------------------------------------------------------------ file d'attente du site
def run_job(job, ffmpeg, out_dir):
    tmp = tempfile.mkdtemp(prefix="mbz_tvid_")
    try:
        files = {}
        for name in job.get("files") or []:
            r = call("GET", f"/render-jobs/talent-videos/{job['id']}/file/{name}")
            if r.status_code != 200:
                print(f"  fichier absent : {name}")
                continue
            files[name] = os.path.join(tmp, re.sub(r"[^A-Za-z0-9_.-]", "_", name))
            with open(files[name], "wb") as f:
                f.write(r.content)
        out = os.path.join(tmp, "video.mp4")
        render = {"ranking": render_ranking, "top3": render_top3, "winners": render_top3, "qualified": render_qualified}.get(job["kind"], render_country)
        total = render(job["spec"], files, out, ffmpeg)
        with open(out, "rb") as v:
            r = call("POST", f"/render-jobs/talent-videos/{job['id']}/result",
                     data={"duration": f"{total:.1f}", "starts": json.dumps(job["spec"].get("_auto_starts") or {})},
                     files={"video": ("video.mp4", v, "video/mp4")}, timeout=600)
        r.raise_for_status()
        pub = job.get("publish")
        if pub and out_dir and os.path.getsize(out) < 15 * 1024 * 1024:
            d = os.path.join(out_dir, pub["date"])
            os.makedirs(d, exist_ok=True)
            shutil.copy(out, os.path.join(d, f"{pub['slug']}.mp4"))
            with open(os.path.join(d, f"{pub['slug']}.json"), "w", encoding="utf-8") as f:
                json.dump({**pub["meta"], "duration_s": round(total)}, f, ensure_ascii=False, indent=2)
            with open(os.path.join(out_dir, "_ids.txt"), "a") as f:
                f.write(job["id"] + "\n")
        print(f"✓ {job['kind']} {job['id'][:8]} ({os.path.getsize(out) // 1024} Ko, {total:.0f} s)")
    except Exception as e:
        err = e.stderr.decode()[-300:] if isinstance(e, subprocess.CalledProcessError) and e.stderr else str(e)
        print(f"✗ {job.get('kind')} {job['id']}: {err}", file=sys.stderr)
        try:
            call("POST", f"/render-jobs/talent-videos/{job['id']}/result", data={"error": err[:300]})
        except Exception:
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test(ffmpeg):
    tmp = tempfile.mkdtemp(prefix="mbz_tvid_test_")
    song = os.path.join(tmp, "s.mp3")
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=330:d=120", song], check=True)
    rows = [{"entry_id": f"e{i}", "rank": i, "number": f"{i * 7:03d}", "name": f"Artiste {i}", "country": "Cameroun",
             "move": [3, -1, 0, None][i % 4]} for i in range(1, 36)]
    sp = {"enabled": True, "name": "Go au Canada", "text": "Sponsor de l'édition.", "address": "app.goaucanada.com"}
    spec = {"round_label": "Tour 1 · Qualifications", "day_n": 3, "days_left": 11, "top": rows[:10], "gate": rows[29:35],
            "qualify": 32, "riser": {**rows[4], "gain": 7}, "short": "mboazick.com/talent", "sponsor": sp, "provisional": True}
    out = os.path.join(tmp, "classement.mp4")
    t = time.time()
    render_ranking(spec, {"music": song}, out, ffmpeg)
    print(out, os.path.getsize(out), f"{time.time() - t:.0f} s")
    spec2 = {"label": "du Cameroun", "ep_index": 2, "ep_total": 5, "season": "Saison 1", "short": "mboazick.com/talent",
             "sponsor": sp, "candidates": [{**r, "city": "Douala", "song": "Chanson", "start": 10} for r in rows[:6]]}
    out2 = os.path.join(tmp, "pays.mp4")
    render_country(spec2, {f"song-{r['entry_id']}": song for r in rows[:6]}, out2, ffmpeg)
    print(out2, os.path.getsize(out2))
    spec3 = {"round_label": "Tour 1 · Qualifications", "short": "mboazick.com/talent", "sponsor": sp, "seconds": 11,
             "prizes": "100 000 FCFA, un Pack Sortie MBOAZICK, un beat exclusif MBOA BEAT et 1 mois MBOAZICK Pro",
             "rows": [{**r, "city": "Douala", "start": 0} for r in rows[:3]]}
    out3 = os.path.join(tmp, "top3.mp4")
    render_top3(spec3, {f"song-{r['entry_id']}": song for r in rows[:3]}, out3, ffmpeg)
    print(out3, os.path.getsize(out3))
    dest = os.environ.get("TEST_OUT")
    if dest:
        os.makedirs(dest, exist_ok=True)
        shutil.copy(out, dest)
        shutil.copy(out2, dest)
        shutil.copy(out3, dest)


def main():
    ffmpeg = ffmpeg_path()
    if len(sys.argv) > 1 and sys.argv[1] == "test":
        test(ffmpeg)
        return
    if not os.environ.get("MBOAZICK_RENDER_SECRET"):
        sys.exit("MBOAZICK_RENDER_SECRET manquant.")
    out_dir = os.environ.get("OUT_DIR") or ""
    started = time.time()
    while (time.time() - started) / 60 < 40:
        r = call("POST", "/render-jobs/talent-videos/claim")
        r.raise_for_status()
        body = r.json()
        if not body.get("job"):
            if body.get("skipped"):
                continue
            break
        run_job(body["job"], ffmpeg, out_dir)


if __name__ == "__main__":
    main()
