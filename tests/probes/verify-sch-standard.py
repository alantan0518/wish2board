"""实机端到端验证：按用户 2026-12-09 标准改造后的原理图链路。

新建干净工程 → 实查放 3 颗器件（A4 内换行）→ 真实导线（两端落在引脚端点）
→ 保存 → 未用引脚自动打 X → 保存 → 写后回读（导线数 + 原理图 DRC）。
明确：代码直调，非 LLM 自主跑，用于验证工具链本身。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wish2board.config import Config
from wish2board.tools.eda import EDAClient
from wish2board.tools.session import BoardSession
from wish2board.tools.lib import ComponentLibrary

OUT = Path(r"C:/w2b-run/sch-final2-1209")
OUT.mkdir(parents=True, exist_ok=True)
cfg = Config.load()
eda = EDAClient(cfg)
s = BoardSession(eda, OUT)
info = s.ensure_project("W2B-SchFinal2-1209")
lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist,
                       session_id=s.session_id)
log: dict = {"project": info, "placed": [], "steps": {}}


def step(name, fn):
    try:
        r = fn()
        log["steps"][name] = r
        print(f"[OK] {name}: {json.dumps(r, ensure_ascii=False)[:400]}", flush=True)
        return r
    except Exception as exc:  # noqa: BLE001
        log["steps"][name] = {"ok": False, "error": str(exc)[:600]}
        print(f"[FAIL] {name}: {str(exc)[:350]}", flush=True)
        return None


# 1. 实查 + 放置（每行 5 颗，A4 内）
for kw, ref in [("NE555 SOP-8", "U1"), ("1k 0603 1%", "R1"),
                ("0603 100nF 电容", "C1")]:
    r = lib.search(kw, limit=10)
    cand = next((c for c in r.get("candidates", [])
                 if c.get("lcsc_id") and not str(c["lcsc_id"]).startswith("C99")), None)
    if not cand:
        print(f"[SKIP] {kw}: 无真编号候选", flush=True)
        continue
    lid = cand["lcsc_id"]
    try:
        res = s.place_component(lib, lid, designator=ref)
        log["placed"].append({"ref": ref, "lcsc_id": lid, "x": res.get("x"), "y": res.get("y")})
        print(f"[OK] place {ref}={lid} @({res.get('x')},{res.get('y')})", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] place {ref}={lid}: {str(exc)[:250]}", flush=True)

# 2. 真实导线：两端都落在引脚端点（不留悬挂线头）
step("wire_vbus", lambda: s.connect_pins("U1", "VCC", "R1", "1", "VBUS_5V"))
step("wire_sig", lambda: s.connect_pins("R1", "2", "C1", "1", "SIG"))
step("wire_gnd", lambda: s.connect_pins("U1", "GND", "C1", "2", "GND"))

# 3. 原理图收尾（新代码路径）
w = s.ensure_session()
step("save_1", lambda: w.save_schematic())
step("mark_unused_pins", lambda: s.mark_unused_pins())
step("save_2", lambda: w.save_schematic())
step("verify_schematic", lambda: s.verify_schematic())
step("sch_drc", lambda: s.sch_drc())

(OUT / "result.json").write_text(json.dumps(log, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
s.dump_state()
print("\n==== 汇总 ====", flush=True)
v = log["steps"].get("verify_schematic") or {}
print("wireCount:", v.get("wireCount"), "| region:", v.get("region"))
print("sch_drc:", json.dumps((v.get("drc") or log["steps"].get("sch_drc") or {}),
                            ensure_ascii=False)[:600])
print("no_connect:", log["steps"].get("mark_unused_pins", {}).get("marked"))
