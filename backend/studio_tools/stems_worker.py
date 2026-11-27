"""Séparation voix / instru du Studio MBOAZICK (Demucs), sur les machines gratuites de GitHub.

    python -m studio_tools.stems_worker          # traite les demandes en attente sur le site
    python -m studio_tools.stems_worker test     # essai sans le site : sépare un son de test

Variables : MBOAZICK_API, MBOAZICK_RENDER_SECRET (le même secret que pour les vidéos).
Le morceau est d'abord converti en WAV (ffmpeg d'imageio-ffmpeg), puis Demucs (modèle htdemucs)
sépare la voix (vocals) et tout le reste (no_vocals), exportés en MP3 320 kbps.
"""
import os
import subprocess
import sys
import tempfile
import time

API = os.environ.get("MBOAZICK_API", "https://mboazick.com/api").rstrip("/")
HEADERS = {"X-Render-Secret": os.environ.get("MBOAZICK_RENDER_SECRET", ""), "User-Agent": "mboazick-stems"}
MAX_JOBS = 8


def _ffmpeg():
    from imageio_ffmpeg import get_ffmpeg_exe
    return get_ffmpeg_exe()


def separate(src: str, workdir: str):
    wav = os.path.join(workdir, "source.wav")
    subprocess.run([_ffmpeg(), "-v", "error", "-y", "-i", src, "-ac", "2", "-ar", "44100", "-t", "600", wav], check=True)
    t0 = time.time()
    subprocess.run([sys.executable, "-m", "demucs", "--two-stems=vocals", "-n", "htdemucs", "--mp3", "--mp3-bitrate", "320",
                    "-o", os.path.join(workdir, "out"), wav], check=True)
    d = os.path.join(workdir, "out", "htdemucs", "source")
    print(f"séparation en {time.time() - t0:.0f} s")
    return os.path.join(d, "vocals.mp3"), os.path.join(d, "no_vocals.mp3")


def test():
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "test.mp3")
        subprocess.run([_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=60", "-f", "lavfi",
                        "-i", "anoisesrc=d=60:c=pink:a=0.1", "-filter_complex", "amix=inputs=2", "-ac", "2", src], check=True)
        v, i = separate(src, tmp)
        print("OK", os.path.getsize(v), os.path.getsize(i))


def main():
    import requests
    if not HEADERS["X-Render-Secret"]:
        print("Secret MBOAZICK_RENDER_SECRET absent : rien à faire.")
        return
    for _ in range(MAX_JOBS):
        r = requests.post(f"{API}/render-jobs/stems/claim", headers=HEADERS, timeout=60)
        if r.status_code == 404:
            sys.exit("Le site ne connaît pas encore la séparation : mets le site à jour (dernière version de main).")
        r.raise_for_status()
        job = r.json().get("job")
        if not job:
            print("Plus rien en attente.")
            return
        jid = job["id"]
        print(f"Tâche {jid}")
        with tempfile.TemporaryDirectory() as tmp:
            try:
                src = os.path.join(tmp, f"in.{job.get('ext') or 'mp3'}")
                rr = requests.get(f"{API}/render-jobs/stems/{jid}/source", headers=HEADERS, timeout=300)
                rr.raise_for_status()
                with open(src, "wb") as f:
                    f.write(rr.content)
                v, i = separate(src, tmp)
                with open(v, "rb") as fv, open(i, "rb") as fi:
                    res = requests.post(f"{API}/render-jobs/stems/{jid}/result", headers=HEADERS, timeout=300,
                                        files={"vocals": ("vocals.mp3", fv, "audio/mpeg"), "instrumental": ("instrumental.mp3", fi, "audio/mpeg")})
                res.raise_for_status()
                print("envoyé")
            except Exception as e:  # noqa: BLE001
                print(f"échec : {e}")
                requests.post(f"{API}/render-jobs/stems/{jid}/result", headers=HEADERS, timeout=60, data={"error": str(e)[:280]})


if __name__ == "__main__":
    test() if sys.argv[1:2] == ["test"] else main()
