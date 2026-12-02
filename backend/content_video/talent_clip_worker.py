"""Machine GitHub : clips verticaux du kit de vote MBOAZICK Talent (25 à 30 s, sans voix off, sans IA).

Séquence : 0-2 s carton « MBOAZICK Talent · Saison 1 » ; 2-22 s photo qui zoome lentement + nom, numéro, pays ;
22-26 s « Votez 047 », lien court, « 1 vote gratuit par compte » ; 26-30 s carton du sponsor (musique baissée,
audio du sponsor s'il existe). Sans sponsor, le clip s'arrête à 26 s. La musique est l'extrait de la chanson
(même point de départ que sur la page de vote).

Lancé par .github/workflows/talent-clips.yml :
    cd backend && python -m content_video.talent_clip_worker          # file d'attente du site
    cd backend && python -m content_video.talent_clip_worker test     # essai sans le site
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

from content_video import talent_kit_render as K
from content_video.highlight import best_start
from content_video.lyrics_worker import call
from content_video.remote_worker import ffmpeg_path

FPS = 25
T_TITLE, T_MAIN, T_VOTE, T_SPONSOR = 2.0, 20.0, 4.0, 4.0


def render(spec: dict, photo: bytes, audio: str, start: float, out: str, ffmpeg: str,
           sponsor_logo: bytes = None, sponsor_audio: str = None) -> str:
    sponsor_on = bool((spec.get("sponsor") or {}).get("enabled"))
    total = T_TITLE + T_MAIN + T_VOTE + (T_SPONSOR if sponsor_on else 0)
    duck = T_TITLE + T_MAIN + T_VOTE
    with tempfile.TemporaryDirectory() as tmp:
        p = lambda n: os.path.join(tmp, n)  # noqa: E731
        K.clip_title_card(spec).convert("RGB").save(p("c1.png"))
        K.clip_background(photo, 2.0).save(p("bg.jpg"), quality=92)   # 2× : zoom sans saccade
        K.clip_overlay(spec).save(p("ov.png"))
        K.clip_vote_card(spec, photo).convert("RGB").save(p("c3.png"))
        frames = int(T_MAIN * FPS)
        inputs = ["-loop", "1", "-t", f"{T_TITLE}", "-i", p("c1.png"),
                  "-i", p("bg.jpg"),
                  "-loop", "1", "-t", f"{T_MAIN}", "-i", p("ov.png"),
                  "-loop", "1", "-t", f"{T_VOTE}", "-i", p("c3.png")]
        flt = [f"[0:v]fps={FPS},setsar=1,format=yuv420p,fade=t=out:st={T_TITLE - 0.3}:d=0.3[s1]",
               f"[1:v]zoompan=z='1+0.10*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={K.W}x{K.H}:fps={FPS},"
               f"setsar=1[bgz]",
               f"[bgz][2:v]overlay=0:0:shortest=1,format=yuv420p,fade=t=in:st=0:d=0.3,fade=t=out:st={T_MAIN - 0.3}:d=0.3[s2]",
               f"[3:v]fps={FPS},setsar=1,format=yuv420p,fade=t=in:st=0:d=0.25[s3]"]
        segs = "[s1][s2][s3]"
        n = 4
        if sponsor_on:
            K.clip_sponsor_card(spec, sponsor_logo).convert("RGB").save(p("c4.png"))
            inputs += ["-loop", "1", "-t", f"{T_SPONSOR}", "-i", p("c4.png")]
            flt.append(f"[4:v]fps={FPS},setsar=1,format=yuv420p,fade=t=in:st=0:d=0.3[s4]")
            segs += "[s4]"
            n = 5
        flt.append(f"{segs}concat=n={len(segs) // 4}:v=1:a=0[v]")
        a = n
        inputs += ["-ss", f"{max(0.0, start):.2f}", "-t", f"{total + 1:.2f}", "-i", audio]
        music = (f"[{a}:a]aresample=44100,apad,atrim=duration={total:.2f},afade=t=in:st=0:d=0.4,"
                 f"volume='if(lt(t,{duck}),1,max(0.22,1-(t-{duck})*1.6))':eval=frame,"
                 f"afade=t=out:st={total - 1.2:.2f}:d=1.2")
        if sponsor_on and sponsor_audio:
            inputs += ["-i", sponsor_audio]
            ms = int(duck * 1000) + 300
            flt.append(f"{music}[m]")
            flt.append(f"[{a + 1}:a]aresample=44100,atrim=duration={T_SPONSOR - 0.3:.2f},adelay={ms}|{ms}[sp]")
            flt.append("[m][sp]amix=inputs=2:duration=first:normalize=0[a]")
        else:
            flt.append(f"{music}[a]")
        cmd = [ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", ";".join(flt),
               "-map", "[v]", "-map", "[a]", "-t", f"{total:.2f}",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-maxrate", "1800k", "-bufsize", "3600k",
               "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "128k", "-ac", "2",
               "-movflags", "+faststart", out]
        subprocess.run(cmd, check=True, timeout=900)
    return out


def run_job(job, ffmpeg):
    tmp = tempfile.mkdtemp(prefix="mbz_tclip_")
    try:
        files = {}
        for name in ("photo", "audio", "sponsor_logo", "sponsor_audio"):
            if name.startswith("sponsor") and not job.get(f"has_{name}"):
                continue
            r = call("GET", f"/render-jobs/talent-clips/{job['id']}/file/{name}")
            if r.status_code == 404 and name == "photo":
                continue          # pas de photo : le logo la remplace
            r.raise_for_status()
            files[name] = os.path.join(tmp, name)
            with open(files[name], "wb") as f:
                f.write(r.content)
        photo = open(files["photo"], "rb").read() if "photo" in files else None
        logo = open(files["sponsor_logo"], "rb").read() if "sponsor_logo" in files else None
        out = os.path.join(tmp, "clip.mp4")
        start, auto = float(job.get("start") or 0), None
        if not job.get("start_manual"):     # pas de point de départ choisi dans l'admin : passage le plus animé
            auto = best_start(ffmpeg, files["audio"], 24.0)
            if auto is not None:
                start = max(0.0, auto - 1.0)
        render(job["spec"], photo, files["audio"], start, out, ffmpeg, logo, files.get("sponsor_audio"))
        with open(out, "rb") as v:
            r = call("POST", f"/render-jobs/talent-clips/{job['id']}/result", files={"video": ("clip.mp4", v, "video/mp4")},
                     data={"auto_start": "" if auto is None else f"{auto:.2f}"}, timeout=600)
        r.raise_for_status()
        print(f"✓ clip talent {job['spec'].get('number')} ({os.path.getsize(out) // 1024} Ko)")
    except Exception as e:
        print(f"✗ clip talent {job['id']}: {e}", file=sys.stderr)
        try:
            call("POST", f"/render-jobs/talent-clips/{job['id']}/result", data={"error": str(e)[:300]})
        except Exception:
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test(ffmpeg):
    tmp = tempfile.mkdtemp(prefix="mbz_tclip_test_")
    audio = os.path.join(tmp, "s.mp3")
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=330:d=90", audio], check=True)
    spec = {"artist": "Artiste test", "number": "047", "country": "Cameroun", "song": "Chanson test",
            "round_label": "Tour 1 · Qualifications", "season": "Saison 1", "short": "mboazick.com/talent/047",
            "sponsor": {"enabled": True, "name": "Go au Canada", "address": "app.goaucanada.com",
                        "text": "Cette édition est sponsorisée par Go au Canada."}}
    out = os.path.join(tmp, "clip.mp4")
    t = time.time()
    render(spec, None, audio, 10.0, out, ffmpeg)
    print(out, os.path.getsize(out), f"{time.time() - t:.0f} s")
    dest = os.environ.get("TEST_OUT")
    if dest:
        os.makedirs(dest, exist_ok=True)
        shutil.copy(out, dest)


def main():
    ffmpeg = ffmpeg_path()
    if len(sys.argv) > 1 and sys.argv[1] == "test":
        test(ffmpeg)
        return
    if not os.environ.get("MBOAZICK_RENDER_SECRET"):
        sys.exit("MBOAZICK_RENDER_SECRET manquant.")
    started = time.time()
    while (time.time() - started) / 60 < 40:
        r = call("POST", "/render-jobs/talent-clips/claim")
        r.raise_for_status()
        body = r.json()
        if not body.get("job"):
            if body.get("skipped"):
                continue
            break
        run_job(body["job"], ffmpeg)


if __name__ == "__main__":
    main()
