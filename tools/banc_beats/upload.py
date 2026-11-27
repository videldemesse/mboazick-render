"""Dépose les beats générés sur le site (Admin → Studio → Banc d'essai Beat IA)."""
import json
import os
import sys
from pathlib import Path

import requests

api = os.environ["MBOAZICK_API"].rstrip("/")
secret = os.environ["MBOAZICK_RENDER_SECRET"]
rep = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else "out/rapport-ace.json").read_text())
model = f"{rep['model']}{' + ' + str(rep['lm']) if rep.get('lm') else ''} · {rep['steps']} étapes · CPU"
for t in rep["tracks"]:
    if not t.get("ok"):
        continue
    f = Path("out") / t["file"]
    meta = {"prompt_id": t["id"], "label": t.get("label"), "caption": t.get("caption"), "gen_s": t.get("gen_s"), "model": model}
    r = requests.post(f"{api}/render-jobs/beat-bench/upload", headers={"X-Render-Secret": secret},
                      files={"file": (f.name, f.read_bytes(), "audio/mpeg")}, data={"meta": json.dumps(meta)}, timeout=120)
    print(t["id"], r.status_code, r.text[:120])
