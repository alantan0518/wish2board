"""筛选不报 ATTRMATCHCODE 的 2P 接口料（连接器/排针/端子）。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wish2board.config import Config          # noqa: E402
from wish2board.tools import ComponentLibrary, EDAClient  # noqa: E402
from wish2board.tools.session import BoardSession          # noqa: E402

STAMP = time.strftime("%H%M%S")
OUT = Path(f"C:/w2b-run/conn-probe-{STAMP}")
cfg = Config.load()
eda = EDAClient(cfg)
lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist)
s = BoardSession(eda, OUT)
info = s.ensure_project(f"W2B-ConnProbe-{STAMP}")
lib.session_id = s.session_id
w = s.ensure_session()

KEYWORDS = ["HDR-M-2.54_1x2", "1x2P 2.54 排针", "2.54mm 2P 排针",
            "KF301-2P", "接线端子 2P 5.08", "PH2.0 2P 连接器",
            "1x2 排母 2.54", "2P 接线端子"]
seen: dict[str, dict] = {}
for kw in KEYWORDS:
    try:
        for c in (lib.search(kw, limit=6).get("candidates") or []):
            lid = str(c.get("lcsc_id") or "")
            if lid and not lid.startswith("C99") and lid not in seen:
                seen[lid] = c
    except Exception as exc:  # noqa: BLE001
        print(f"[SEARCH FAIL] {kw}: {exc}", flush=True)

cands = list(seen.values())[:10]
print(f"候选 {len(cands)} 颗：", flush=True)
placed: list[dict] = []
for i, c in enumerate(cands):
    row, col = divmod(i, 5)
    x, y = 200 + col * 180, 150 + row * 160
    try:
        comp = lib.guard(c["lcsc_id"])
        r = w.place_component(s.project_uuid, s.schematic_name, s.page_name,
                              library_uuid=comp.library_uuid, name=comp.name,
                              x=x, y=y)
        placed.append({"id": r["primitiveId"], "lcsc": c["lcsc_id"],
                       "name": comp.name, "ref": r.get("designator")})
        print(f"    [OK] {c['lcsc_id']} {comp.name[:44]}", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"    [SKIP] {c['lcsc_id']}: {str(exc)[:140]}", flush=True)

time.sleep(2.0)
drc = s.sch_drc()
bad_ids: set[str] = set()
for e in (drc.get("errors") or []):
    if e.get("rule") == "ATTRMATCHCODE":
        for p in (e.get("primitives") or []):
            bad_ids.add(str(p.get("primitiveId")))
result = {
    "total": len(placed),
    "attr_match_code_count": len([e for e in (drc.get('errors') or [])
                                  if e.get('rule') == 'ATTRMATCHCODE']),
    "drc_summary": {"passed": drc.get("passed"), "total": drc.get("total"),
                    "counts": drc.get("counts")},
    "clean": [p for p in placed if p["id"] not in bad_ids],
    "bad": [p for p in placed if p["id"] in bad_ids],
    "other_rules": sorted({str(e.get("rule")) for e in (drc.get("errors") or [])
                           if e.get("rule") != "ATTRMATCHCODE"}),
}
print("\n==== 筛选结果 ====", flush=True)
print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
(ROOT / "docs" / "evidence" / f"conn-probe-{STAMP}.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
