"""Ajout ou retrait d'un élément de la bibliothèque des vidéos du blog (lancé par library-add.yml).

Ajout : le site a déposé l'original dans `library/_incoming/<id>.<ext>`. Ici :
- décor : recadré en 1920 × 1080, JPEG ;
- personnage ou objet : PNG à fond transparent ; détourage rembg si l'image n'a pas de transparence ;
- `library.json` mis à jour, original retiré de `_incoming`.
Retrait : fichier et entrée supprimés.
Le workflow prévient ensuite le site par /render-jobs/library/result (secret de rendu).
"""
import json
import os
import sys
from datetime import date
from pathlib import Path

from PIL import Image

LIB = Path("library")
INDEX = LIB / "library.json"


def has_transparency(im: Image.Image) -> bool:
    if im.mode not in ("RGBA", "LA", "PA") and not (im.mode == "P" and "transparency" in im.info):
        return False
    a = im.convert("RGBA").getchannel("A")
    hist = a.histogram()
    clear = sum(hist[:16])
    return clear > 0.02 * im.width * im.height


def cutout(im: Image.Image) -> Image.Image:
    from rembg import new_session, remove
    out = remove(im.convert("RGB"), session=new_session("isnet-general-use"))
    bbox = out.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if bbox:   # marge de 2 % autour du sujet
        m = int(0.02 * max(out.size))
        bbox = (max(0, bbox[0] - m), max(0, bbox[1] - m), min(out.width, bbox[2] + m), min(out.height, bbox[3] + m))
        out = out.crop(bbox)
    return out


def cover_1080(im: Image.Image) -> Image.Image:
    im = im.convert("RGB")
    s = max(1920 / im.width, 1080 / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    x, y = (im.width - 1920) // 2, (im.height - 1080) // 2
    return im.crop((x, y, x + 1920, y + 1080))


def load_index() -> dict:
    d = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else {"version": 1, "items": []}
    d.setdefault("items", [])
    return d


def save_index(d: dict):
    d["updated"] = date.today().isoformat()
    d["items"].sort(key=lambda i: ({"personnage": 0, "objet": 1, "decor": 2}.get(i.get("kind"), 3), i["id"]))
    INDEX.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def add(item_id: str, kind: str, tags: list, side: str) -> dict:
    src = next(iter(sorted((LIB / "_incoming").glob(f"{item_id}.*"))), None)
    if not src:
        raise RuntimeError("fichier déposé introuvable dans library/_incoming")
    im = Image.open(src)
    im.load()
    note = ""
    if kind == "decor":
        out, name = cover_1080(im), f"{item_id}.jpg"
        out.save(LIB / name, "JPEG", quality=88, optimize=True, progressive=True)
    else:
        if has_transparency(im):
            out = im.convert("RGBA")
        else:
            out, note = cutout(im), "détouré automatiquement"
        if out.height > 2048:
            out = out.resize((round(out.width * 2048 / out.height), 2048), Image.LANCZOS)
        name = f"{item_id}.png"
        out.save(LIB / name, "PNG", optimize=True)
        if out.height < 1500:
            note = (note + " · " if note else "") + f"{out.height} px de haut (1 500 conseillés)"
    for old in LIB.glob(f"{item_id}.*"):
        if old.name != name:
            old.unlink()
    src.unlink()
    d = load_index()
    d["items"] = [i for i in d["items"] if i.get("id") != item_id]
    entry = {"id": item_id, "file": name, "kind": kind, "tags": tags, "width": out.width, "height": out.height}
    if kind == "personnage":
        entry["side"] = side or "face"
    d["items"].append(entry)
    save_index(d)
    return {"id": item_id, "ok": True, "file": name, "width": out.width, "height": out.height, "note": note}


def remove_item(item_id: str) -> dict:
    d = load_index()
    for i in d["items"]:
        if i.get("id") == item_id:
            p = LIB / i["file"]
            if p.exists():
                p.unlink()
    d["items"] = [i for i in d["items"] if i.get("id") != item_id]
    save_index(d)
    return {"id": item_id, "ok": True, "removed": True}


if __name__ == "__main__":
    action, item_id = os.environ["ACTION"], os.environ["ITEM_ID"]
    try:
        if action == "remove":
            res = remove_item(item_id)
        else:
            tags = [t.strip() for t in os.environ.get("TAGS", "").split(",") if t.strip()]
            res = add(item_id, os.environ.get("KIND", "objet"), tags, os.environ.get("SIDE", ""))
    except Exception as ex:  # noqa: BLE001
        res = {"id": item_id, "ok": False, "error": str(ex)[:300]}
        for p in (LIB / "_incoming").glob(f"{item_id}.*"):
            p.unlink()
    print(json.dumps(res, ensure_ascii=False))
    Path(os.environ.get("RESULT_FILE", "result.json")).write_text(json.dumps(res, ensure_ascii=False))
    sys.exit(0)
