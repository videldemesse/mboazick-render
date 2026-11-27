"""Render one promo video in its own process (low CPU priority).

    python -m content_video.cli job.json out.mp4

job.json: the renderer spec (cover, audio, optional voice: local paths) plus
"duration" and "ffmpeg". Runs apart from the web server so a render never
slows the site down or blocks its requests.
"""
import json
import os
import sys

from content_video.render import audio_length, plan_audio, render_video


def main():
    spec_path, out_path = sys.argv[1], sys.argv[2]
    try:
        os.nice(19)  # the website always comes first
    except (AttributeError, OSError):
        pass
    with open(spec_path) as f:
        spec = json.load(f)
    ffmpeg = spec.pop("ffmpeg", "ffmpeg")
    voice = spec.get("voice")
    voice_len = audio_length(ffmpeg, voice) if voice else 0.0
    start, dur = plan_audio(ffmpeg, spec["audio"], float(spec.get("duration") or 30), voice_len)
    render_video({**spec, "audio_start": start, "duration": dur}, out_path, ffmpeg)


if __name__ == "__main__":
    main()
