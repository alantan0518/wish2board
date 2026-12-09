"""探查：电流采样模块所需器件能否实查+放置，以及网络端口/网络符号 API。

用户 2026-12-09 指出上一轮是「摆件式」原理图，要求真实电路：
外围阻容 + 每个点位有命名网络（输入/输出）+ 模块间可对接。
本脚本只做能力探查，不改产品代码。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from wish2board.config import Config          # noqa: E402
from wish2board.tools import ComponentLibrary, EDAClient  # noqa: E402
from wish2board.tools.session import BoardSession          # noqa: E402

STAMP = time.strftime("%H%M%S")
PROJ = f"W2B-CS-Probe-{STAMP}"
OUT = Path(f"C:/w2b-run/cs-probe-{STAMP}")
OUT.mkdir(parents=True, exist_ok=True)

cfg = Config.load()
eda = EDAClient(cfg)
lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist)
s = BoardSession(eda, OUT)
info = s.ensure_project(PROJ)
lib.session_id = s.session_id
print("工程:", PROJ, info["projectUuid"], flush=True)

KEYWORDS = [
    "LMV321", "INA199", "LMV321IDBVR", "INA199A2DCKR",
    "10k 0603 1%", "100nF 0603", "10mR 采样电阻", "10mΩ 2512",
    "2.54mm 2P 排针", "HDR-M-2.54_1x2", "10k 电阻", "0.1uF 0603",
]
report: dict = {"project": PROJ, "search": {}, "place": [], "api": {}}

for kw in KEYWORDS:
    try:
        r = lib.search(kw, limit=8)
        cands = r.get("candidates") or []
        report["search"][kw] = [
            {"lcsc": c.get("lcsc_id"), "name": c.get("name"),
             "package": c.get("package"), "lib": str(c.get("library_uuid"))[:12]}
            for c in cands
        ]
        print(f"\n[SEARCH] {kw}: {len(cands)} 候选", flush=True)
        for c in cands[:5]:
            print(f"    {c.get('lcsc_id')} | {str(c.get('name'))[:52]} | {c.get('package')}",
                  flush=True)
        # 试放第一个真编号（非 C99 伪编号）
        cand = next((c for c in cands
                     if c.get("lcsc_id") and not str(c["lcsc_id"]).startswith("C99")), None)
        if cand:
            try:
                p = s.place_component(lib, cand["lcsc_id"])
                report["place"].append({"kw": kw, "lcsc": cand["lcsc_id"],
                                        "ok": True, "ref": p.get("designator")})
                print(f"    [PLACE OK] {cand['lcsc_id']} -> {p.get('designator')}", flush=True)
            except Exception as exc:  # noqa: BLE001
                report["place"].append({"kw": kw, "lcsc": cand["lcsc_id"],
                                        "ok": False, "error": str(exc)[:260]})
                print(f"    [PLACE FAIL] {str(exc)[:220]}", flush=True)
    except Exception as exc:  # noqa: BLE001
        report["search"][kw] = {"error": str(exc)[:200]}
        print(f"[SEARCH FAIL] {kw}: {exc}", flush=True)

# ---- API 探查：网络端口 / 网络符号 / 网络标签 ----
JS = r"""
const out = { ns: {}, errors: [] };
for (const k of ['sch_PrimitiveComponent','sch_SourcePrimitiveComponent',
                 'sch_PrimitiveAttribute','sch_SourcePrimitiveAttribute',
                 'sch_Document','sch_SourcePrimitiveWire']) {
  const o = eda[k];
  if (!o) { out.ns[k] = null; continue; }
  let names = [], p = o;
  for (let i = 0; i < 3 && p; i++) {
    names = names.concat(Object.getOwnPropertyNames(p));
    p = Object.getPrototypeOf(p);
  }
  out.ns[k] = [...new Set(names)].filter(n => /net|port|flag|label|wire/i.test(n)).slice(0, 60);
}
return out;
"""
try:
    res = eda.run_js(s.session_id, HERE / "probe-netport-ns.js", {}, 60000)
    report["api"] = res.get("value") or res
except Exception as exc:  # noqa: BLE001
    report["api"] = {"error": str(exc)[:300]}

path = ROOT / "docs" / "evidence" / f"cs-probe-{STAMP}.json"
path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8")
print("\n==== 探查写入:", path, "====", flush=True)
print(json.dumps(report["api"], ensure_ascii=False, indent=2)[:2500], flush=True)
