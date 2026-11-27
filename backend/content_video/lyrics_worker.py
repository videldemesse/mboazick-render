"""Machine GitHub : fabrique les vidéos lyrics en attente (16:9 YouTube, Short 9:16, miniature).

Lancé par .github/workflows/lyric-videos.yml :
    cd backend && python -m content_video.lyrics_worker            # file d'attente du site
    cd backend && python -m content_video.lyrics_worker test       # essai sans le site (son et photo de synthèse)
"""
import os
import shutil
import sys
import tempfile
import time

import requests

from content_video.lyrics_render import render_lyrics, render_thumbnail
from content_video.remote_worker import ffmpeg_path

API = os.environ.get("MBOAZICK_API", "https://mboazick.com/api").rstrip("/")
SECRET = os.environ.get("MBOAZICK_RENDER_SECRET", "")
HEADERS = {"X-Render-Secret": SECRET, "User-Agent": "mboazick-lyrics-worker"}
MAX_MINUTES = float(os.environ.get("MAX_MINUTES", "50"))


def call(method, path, **kw):
    for attempt in range(3):
        try:
            r = requests.request(method, f"{API}{path}", headers=HEADERS, timeout=kw.pop("timeout", 300), **kw)
            if r.status_code in (502, 503, 504, 520, 522, 524) and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            return r
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))


def fetch(job_id, name, dest):
    r = call("GET", f"/render-jobs/lyrics/{job_id}/file/{name}")
    if r.status_code != 200:
        return None
    with open(dest, "wb") as f:
        f.write(r.content)
    return dest


def render_all(job, tmp, ffmpeg, files):
    spec = {"title": job["title"], "artist": job["artist"], "lines": job["lines"], "duration": float(job["duration"]),
            "audio": files["audio"], "cover": files["cover"]}
    video = os.path.join(tmp, "youtube.mp4")
    render_lyrics({**spec, "bg": files.get("bg16")}, video, ffmpeg)
    short = os.path.join(tmp, "short.mp4")
    s0 = float(job.get("short_start") or 0)
    length = min(float(job.get("short_len") or 30), max(10.0, spec["duration"] - s0))
    render_lyrics({**spec, "bg": files.get("bg9"), "start": s0, "length": length}, short, ffmpeg, vertical=True)
    thumb = os.path.join(tmp, "miniature.jpg")
    render_thumbnail({**spec, "bg": files.get("bg16")}, thumb)
    return video, short, thumb


def run_job(job, ffmpeg):
    tmp = tempfile.mkdtemp(prefix="mbz_lyr_")
    t0 = time.time()
    try:
        files = {"audio": fetch(job["id"], "audio", os.path.join(tmp, "audio")),
                 "cover": fetch(job["id"], "cover", os.path.join(tmp, "cover"))}
        for k in ("bg16", "bg9"):
            if job["files"].get(k):
                files[k] = fetch(job["id"], k, os.path.join(tmp, f"{k}.jpg"))
        if not files["audio"] or not files["cover"]:
            raise RuntimeError("son ou pochette introuvable")
        video, short, thumb = render_all(job, tmp, ffmpeg, files)
        secs = int(time.time() - t0)
        with open(video, "rb") as v, open(short, "rb") as s, open(thumb, "rb") as m:
            r = call("POST", f"/render-jobs/lyrics/{job['id']}/result", data={"seconds": str(secs)},
                     files={"video": ("youtube.mp4", v, "video/mp4"), "short": ("short.mp4", s, "video/mp4"),
                            "thumb": ("miniature.jpg", m, "image/jpeg")}, timeout=600)
        r.raise_for_status()
        print(f"✓ {job['title']} — {secs} s")
    except Exception as e:
        print(f"✗ {job['id']}: {e}", file=sys.stderr)
        try:
            call("POST", f"/render-jobs/lyrics/{job['id']}/result", data={"error": str(e)[:300]})
        except Exception:
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test(ffmpeg):
    """Essai complet sans le site : son de synthèse, pochette de couleur, 12 lignes."""
    from PIL import Image
    import subprocess
    tmp = tempfile.mkdtemp(prefix="mbz_lyr_test_")
    audio = os.path.join(tmp, "a.mp3")
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=220:d=70", "-f", "lavfi", "-i", "sine=f=330:d=70",
                    "-filter_complex", "amix=inputs=2", audio], check=True)
    cover = os.path.join(tmp, "c.jpg")
    Image.new("RGB", (800, 800), (180, 60, 120)).save(cover)
    lines = [{"text": t, "start": 6 + i * 4.5} for i, t in enumerate(
        ["Je viens de Douala, la rue m'a appris", "À me lever tôt quand le soleil rit", "Mama o mama, tu m'as porté",
         "Aujourd'hui je chante pour te remercier", "Mama o mama, tu m'as porté", "Aujourd'hui je chante pour te remercier",
         "Les nuits sont longues mais le rêve est grand", "On avance ensemble, on est vaillants", "Mama o mama, tu m'as porté",
         "Aujourd'hui je chante pour te remercier", "Merci pour la vie", "Mboa on est là"])]
    job = {"title": "Mama (test)", "artist": "Artiste test", "lines": lines, "duration": 70, "short_start": 14, "short_len": 30}
    out = render_all(job, tmp, ffmpeg, {"audio": audio, "cover": cover})
    for p in out:
        print(p, os.path.getsize(p))
    dest = os.environ.get("TEST_OUT")
    if dest:
        os.makedirs(dest, exist_ok=True)
        for p in out:
            shutil.copy(p, dest)


def main():
    ffmpeg = ffmpeg_path()
    if len(sys.argv) > 1 and sys.argv[1] == "test":
        test(ffmpeg)
        return
    if not SECRET:
        sys.exit("MBOAZICK_RENDER_SECRET manquant.")
    started, idle = time.time(), 0
    while (time.time() - started) / 60 < MAX_MINUTES:
        r = call("POST", "/render-jobs/lyrics/claim")
        if r.status_code == 401:
            sys.exit("Secret refusé par le site.")
        r.raise_for_status()
        body = r.json()
        if not body.get("job"):
            if body.get("skipped"):
                continue
            if idle < 2:
                idle += 1
                time.sleep(20)
                continue
            break
        idle = 0
        run_job(body["job"], ffmpeg)


if __name__ == "__main__":
    main()
