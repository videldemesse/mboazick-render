"""Branche `talent-demos` du dépôt de rendu : toutes les vidéos playback de l'édition (aucune n'est retirée).

    python talent_demo_publish.py merge <dossier de la branche> <dossier des nouvelles vidéos>
    python talent_demo_publish.py report <dossier des nouvelles vidéos> ok|<erreur>     (prévient le site)
"""
import json
import os
import shutil
import sys
from datetime import date

BRANCH = "talent-demos"


def merge(pub: str, new: str) -> int:
    os.makedirs(pub, exist_ok=True)
    n = 0
    for root, _dirs, files in os.walk(new):
        for f in files:
            if f.startswith("_"):
                continue
            rel = os.path.relpath(os.path.join(root, f), new)
            dst = os.path.join(pub, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy(os.path.join(root, f), dst)
            n += f.endswith(".mp4")
    items = []
    for root, _dirs, files in os.walk(pub):
        for f in sorted(files):
            if f.endswith(".mp4"):
                rel = os.path.relpath(os.path.join(root, f), pub)
                items.append({"video": rel, "thumbnail": rel[:-4] + ".jpg"})
    with open(os.path.join(pub, "index.json"), "w", encoding="utf-8") as fh:
        json.dump({"updated": date.today().isoformat(), "videos": sorted(items, key=lambda x: x["video"])}, fh,
                  ensure_ascii=False, indent=2)
    with open(os.path.join(pub, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("# Vidéos playback MBOAZICK Talent\n\nVidéos envoyées par les qualifiés (allégées en 720p), rangées par tour.\n")
    return n


def report(new: str, status: str) -> None:
    import requests
    path = os.path.join(new, "_jobs.json")
    jobs = json.load(open(path)) if os.path.exists(path) else []
    api = os.environ.get("MBOAZICK_API", "https://mboazick.com/api")
    repo = os.environ.get("GITHUB_REPOSITORY", "videldemesse/mboazick-render")
    v = f"?v={os.environ.get('PUB_SHA', '')[:8]}" if os.environ.get("PUB_SHA") else ""
    for j in jobs:
        base = f"https://raw.githubusercontent.com/{repo}/{BRANCH}/{j['name']}"
        body = {"ok": True, "video_url": f"{base}.mp4{v}", "thumb_url": f"{base}.jpg{v}", "duration": j.get("duration"),
                "trimmed": j.get("trimmed")} if status == "ok" else {"ok": False, "error": status[:300]}
        try:
            requests.post(f"{api}/render-jobs/talent-demos/{j['id']}/result", json=body, timeout=30,
                          headers={"X-Render-Secret": os.environ.get("MBOAZICK_RENDER_SECRET", "")})
        except Exception as ex:  # noqa: BLE001
            print("compte rendu impossible :", ex)


if __name__ == "__main__":
    if sys.argv[1] == "merge":
        print(f"{merge(sys.argv[2], sys.argv[3])} vidéo(s) ajoutée(s)")
    elif sys.argv[1] == "report":
        report(sys.argv[2], sys.argv[3])
