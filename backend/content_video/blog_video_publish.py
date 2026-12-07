"""Branche `blog-videos` du dépôt de rendu : les 8 dernières vidéos du blog + index.json (pour la Vidéothèque).

    python blog_video_publish.py merge <dossier de la branche> <dossier des nouvelles vidéos>
    python blog_video_publish.py report <dossier des nouvelles vidéos> ok|<erreur>     (prévient le site)

Chaque vidéo : <AAAA-MM-JJ-slug>/video.mp4, miniature.jpg, info.json. Le site ne reçoit que l'adresse publique
(raw.githubusercontent.com), jamais le fichier. Script autonome (bibliothèque standard + requests).
"""
import json
import os
import shutil
import sys
from datetime import date

KEEP = 8
BRANCH = "blog-videos"


def merge(pub: str, new: str) -> int:
    os.makedirs(pub, exist_ok=True)
    added = 0
    for folder in sorted(os.listdir(new)):
        src = os.path.join(new, folder)
        if not os.path.isdir(src) or not os.path.exists(os.path.join(src, "video.mp4")):
            continue
        dst = os.path.join(pub, folder)
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
        added += 1
    folders = sorted((d for d in os.listdir(pub) if os.path.isdir(os.path.join(pub, d)) and not d.startswith(".")), reverse=True)
    for old in folders[KEEP:]:
        shutil.rmtree(os.path.join(pub, old))
    items = []
    for folder in folders[:KEEP]:
        try:
            with open(os.path.join(pub, folder, "info.json"), encoding="utf-8") as fh:
                info = json.load(fh)
        except Exception:  # noqa: BLE001
            continue
        items.append({**info, "folder": folder, "video": f"{folder}/video.mp4", "thumbnail": f"{folder}/miniature.jpg"})
    with open(os.path.join(pub, "index.json"), "w", encoding="utf-8") as fh:
        json.dump({"updated": date.today().isoformat(), "keep": KEEP, "videos": items}, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(pub, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("# Vidéos du blog MBOAZICK\n\nLes 8 dernières vidéos 16:9 tirées des articles du blog, avec miniature, "
                 "titre, description et mots-clés YouTube (`info.json`). Liste : `index.json`. Branche réécrite à chaque dépôt.\n")
    return added


def report(new: str, status: str) -> None:
    import requests
    path = os.path.join(new, "_jobs.json")
    jobs = json.load(open(path)) if os.path.exists(path) else []
    api = os.environ.get("MBOAZICK_API", "https://mboazick.com/api")
    repo = os.environ.get("GITHUB_REPOSITORY", "videldemesse/mboazick-render")
    sha = os.environ.get("PUB_SHA", "")
    v = f"?v={sha[:8]}" if sha else ""   # change à chaque dépôt : pas de cache d'une ancienne version après « Refaire »
    for j in jobs:
        base = f"https://raw.githubusercontent.com/{repo}/{BRANCH}/{j['folder']}"
        body = {"ok": True, "video_url": f"{base}/video.mp4{v}", "thumb_url": f"{base}/miniature.jpg{v}", "folder": j["folder"],
                "duration": j.get("duration"), "size": j.get("size")} if status == "ok" else {"ok": False, "error": status[:300]}
        try:
            requests.post(f"{api}/render-jobs/blog-videos/{j['id']}/result", json=body, timeout=30,
                          headers={"X-Render-Secret": os.environ.get("MBOAZICK_RENDER_SECRET", "")})
        except Exception as ex:  # noqa: BLE001
            print("compte rendu impossible :", ex)


if __name__ == "__main__":
    if sys.argv[1] == "merge":
        print(f"{merge(sys.argv[2], sys.argv[3])} vidéo(s) ajoutée(s)")
    elif sys.argv[1] == "report":
        report(sys.argv[2], sys.argv[3])
