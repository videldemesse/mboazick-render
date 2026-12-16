"""Machine GitHub : vidéos playback des qualifiés MBOAZICK Talent (quarts de finale et finale).

Le candidat a téléversé sa vidéo sur le site ; ici on la récupère, on la coupe à 90 s, on l'allège (720p, H.264, AAC)
et on fait une vignette. Les fichiers vont dans OUT_DIR/<tourN>/<numéro>-<nom>.mp4|.jpg ; talent_demo_publish.py les range
sur la branche `talent-demos` et donne au site leur adresse GitHub (le site vide ensuite sa copie d'origine).

    cd backend && python -m content_video.talent_demo_worker
"""
import json
import os
import subprocess
import sys
import tempfile
import time

from content_video.lyrics_worker import call
from content_video.remote_worker import ffmpeg_path
from content_video.talent_video_worker import duration_of

OUT_DIR = os.environ.get("OUT_DIR", "out")


def transcode(ffmpeg: str, src: str, dst: str, thumb: str, max_s: float) -> tuple:
    dur = duration_of(ffmpeg, src)
    vf = "scale=w='min(1280,iw)':h='min(1280,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,fps=30"
    subprocess.run([ffmpeg, "-y", "-v", "error", "-i", src, "-t", f"{max_s:.2f}", "-vf", vf, "-c:v", "libx264", "-preset", "medium",
                    "-crf", "25", "-maxrate", "2500k", "-bufsize", "5000k", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                    "-ac", "2", "-af", f"afade=t=out:st={max(0.0, min(dur, max_s) - 0.8):.2f}:d=0.8", "-movflags", "+faststart", dst],
                   check=True, timeout=1200, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    at = min(2.0, max(0.0, dur / 3))
    subprocess.run([ffmpeg, "-y", "-v", "error", "-ss", f"{at:.2f}", "-i", dst, "-frames:v", "1", "-vf", "scale=720:-2", "-q:v", "3",
                    thumb], check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return min(dur, max_s), dur > max_s + 0.5


def run():
    ffmpeg = ffmpeg_path()
    os.makedirs(OUT_DIR, exist_ok=True)
    done, t0 = [], time.time()
    while time.time() - t0 < 40 * 60 and len(done) < 20:
        r = call("POST", "/render-jobs/talent-demos/claim")
        if r is None or r.status_code != 200:
            print("file d'attente injoignable", getattr(r, "status_code", ""))
            break
        job = (r.json() or {}).get("job")
        if not job:
            break
        print(f"vidéo de {job.get('artist_name')} → {job['name']}")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                rr = call("GET", f"/render-jobs/talent-demos/{job['id']}/raw", timeout=600)
                if rr is None or rr.status_code != 200:
                    raise RuntimeError("vidéo d'origine introuvable")
                src = os.path.join(tmp, "src")
                with open(src, "wb") as f:
                    f.write(rr.content)
                dst = os.path.join(OUT_DIR, job["name"] + ".mp4")
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                dur, trimmed = transcode(ffmpeg, src, dst, os.path.join(OUT_DIR, job["name"] + ".jpg"), float(job.get("max_seconds") or 90))
            done.append({"id": job["id"], "name": job["name"], "duration": round(dur, 1), "trimmed": trimmed})
            print(f"  ✓ {dur:.0f} s, {os.path.getsize(dst) // 1024} Ko{' (coupée)' if trimmed else ''}")
        except Exception as ex:  # noqa: BLE001
            err = ex.stderr.decode()[-250:] if isinstance(ex, subprocess.CalledProcessError) and ex.stderr else str(ex)
            print(f"  ✗ {err}", file=sys.stderr)
            call("POST", f"/render-jobs/talent-demos/{job['id']}/result", json={"ok": False, "error": err[:300]})
    with open(os.path.join(OUT_DIR, "_jobs.json"), "w") as f:
        json.dump(done, f)
    print(f"{len(done)} vidéo(s) prête(s)")


if __name__ == "__main__":
    run()
