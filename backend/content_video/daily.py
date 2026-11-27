"""« Vidéo du jour » MBOAZICK.

    python -m content_video.daily export DOSSIER         # GitHub Actions, le matin
    python -m content_video.daily export DOSSIER LIEN    # GitHub Actions, colis d'un artiste
    python -m content_video.daily render DOSSIER         # Claude : fabrique la vidéo
    python -m content_video.daily upload DOSSIER         # GitHub Actions : renvoie la vidéo au site

export : demande au site le colis du jour (morceau choisi, voix ElevenLabs,
légende) et l'écrit dans DOSSIER : info.json, cover, audio.mp3, voice.mp3.
Avec LIEN (lien d'un morceau ou d'un projet) : même colis, pour ce morceau-là.
Variables : MBOAZICK_API, MBOAZICK_RENDER_SECRET.

render : fabrique DOSSIER/video.mp4 et 3 images de contrôle
(DOSSIER/controle_1.jpg… intro, voix, musique) à partir du colis.
"""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = "America/Toronto"


def _ffmpeg():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    from imageio_ffmpeg import get_ffmpeg_exe
    return get_ffmpeg_exe()


def export(folder, ref=None):
    import requests
    api = os.environ.get("MBOAZICK_API", "https://mboazick.com/api").rstrip("/")
    headers = {"X-Render-Secret": os.environ.get("MBOAZICK_RENDER_SECRET", ""), "User-Agent": "mboazick-daily"}
    os.makedirs(folder, exist_ok=True)
    day = datetime.now(ZoneInfo(TZ)).date().isoformat()
    if ref:
        r = requests.post(f"{api}/render-jobs/artist-pack", params={"ref": ref}, headers=headers, timeout=180)
    else:
        r = requests.post(f"{api}/render-jobs/daily-pack", params={"date": day}, headers=headers, timeout=180)
    if r.status_code == 401:
        sys.exit("Secret refusé par le site (MBOAZICK_RENDER_SECRET).")
    if r.status_code == 404 and ref:
        sys.exit("Le site ne connaît pas encore le colis artiste : mets le site à jour (dernière version de main).")
    r.raise_for_status()
    body = r.json()
    pack = body.get("pack")
    info = {"date": day, "ok": bool(pack), "reason": body.get("reason")}
    if ref:
        info["ref"] = ref
    if pack:
        info.update(pack)
        base = f"{api}/render-jobs/artist-pack/{pack['id']}" if ref else f"{api}/render-jobs/daily-pack/{day}"

        def get(name, dest, **params):
            rr = requests.get(f"{base}/file/{name}", params=params, headers=headers, timeout=300)
            rr.raise_for_status()
            with open(dest, "wb") as f:
                f.write(rr.content)

        get("cover", os.path.join(folder, "cover"))
        try:
            get("audio", os.path.join(folder, "audio_src"))
        except Exception as e:
            print(f"morceau complet indisponible ({e}) : extrait de 30 s")
            get("audio", os.path.join(folder, "audio_src"), preview=1)
        # mp3 128k: keeps the daily branch light
        subprocess.run([_ffmpeg(), "-v", "error", "-y", "-i", os.path.join(folder, "audio_src"),
                        "-vn", "-ac", "2", "-b:a", "128k", os.path.join(folder, "audio.mp3")], check=True)
        os.remove(os.path.join(folder, "audio_src"))
        if pack.get("voice"):
            get("voice", os.path.join(folder, "voice.mp3"))
    with open(os.path.join(folder, "info.json"), "w") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: info.get(k) for k in ("date", "ok", "reason", "voice", "voice_error")}, ensure_ascii=False))
    if pack:
        what = "Colis artiste" if ref else "Morceau du jour"
        print(f"{what} : « {pack['spec'].get('title')} » — {pack['spec'].get('artist')}")


def render(folder):
    from content_video.render import audio_length, plan_audio, render_video
    ffmpeg = _ffmpeg()
    with open(os.path.join(folder, "info.json")) as f:
        info = json.load(f)
    if not info.get("ok"):
        sys.exit(f"PAS_DE_COLIS : {info.get('reason')}")
    voice = os.path.join(folder, "voice.mp3")
    voice = voice if info.get("voice") and os.path.exists(voice) else None
    audio = os.path.join(folder, "audio.mp3")
    voice_len = audio_length(ffmpeg, voice) if voice else 0.0
    start, dur = plan_audio(ffmpeg, audio, float(info.get("duration") or 30), voice_len)
    out = os.path.join(folder, "video.mp4")
    render_video({**info["spec"], "cover": os.path.join(folder, "cover"), "audio": audio, "voice": voice,
                  "audio_start": start, "duration": dur}, out, ffmpeg)
    for i, t in enumerate((1.0, max(3.0, (1.6 + voice_len) / 2 + 1), dur - 6), start=1):
        subprocess.run([ffmpeg, "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", out, "-frames:v", "1",
                        os.path.join(folder, f"controle_{i}.jpg")], check=True)
    with open(os.path.join(folder, "legende.txt"), "w") as f:
        f.write(info.get("caption") or "")
    print(json.dumps({"video": out, "duree": dur, "voix": bool(voice), "voice_error": info.get("voice_error"),
                      "titre": info["spec"].get("title"), "artiste": info["spec"].get("artist")}, ensure_ascii=False))


def upload(folder):
    """Renvoie DOSSIER/video.mp4 au site (vidéo du jour de info.json) : elle y attend d'être
    validée dans Admin → Telegram, puis part dans le canal Telegram."""
    import requests
    api = os.environ.get("MBOAZICK_API", "https://mboazick.com/api").rstrip("/")
    headers = {"X-Render-Secret": os.environ.get("MBOAZICK_RENDER_SECRET", ""), "User-Agent": "mboazick-daily",
               "Content-Type": "video/mp4"}
    with open(os.path.join(folder, "info.json")) as f:
        info = json.load(f)
    with open(os.path.join(folder, "video.mp4"), "rb") as f:
        data = f.read()
    r = requests.post(f"{api}/render-jobs/daily-pack/{info['date']}/video", data=data, headers=headers, timeout=300)
    if r.status_code == 401:
        sys.exit("Secret refusé par le site (MBOAZICK_RENDER_SECRET).")
    if r.status_code == 405 or (r.status_code == 404 and "colis" not in r.text.lower()):
        sys.exit("Le site ne connaît pas encore l'envoi de la vidéo du jour : mets le site à jour (dernière version de main).")
    if r.status_code >= 400:
        sys.exit(f"Le site a refusé la vidéo ({r.status_code}) : {r.text[:300]}")
    print(json.dumps({"date": info["date"], **r.json()}, ensure_ascii=False))


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["export"] and len(args) in (2, 3):
        export(args[1], (args[2] if len(args) == 3 else "").strip() or None)
    elif args[:1] == ["render"] and len(args) == 2:
        render(args[1])
    elif args[:1] == ["upload"] and len(args) == 2:
        upload(args[1])
    else:
        sys.exit(__doc__)
