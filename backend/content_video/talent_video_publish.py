"""Branche `talent-videos` du dépôt de rendu : vidéos Talent des 7 derniers jours + index.json (pour la Vidéothèque).

    python talent_video_publish.py merge <dossier de la branche> <dossier des nouvelles vidéos>
    python talent_video_publish.py report <dossier des nouvelles vidéos> ok|<erreur>     (prévient le site)

Script autonome (bibliothèque standard + requests) : lancé par .github/workflows/talent-videos.yml.
"""
import json
import os
import shutil
import sys
from datetime import date, timedelta

KEEP_DAYS = 7


def merge(pub: str, new: str) -> int:
    os.makedirs(pub, exist_ok=True)
    added = 0
    for day in sorted(os.listdir(new)):
        src = os.path.join(new, day)
        if not os.path.isdir(src):
            continue
        dst = os.path.join(pub, day)
        os.makedirs(dst, exist_ok=True)
        for f in os.listdir(src):
            shutil.copy(os.path.join(src, f), os.path.join(dst, f))
            added += f.endswith(".mp4")
    limit = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
    for day in os.listdir(pub):
        p = os.path.join(pub, day)
        if os.path.isdir(p) and not day.startswith(".") and day < limit:
            shutil.rmtree(p)
    items = []
    for day in sorted((d for d in os.listdir(pub) if os.path.isdir(os.path.join(pub, d)) and not d.startswith(".")), reverse=True):
        for f in sorted(os.listdir(os.path.join(pub, day))):
            if not f.endswith(".json"):
                continue
            try:
                with open(os.path.join(pub, day, f), encoding="utf-8") as fh:
                    meta = json.load(fh)
            except Exception:  # noqa: BLE001
                continue
            mp4 = f[:-5] + ".mp4"
            if not os.path.exists(os.path.join(pub, day, mp4)):
                continue
            items.append({"id": meta.get("id"), "date": day, "type": meta.get("type"), "title": meta.get("title"),
                          "file": f"{day}/{mp4}", "json": f"{day}/{f}"})
    with open(os.path.join(pub, "index.json"), "w", encoding="utf-8") as fh:
        json.dump({"updated": date.today().isoformat(), "keep_days": KEEP_DAYS, "videos": items}, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(pub, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("# Vidéos MBOAZICK Talent\n\nVidéos automatiques des 7 derniers jours (classement du jour, candidats par pays), "
                 "avec leurs légendes. Liste : `index.json`. Branche réécrite à chaque dépôt.\n")
    return added


def report(new: str, status: str) -> None:
    import requests
    ids_file = os.path.join(new, "_ids.txt")
    ids = [x.strip() for x in open(ids_file).read().splitlines() if x.strip()] if os.path.exists(ids_file) else []
    if not ids:
        return
    api = os.environ.get("MBOAZICK_API", "https://mboazick.com/api")
    requests.post(f"{api}/render-jobs/talent-videos/published", timeout=30,
                  headers={"X-Render-Secret": os.environ.get("MBOAZICK_RENDER_SECRET", "")},
                  json={"ids": ids, "ok": status == "ok", "error": "" if status == "ok" else status[:300]})


if __name__ == "__main__":
    if sys.argv[1] == "merge":
        print(f"{merge(sys.argv[2], sys.argv[3])} vidéo(s) ajoutée(s)")
    elif sys.argv[1] == "report":
        report(sys.argv[2], sys.argv[3])
