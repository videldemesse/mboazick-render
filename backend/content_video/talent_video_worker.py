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


def render_top3(spec, files, out, ffmpeg):
    photos = {k[len("photo-"):]: open(v, "rb").read() for k, v in files.items() if k.startswith("photo-")}
    logo = open(files["sponsor_logo"], "rb").read() if files.get("sponsor_logo") else None
    rows = sorted(spec.get("rows") or [], key=lambda r: -(r.get("rank") or 0))     # 3e, 2e puis 1er
    seg_d = float(spec.get("seconds") or 11.0)
    voice, voice2 = files.get("voice"), files.get("voice2")
    intro_d = min(12.0, max(6.0, (duration_of(ffmpeg, voice) + 0.8) if voice else 6.0))
    outro_d = min(9.0, max(5.0, (duration_of(ffmpeg, voice2) + 0.8) if voice2 else 5.0))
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
        # --- son : chaque extrait entre en fondu 1 s avant son plan et sort en fondu (enchaînement façon DJ),
        #     un « whoosh » monte à chaque transition, la voix d'Hugo passe par-dessus (musique baissée).
        ins, parts, music, idx = [], [], [], 1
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
            t0 = starts[1 + i]
            pre = 1.0 if i else min(intro_d, 4.0)            # le 3e démarre sous la fin de l'intro
            last = i == len(rows) - 1
            length = pre + seg_d + ((total - (t0 + seg_d)) if last else 0.6)
            ins.append((["-ss", f"{max(0.0, st - pre):.2f}", "-t", f"{length + 0.5:.2f}"], song))
            fade_out = 2.5 if last else 1.2
            ms = int(max(0.0, t0 - pre) * 1000)
            vol = f"volume='if(lt(t,{pre:.2f}),0.35+0.65*t/{pre:.2f},1)':eval=frame" if not i else "volume=1"
            parts.append(f"[{idx}:a]aresample=44100,apad,atrim=duration={length:.2f},{vol},afade=t=in:st=0:d={min(pre, 1.0):.2f},"
                         f"afade=t=out:st={length - fade_out:.2f}:d={fade_out:.2f},adelay={ms}|{ms}[m{idx}]")
            music.append(f"[m{idx}]")
            idx += 1
        for i in range(1, len(starts)):
            if i > len(rows):
                break
            ins.append((["-f", "lavfi", "-t", "1.2"], "anoisesrc=c=pink:r=44100:a=0.5"))
            ms = int(max(0.0, starts[i] - 0.9) * 1000)
            parts.append(f"[{idx}:a]highpass=f=1500,lowpass=f=9000,afade=t=in:st=0:d=0.9,afade=t=out:st=0.9:d=0.3,volume=0.35,"
                         f"aformat=channel_layouts=stereo,adelay={ms}|{ms}[m{idx}]")
            music.append(f"[m{idx}]")
            idx += 1
        voices = []
        for v, at in ((voice, 0.3), (voice2, starts[1 + len(rows)] + 0.3 if len(starts) > 1 + len(rows) else None)):
            if v and at is not None:
                ins.append(([], v))
                ms = int(at * 1000)
                parts.append(f"[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,adelay={ms}|{ms},volume=1.6[v{idx}]")
                voices.append(f"[v{idx}]")
                idx += 1
        if music:
            parts.append(f"{''.join(music)}amix=inputs={len(music)}:duration=longest:normalize=0,apad,atrim=duration={total:.2f}[mb]")
        if voices:
            parts.append(f"{''.join(voices)}amix=inputs={len(voices)}:duration=longest:normalize=0,apad,atrim=duration={total:.2f}[vb]")
        if music and voices:
            parts.append("[vb]asplit=2[vb1][vb2];[mb][vb1]sidechaincompress=threshold=0.03:ratio=10:attack=20:release=500[md];"
                         "[md][vb2]amix=inputs=2:duration=first:normalize=0[a]")
        elif music:
            parts.append("[mb]anull[a]")
        elif voices:
            parts.append("[vb]anull[a]")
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
        render = {"ranking": render_ranking, "top3": render_top3}.get(job["kind"], render_country)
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
