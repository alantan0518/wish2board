"""代跑全新工程（原理图标准验收版）—— 2026-12-09。

用户诉求：「代我跑一遍新工程，跑完我点检查 DRC」。
即按用户 12-09 给出的原理图标准（① 每个引脚有对应网络 ② 不用的引脚用 X 覆盖）
建一个全新干净工程，跑完停在原理图页，由用户在 GUI 亲自点「检查 DRC」验收。

实现：调用 pipeline.build_tools 产出的真实工具表（与 Agent 运行时同一批 handler），
代码代替 LLM 做确定性编排；不跑 PCB/布线/导出，避免文档上下文切走导致用户
点 DRC 时落在 PCB 文档上（见 docs/cli-capability-probe.md 补充 B）。

产物：docs/evidence/sch-check-1209-<stamp>/{result.json,session-state.json}
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from wish2board.config import Config          # noqa: E402
from wish2board.pipeline import build_tools   # noqa: E402
from wish2board.tools import ComponentLibrary, EDAClient  # noqa: E402
from wish2board.tools.session import BoardSession          # noqa: E402

STAMP = time.strftime("%H%M%S")
PROJ = f"W2B-SchCheck-1209-{STAMP}"
OUT = Path(f"C:/w2b-run/sch-check-1209-{STAMP}")
EVID = ROOT / "docs" / "evidence" / f"sch-check-1209-{STAMP}"
OUT.mkdir(parents=True, exist_ok=True)
EVID.mkdir(parents=True, exist_ok=True)

cfg = Config.load()
eda = EDAClient(cfg)
lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist)
session = BoardSession(eda, OUT)
tools, gates = build_tools(cfg, eda, lib, session, OUT)

log: dict = {
    "project": PROJ,
    "started_at": datetime.now().isoformat(timespec="seconds"),
    "mode": "代码按阶段代跑 Agent 真实工具表（非 LLM 自主），只到原理图收尾",
    "steps": {},
}


def call(tool_name: str, **kw):
    t0 = time.time()
    r = tools[tool_name].run(**kw)
    ok = r.get("ok", True) if isinstance(r, dict) else True
    brief = json.dumps(r, ensure_ascii=False, default=str)
    log["steps"][tool_name] = r
    print(f"[{'OK ' if ok else 'FAIL'}] {tool_name} ({time.time() - t0:.1f}s) {brief[:260]}",
          flush=True)
    if not ok:
        raise RuntimeError(f"工具 {tool_name} 返回失败：{brief[:600]}")
    return r


def pick_pin(pins: list[dict], prefer: list[str], fallback: str) -> str:
    """从真实引脚几何表里挑电源/地脚，优先按 pinName，回退按引脚号。"""
    for want in prefer:
        for p in pins:
            if want.upper() in str(p.get("pinName", "")).upper():
                return str(p.get("pinNumber"))
    for p in pins:
        if str(p.get("pinNumber")) == fallback:
            return fallback
    raise RuntimeError(f"找不到引脚 {prefer}/{fallback}，可用："
                       f"{[(p.get('pinNumber'), p.get('pinName')) for p in pins]}")


try:
    print(f"== 代跑新工程：{PROJ} ==", flush=True)

    # 1. 全新工程（带时间戳，避免 ensure_project 幂等复用旧脏工程）
    proj = call("eda_new_project", name=PROJ)
    assert proj.get("created") is True, f"不是新建工程（复用了同名？）：{proj}"

    # 2. 器件实查入白名单 + 放置（复用 12-09 实机验证过、引脚落在 10mil 栅格的组合）
    #    检索词沿用 verify-sch-standard.py（上一轮 sch_Drc total=0 的干净组合）
    specs = [
        ("NE555 SOP-8", "U1"),
        ("1k 0603 1%", "R1"),
        ("0603 100nF 电容", "C1"),
    ]
    placed: list[str] = []
    for kw, ref in specs:
        r = tools["search_components"].run(keyword=kw, limit=10)
        cands = [c for c in (r.get("candidates") or [])
                 if c.get("lcsc_id") and not str(c["lcsc_id"]).startswith("C99")]
        assert cands, f"{kw} 无真编号候选：{r}"
        # 优先取上一轮实机验证过能放置且引脚在栅格上的编号
        verified = {"C7360617", "C5123583", "C46804"}
        cands.sort(key=lambda c: c["lcsc_id"] not in verified)
        chosen = None
        for c in cands[:4]:
            res = tools["eda_place_component"].run(lcsc_id=c["lcsc_id"],
                                                   designator=ref)
            if isinstance(res, dict) and res.get("ok") is False:
                print(f"    换料：{c['lcsc_id']} 不可放置 -> 试下一个候选", flush=True)
                continue
            chosen = c
            break
        assert chosen, f"{ref} 所有候选均 DEVICE_NOT_FOUND"
        placed.append(ref)
        print(f"    放置 {ref} = {chosen['lcsc_id']} {chosen.get('name')}", flush=True)
    log["placed"] = placed

    # 3. 引脚表 + 3 根真实导线（6 个引脚有网络，其余由收尾工具打 X）
    tables: dict[str, list[dict]] = {}
    for ref in placed:
        t = call("eda_get_pin_table", designator=ref)
        tables[ref] = t["pins"]
        print(f"    {ref} 引脚：{[(p.get('pinNumber'), p.get('pinName')) for p in t['pins']]}",
              flush=True)
    u_pwr = pick_pin(tables["U1"], ["VCC", "VDD"], "8")
    u_gnd = pick_pin(tables["U1"], ["GND", "VSS"], "4")
    call("eda_wire", from_ref="U1", from_pin=u_pwr, to_ref="R1", to_pin="1",
         net="VBUS_5V")
    call("eda_wire", from_ref="R1", from_pin="2", to_ref="C1", to_pin="1",
         net="SIG")
    call("eda_wire", from_ref="U1", from_pin=u_gnd, to_ref="C1", to_pin="2",
         net="GND")
    log["used_pin_hint"] = {"U1_power": u_pwr, "U1_gnd": u_gnd}

    # 4. 原理图收尾（代码强制：保存 → 未用脚 X → 保存 → 写后回读 → 原理图 DRC）
    call("eda_save_schematic")
    fin = call("eda_finalize_schematic")
    sch = fin.get("sch_drc") or {}
    assert (fin.get("wire_count") or 0) >= 3, f"写后回读导线数不足：{fin}"
    assert sch.get("passed") is True, f"原理图 DRC 未通过：{sch}"
    assert (sch.get("total") or 0) == 0, f"原理图 DRC 未清零：{sch}"
    print(f"    收尾：wire={fin['wire_count']} X={fin['no_connect']['marked']} "
          f"sch_drc passed={sch.get('passed')} total={sch.get('total')}", flush=True)

    # 5. 显式激活原理图页 —— 让 GUI 停驻在原理图，用户点「检查 DRC」上下文正确
    w = session.ensure_session()
    sch_info = w.ensure_schematic(session.project_uuid, session.schematic_name)
    act = w.open_project(session.project_uuid, document_uuid=sch_info["pageUuid"])
    log["steps"]["activate_schematic_page"] = {"pageUuid": sch_info["pageUuid"],
                                                "activated": act}
    print(f"[OK ] 原理图页已激活 tabId={act.get('tabId')}", flush=True)
    # 激活后再跑一次原理图 DRC，模拟用户手动点 DRC 的文档上下文
    drc_gui = session.sch_drc()
    log["steps"]["sch_drc_after_activate"] = drc_gui
    assert drc_gui.get("passed") is True and (drc_gui.get("total") or 0) == 0, \
        f"激活原理图页后 DRC 未清零：{drc_gui}"
    print(f"[OK ] 激活后原理图 DRC：passed={drc_gui.get('passed')} "
          f"total={drc_gui.get('total')} counts={drc_gui.get('counts')}", flush=True)

    log["verdict"] = {
        "project": PROJ,
        "projectUuid": session.project_uuid,
        "schematic": session.schematic_name,
        "page": session.page_name,
        "wires": fin.get("wire_count"),
        "x_marks": fin["no_connect"]["marked"],
        "sch_drc": sch,
        "sch_drc_after_activate": drc_gui,
        "ready_for_user_drc": True,
        "note": "工程已保存并停在原理图页，等待用户在 GUI 点「检查 DRC」验收",
    }
    session.dump_state()
    (EVID / "session-state.json").write_text(
        json.dumps(session.snapshot(), ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n==== 代跑完成，等你点 DRC ====", flush=True)
    print(json.dumps(log["verdict"], ensure_ascii=False, indent=2), flush=True)
except Exception as exc:  # noqa: BLE001
    log["error"] = f"{type(exc).__name__}: {exc}"
    log["traceback"] = traceback.format_exc()[-2000:]
    print(f"\n[FAIL] {log['error']}", flush=True)
finally:
    log["finished_at"] = datetime.now().isoformat(timespec="seconds")
    (EVID / "result.json").write_text(json.dumps(log, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    (OUT / "result.json").write_text(json.dumps(log, ensure_ascii=False, indent=2),
                                     encoding="utf-8")
    try:
        session.dump_state()
    except Exception:  # noqa: BLE001
        pass
    print(f"证据：{EVID}", flush=True)

raise SystemExit(0 if "error" not in log else 1)
