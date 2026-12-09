"""在 GUI 窗口会话里补齐导线并导出正确的原理图图片。

背景：上一版代跑在 headless CLI 会话里连线，GUI 窗口加载的工程只有 10 个器件、
0 根导线（跨会话/文档实例不同步），所以直接导出的图是「摆件图」。
本脚本把网表连线重放到用户当前打开的窗口会话，验证后【同会话】导出 PNG/SVG。
"""
from __future__ import annotations

import base64
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from wish2board.config import Config                     # noqa: E402
from wish2board.tools import EDAClient                   # noqa: E402
from wish2board.tools.session import BoardSession        # noqa: E402
from wish2board.tools.write import EdaWriter             # noqa: E402

PROJ = "W2B-CurrentSense-1209-112438"
EVID = ROOT / "docs" / "evidence" / "current-sense-112438"
OUT = Path("C:/w2b-run/current-sense-imagefix")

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
    "V+":  (["V+", "VCC", "VDD", "VPLUS"], "5"),
    "V-":  (["V-", "VSS", "VEE"], "2"),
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


def main() -> None:
    cfg = Config.load()
    eda = EDAClient(cfg)
    sessions = eda.session_list().get("value") or []
    hit = next((s for s in sessions
                if PROJ in str(s.get("title")) and s.get("status") == "alive"), None)
    if not hit:
        raise SystemExit(f"未找到打开中的窗口：{PROJ}")
    sid = hit["sessionId"]
    print(f"目标窗口会话: {sid} | {hit.get('title')}", flush=True)

    st = json.loads((EVID / "session-state.json").read_text(encoding="utf-8"))
    puuid = st["project"]["uuid"]
    sch_name, page_name = st["schematic"]["name"], st["schematic"]["page"]

    OUT.mkdir(parents=True, exist_ok=True)
    s = BoardSession(eda, OUT)
    # 关键：绑定到用户当前 GUI 窗口会话，而不是新建 headless 会话
    s.session_id = sid
    s.writer = EdaWriter(eda, sid)
    s.project_uuid = puuid
    s.project_name = PROJ
    s.schematic_name = sch_name
    s.page_name = page_name
    s.placed = [dict(e) for e in st["placed_components"]]
    w = s.writer
    lib_ids = {e["designator"]: e["primitiveId"] for e in s.placed}
    print(f"复用已放置器件 {len(lib_ids)} 颗；工程 {puuid}", flush=True)

    # 0. 确认起点：导线应为 0（诊断结论）
    pre = s.verify_schematic()
    print(f"补线前导线回读: wireCount={pre.get('wireCount')} region={pre.get('region')}", flush=True)

    # 1. 实读引脚表
    tables = {ref: s.pin_table(ref)["pins"] for ref in lib_ids}
    for ref, pins in tables.items():
        print(f"  {ref}: {[(p.get('pinNumber'), p.get('pinName')) for p in pins]}", flush=True)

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

    # 2. 重放 20 根真实导线（同会话）
    wires = []
    for net, members in NETS.items():
        for i in range(len(members) - 1):
            ra, la = members[i]
            rb, lb = members[i + 1]
            r = s.connect_pins(ra, resolve(ra, la), rb, resolve(rb, lb), net)
            wires.append({"net": net, "from": f"{ra}.{la}", "to": f"{rb}.{lb}",
                          "line": r.get("line")})
        print(f"  [OK] {net}: {len(members)} 脚 / {len(members)-1} 根线", flush=True)

    # 3. 收尾 + 验证（都在同一会话）
    w.save_schematic()
    x_marks = s.mark_unused_pins()
    w.save_schematic()
    verify = s.verify_schematic()
    drc = s.sch_drc()
    print(f"补线后: wireCount={verify.get('wireCount')} region={verify.get('region')} "
          f"X={x_marks.get('marked')} DRC passed={drc.get('passed')} total={drc.get('total')}",
          flush=True)
    assert verify.get("wireCount") == 20 or (verify.get("region") or {}).get("wireCount") == 20, \
        f"导线未写入：{verify}"

    # 4. 同会话导出图片（在保存动作之前先把内存里的图导出，防止保存重载丢线）
    args = {
        "fileName": PROJ,
        "fileTypes": ["PNG", "SVG"],
        "object": "Current Schematic Page",
        "outDir": "C:/w2b-out",
        "theme": "Black on White",
        "maxBytes": 900000,
    }
    res = eda.run_js(sid, HERE / "export-sch-image.js", args, 180000)
    v = res.get("value") if isinstance(res, dict) else res
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except Exception:
            pass
    if not isinstance(v, dict):
        raise SystemExit(f"导出返回异常：{str(res)[:600]}")

    made = []
    for ft in ("PNG", "SVG"):
        meta = v.get(ft) or {}
        if meta.get("error"):
            print(f"[WARN] {ft}: {meta['error']}", flush=True)
            continue
        name = meta.get("name") or f"{PROJ}.{ft.lower()}"
        ext = ".png" if ft == "PNG" else ".svg"
        if not name.lower().endswith(ext):
            name = Path(name).stem + ext
        dest = EVID / name
        if meta.get("b64"):
            dest.write_bytes(base64.b64decode(meta["b64"]))
            print(f"[OK] {ft} -> {dest} ({dest.stat().st_size} bytes)", flush=True)
            made.append(str(dest))
        elif meta.get("saved") and Path(meta["uri"]).is_file():
            import shutil
            shutil.copy2(meta["uri"], dest)
            made.append(str(dest))
    assert made, "两种格式都未导出成功"

    report = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "project": PROJ, "session": sid, "title": hit.get("title"),
        "root_cause": "headless CLI 会话写入的导线未同步到 GUI 窗口文档实例（wireGetAll=0）",
        "fix": "在同一 GUI 会话内重放网表连线后立即导出",
        "pre_wires": pre.get("wireCount"),
        "post_wires": verify.get("wireCount"), "region": verify.get("region"),
        "x_marks": x_marks.get("marked"), "sch_drc": drc,
        "wires": wires, "files": made,
        "eda_export": {k: {kk: vv for kk, vv in (v.get(k) or {}).items() if kk != "b64"}
                       for k in ("PNG", "SVG")},
    }
    (EVID / "export-image-result.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("\n完成，产出：", made, flush=True)


if __name__ == "__main__":
    main()
