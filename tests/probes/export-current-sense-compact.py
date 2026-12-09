"""导出【紧凑布局版】电流采样原理图图片。

相对 W2B-CurrentSense-1209-112438 的改进（只改布局与连线顺序，不改电路/网表）：
  1) 器件坐标全部收进 A4 图框上半区（避开标题栏），图面不再大片空白
  2) 同名网络内按引脚空间距离「最近邻」排序连线，减少长距离折线与交叉
  3) 全程在【同一个会话】内完成建工程→连线→DRC→导出，规避跨会话导线丢失

产出：docs/evidence/current-sense-compact-<stamp>/ 下的 PNG + SVG + result.json
"""
from __future__ import annotations

import base64
import json
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from wish2board.config import Config                       # noqa: E402
from wish2board.tools import ComponentLibrary, EDAClient   # noqa: E402
from wish2board.tools.session import BoardSession          # noqa: E402

STAMP = time.strftime("%H%M%S")
PROJ = f"W2B-CurrentSense-Compact-{STAMP}"
OUT = Path(f"C:/w2b-run/current-sense-compact-{STAMP}")
EVID = ROOT / "docs" / "evidence" / f"current-sense-compact-{STAMP}"
OUT.mkdir(parents=True, exist_ok=True)
EVID.mkdir(parents=True, exist_ok=True)

# 紧凑布局：图框 x∈[0,1180]，显示 y = 835 - EDA_y；标题栏在显示 y>=630（EDA_y<=205）
BOM = [
    ("J1", ["3.81_2P接线端子", "接线端子 2P 5.08"], "C2895155", "电源输入 3V3/GND", 140, 600),
    ("R4", "10k 0603 1%", "C5123581", "分压上臂", 300, 700),
    ("R5", "10k 0603 1%", "C5123581", "分压下臂", 300, 500),
    ("U3", "LMV321", "C2904381", "1.65V 参考跟随器", 460, 600),
    ("C7", "100nF 0603", "C56174830", "U3 去耦", 460, 760),
    ("C8", "100nF 0603", "C56174830", "U4 去耦", 740, 760),
    ("U4", "INA199A2DCKR", "C131913", "电流检测放大器", 740, 600),
    ("R6", ["10mΩ 2512", "LRBM25GGER010", "2512 10mR 采样电阻"],
     "C7436384", "10mR 采样电阻", 960, 600),
    ("J2", ["3.81_2P接线端子", "接线端子 2P 5.08"], "C2895155",
     "采样输入 IN+/IN-", 960, 760),
    ("J3", ["3.81_2P接线端子", "接线端子 2P 5.08"], "C2895155",
     "ADC 输出 ADC_CURRENT/GND", 960, 420),
]
NETS: dict[str, list[tuple[str, str]]] = {
    "3V3":         [("J1", "1"), ("R4", "1"), ("U3", "V+"), ("C7", "1"),
                    ("U4", "V+"), ("C8", "1")],
    "GND":         [("J1", "2"), ("R5", "2"), ("C7", "2"), ("U3", "V-"),
                    ("C8", "2"), ("U4", "GND"), ("U4", "REF"), ("J3", "2")],
    "VREF_1V65":   [("R4", "2"), ("R5", "1"), ("U3", "+IN")],
    "VREF_BUF":    [("U3", "OUT"), ("U3", "-IN")],
    "IN_PLUS":     [("J2", "1"), ("U4", "IN+"), ("R6", "1")],
    "IN_MINUS":    [("J2", "2"), ("U4", "IN-"), ("R6", "2")],
    "ADC_CURRENT": [("U4", "OUT"), ("J3", "1")],
}
PIN_ALIAS = {
    "V+":  (["V+", "VCC", "VDD", "VPLUS", "VCC+"], "5"),
    "V-":  (["V-", "VSS", "VEE", "GND"], "2"),
    "+IN": (["+IN", "IN+", "INP", "NONINV"], "1"),
    "-IN": (["-IN", "IN-", "INN", "INV"], "3"),
    "OUT": (["OUT", "VO"], "4"),
    "REF": (["REF"], "1"),
    "GND": (["GND"], "2"),
    "IN+": (["IN+", "INP"], "4"),
    "IN-": (["IN-", "INN"], "5"),
    "1":   (["1"], "1"),
    "2":   (["2"], "2"),
}

cfg = Config.load()
eda = EDAClient(cfg)
lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist)
s = BoardSession(eda, OUT)
log: dict = {"project": PROJ, "started_at": datetime.now().isoformat(timespec="seconds"),
             "layout": "A4 上半区紧凑布局 + 网络内最近邻连线", "steps": {}}

try:
    print(f"== 紧凑版：{PROJ} ==", flush=True)
    info = s.ensure_project(PROJ)
    lib.session_id = s.session_id
    assert info.get("created") is True, f"不是新建工程：{info}"
    w = s.ensure_session()

    placed = {}
    for ref, kw, lcsc, role, x, y in BOM:
        kws = kw if isinstance(kw, list) else [kw]
        cands: list[dict] = []
        for k in kws:
            cands.extend(lib.search(k, limit=8).get("candidates") or [])
        cand = next((c for c in cands if c.get("lcsc_id") == lcsc), None)
        if cand is None:
            cand = next((c for c in cands
                         if c.get("lcsc_id") and not str(c["lcsc_id"]).startswith("C99")), None)
            if cand:
                print(f"    [换料] {ref} -> {cand['lcsc_id']}", flush=True)
                lcsc = cand["lcsc_id"]
        assert cand, f"{ref} 未找到候选：{kws}"
        comp = lib.guard(lcsc)
        res = w.place_component(s.project_uuid, s.schematic_name, s.page_name,
                                library_uuid=comp.library_uuid, name=comp.name,
                                x=x, y=y, designator=ref)
        entry = {"primitiveId": res.get("primitiveId"), "designator": ref,
                 "lcsc_id": lcsc, "name": comp.name, "x": x, "y": y, "role": role}
        s.placed.append(entry)
        placed[ref] = entry
        print(f"    [OK] {ref} @({x},{y})", flush=True)

    fix = eda.run_js(s.session_id, HERE / "fix-sch-attrs.js",
                     {"projectUuid": s.project_uuid,
                      "ids": [e["primitiveId"] for e in s.placed]}, 90000)
    fv = fix.get("value") or fix
    print(f"    [OK] 属性规范化：修正 {len(fv.get('fixed', []))} 颗", flush=True)

    tables = {ref: s.pin_table(ref)["pins"] for ref in placed}

    def resolve(ref: str, logical: str) -> str:
        names, fallback = PIN_ALIAS.get(logical, ([logical], logical))
        for nm in names:
            for p in tables[ref]:
                if str(p.get("pinName", "")).upper() == nm.upper():
                    return str(p["pinNumber"])
        for p in tables[ref]:
            if str(p.get("pinNumber")) == fallback:
                return fallback
        raise RuntimeError(f"{ref}.{logical} 解析失败：{tables[ref]}")

    def point(ref: str, logical: str) -> tuple[float, float]:
        pin = resolve(ref, logical)
        for p in tables[ref]:
            if str(p.get("pinNumber")) == pin:
                return float(p["x"]), float(p["y"])
        raise RuntimeError(f"无坐标 {ref}.{pin}")

    def nearest_order(members: list[tuple[str, str]]) -> list[tuple[str, str]]:
        pts = [point(r, l) for r, l in members]
        rest = list(range(len(members)))
        order = [rest.pop(0)]
        while rest:
            last = order[-1]
            nxt = min(rest, key=lambda i: (pts[last][0] - pts[i][0]) ** 2
                      + (pts[last][1] - pts[i][1]) ** 2)
            order.append(nxt)
            rest.remove(nxt)
        return [members[i] for i in order]

    wires = []
    for net, members in NETS.items():
        seq = nearest_order(members)
        for i in range(len(seq) - 1):
            ra, la = seq[i]
            rb, lb = seq[i + 1]
            r = s.connect_pins(ra, resolve(ra, la), rb, resolve(rb, lb), net)
            wires.append({"net": net, "from": f"{ra}.{la}", "to": f"{rb}.{lb}"})
        print(f"    [OK] {net}: {len(seq)} 脚 / {len(seq)-1} 线 | 顺序 {seq}", flush=True)

    w.save_schematic()
    x_marks = s.mark_unused_pins()
    w.save_schematic()
    verify = s.verify_schematic()
    drc = s.sch_drc()
    print(f"    [OK] Wire={verify.get('wireCount')} region={verify.get('region')} "
          f"X={x_marks.get('marked')} DRC={drc.get('passed')}/{drc.get('total')}", flush=True)
    assert (verify.get("region") or {}).get("wireCount") == 20, f"导线数异常：{verify}"
    assert drc.get("passed") is True and drc.get("total") == 0, f"DRC 未清零：{drc}"

    # 同会话导出图片（不跨会话、不重新 openProject）
    args = {"fileName": PROJ, "fileTypes": ["PNG", "SVG"],
            "object": "Current Schematic Page", "outDir": "C:/w2b-out",
            "theme": "Black on White", "maxBytes": 900000}
    res = eda.run_js(s.session_id, HERE / "export-sch-image.js", args, 180000)
    v = res.get("value") if isinstance(res, dict) else res
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except Exception:
            pass
    assert isinstance(v, dict), f"导出返回异常：{str(res)[:500]}"

    made = []
    for ft in ("PNG", "SVG"):
        meta = v.get(ft) or {}
        if meta.get("error") or not meta.get("b64"):
            print(f"[WARN] {ft}: {meta.get('error') or '无 b64'}", flush=True)
            continue
        ext = ".png" if ft == "PNG" else ".svg"
        name = meta.get("name") or f"{PROJ}{ext}"
        if not name.lower().endswith(ext):
            name = Path(name).stem + ext
        dest = EVID / name
        dest.write_bytes(base64.b64decode(meta["b64"]))
        print(f"[OK] {ft} -> {dest} ({dest.stat().st_size} bytes)", flush=True)
        made.append(str(dest))
    assert made, "未导出任何图片"

    log["verdict"] = {
        "project": PROJ, "projectUuid": s.project_uuid, "session": s.session_id,
        "components": len(placed), "wires": len(wires), "x_marks": x_marks.get("marked"),
        "region": verify.get("region"), "sch_drc": drc, "files": made,
        "wires_detail": wires,
    }
    (EVID / "result.json").write_text(
        json.dumps(log, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (EVID / "session-state.json").write_text(
        json.dumps(s.snapshot(), ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n==== 紧凑版导出完成 ====", flush=True)
    print(json.dumps(log["verdict"], ensure_ascii=False, indent=2), flush=True)
except Exception as exc:  # noqa: BLE001
    log["error"] = f"{type(exc).__name__}: {exc}"
    log["traceback"] = traceback.format_exc()[-2500:]
    print(f"\n[FAIL] {log['error']}", flush=True)
finally:
    (EVID / "result.json").write_text(
        json.dumps(log, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("证据:", EVID, flush=True)

raise SystemExit(0 if "error" not in log else 1)
