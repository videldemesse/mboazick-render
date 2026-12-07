"""Machine GitHub : vidéos 16:9 tirées des articles du blog.

Le site fournit le script (scènes), une voix d'Hugo par scène et l'image de couverture ; la bibliothèque (images,
musique) est lue dans le dossier `library/` du dépôt de rendu. Ici : montage 1920 × 1080 (Pillow + ffmpeg) et miniature
1280 × 720, rangés dans OUT_DIR/<AAAA-MM-JJ-slug>/. Le dépôt sur la branche `blog-videos` et le compte rendu au site
sont faits ensuite par blog_video_publish.py : le site ne reçoit que l'adresse GitHub, jamais le fichier.

    cd backend && python -m content_video.blog_video_worker          # file d'attente du site
    cd backend && python -m content_video.blog_video_worker test     # essai sans le site (voix muettes)
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import time

from PIL import Image

from content_video import blog_video_render as R
from content_video.lyrics_worker import call
from content_video.remote_worker import ffmpeg_path
from content_video.talent_video_worker import duration_of

LIB_DIR = os.environ.get("LIBRARY_DIR") or os.path.join(os.path.dirname(__file__), "..", "..", "library")
OUT_DIR = os.environ.get("OUT_DIR", "out")
MAX_MB = 19.0
LEAD, TAIL, CTA_TAIL = 0.35, 0.5, 2.6


def _fetch(job_id, name, dest):
    r = call("GET", f"/render-jobs/blog-videos/{job_id}/file/{name}")
    if r is None or r.status_code != 200:
        return None
    with open(dest, "wb") as f:
        f.write(r.content)
    return dest


def plan(scenes, voice_durs):
    """Début et durée de chaque scène, début de la voix dans la vidéo."""
    out, t = [], 0.0
    for i, (s, vd) in enumerate(zip(scenes, voice_durs)):
        lead = 0.6 if i == 0 else LEAD
        tail = CTA_TAIL if s["type"] == "cta" else (0.8 if i == 0 else TAIL)
        dur = lead + vd + tail
        out.append({"start": t, "dur": dur, "v_start": lead, "v_dur": vd})
        t += dur
    return out, t


def render_video(job, voices, cover_bytes, lib, ffmpeg, tmp, out_mp4):
    scenes = job["scenes"]
    vd = [max(0.8, duration_of(ffmpeg, v)) if v else max(1.5, len(s.get("voice") or "") / 15.0) for s, v in zip(scenes, voices)]
    timing, total = plan(scenes, vd)
    cover = None
    if cover_bytes:
        try:
            cover = Image.open(io.BytesIO(cover_bytes)).convert("RGB")
        except Exception:  # noqa: BLE001
            cover = None
    meta = {"kicker": f"BLOG · {job.get('category') or 'Conseils'}".upper(), "label": "MBOAZICK · GUIDE" if job.get("category") == "Guides" else "MBOAZICK · CONSEILS"}

    # ---- image : rendu image par image, envoyé à ffmpeg
    silent = os.path.join(tmp, "v.mp4")
    v_kbps = int(min(2600, max(700, (MAX_MB * 8 * 1024) / max(total, 1) - 140)))
    enc = subprocess.Popen([ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{R.W}x{R.H}",
                            "-r", str(R.FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "23",
                            "-maxrate", f"{v_kbps}k", "-bufsize", f"{v_kbps * 2}k", "-pix_fmt", "yuv420p",
                            "-g", str(R.FPS * 4), "-movflags", "+faststart", silent], stdin=subprocess.PIPE)
    n_scenes = len(scenes)
    frames = 0
    for i, (s, tm) in enumerate(zip(scenes, timing)):
        sc = R.build_scene(s, i, n_scenes, tm["dur"], tm["v_start"], tm["v_dur"], lib, cover, meta)
        n = int(round(tm["dur"] * R.FPS))
        last_key, last_bytes = object(), b""
        for f in range(n):
            t = f / R.FPS
            k = sc.key(t)
            if k is None or k != last_key:
                img = sc.frame(t)
                if i == 0 and t < 0.4:   # ouverture en fondu depuis le noir
                    img = Image.blend(Image.new("RGB", img.size, (0, 0, 0)), img, t / 0.4)
                if i == n_scenes - 1 and t > tm["dur"] - 0.6:   # fermeture en fondu
                    img = Image.blend(img, Image.new("RGB", img.size, (0, 0, 0)), min(1.0, (t - (tm["dur"] - 0.6)) / 0.6))
                    k = None
                last_bytes, last_key = img.tobytes(), k
            enc.stdin.write(last_bytes)
            frames += 1
    enc.stdin.close()
    if enc.wait() != 0:
        raise RuntimeError("encodage vidéo impossible")
    total = frames / R.FPS

    # ---- son : voix scène par scène, fond musical baissé sous la voix, jingle sur la scène finale
    ins, parts, labels = [], [], []
    for i, (v, tm) in enumerate(zip(voices, timing)):
        if not v:
            continue
        ins += ["-i", v]
        ms = int((tm["start"] + tm["v_start"]) * 1000)
        parts.append(f"[{len(labels) + 1}:a]aresample=44100,aformat=channel_layouts=stereo,adelay={ms}|{ms}[v{i}]")
        labels.append(f"[v{i}]")
    idx = len(labels) + 1
    cta_start = timing[-1]["start"] if scenes[-1]["type"] == "cta" else total
    graph = ";".join(parts)
    if labels:
        graph += f";{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,apad,atrim=duration={total:.2f},volume=1.5[vo]"
    else:
        graph = f"anullsrc=r=44100:cl=stereo,atrim=duration={total:.2f}[vo]"
    mus = []
    fond, jingle = lib.music.get("fond"), lib.music.get("final")
    if fond and os.path.exists(fond):
        end = min(total, cta_start + 0.8)
        ins += ["-stream_loop", "-1", "-i", fond]
        graph += (f";[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,atrim=duration={end:.2f},volume=0.20,"
                  f"afade=t=in:st=0:d=1.2,afade=t=out:st={max(0.0, end - 1.6):.2f}:d=1.6,apad,atrim=duration={total:.2f}[mf]")
        mus.append("[mf]")
        idx += 1
    if jingle and os.path.exists(jingle) and cta_start < total:
        ms = int(max(0.0, cta_start - 0.2) * 1000)
        jl = total - cta_start + 0.2
        graph += (f";[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,atrim=duration={jl:.2f},volume=0.32,"
                  f"afade=t=out:st={max(0.0, jl - 1.8):.2f}:d=1.8,adelay={ms}|{ms},apad,atrim=duration={total:.2f}[mj]")
        ins += ["-i", jingle]
        mus.append("[mj]")
        idx += 1
    if mus:
        graph += (f";{''.join(mus)}amix=inputs={len(mus)}:duration=first:normalize=0[mm];[vo]asplit=2[vo1][vo2];"
                  "[mm][vo1]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=450[md];"
                  "[md][vo2]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]")
    else:
        graph += ";[vo]alimiter=limit=0.95[a]"
    subprocess.run([ffmpeg, "-y", "-v", "error", "-i", silent, *ins, "-filter_complex", graph, "-map", "0:v", "-map", "[a]",
                    "-t", f"{total:.2f}", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart",
                    out_mp4], check=True, timeout=900, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    size = os.path.getsize(out_mp4)
    if size > MAX_MB * 1024 * 1024:   # rare : on réencode plus serré
        tight = out_mp4 + ".tight.mp4"
        kb = int((MAX_MB * 0.92 * 8 * 1024) / total - 140)
        subprocess.run([ffmpeg, "-y", "-v", "error", "-i", out_mp4, "-c:v", "libx264", "-preset", "medium", "-b:v", f"{kb}k",
                        "-maxrate", f"{kb}k", "-bufsize", f"{kb * 2}k", "-pix_fmt", "yuv420p", "-c:a", "copy",
                        "-movflags", "+faststart", tight], check=True, timeout=1200)
        os.replace(tight, out_mp4)
    return total, cover


def make(job, voices, cover_bytes, ffmpeg, out_root):
    lib = R.Library(LIB_DIR)
    folder = job["folder"]
    dest = os.path.join(out_root, folder)
    os.makedirs(dest, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        mp4 = os.path.join(dest, "video.mp4")
        total, cover = render_video(job, voices, cover_bytes, lib, ffmpeg, tmp, mp4)
    first_img = next((s.get("image") for s in job["scenes"] if lib.kind(s.get("image") or "") == "personnage"), None)
    R.thumbnail(job.get("thumb_title") or job["title"], cover, lib, first_img).save(os.path.join(dest, "miniature.jpg"), quality=88)
    info = {"id": job["id"], "title": job["title"], "description": job.get("description") or "", "tags": job.get("tags") or [],
            "article_url": job.get("article_url") or "", "category": job.get("category") or "", "date": job.get("date") or "",
            "duration": round(total, 1), "size": os.path.getsize(mp4)}
    with open(os.path.join(dest, "info.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
    return info


# ------------------------------------------------------------------ essai sans le site
SAMPLE = {
    "id": "essai", "folder": "essai-blog", "title": "5 erreurs qui tuent ta sortie", "category": "Promouvoir sa musique",
    "description": "Les erreurs les plus courantes avant une sortie, et comment les éviter.", "tags": ["musique africaine"],
    "article_url": "https://mboazick.com/blog/essai", "date": "2026-12-07",
    "scenes": [
        {"type": "title", "voice": "Tu prépares une sortie ? Voici cinq erreurs qui peuvent tout gâcher, et comment les éviter.",
         "title": "5 erreurs qui tuent ta sortie", "subtitle": "Et comment les éviter dès aujourd'hui", "image": "junior_reflechit"},
        {"type": "point", "voice": "Première erreur : sortir sans prévenir ton public. Annonce ta date au moins deux semaines avant.",
         "title": "Sortir sans prévenir", "text": "Annonce ta date au moins deux semaines avant : ton public doit l'attendre.",
         "image": "junior_telephone"},
        {"type": "list", "voice": "Prépare trois choses : une pochette soignée, un extrait vidéo, et un message pour tes fans.",
         "title": "À préparer avant le jour J", "items": ["Une pochette soignée", "Un extrait vidéo de 15 secondes", "Un message pour tes fans"],
         "image": "objet_calendrier"},
        {"type": "figure", "voice": "Sur MBOAZICK, tu gardes soixante-dix pour cent de chaque vente.", "value": "70 %",
         "label": "de chaque vente pour l'artiste", "image": None},
        {"type": "steps", "voice": "Le jour de la sortie : publie, partage le lien, puis remercie ceux qui achètent.",
         "title": "Le jour de la sortie", "items": ["Publie ton titre", "Partage le lien partout", "Remercie chaque acheteur"],
         "image": "decor_studio"},
        {"type": "compare", "voice": "Avant, on sortait un titre et on attendait. Maintenant, on prépare, on annonce, on relance.",
         "title": "Changer d'habitude", "left": {"title": "Avant", "items": ["Sortie surprise", "Aucun extrait"]},
         "right": {"title": "Après", "items": ["Date annoncée", "Extraits chaque semaine"]}},
        {"type": "quote", "voice": "Retiens ceci : une sortie, ça se prépare comme un concert.",
         "text": "Une sortie, ça se prépare comme un concert.", "image": "junior_micro"},
        {"type": "cta", "voice": "Lis l'article complet sur mboazick point com, et abonne-toi pour la suite.",
         "title": "Lis l'article complet", "url": "mboazick.com/blog/essai"},
    ],
}


def test():
    ffmpeg = ffmpeg_path()
    out = os.environ.get("TEST_OUT", "test-out")
    os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        voices = []
        for i, s in enumerate(SAMPLE["scenes"]):   # voix muettes de la bonne longueur
            p = os.path.join(tmp, f"v{i}.mp3")
            d = max(1.5, len(s["voice"]) / 15.0)
            subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-t", f"{d:.2f}", "-i",
                            "sine=frequency=220:sample_rate=44100", "-af", "volume=0.05", p], check=True)
            voices.append(p)
        t = time.time()
        info = make(SAMPLE, voices, None, ffmpeg, out)
    print(f"essai : {info['duration']} s, {info['size'] / 1e6:.1f} Mo, {time.time() - t:.0f} s de rendu")


# ------------------------------------------------------------------ file d'attente du site
def run():
    ffmpeg = ffmpeg_path()
    os.makedirs(OUT_DIR, exist_ok=True)
    done = []
    t_start = time.time()
    while time.time() - t_start < 35 * 60 and len(done) < 4:
        r = call("POST", "/render-jobs/blog-videos/claim")
        if r is None or r.status_code != 200:
            print("file d'attente injoignable", getattr(r, "status_code", ""))
            break
        job = (r.json() or {}).get("job")
        if not job:
            break
        print(f"vidéo blog {job['id']} : {job['title']}")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                voices = []
                for i, _ in enumerate(job["scenes"]):
                    p = _fetch(job["id"], f"voice-{i:02d}", os.path.join(tmp, f"v{i}.mp3"))
                    if not p:
                        raise RuntimeError(f"voix de la scène {i + 1} introuvable")
                    voices.append(p)
                cover = None
                if "cover" in (job.get("files") or []):
                    cp = _fetch(job["id"], "cover", os.path.join(tmp, "cover"))
                    cover = open(cp, "rb").read() if cp else None
                info = make(job, voices, cover, ffmpeg, OUT_DIR)
            done.append({"id": job["id"], "folder": job["folder"], "duration": info["duration"], "size": info["size"]})
        except Exception as ex:  # noqa: BLE001
            print("échec :", ex)
            call("POST", f"/render-jobs/blog-videos/{job['id']}/result", json={"ok": False, "error": str(ex)[:300]})
    with open(os.path.join(OUT_DIR, "_jobs.json"), "w") as f:
        json.dump(done, f)
    print(f"{len(done)} vidéo(s) prête(s)")


if __name__ == "__main__":
    test() if len(sys.argv) > 1 and sys.argv[1] == "test" else run()
