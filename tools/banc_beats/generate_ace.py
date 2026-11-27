"""Banc d'essai « Beat IA » : génère des instrumentaux afro avec ACE-Step 1.5 (licence MIT) sur CPU.

Utilisé par .github/workflows/banc-beats-ia.yml. Les MP3 et un rapport (temps, réglages) sont rangés dans out/.
"""
import json
import os
import sys
import time
import traceback
from pathlib import Path

ACE = Path(os.environ.get("ACE_DIR", "ace")).resolve()
sys.path.insert(0, str(ACE))
os.environ.setdefault("ACESTEP_CHECKPOINTS_DIR", str(ACE / "checkpoints"))

import torch  # noqa: E402
from acestep.handler import AceStepHandler  # noqa: E402
from acestep.llm_inference import LLMHandler  # noqa: E402
from acestep.inference import GenerationParams, GenerationConfig, generate_music  # noqa: E402
from acestep.model_downloader import ensure_main_model, ensure_lm_model  # noqa: E402

OUT = Path("out"); OUT.mkdir(exist_ok=True)
HERE = Path(__file__).parent
prompts = json.loads((HERE / os.environ.get("PROMPTS", "prompts.json")).read_text())
only = [x for x in os.environ.get("ONLY", "").split(",") if x]
if only:
    prompts = [p for p in prompts if p["id"] in only]
DURATION = int(os.environ.get("DURATION", "60"))
USE_LM = os.environ.get("USE_LM", "1") == "1"
STEPS = int(os.environ.get("STEPS", "8"))
MODEL = os.environ.get("MODEL", "acestep-v15-turbo")
LM_MODEL = os.environ.get("LM_MODEL", "acestep-5Hz-lm-0.6B")
torch.set_num_threads(os.cpu_count() or 4)
ckpt = Path(os.environ["ACESTEP_CHECKPOINTS_DIR"])

report = {"model": f"ACE-Step 1.5 {MODEL.replace('acestep-v15-', '')}", "device": "cpu", "duration_s": DURATION, "steps": STEPS, "lm": False, "tracks": []}
t = time.time()
ok, msg = ensure_main_model(ckpt, prefer_source="huggingface"); print("main model:", ok, msg, flush=True)
if MODEL != "acestep-v15-turbo":
    from acestep.model_downloader import ensure_dit_model
    print("DiT model:", ensure_dit_model(MODEL, ckpt, prefer_source="huggingface"), flush=True)
dit = AceStepHandler()
status, ok = dit.initialize_service(project_root=str(ACE), config_path=MODEL, device="cpu", offload_to_cpu=False)
print("DiT:", ok, status, f"{time.time() - t:.0f}s", flush=True)
if not ok:
    sys.exit(1)
llm = LLMHandler()
if USE_LM:
    try:
        ensure_lm_model(LM_MODEL, ckpt, prefer_source="huggingface")
        status, lm_ok = llm.initialize(checkpoint_dir=str(ckpt), lm_model_path=LM_MODEL, backend="pt", device="cpu")
        print("LM:", lm_ok, status, flush=True)
        report["lm"] = LM_MODEL.replace("acestep-5Hz-lm-", "LM ") if lm_ok else False
    except Exception:  # noqa: BLE001
        traceback.print_exc()
report["load_s"] = round(time.time() - t)

for p in prompts:
    t0 = time.time()
    entry = {**p, "ok": False}
    try:
        params = GenerationParams(task_type="text2music", thinking=report["lm"], caption=p["caption"], lyrics=p.get("lyrics") or "[Instrumental]",
                                  keyscale=p.get("keyscale", ""),
                                  instrumental=True, bpm=p.get("bpm"), duration=DURATION, inference_steps=STEPS,
                                  guidance_scale=1.0, seed=int(os.environ.get("SEED", "42")))
        cfg = GenerationConfig(batch_size=1, audio_format="mp3", mp3_bitrate="192k", mp3_sample_rate=44100)
        res = generate_music(dit, llm if report["lm"] else None, params=params, config=cfg, save_dir=str(OUT / "tmp"))
        if res.success and res.audios:
            src = Path(res.audios[0]["path"])
            dst = OUT / f"ace-{os.environ.get('TAG', '')}{p['id']}.mp3"
            src.replace(dst)
            entry.update(ok=True, file=dst.name, key=res.audios[0].get("key"))
        else:
            entry["error"] = getattr(res, "error", None) or getattr(res, "status_message", "")
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        entry["error"] = str(e)[:300]
    entry["gen_s"] = round(time.time() - t0)
    print(p["id"], entry.get("ok"), entry["gen_s"], "s", entry.get("error", ""), flush=True)
    report["tracks"].append(entry)
    (OUT / "rapport-ace.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
