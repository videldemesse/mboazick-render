"""GitHub Actions worker: renders the queued MBOAZICK promo videos.

Run by .github/workflows/render-videos.yml:
    cd backend && python -m content_video.remote_worker

Environment:
    MBOAZICK_API          e.g. https://mboazick.com/api
    MBOAZICK_RENDER_SECRET  shared secret created in the admin (Contenus → Rendu)

It claims a job from the site, downloads the cover / audio / voice, renders
with the same code as the server (content_video/render.py) and uploads the
MP4. It keeps going until the queue is empty, then exits.
"""
import os
import shutil
import sys
import tempfile
import time

import requests

from content_video.render import audio_length, plan_audio, render_video

API = os.environ.get("MBOAZICK_API", "https://mboazick.com/api").rstrip("/")
SECRET = os.environ.get("MBOAZICK_RENDER_SECRET", "")
MAX_JOBS = int(os.environ.get("MAX_JOBS", "20"))
MAX_MINUTES = float(os.environ.get("MAX_MINUTES", "25"))
HEADERS = {"X-Render-Secret": SECRET, "User-Agent": "mboazick-render-worker"}


def ffmpeg_path() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    from imageio_ffmpeg import get_ffmpeg_exe
    return get_ffmpeg_exe()


def call(method, path, **kw):
    for attempt in range(3):
        try:
            r = requests.request(method, f"{API}{path}", headers={**HEADERS, **kw.pop("headers", {})},
                                 timeout=kw.pop("timeout", 120), **kw)
            if r.status_code in (502, 503, 504, 520, 522, 524) and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            return r
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))


def download(job_id, name, dest):
    r = call("GET", f"/render-jobs/{job_id}/file/{name}", timeout=300)
    r.raise_for_status()
    with open(dest, "wb") as f:
        f.write(r.content)
    return dest


def render_one(job, ffmpeg) -> None:
    tmp = tempfile.mkdtemp(prefix="mbz_job_")
    try:
        t0 = time.time()
        cover = download(job["id"], "cover", os.path.join(tmp, "cover"))
        try:
            audio = download(job["id"], "audio", os.path.join(tmp, "audio"))
        except Exception as e:  # very large master file: fall back to the 30 s preview
            print(f"  morceau complet indisponible ({e}), extrait de 30 s utilisé")
            audio = download(job["id"], "audio?preview=1", os.path.join(tmp, "audio"))
        voice = download(job["id"], "voice", os.path.join(tmp, "voice.mp3")) if job["files"].get("voice") else None
        voice_len = audio_length(ffmpeg, voice) if voice else 0.0
        start, dur = plan_audio(ffmpeg, audio, float(job["duration"]), voice_len)
        out = os.path.join(tmp, "out.mp4")
        render_video({**job["spec"], "cover": cover, "audio": audio, "voice": voice,
                      "audio_start": start, "duration": dur}, out, ffmpeg)
        secs = int(time.time() - t0)
        with open(out, "rb") as f:
            r = call("POST", f"/render-jobs/{job['id']}/result", data=f.read(), timeout=300,
                     headers={"Content-Type": "video/mp4", "X-Render-Seconds": str(secs)})
        r.raise_for_status()
        print(f"✓ {job['spec'].get('label') or job['id']} — {secs} s")
    except Exception as e:
        print(f"✗ {job['id']}: {e}", file=sys.stderr)
        try:
            call("POST", f"/render-jobs/{job['id']}/result", json={"error": str(e)[:350]})
        except Exception:
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    if not SECRET:
        sys.exit("MBOAZICK_RENDER_SECRET manquant : ajoute-le dans les secrets du dépôt GitHub.")
    ffmpeg = ffmpeg_path()
    started, done, idle_checks = time.time(), 0, 0
    while done < MAX_JOBS and (time.time() - started) / 60 < MAX_MINUTES:
        r = call("POST", "/render-jobs/claim")
        if r.status_code == 401:
            sys.exit("Secret refusé par le site : recopie le secret de l'admin dans MBOAZICK_RENDER_SECRET.")
        r.raise_for_status()
        body = r.json()
        job = body.get("job")
        if not job:
            if body.get("skipped"):
                continue  # a job failed while being prepared; try the next one
            # Queue empty: wait a little for videos requested in the meantime
            # before stopping (costs ~1 min of GitHub time at most).
            if idle_checks < 3:
                idle_checks += 1
                time.sleep(20)
                continue
            break
        idle_checks = 0
        render_one(job, ffmpeg)
        done += 1
    print(f"Terminé : {done} vidéo(s).")


if __name__ == "__main__":
    main()
