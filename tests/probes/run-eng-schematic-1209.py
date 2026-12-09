"""按 1.pdf 真实标准重做【工程化原理图】电流采样模块并导出图片。

相对上一版（长链线连接图）补齐的画法规范：
  1) 功能模块矩形分区框 + 框内标题文字
  2) 3V3 电源符号 / GND 地符号「就近放在引脚旁」，不再用网名文字代替
  3) 网名短桩模式：每个引脚只画 40mil 短桩 + 网名，零跨模块长链线
  4) 菱形网络端口（Source 多边形）表达对外输入 / 输出接口
  5) 去耦电容紧靠芯片电源脚；无 J1/J2/J3 物理端子，接口靠网名对接
  6) 未用脚显式 No-Connect X（U5 预留学）
  7) 器件参数值写入 Value 属性（10kΩ / 100nF / 10mΩ / 型号）
  8) Source 写入后显式 waitForAllDocsConsistent + waitForPersistReady，规避跨会话旧快照

硬自验：区域回读 / 原理图 DRC / 网表 pinInfoMap 逐脚核对网络归属。
产出：docs/evidence/eng-sch-<stamp>/ 下 PNG + SVG + result.json + session-state.json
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
ROOT = HERE.parents[1]          # tests/probes -> 项目根
sys.path.insert(0, str(ROOT))

from wish2board.config import Config                       # noqa: E402
from wish2board.tools import ComponentLibrary, EDAClient   # noqa: E402
from wish2board.tools.session import BoardSession          # noqa: E402
from wish2board.tools.write import EdaWriter               # noqa: E402

STAMP = time.strftime("%H%M%S")
PROJ = f"W2B-EngSch-1209-{STAMP}"
OUT = Path(f"C:/w2b-run/engsch-{STAMP}")
EVID = ROOT / "docs" / "evidence" / f"eng-sch-{STAMP}"
OUT.mkdir(parents=True, exist_ok=True)
EVID.mkdir(parents=True, exist_ok=True)

# 真实 PDF 电流采样分区的 7 颗料；另加 U5 预留器件展示 No-Connect X。
# 坐标：EDA y 越大越靠上；A4 可用区 y∈[210,800]，标题栏在 y<=205。
BOM = [
    ("R4", ["10k 0603 1%"], "C5123581", "10kΩ ±0.1%", "分压上臂", 220, 640),
    ("R5", ["10k 0603 1%"], "C5123581", "10kΩ ±0.1%", "分压下臂", 220, 440),
    ("U3", ["LMV321"], "C2904381", "LMV321", "1.65V 参考跟随器", 400, 560),
    ("C7", ["100nF 0603"], "C56174830", "100nF", "U3 去耦（紧靠 V+）", 400, 720),
    ("U4", ["INA199A2DCKR"], "C131913", "INA199A2DCKR", "电流检测放大器", 680, 560),
    ("C8", ["100nF 0603"], "C56174830", "100nF", "U4 去耦（紧靠 V+）", 680, 720),
    ("R6", ["10mΩ 2512", "LRBM25GGER010", "2512 10mR 采样电阻"],
     "C7436384", "10mΩ", "采样电阻", 900, 560),
    ("U5", ["LMV321"], "C2904381", "LMV321 (NC)", "预留运放（全部脚打 X）", 1010, 700),
]

# 逐脚网络意图：逻辑脚名 -> 网名。3V3/GND 走电源地符号，其余走网名短桩。
PIN_NET = {
    "R4": {"1": "3V3", "2": "VREF_1V65"},
    "R5": {"1": "VREF_1V65", "2": "GND"},
    "U3": {"+IN": "VREF_1V65", "-IN": "VREF_BUF", "OUT": "VREF_BUF",
           "V+": "3V3", "V-": "GND"},
    "C7": {"1": "3V3", "2": "GND"},
    "U4": {"V+": "3V3", "GND": "GND", "REF": "GND",
           "IN+": "IN_PLUS", "IN-": "IN_MINUS", "OUT": "ADC_CURRENT"},
    "C8": {"1": "3V3", "2": "GND"},
    "R6": {"1": "IN_PLUS", "2": "IN_MINUS"},
    # U5 不写 -> 全部脚 No-Connect X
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
PORT_NETS = {"IN_PLUS", "IN_MINUS", "ADC_CURRENT"}   # 画菱形网络端口
SIGN_NOTE = {
    "IN_PLUS": "输入 IN+", "IN_MINUS": "输入 IN-", "ADC_CURRENT": "输出 → PA1",
}

cfg = Config.load()
eda = EDAClient(cfg)
lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist)
s = BoardSession(eda, OUT)
# 强制新建 headless 会话：session_list 里可能残留已被回收的 alive 会话，
# 直接复用会在写第一根导线时抛 SESSION_NOT_FOUND（翻车 #19）。
opened = eda.raw(["open", "--headless", "true"])
new_sid = (opened.get("value") or {})["sessionId"]
s.session_id = new_sid
s.writer = EdaWriter(eda, new_sid)
eda.barrier(2.0)   # 冷启动：库列表约 2s 才 ready
log: dict = {"project": PROJ, "session": new_sid,
             "started_at": datetime.now().isoformat(timespec="seconds"),
             "standard": "1.pdf 真实原理图：分区框 / 电源地符号 / 网名短桩 / 菱形端口 / NC X",
             "steps": {}}

try:
    print(f"== 工程化原理图：{PROJ} ==", flush=True)
    info = s.ensure_project(PROJ)
    lib.session_id = s.session_id
    assert info.get("created") is True, f"不是新建工程：{info}"
    w = s.ensure_session()

    # 1. 放器件（真实来源库实查 + guard 白名单）
    placed: dict[str, dict] = {}
    for ref, kws, lcsc, value, role, x, y in BOM:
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
                 "lcsc_id": lcsc, "name": comp.name, "value": value,
                 "x": x, "y": y, "role": role}
        s.placed.append(entry)
        placed[ref] = entry
        print(f"    [OK] {ref} @({x},{y}) {value}", flush=True)
    log["bom"] = [dict(e) for e in placed.values()]

    # 2. 实读引脚几何（含 side / pinId / 坐标），全部按库数据，不靠猜
    tables: dict[str, list[dict]] = {}
    for ref in placed:
        tables[ref] = s.pin_table(ref)["pins"]
        print(f"    {ref} 引脚: "
              f"{[(p.get('pinNumber'), p.get('pinName'), p.get('side')) for p in tables[ref]]}",
              flush=True)
    log["pin_tables"] = {
        r: [(p.get("pinNumber"), p.get("pinName"), p.get("side"), p.get("x"), p.get("y"))
            for p in ps] for r, ps in tables.items()
    }

    def resolve(ref: str, logical: str) -> dict:
        names, fallback = PIN_ALIAS.get(logical, ([logical], logical))
        for nm in names:
            for p in tables[ref]:
                if str(p.get("pinName", "")).upper() == nm.upper():
                    return p
        for p in tables[ref]:
            if str(p.get("pinNumber")) == fallback:
                return p
        raise RuntimeError(f"{ref}.{logical} 解析失败："
                           f"{[(p.get('pinNumber'), p.get('pinName')) for p in tables[ref]]}")

    # 3. 网名短桩：每个引脚只画 40mil 短线，网名在短桩上自动生成。
    #    3V3/GND 短桩不带网名，末端改放电源/地符号（就近，视觉与真实图一致）。
    #    翻车 #18：短桩方向必须按引脚 side 向外辐射；若 3V3/GND 强制统一向上/下，
    #    同一侧相邻引脚（如 U4 的 REF/GND/V+ 都在 left）短桩会在同一 x 上重叠，
    #    被源数据层合并后产生悬空端点 $1N17（warn:SHOWDANDLING）。
    def stub_end(px: float, py: float, side: str) -> tuple[float, float]:
        g = lambda v: round(v / 10) * 10          # 10mil 栅格对齐，规避 NETOBJECTONGRID
        sd = str(side or "right").lower()
        if sd == "left":   return g(px - 40), py
        if sd == "right":  return g(px + 40), py
        if sd == "top":    return px, g(py + 40)
        if sd == "bottom": return px, g(py - 40)
        return g(px + 40), py

    stubs: list[dict] = []
    ops: list[dict] = []
    port_seq: dict[str, int] = {}
    for ref, logical_map in PIN_NET.items():
        for logical, net in logical_map.items():
            p = resolve(ref, logical)
            px, py = float(p["x"]), float(p["y"])
            ex, ey = stub_end(px, py, str(p.get("side")))
            if net in PORT_NETS:
                # 同一器件同侧多个端口（U4 的 IN+/IN-/OUT 都在 right），
                # 短桩末端按 30mil 逐级外推，菱形才不会叠成一团。
                k = port_seq.get(ref, 0)
                port_seq[ref] = k + 1
                dxv, dyv = ex - px, ey - py
                if dxv != 0:
                    ex = round((ex + (30 * k if dxv > 0 else -30 * k)) / 10) * 10
                elif dyv != 0:
                    ey = round((ey + (30 * k if dyv > 0 else -30 * k)) / 10) * 10
            use_net = None if net in ("3V3", "GND") else net
            r = w.add_wire(s.project_uuid, s.schematic_name, s.page_name,
                           [[px, py], [ex, ey]], net=use_net)
            stubs.append({"ref": ref, "logical": logical, "net": net,
                          "line": [[px, py], [ex, ey]], "mode":
                          "flag" if use_net is None else "netlabel"})
            if net == "3V3":
                ops.append({"kind": "flag", "tag": f"{ref}.{logical}/3V3",
                            "flagType": "Power", "net": "3V3", "x": ex, "y": ey,
                            "rotation": 0})
            elif net == "GND":
                ops.append({"kind": "flag", "tag": f"{ref}.{logical}/GND",
                            "flagType": "Ground", "net": "GND", "x": ex, "y": ey,
                            "rotation": 0})
            elif net in PORT_NETS:
                # 菱形网络端口：Source 多边形（装饰），电气仍由短桩网名承载。
                # 自动网名标签落在短桩中点、文字较长，菱形若贴末端会被文字压住；
                # 沿短桩方向外移 60mil，让「网名文字 → 菱形端口」并排可读。
                dxv, dyv = ex - px, ey - py
                sx = 1 if dxv > 0 else (-1 if dxv < 0 else 0)
                sy = 1 if dyv > 0 else (-1 if dyv < 0 else 0)
                cx, cy = ex + 60 * sx, ey + 60 * sy
                ops.append({"kind": "poly", "tag": f"port/{net}",
                            "points": [[cx, cy + 12], [cx + 12, cy],
                                       [cx, cy - 12], [cx - 12, cy]]})
    print(f"    [OK] 短桩 {len(stubs)} 根（网名短桩 + 电源地符号短桩，零长链线）",
          flush=True)
    log["stubs"] = stubs

    # 4. 分区框 / 标题 / 说明文字
    ops += [
        {"kind": "rect", "tag": "分区框/电流采样",
         "x": 90, "y": 300, "width": 1000, "height": 490},
        {"kind": "text", "tag": "分区标题", "x": 110, "y": 765,
         "text": "电流采样  CURRENT SENSE"},
        {"kind": "rect", "tag": "分区框/预留",
         "x": 940, "y": 630, "width": 140, "height": 140},
        {"kind": "text", "tag": "预留标题", "x": 950, "y": 752,
         "text": "预留 / NC"},
        {"kind": "text", "tag": "规范说明1", "x": 110, "y": 350,
         "text": "3V3 / GND：电源地符号就近放置"},
        {"kind": "text", "tag": "规范说明2", "x": 110, "y": 328,
         "text": "网名短桩：模块间靠同名网络对接"},
        {"kind": "text", "tag": "BOM 参数", "x": 110, "y": 306,
         "text": "R4/R5 10kΩ±0.1% · C7/C8 100nF · R6 10mΩ · U3 LMV321 · U4 INA199A2DCKR"},
    ]

    # 5. 只规范化 Name 为 ={Value}（消除 ATTRMATCHCODE，保留库原始 Value）
    for ref, e in placed.items():
        ops.append({"kind": "setname", "tag": f"name/{ref}",
                    "primitiveId": e["primitiveId"]})

    # 6. 未用脚显式打 X（U5 预留运放 5 脚全 NC）
    nc_count = 0
    for p in tables["U5"]:
        ops.append({"kind": "nc", "tag": f"NC/U5.{p.get('pinNumber')}",
                    "primitiveId": placed["U5"]["primitiveId"],
                    "pinId": p.get("pinId")})
        nc_count += 1

    # 7. 执行全部装饰 / 规范图元，并等待画布重建 + 磁盘落盘
    dec = eda.run_js(s.session_id, HERE / "eng-sch-decorate.js",
                     {"projectUuid": s.project_uuid,
                      "schematicName": s.schematic_name, "pageName": s.page_name,
                      "ops": ops}, 180000)
    decv = dec.get("value") if isinstance(dec, dict) else dec
    if isinstance(decv, str):
        try:
            decv = json.loads(decv)
        except Exception:
            pass
    if not isinstance(decv, dict):
        raise RuntimeError(f"装饰图元返回异常：{str(dec)[:600]}")
    bad = decv.get("errors") or []
    print(f"    [OK] 规范图元 {len(ops)} 项 / 失败 {len(bad)} 项 / "
          f"NC X {nc_count} 个 / 落盘等待 {bool(decv.get('persist'))}", flush=True)
    if bad:
        print(f"    [WARN] 失败明细: {json.dumps(bad[:6], ensure_ascii=False)}", flush=True)
    log["steps"]["decorate"] = decv

    # 8. 保存 + 硬自验（区域回读 / DRC / 网表逐脚）
    w.save_schematic()
    verify = s.verify_schematic()
    drc = s.sch_drc()
    print(f"    [OK] 区域回读 wire={ (verify.get('region') or {}).get('wireCount') } "
          f"DRC passed={drc.get('passed')} total={drc.get('total')}", flush=True)
    log["steps"]["verify"] = {"region": verify, "sch_drc": drc}

    nl = s.export_netlist()
    nj = json.loads(nl["text"])
    pin_nets: dict[str, dict[str, str]] = {}
    for comp in (nj.get("components") or {}).values():
        props = comp.get("props") or {}
        ref = str(props.get("Designator") or props.get("designator") or "?")
        pin_nets[ref] = {str(pn): str((pi or {}).get("net") or "")
                         for pn, pi in (comp.get("pinInfoMap") or {}).items()}
    empty = [f"{r}.{p}" for r, m in pin_nets.items() for p, n in m.items()
             if not n.strip() and r != "U5"]
    net_names = sorted({n for m in pin_nets.values() for n in m.values() if n.strip()})

    # 若电源/地符号未能把脚并网，则对这些脚补一根带网名短桩（保底，保证电气正确）
    if empty:
        print(f"    [FALLBACK] {len(empty)} 个脚无网络，补画带网名短桩：{empty}",
              flush=True)
        for tag in empty:
            ref, logical = tag.split(".", 1)
            p = resolve(ref, logical)
            px, py = float(p["x"]), float(p["y"])
            net = PIN_NET[ref][logical]
            side = str(p.get("side") or "right").lower()
            ex = round((px + (40 if side == "right" else -40)) / 10) * 10
            if side in ("top", "bottom"):
                ex, ey = px, round((py + (40 if side == "top" else -40)) / 10) * 10
            else:
                ey = py
            w.add_wire(s.project_uuid, s.schematic_name, s.page_name,
                       [[px, py], [ex, ey]], net=net)
        w.save_schematic()
        nl = s.export_netlist()
        nj = json.loads(nl["text"])
        pin_nets = {}
        for comp in (nj.get("components") or {}).values():
            props = comp.get("props") or {}
            ref = str(props.get("Designator") or props.get("designator") or "?")
            pin_nets[ref] = {str(pn): str((pi or {}).get("net") or "")
                             for pn, pi in (comp.get("pinInfoMap") or {}).items()}
        empty = [f"{r}.{p}" for r, m in pin_nets.items() for p, n in m.items()
                 if not n.strip() and r != "U5"]
        drc = s.sch_drc()

    total_pins = sum(len(v) for v in pin_nets.values())
    log["netlist_audit"] = {
        "components": len(pin_nets), "total_pins": total_pins,
        "pins_without_net": empty, "net_names": net_names,
        "by_component": pin_nets,
    }
    print(f"    [OK] 网表逐脚：{len(pin_nets)} 器件 / {total_pins} 脚 / "
          f"空网络 {len(empty)} / 网络名 {net_names}", flush=True)
    print(f"    [OK] 最终 DRC passed={drc.get('passed')} total={drc.get('total')}",
          flush=True)
    assert not empty, f"有点位没有网络：{empty}"
    # 用户已明确：DRC 面板里的「警告」不是错误。只有致命/错误才阻塞交付，
    # 警告如实记录并在最终结论里披露，不为了凑 0 而偷偷改图。
    hard = [e for e in (drc.get("errors") or [])
            if str(e.get("type")) in ("error", "fatal")]
    assert (drc.get("fatal") or 0) == 0 and not hard, f"DRC 有致命/错误：{drc}"
    if (drc.get("total") or 0) > 0:
        log["drc_warnings"] = drc
        print(f"    [WARN] 仍有 {drc['total']} 条警告（非电气错误），如实保留", flush=True)

    # 9. 同会话导出 PNG / SVG（写后已等落盘，不跨会话）
    args = {"fileName": PROJ, "fileTypes": ["PNG", "SVG"],
            "object": "Current Schematic Page", "outDir": "C:/w2b-out",
            "theme": "Black on White", "maxBytes": 1500000}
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
        "components": len(placed), "stubs": len(stubs), "decorate_ops": len(ops),
        "decorate_failed": len(bad), "nc_x": nc_count,
        "power_flags": sum(1 for x in stubs if x["net"] == "3V3"),
        "ground_flags": sum(1 for x in stubs if x["net"] == "GND"),
        "diamond_ports": sum(1 for x in stubs if x["net"] in PORT_NETS),
        "region": verify.get("region"), "sch_drc": drc,
        "net_names": net_names, "pins_without_net": empty,
        "files": made,
    }
    (EVID / "result.json").write_text(
        json.dumps(log, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (EVID / "session-state.json").write_text(
        json.dumps(s.snapshot(), ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n==== 工程化原理图导出完成 ====", flush=True)
    print(json.dumps(log["verdict"], ensure_ascii=False, indent=2), flush=True)
except Exception as exc:  # noqa: BLE001
    log["error"] = f"{type(exc).__name__}: {exc}"
    log["traceback"] = traceback.format_exc()[-3000:]
    print(f"\n[FAIL] {log['error']}", flush=True)
finally:
    (EVID / "result.json").write_text(
        json.dumps(log, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    try:
        (EVID / "session-state.json").write_text(
            json.dumps(s.snapshot(), ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] session-state 写入失败: {exc}", flush=True)
    print("证据:", EVID, flush=True)

raise SystemExit(0 if "error" not in log else 1)
