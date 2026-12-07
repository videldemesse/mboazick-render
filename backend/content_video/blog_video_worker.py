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


SNIPPET = 9.0          # Brand New : secondes d'extrait après l'annonce de chaque titre
PORTRAIT_OUTRO = 9.0   # fin des portraits : la chanson seule, avec le QR code
TRANS = 10   # images de transition entre deux scènes (1/3 s)
SITE = os.environ.get("MBOAZICK_SITE", "https://mboazick.com")


def transition(a, b, k, i):
    """Poussée vers la gauche, vers le haut, ou zoom fondu (en alternance)."""
    e = 1 - (1 - k) ** 3
    kind = i % 3
    if kind == 2:
        z = 1.08 - 0.08 * e
        w, h = R.W / z, R.H / z
        bz = b.resize((R.W, R.H), Image.BILINEAR, box=((R.W - w) / 2, (R.H - h) / 2, (R.W + w) / 2, (R.H + h) / 2))
        return Image.blend(a, bz, e)
    out = Image.new("RGB", (R.W, R.H))
    if kind == 0:
        dx = int(R.W * e)
        out.paste(a, (-dx, 0))
        out.paste(b, (R.W - dx, 0))
    else:
        dy = int(R.H * e)
        out.paste(a, (0, -dy))
        out.paste(b, (0, R.H - dy))
    return out


def capture_screens(specs):
    """Captures des pages publiques du site, vues sur téléphone (Playwright, sans compte).
    specs : [(chemin, texte du bouton à montrer ou None)] → {clé: {img, box}} ; box = bouton dans la capture (pixels)."""
    specs = sorted({(p, t or None) for p, t in specs if p}, key=lambda x: (x[0], x[1] or ""))
    if not specs:
        return {}
    out = {}
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright absent : scènes sans capture")
        return {}
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome")
        except Exception:  # noqa: BLE001
            browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True,
                                  has_touch=True, locale="fr-FR")
        page = ctx.new_page()
        for p, tap in specs:
            try:
                page.goto(SITE + p, wait_until="networkidle", timeout=40000)
                page.wait_for_timeout(1500)
                box = None
                if tap:
                    for loc in (page.get_by_role("button", name=tap), page.get_by_role("link", name=tap), page.get_by_text(tap)):
                        try:
                            el = loc.first
                            if el.count() and el.is_visible():
                                box = el.evaluate("e => {const r = e.getBoundingClientRect(); "
                                                  "return [r.x, r.y + window.scrollY, r.width, r.height]}")
                                break
                        except Exception:  # noqa: BLE001
                            continue
                    if not box:
                        print(f"bouton « {tap} » introuvable sur {p} : simple défilement")
                full = page.evaluate("document.documentElement.scrollHeight") or 844
                h = min(full, max(2600, int(box[1] + 900) if box else 2600), 6000)
                png = page.screenshot(full_page=True, clip={"x": 0, "y": 0, "width": 390, "height": h})
                img = Image.open(io.BytesIO(png)).convert("RGB")
                k = img.width / 390
                out[R.screen_key(p, tap)] = {"img": img, "box": [v * k for v in box] if box else None}
                print(f"capture {p}{f' (bouton « {tap} »)' if tap else ''} : {img.size}")
            except Exception as ex:  # noqa: BLE001
                print(f"capture impossible {p} : {ex}")
        browser.close()
    return out


def plan(scenes, voice_durs, cta_tail=None):
    """Début et durée de chaque scène, début de la voix dans la vidéo."""
    out, t = [], 0.0
    for i, (s, vd) in enumerate(zip(scenes, voice_durs)):
        lead = 0.6 if i == 0 else LEAD
        tail = (cta_tail or CTA_TAIL) if s["type"] == "cta" else \
            float(s.get("snippet") or SNIPPET) if s["type"] == "track" else (0.8 if i == 0 else TAIL)
        dur = lead + vd + tail
        out.append({"start": t, "dur": dur, "v_start": lead, "v_dur": vd})
        t += dur
    return out, t


def render_video(job, voices, cover_bytes, lib, ffmpeg, tmp, out_mp4, track=None, scene_tracks=None):
    scenes = job["scenes"]
    vd = [max(0.8, duration_of(ffmpeg, v)) if v else max(1.5, len(s.get("voice") or "") / 15.0) for s, v in zip(scenes, voices)]
    portrait = job.get("kind") == "portrait"
    timing, total = plan(scenes, vd, PORTRAIT_OUTRO if portrait and track else None)
    cover = None
    if cover_bytes:
        try:
            cover = Image.open(io.BytesIO(cover_bytes)).convert("RGB")
        except Exception:  # noqa: BLE001
            cover = None
    meta = {"kicker": "BRAND NEW MBOAZICK", "label": "BRAND NEW · LES SORTIES"} if job.get("kind") == "brandnew" else \
        {"kicker": "PORTRAIT MBOAZICK", "label": "PORTRAIT MBOAZICK"} if portrait else \
        {"kicker": f"BLOG · {job.get('category') or 'Conseils'}".upper(), "label": "MBOAZICK · GUIDE" if job.get("category") == "Guides" else "MBOAZICK · CONSEILS"}

    # ---- image : rendu image par image, envoyé à ffmpeg
    silent = os.path.join(tmp, "v.mp4")
    v_kbps = int(min(2600, max(700, (MAX_MB * 8 * 1024) / max(total, 1) - 140)))
    enc = subprocess.Popen([ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{R.W}x{R.H}",
                            "-r", str(R.FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "23",
                            "-maxrate", f"{v_kbps}k", "-bufsize", f"{v_kbps * 2}k", "-pix_fmt", "yuv420p",
                            "-g", str(R.FPS * 4), "-movflags", "+faststart", silent], stdin=subprocess.PIPE)
    n_scenes = len(scenes)
    frames = 0
    screens = capture_screens([(s.get("screen"), s.get("tap")) for s in scenes if s.get("screen")])
    prev = None
    for i, (s, tm) in enumerate(zip(scenes, timing)):
        sc = R.build_scene(s, i, n_scenes, tm["dur"], tm["v_start"], tm["v_dur"], lib, cover, meta, screens)
        n = int(round(tm["dur"] * R.FPS))
        img = None
        for f in range(n):
            t = f / R.FPS
            img = sc.frame(t)
            if i == 0 and t < 0.4:   # ouverture en fondu depuis le noir
                img = Image.blend(Image.new("RGB", img.size, (0, 0, 0)), img, t / 0.4)
            elif prev is not None and f < TRANS:   # transition depuis la scène précédente
                img = transition(prev, img, (f + 1) / TRANS, i)
            if i == n_scenes - 1 and t > tm["dur"] - 0.6:   # fermeture en fondu
                img = Image.blend(img, Image.new("RGB", img.size, (0, 0, 0)), min(1.0, (t - (tm["dur"] - 0.6)) / 0.6))
            enc.stdin.write(img.tobytes())
            frames += 1
        prev = img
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
    if portrait and track:   # la chanson de l'artiste : sous la voix, puis seule à la fin
        from content_video.highlight import best_start
        start = best_start(ffmpeg, track, min(total, 60.0)) or 0.0
        last_voice = timing[-1]["start"] + timing[-1]["v_start"] + timing[-1]["v_dur"]
        ins += ["-ss", f"{start:.2f}", "-i", track]
        graph += (f";[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,atrim=duration={total:.2f},"
                  f"volume='if(lt(t,{last_voice:.2f}),0.22,min(0.9,0.22+(t-{last_voice:.2f})*0.6))':eval=frame,"
                  f"afade=t=in:st=0:d=1.5,afade=t=out:st={max(0.0, total - 2.5):.2f}:d=2.5,apad,atrim=duration={total:.2f}[mf]")
        mus.append("[mf]")
        idx += 1
        fond = jingle = None
    scene_tracks = scene_tracks or {}
    if scene_tracks:   # Brand New : l'extrait de chaque titre, sous l'annonce puis seul
        from content_video.highlight import best_start
        for i, path in sorted(scene_tracks.items()):
            tm = timing[i]
            d = tm["dur"] + 0.6
            try:
                st = best_start(ffmpeg, path, d) or 0.0
            except Exception:  # noqa: BLE001
                st = 20.0
            v_end = tm["v_start"] + tm["v_dur"]
            ms = int(tm["start"] * 1000)
            ins += ["-ss", f"{st:.2f}", "-i", path]
            graph += (f";[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,atrim=duration={d:.2f},"
                      f"volume='if(lt(t,{v_end:.2f}),0.18,min(1.0,0.18+(t-{v_end:.2f})*1.6))':eval=frame,"
                      f"afade=t=in:st=0:d=0.4,afade=t=out:st={max(0.0, d - 1.1):.2f}:d=1.1,adelay={ms}|{ms},"
                      f"apad,atrim=duration={total:.2f}[t{i}]")
            mus.append(f"[t{i}]")
            idx += 1
        first = min(scene_tracks)
        cta_fond_end = timing[first]["start"] + 0.5
    else:
        cta_fond_end = None
    if fond and os.path.exists(fond):
        end = min(total, cta_fond_end if cta_fond_end else cta_start + 0.8)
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


def make(job, voices, cover_bytes, ffmpeg, out_root, photos=None, track=None, scene_tracks=None):
    lib = R.Library(LIB_DIR)
    if photos and job.get("kind") == "brandnew":   # miniature : mosaïque des pochettes
        covers = [photos[k] for k in sorted(photos, key=lambda k: int(k.rsplit("-", 1)[1])) if k.startswith("bn-cover-")][:4]
        if covers:
            n = 2 if len(covers) >= 4 else 1
            mos = Image.new("RGB", (1000, 1000))
            for i, c in enumerate(covers[:n * n]):
                mos.paste(c.convert("RGB").resize((1000 // n, 1000 // n)), ((i % n) * (1000 // n), (i // n) * (1000 // n)))
            buf = io.BytesIO()
            mos.save(buf, "JPEG", quality=92)
            cover_bytes = buf.getvalue()
    if photos:
        lib.add_photos(photos)
        if not cover_bytes:   # miniature des portraits : la première photo
            buf = io.BytesIO()
            photos[sorted(photos)[0]].convert("RGB").save(buf, "JPEG", quality=92)
            cover_bytes = buf.getvalue()
    folder = job["folder"]
    dest = os.path.join(out_root, folder)
    os.makedirs(dest, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        mp4 = os.path.join(dest, "video.mp4")
        total, cover = render_video(job, voices, cover_bytes, lib, ffmpeg, tmp, mp4, track=track, scene_tracks=scene_tracks)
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
        {"type": "point", "voice": "Pour voter, ouvre la page des votes de MBOAZICK Talent, choisis ton candidat et valide avec ton numéro.",
         "title": "La page des votes", "text": "Choisis ton candidat, puis valide avec ton prénom et ton numéro.",
         "screen": "/talent/votes", "tap": "Voter", "image": "junior_telephone"},
        {"type": "compare", "voice": "Avant, on sortait un titre et on attendait. Maintenant, on prépare, on annonce, on relance.",
         "title": "Changer d'habitude", "left": {"title": "Avant", "items": ["Sortie surprise", "Aucun extrait"]},
         "right": {"title": "Après", "items": ["Date annoncée", "Extraits chaque semaine"]}},
        {"type": "quote", "voice": "Retiens ceci : une sortie, ça se prépare comme un concert.",
         "text": "Une sortie, ça se prépare comme un concert.", "image": "junior_micro"},
        {"type": "cta", "voice": "Lis l'article complet sur mboazick point com, et abonne-toi pour la suite.",
         "title": "Lis l'article complet", "url": "mboazick.com/blog", "screen": "/blog"},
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
                photos, track, scene_tracks = {}, None, {}
                for name in job.get("files") or []:
                    if name.startswith("bn-track-"):   # Brand New : extrait de la scène N
                        tp = _fetch(job["id"], name, os.path.join(tmp, name))
                        if tp:
                            scene_tracks[int(name.rsplit("-", 1)[1])] = tp
                        continue
                    if name.startswith("photo") or name.startswith("bn-cover-"):
                        pp = _fetch(job["id"], name, os.path.join(tmp, name))
                        try:
                            photos[name if name.startswith("bn-") else name.replace("-", "")] = \
                                Image.open(pp).convert("RGB") if pp else None
                        except Exception:  # noqa: BLE001
                            pass
                photos = {k: v for k, v in photos.items() if v is not None}
                if "track" in (job.get("files") or []):
                    track = _fetch(job["id"], "track", os.path.join(tmp, "track"))
                info = make(job, voices, cover, ffmpeg, OUT_DIR, photos=photos, track=track, scene_tracks=scene_tracks)
            done.append({"id": job["id"], "folder": job["folder"], "duration": info["duration"], "size": info["size"]})
        except Exception as ex:  # noqa: BLE001
            print("échec :", ex)
            call("POST", f"/render-jobs/blog-videos/{job['id']}/result", json={"ok": False, "error": str(ex)[:300]})
    with open(os.path.join(OUT_DIR, "_jobs.json"), "w") as f:
        json.dump(done, f)
    print(f"{len(done)} vidéo(s) prête(s)")


if __name__ == "__main__":
    test() if len(sys.argv) > 1 and sys.argv[1] == "test" else run()
