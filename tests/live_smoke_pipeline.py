"""实机冒烟：pipeline 28 工具绑定后的真实全链路（W2B_LIVE=1 启用）。

与 tests/test_write.py 的区别：那个测 EdaWriter 动作层；本脚本测
【pipeline.build_tools 产出的工具表】—— LLM 将来调用的就是这些 handler，
此处用代码代替 LLM 按 STAGES 顺序调用，验证绑定无误、状态传递正确。

链路：eda_new_project → search_components(NE555/电阻/LED) → eda_place_component×N
     → eda_get_pin_table → eda_wire → eda_save_schematic → eda_export_netlist
     → run_rule_scan → apply_fix → eda_create_pcb → eda_import_changes
     → eda_set_board_outline → eda_autoroute → eda_run_drc → 三件套导出 → verify_outputs
运行：W2B_LIVE=1 python tests/live_smoke_pipeline.py
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wish2board.config import Config          # noqa: E402
from wish2board.pipeline import build_tools   # noqa: E402
from wish2board.tools import ComponentLibrary, EDAClient  # noqa: E402
from wish2board.tools.session import BoardSession  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "run" / "smoke-pipeline"


def main() -> int:
    if os.environ.get("W2B_LIVE") != "1":
        print("跳过（设 W2B_LIVE=1 启用实机冒烟）")
        return 0

    cfg = Config.load()
    eda = EDAClient(cfg)
    lib = ComponentLibrary(eda, whitelist_path=cfg.component_whitelist)
    session = BoardSession(eda, OUT)
    tools, gates = build_tools(cfg, eda, lib, session, OUT)

    def call(tool_name: str, **kw):
        t0 = time.time()
        result = tools[tool_name].run(**kw)
        ok = result.get("ok", True) if isinstance(result, dict) else True
        flag = "OK " if ok else "FAIL"
        brief = json.dumps(result, ensure_ascii=False, default=str)
        print(f"[{flag}] {tool_name} ({time.time() - t0:.1f}s) {brief[:220]}")
        if not ok:
            raise SystemExit(f"工具 {tool_name} 失败：{brief[:500]}")
        return result

    print("== 1 建工程 ==")
    # 工程名带跑次后缀：ensure_project 幂等复用同名工程，
    # 上次失败运行留下的脏工程（已放错料）不能复用
    stamp = time.strftime("%H%M%S")
    proj = call("eda_new_project", name=f"W2B-PipeSmoke-{stamp}")
    assert proj["projectUuid"]

    print("\n== 2 实查选型（白名单入册）==")
    # 检索词按 2026-12-08 实机采样选定：确保能返回真编号（C+6~9位数字）。
    # 注意：'0603 1k 电阻' 这类口语词前 8 条全是 C99 社区伪编号，已被
    # _parse_live_items 过滤，故改用采样验证过有真编号的词。
    for kw in ("NE555", "1k 0603 1%", "10uF 0603", "19-217/R6C-AL1M2VY/3T"):
        r = call("search_components", keyword=kw, limit=5)
        assert r.get("candidates"), f"{kw} 无候选（真编号被过滤光了？）"

    def pick(keyword: str) -> str:
        r = tools["search_components"].run(keyword=keyword, limit=5)
        c = r["candidates"][0]
        print(f"    选定 {keyword} -> {c['lcsc_id']} {c['name']}")
        return c["lcsc_id"]

    u1 = pick("NE555")
    r1 = pick("1k 0603 1%")
    c1 = pick("10uF 0603")
    d1 = pick("19-217/R6C-AL1M2VY/3T")

    print("\n== 3 放置器件（白名单硬拦截验证）==")
    call("eda_place_component", lcsc_id=u1)
    call("eda_place_component", lcsc_id=r1)
    call("eda_place_component", lcsc_id=c1)
    call("eda_place_component", lcsc_id=d1)
    # 幻觉编号必须被拒绝
    try:
        tools["eda_place_component"].run(lcsc_id="C999999999")
        raise SystemExit("白名单拦截失效！幻觉编号被放行了")
    except PermissionError as exc:
        print(f"[OK ] 白名单拦截生效：{str(exc)[:80]}")

    print("\n== 4 引脚表 + 连线 ==")
    desigs = [p["designator"] for p in session.placed]
    print("    已放位号：", desigs)
    for d in desigs:
        call("eda_get_pin_table", designator=d)
    # 冒烟连 3 根线（电源/地/输出各一），用真实引脚号
    # 实测：引脚几何字段为 pinNumber / pinName（2026-12-08 采样）
    pt = tools["eda_get_pin_table"].run(designator=desigs[0])
    pin_names = [(p.get("pinNumber"), p.get("pinName")) for p in pt["pins"]][:3]
    print(f"    {desigs[0]} 引脚样本：{pin_names}")
    p0, p1 = pin_names[0], pin_names[1]
    call("eda_wire", from_ref=desigs[0], from_pin=str(p0[0]),
         to_ref=desigs[1], to_pin="1", net="SMOKE_NET1")
    call("eda_wire", from_ref=desigs[0], from_pin=str(p1[0]),
         to_ref=desigs[2], to_pin="1", net="SMOKE_NET2")

    print("\n== 5 保存 + 原理图收尾（X 标记 + 写后回读 + 原理图 DRC）+ 导网表 ==")
    call("eda_save_schematic")
    fin = call("eda_finalize_schematic")
    sch = fin.get("sch_drc") or {}
    assert (fin.get("wire_count") or 0) > 0, "写后回读导线数为 0（ok:true≠业务成功）"
    assert sch.get("fatal", 99) == 0, f"原理图 DRC 出现致命错误：{sch.get('errors')}"
    print(f"[OK ] 原理图收尾：wireCount={fin.get('wire_count')} "
          f"X={fin['no_connect']['marked']} sch_drc.passed={sch.get('passed')} "
          f"total={sch.get('total')} counts={sch.get('counts')}")
    if not sch.get("passed"):
        print(f"[WARN] 原理图 DRC 未清零（如实记录，不粉饰）：{sch.get('counts')}")
    nl = call("eda_export_netlist")
    assert nl["text"].strip(), "网表为空"
    scan = tools["run_rule_scan"].run()      # 走缓存，不传原文
    print(f"[OK ] run_rule_scan(缓存) 命中 {scan['summary']['rule_ids']}")
    fix = tools["apply_fix"].run()
    print(f"[OK ] apply_fix total={fix['total']} auto={fix['auto_fixable']}")
    rr = tools["write_review_report"].run(project=f"W2B-PipeSmoke")
    print(f"[OK ] 审查报告：{rr['path']}")

    print("\n== 6 PCB：导入布局 + 板框 + 布线 + DRC ==")
    call("eda_create_pcb")
    call("eda_import_changes")
    # 翻车 #10 回归点：无板框 → 布线引擎拒绝（0/N 全败）。
    # 先验证 eda_autoroute 缺板框时必须报错（不许静默假成功），再画板框布通。
    try:
        tools["eda_autoroute"].run()
        raise SystemExit("板框前置检查失效！无板框时 eda_autoroute 竟然没报错")
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        assert "板框" in msg, f"eda_autoroute 无板框报错文案不对: {msg[:200]}"
        print(f"[OK ] 无板框拦截生效：{msg[:100]}")
    ob = call("eda_set_board_outline")
    assert ob["layer"] == 11, f"板框层回读异常: {ob}"
    print(f"    板框矩形(mil)：{ob.get('rect_mil')} {ob.get('size')}")
    rt = call("eda_autoroute")
    assert rt.get("routabitity") == 1, f"布线未收敛: {rt}"
    print(f"[OK ] 布线收敛 routabitity=1 走线 {rt['trackCount']} 条 "
          f"飞线残留 {rt['ratlineCount']}（翻车 #10 回归通过）")
    drc = tools["eda_run_drc"].run()
    print(f"[{'OK ' if drc['ok'] else 'FAIL'}] DRC passed={drc['passed']} "
          f"errors={drc['error_count']}（如实记录，冒烟电路不要求清零）")

    print("\n== 7 制造三件套 + 校验 ==")
    for kind in ("gerber", "bom", "pickplace"):
        r = call(f"eda_export_{kind}")
        assert r["bytes"] > 0
    vo = tools["verify_outputs"].run()
    print(f"[{'OK ' if vo['ok'] else 'FAIL'}] verify_outputs missing={vo['missing']}")

    print("\n== 8 会话快照 ==")
    state_path = session.dump_state()
    print(f"[OK ] {state_path}")
    print("\n冒烟全链路完成。冒烟工程留在客户端（CLI 无法删除），可手动清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
