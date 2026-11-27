"""Machine GitHub : montage des « Clips TikTok » (animation fal.ai + extrait du morceau + logo + appel à écouter).

Lancé par .github/workflows/lyric-videos.yml (après les vidéos lyrics) :
    cd backend && python -m content_video.clip_worker          # file d'attente du site
    cd backend && python -m content_video.clip_worker test     # essai sans le site
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageDraw

from content_video.lyrics_render import _centered, _fit_rows, _logo_rgba
from content_video.lyrics_worker import call
from content_video.remote_worker import ffmpeg_path
from content_video.render import FONT_B, FONT_M, GREEN, _clean, _font

W, H, FPS, END = 1080, 1920, 25, 3.0


def overlays(title, artist, tmp):
    """Calque permanent (logo, titre) et carte de fin (appel à écouter)."""
    top = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    logo = _logo_rgba(300)
    top.alpha_composite(logo, ((W - logo.width) // 2, 70))
    d = ImageDraw.Draw(top)
    f, rows = _fit_rows(d, f"{_clean(artist)} — {_clean(title)}", FONT_M, W * 0.86, 40, 28, 2)
    _centered(d, rows, f, W / 2, 70 + logo.height + 24, (255, 255, 255, 235), 3)
    pill = _font(FONT_B, 38)
    txt = "Écoute sur mboazick.com"
    tw = d.textlength(txt, font=pill)
    x, y = (W - tw) / 2 - 30, H - 210
    d.rounded_rectangle((x, y, x + tw + 60, y + 70), 35, fill=(0, 0, 0, 150))
    d.text((x + 30, y + 10), txt, font=pill, fill=(255, 255, 255, 255))
    end = Image.new("RGBA", (W, H), (0, 0, 0, 170))
    end.alpha_composite(logo, ((W - logo.width) // 2, int(H * 0.28)))
    d2 = ImageDraw.Draw(end)
    f2, rows2 = _fit_rows(d2, f"« {_clean(title)} »", FONT_B, W * 0.86, 84, 48, 2)
    y2 = _centered(d2, rows2, f2, W / 2, int(H * 0.46), (255, 255, 255, 255), 3)
    _centered(d2, [_clean(artist)], _font(FONT_M, 52), W / 2, y2 + 10, (255, 255, 255, 230), 2)
    _centered(d2, ["Écoute sur", "mboazick.com"], _font(FONT_B, 76), W / 2, int(H * 0.66), GREEN + (255,), 3)
    a, b = os.path.join(tmp, "top.png"), os.path.join(tmp, "end.png")
    top.save(a)
    end.save(b)
    return a, b


def render_clip(anim, audio, start, length, title, artist, out, ffmpeg):
    with tempfile.TemporaryDirectory() as tmp:
        top, end = overlays(title, artist, tmp)
        total = length + END
        flt = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1,"
               f"trim=duration={length:.2f},tpad=stop_mode=clone:stop_duration={END}[v0];"
               f"[v0][1:v]overlay=0:0:enable='lt(t,{length:.2f})'[v1];"
               f"[v1][2:v]overlay=0:0:enable='gte(t,{length:.2f})',fade=t=in:st=0:d=0.4,format=yuv420p[v];"
               f"[3:a]afade=t=in:st=0:d=0.3,afade=t=out:st={total - 1.5:.2f}:d=1.5[a]")
        cmd = [ffmpeg, "-y", "-v", "error", "-i", anim, "-loop", "1", "-i", top, "-loop", "1", "-i", end,
               "-ss", f"{start:.2f}", "-t", f"{total:.2f}", "-i", audio,
               "-filter_complex", flt, "-map", "[v]", "-map", "[a]", "-t", f"{total:.2f}",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k",
               "-movflags", "+faststart", out]
        subprocess.run(cmd, check=True, timeout=900)
    return out


def run_job(job, ffmpeg):
    tmp = tempfile.mkdtemp(prefix="mbz_clip_")
    try:
        files = {}
        for name in ("anim", "audio"):
            r = call("GET", f"/render-jobs/clips/{job['id']}/file/{name}")
            r.raise_for_status()
            files[name] = os.path.join(tmp, name)
            with open(files[name], "wb") as f:
                f.write(r.content)
        out = os.path.join(tmp, "clip.mp4")
        render_clip(files["anim"], files["audio"], float(job["start"]), float(job["length"]), job["title"], job["artist"], out, ffmpeg)
        with open(out, "rb") as v:
            r = call("POST", f"/render-jobs/clips/{job['id']}/result", files={"video": ("clip.mp4", v, "video/mp4")}, timeout=600)
        r.raise_for_status()
        print(f"✓ clip {job['title']}")
    except Exception as e:
        print(f"✗ clip {job['id']}: {e}", file=sys.stderr)
        try:
            call("POST", f"/render-jobs/clips/{job['id']}/result", data={"error": str(e)[:300]})
        except Exception:
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test(ffmpeg):
    tmp = tempfile.mkdtemp(prefix="mbz_clip_test_")
    anim, audio = os.path.join(tmp, "a.mp4"), os.path.join(tmp, "s.mp3")
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=24:duration=10", anim], check=True)
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=330:d=60", audio], check=True)
    out = os.path.join(tmp, "clip.mp4")
    render_clip(anim, audio, 12.0, 10.0, "Mama (test)", "Artiste test", out, ffmpeg)
    print(out, os.path.getsize(out))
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
    while (time.time() - started) / 60 < 30:
        r = call("POST", "/render-jobs/clips/claim")
        r.raise_for_status()
        body = r.json()
        if not body.get("job"):
            if body.get("skipped"):
                continue
            break
        run_job(body["job"], ffmpeg)


if __name__ == "__main__":
    main()
