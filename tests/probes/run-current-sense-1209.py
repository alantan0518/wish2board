"""按用户 2026-12-09 标准重做【真实功能电路】：电流采样模块。

对照用户截图（USB 简易电流表 · 电流采样）：
  R4/R5 10k 分压 -> U3 LMV321 缓冲 VREF -> U4 INA199A2 电流检测放大
  C7/C8 100nF 去耦、R6 10mR 采样电阻
  对外网络：3V3 / GND / IN+ / IN- / ADC_CURRENT（输入/输出/电源，可与其他模块对接）

与上一版「摆件式」验证的本质区别：
  1) 10 颗真实器件构成有功能的电路，不是 3 个无关器件
  2) 每个引脚都归入一个【命名网络】，共 27 脚 / 7 网络 / 0 个 X
  3) 网络用真实导线把多个引脚互连（两端都落引脚端点，不是短桩悬空）
  4) 对外用 2P 排针做物理接口 J1/J2/J3，网名即模块间对接契约
  5) 收尾后回读【网表 pinInfoMap】逐脚核对 net，而不是只数导线

实现：BoardSession 真实工具链 + 代码编排（非 LLM 自主），只到原理图收尾，
停在原理图页等用户点 GUI「检查 DRC」验收。
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from wish2board.config import Config          # noqa: E402
from wish2board.tools import ComponentLibrary, EDAClient  # noqa: E402
from wish2board.tools.session import BoardSession          # noqa: E402

STAMP = time.strftime("%H%M%S")
PROJ = f"W2B-CurrentSense-1209-{STAMP}"
OUT = Path(f"C:/w2b-run/current-sense-{STAMP}")
EVID = ROOT / "docs" / "evidence" / f"current-sense-{STAMP}"
OUT.mkdir(parents=True, exist_ok=True)
EVID.mkdir(parents=True, exist_ok=True)

cfg = Config.load()
eda = EDAClient(cfg)
lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist)
s = BoardSession(eda, OUT)
log: dict = {"project": PROJ, "started_at": datetime.now().isoformat(timespec="seconds"),
             "design": "电流采样模块（对照用户 2026-12-09 截图）", "steps": {}}

# ---- BOM：位号 / 检索词 / 立创编号（探查已验证全部可放置）/ 功能 / 分区坐标 ----
BOM = [
    ("J1", ["3.81_2P接线端子", "接线端子 2P 5.08", "2P 接线端子"],
     "C2895155", "电源输入接口 3V3/GND", 140, 420),
    ("R4", "10k 0603 1%", "C5123581", "分压上臂 3V3->VREF", 260, 140),
    ("R5", "10k 0603 1%", "C5123581", "分压下臂 VREF->GND", 260, 260),
    ("U3", "LMV321", "C2904381", "运放：1.65V 参考电压跟随器", 430, 200),
    ("C7", "100nF 0603", "C56174830", "U3 V+ 去耦", 580, 130),
    ("C8", "100nF 0603", "C56174830", "U4 V+ 去耦", 620, 320),
    ("U4", "INA199A2DCKR", "C131913", "电流检测放大器", 740, 210),
    ("R6", ["10mΩ 2512", "LRBM25GGER010", "2512 10mR 采样电阻"],
     "C7436384", "10mR 采样电阻", 860, 280),
    ("J2", ["3.81_2P接线端子", "接线端子 2P 5.08", "2P 接线端子"],
     "C2895155", "采样输入接口 IN+/IN-", 860, 100),
    ("J3", ["3.81_2P接线端子", "接线端子 2P 5.08", "2P 接线端子"],
     "C2895155", "ADC 输出接口 ADC_CURRENT/GND", 860, 450),
]

# ---- 网表：网络名 -> 成员引脚（位号, 引脚逻辑名）。每个引脚恰好归入一个网络 ----
# 引脚逻辑名先按 pinName 匹配，回退按 pinNumber；实际值以放置后实读为准。
NETS: dict[str, list[tuple[str, str]]] = {
    "3V3":        [("J1", "1"), ("R4", "1"), ("U3", "V+"), ("C7", "1"),
                   ("U4", "V+"), ("C8", "1")],
    "GND":        [("J1", "2"), ("R5", "2"), ("C7", "2"), ("U3", "V-"),
                   ("C8", "2"), ("U4", "GND"), ("U4", "REF"), ("J3", "2")],
    "VREF_1V65":  [("R4", "2"), ("R5", "1"), ("U3", "+IN")],
    "VREF_BUF":   [("U3", "OUT"), ("U3", "-IN")],
    "IN_PLUS":    [("J2", "1"), ("U4", "IN+"), ("R6", "1")],
    "IN_MINUS":   [("J2", "2"), ("U4", "IN-"), ("R6", "2")],
    "ADC_CURRENT": [("U4", "OUT"), ("J3", "1")],
}

# 引脚逻辑名 -> (优先 pinName, 回退 pinNumber)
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

# 对外接口方向（用户要求：或输出或输入，才能与其他部分正确连接）
NET_DIRECTION = {
    "3V3": "电源输入（来自电源模块）",
    "GND": "地（全局回流，与所有模块共地）",
    "IN_PLUS": "输入（采样电阻高端 → 被测电流回路）",
    "IN_MINUS": "输入（采样电阻低端 → 被测电流回路）",
    "ADC_CURRENT": "输出（→ MCU PA1 / ADC 采样）",
    "VREF_1V65": "内部（分压参考，模块内）",
    "VREF_BUF": "内部（运放缓冲输出 + 反馈，模块内）",
}

try:
    print(f"== 代跑真实电路：{PROJ} ==", flush=True)
    info = s.ensure_project(PROJ)
    lib.session_id = s.session_id
    assert info.get("created") is True, f"不是新建工程：{info}"
    log["steps"]["new_project"] = info
    w = s.ensure_session()

    # 1. 实查入白名单 + 指定坐标放置（模块分区，非自动挤在一行）
    placed: dict[str, dict] = {}
    for ref, kw, lcsc, role, x, y in BOM:
        kws = kw if isinstance(kw, list) else [kw]
        cands: list[dict] = []
        for k in kws:
            cands.extend(lib.search(k, limit=8).get("candidates") or [])
        cand = next((c for c in cands if c.get("lcsc_id") == lcsc), None)
        if cand is None:
            # 实查结果有波动（本次未返回预定编号）→ 同批关键词里取真编号候选，
            # 如实记录换料，不静默改成别的器件。
            cand = next((c for c in cands
                         if c.get("lcsc_id") and not str(c["lcsc_id"]).startswith("C99")), None)
            if cand:
                print(f"    [换料] {ref}: 预定 {lcsc} 未在本次实查结果，改用 "
                      f"{cand['lcsc_id']} {str(cand.get('name'))[:40]}", flush=True)
                lcsc = cand["lcsc_id"]
        assert cand, f"{ref} 关键词 {kws} 未返回任何真编号候选"
        comp = lib.guard(lcsc)
        res = w.place_component(s.project_uuid, s.schematic_name, s.page_name,
                                library_uuid=comp.library_uuid, name=comp.name,
                                x=x, y=y, designator=ref)
        entry = {"primitiveId": res.get("primitiveId"),
                 "designator": res.get("designator") or ref,
                 "lcsc_id": lcsc, "name": comp.name, "x": x, "y": y, "role": role}
        s.placed.append(entry)
        placed[ref] = entry
        print(f"    [OK] {ref} {lcsc} {comp.name[:38]} @({x},{y}) - {role}", flush=True)
    log["bom"] = [{"ref": r, "lcsc": l, "role": role, "x": x, "y": y}
                  for r, _, l, role, x, y in BOM]

    # 1.5 规范化器件 Name 属性：库里部分料的 Name 是空值或型号名（非 ={Value} 公式），
    #     会触发 ATTRMATCHCODE 属性匹配码警告。统一改为 ={Value}（只改显示属性，不动电气）。
    fix = eda.run_js(s.session_id, HERE / "fix-sch-attrs.js",
                     {"projectUuid": s.project_uuid,
                      "ids": [e["primitiveId"] for e in s.placed]}, 90000)
    fix_val = fix.get("value") or fix
    log["steps"]["fix_attrs"] = fix_val
    print(f"    [OK] 属性规范化：检查 {len(fix_val.get('checked', []))} 颗 / "
          f"修正 {len(fix_val.get('fixed', []))} 颗 Name -> ={{Value}}", flush=True)

    # 2. 实读每个器件的引脚表（坐标/名字来自库，不靠猜）
    tables: dict[str, list[dict]] = {}
    for ref in placed:
        t = s.pin_table(ref)
        tables[ref] = t["pins"]
        brief = [(p.get("pinNumber"), p.get("pinName"), p.get("x"), p.get("y"))
                 for p in t["pins"]]
        print(f"    {ref} 引脚: {brief}", flush=True)
    log["pin_tables"] = {r: [(p.get("pinNumber"), p.get("pinName"), p.get("x"), p.get("y"))
                             for p in ps] for r, ps in tables.items()}

    def resolve(ref: str, logical: str) -> str:
        """按 pinName 优先、pinNumber 回退，把逻辑引脚名解析成真实引脚号。"""
        names, fallback = PIN_ALIAS.get(logical, ([logical], logical))
        for nm in names:
            for p in tables[ref]:
                if str(p.get("pinName", "")).upper() == nm.upper():
                    return str(p["pinNumber"])
        for p in tables[ref]:
            if str(p.get("pinNumber")) == fallback:
                return fallback
        raise RuntimeError(f"{ref}.{logical} 解析失败，可用："
                           f"{[(p.get('pinNumber'), p.get('pinName')) for p in tables[ref]]}")

    # 3. 按网表连真实导线（链状：每个网络 N 个脚 -> N-1 根线，同名 net 自动并网）
    wires: list[dict] = []
    for net, members in NETS.items():
        for i in range(len(members) - 1):
            ra, la = members[i]
            rb, lb = members[i + 1]
            pa, pb = resolve(ra, la), resolve(rb, lb)
            r = s.connect_pins(ra, pa, rb, pb, net)
            wires.append({"net": net, "from": f"{ra}.{pa}", "to": f"{rb}.{pb}",
                          "line": r.get("line"), "wireId": r.get("wireId")})
        print(f"    [OK] 网络 {net}: {len(members)} 脚 / {len(members)-1} 根线 "
              f"[{NET_DIRECTION[net]}]", flush=True)
    log["wires"] = wires

    # 4. 原理图收尾：保存 -> 未用脚 X（预期 0 个）-> 保存 -> 写后回读 -> 原理图 DRC
    w.save_schematic()
    x_marks = s.mark_unused_pins()
    w.save_schematic()
    verify = s.verify_schematic()
    sch_drc = s.sch_drc()
    log["steps"]["finalize"] = {"no_connect": x_marks, "verify": verify, "sch_drc": sch_drc}
    print(f"    [OK] 收尾：未用脚 X={x_marks['marked']} "
          f"导线回读={verify.get('wireCount')} region={verify.get('region')} "
          f"sch_drc passed={sch_drc.get('passed')} total={sch_drc.get('total')}", flush=True)

    # 5. 硬核证据：回读网表，逐脚核对「每个点位都有命名网络」
    nl = s.export_netlist()
    nj = json.loads(nl["text"])
    pin_nets: dict[str, dict[str, str]] = {}
    for comp in (nj.get("components") or {}).values():
        props = comp.get("props") or {}
        ref = str(props.get("Designator") or props.get("designator") or "?")
        pin_nets[ref] = {str(pn): str((pi or {}).get("net") or "")
                         for pn, pi in (comp.get("pinInfoMap") or {}).items()}
    total_pins = sum(len(v) for v in pin_nets.values())
    empty_pins = [f"{r}.{p}" for r, m in pin_nets.items() for p, n in m.items() if not n.strip()]
    net_names = sorted({n for m in pin_nets.values() for n in m.values() if n.strip()})
    log["netlist_audit"] = {
        "components": len(pin_nets), "total_pins": total_pins,
        "pins_without_net": empty_pins, "net_names": net_names,
        "by_component": pin_nets,
    }
    print(f"    [OK] 网表逐脚核对：{len(pin_nets)} 器件 / {total_pins} 脚 / "
          f"空网络 {len(empty_pins)} 个 / 网络名 {net_names}", flush=True)
    assert total_pins >= 20, f"引脚数异常：{total_pins}"
    assert not empty_pins, f"有点位没有网络：{empty_pins}"
    assert sch_drc.get("passed") is True and (sch_drc.get("total") or 0) == 0, \
        f"原理图 DRC 未清零：{sch_drc}"

    # 6. 激活原理图页后复跑 DRC（模拟用户手动点 DRC 的文档上下文）
    sch_info = w.ensure_schematic(s.project_uuid, s.schematic_name)
    act = w.open_project(s.project_uuid, document_uuid=sch_info["pageUuid"])
    drc_gui = s.sch_drc()
    log["steps"]["activate_and_drc"] = {"tabId": act.get("tabId"), "drc": drc_gui}
    print(f"    [OK] 激活页后 DRC：passed={drc_gui.get('passed')} "
          f"total={drc_gui.get('total')} counts={drc_gui.get('counts')}", flush=True)

    log["verdict"] = {
        "project": PROJ, "projectUuid": s.project_uuid,
        "components": len(placed), "wires": len(wires),
        "total_pins": total_pins, "pins_without_net": len(empty_pins),
        "x_marks": x_marks["marked"], "nets": net_names,
        "net_direction": NET_DIRECTION,
        "sch_drc": sch_drc, "sch_drc_after_activate": drc_gui,
        "ready_for_user_drc": True,
    }
    s.dump_state()
    (EVID / "session-state.json").write_text(
        json.dumps(s.snapshot(), ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n==== 真实电路代跑完成，等你点 DRC ====", flush=True)
    print(json.dumps(log["verdict"], ensure_ascii=False, indent=2), flush=True)
except Exception as exc:  # noqa: BLE001
    log["error"] = f"{type(exc).__name__}: {exc}"
    log["traceback"] = traceback.format_exc()[-2500:]
    print(f"\n[FAIL] {log['error']}", flush=True)
finally:
    log["finished_at"] = datetime.now().isoformat(timespec="seconds")
    (EVID / "result.json").write_text(json.dumps(log, ensure_ascii=False, indent=2,
                                                 default=str), encoding="utf-8")
    (OUT / "result.json").write_text(json.dumps(log, ensure_ascii=False, indent=2,
                                                default=str), encoding="utf-8")
    try:
        s.dump_state()
    except Exception:  # noqa: BLE001
        pass
    print("证据:", EVID, flush=True)

raise SystemExit(0 if "error" not in log else 1)
