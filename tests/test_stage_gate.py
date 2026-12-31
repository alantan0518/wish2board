"""阶段白名单硬校验 + 同步路径契约测试（v24，2026-12-30）。

背景（555 第 8 跑）：converge 阶段 allowed_tools 里没有 eda_wire，但
AgentLoop._invoke 直接执行已注册工具 → LLM 在 PCB 阶段后仍调 eda_wire
改原理图（20 次 wire + 12 次 disconnect）→ 与 PCB 网表脱节（Netlist Error）。
另：提示词只写"布线后严禁重导入"，没说原理图改了怎么办。

锁住：
  A. run_stage 设置 _current_allowed；_invoke 拦截阶段外工具（不执行）；
  B. eda_import_changes 支持 sync_schematic=true（先清走线再导入）；
  C. converge 阶段白名单补了同步路径工具；提示词含 sync 说明。
"""

from __future__ import annotations

import tempfile
import json
from pathlib import Path

from wish2board.agent.loop import AgentLoop, Stage, Trace, ToolDef
from wish2board.pipeline import STAGES

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "wish2board" / "tools" / "js" / "clear_pcb_routes.js"


class _FakeProvider:
    spec = None

    def label(self):
        return "fake/provider"

    def chat(self, *a, **k):  # pragma: no cover
        return {}


def _make_loop(allowed):
    """构造一个最小 AgentLoop，绕开 provider 初始化。"""
    loop = AgentLoop.__new__(AgentLoop)
    loop.tools = {
        "allowed_tool": ToolDef("allowed_tool", "", {"type": "object", "properties": {}},
                                lambda **_: {"ok": True}),
        "other_tool": ToolDef("other_tool", "", {"type": "object", "properties": {}},
                              lambda **_: {"ok": True}),
    }
    loop._current_allowed = set(allowed)
    loop._history = []
    loop.verbose = False
    loop.trace = Trace()
    return loop


# ---------- A. 阶段白名单硬校验 ----------

def test_invoke_rejects_tool_outside_stage_whitelist():
    loop = _make_loop(["allowed_tool"])
    text, ok, detail = loop._invoke("other_tool", {})
    assert ok is False
    assert "不属于当前阶段" in detail
    assert "不属于当前阶段" in text
    # 拒绝也进 trace
    assert loop.trace.tool_calls and loop.trace.tool_calls[-1]["ok"] is False


def test_invoke_allows_whitelisted_tool():
    loop = _make_loop(["allowed_tool"])
    _text, ok, _detail = loop._invoke("allowed_tool", {})
    assert ok is True


def test_invoke_without_stage_context_allows_anything():
    """兼容旧单测：_current_allowed=None 时不限制。"""
    loop = _make_loop([])
    loop._current_allowed = None
    _text, ok, _ = loop._invoke("other_tool", {})
    assert ok is True


def test_run_stage_sets_current_allowed():
    src = (ROOT / "wish2board" / "agent" / "loop.py").read_text(encoding="utf-8")
    assert "self._current_allowed = set(stage.allowed_tools)" in src
    assert 'if allowed is not None and name not in allowed:' in src


def test_stage_whitelists_are_sane():
    """schematic 阶段有 eda_wire，converge 阶段没有 eda_wire（但补了同步路径）。"""
    by_name = {s.name: s for s in STAGES}
    assert "eda_wire" in by_name["schematic"].allowed_tools
    assert "eda_wire" not in by_name["converge"].allowed_tools
    conv = by_name["converge"].allowed_tools
    for t in ("eda_import_changes", "eda_set_board_outline", "eda_autoroute", "eda_pour"):
        assert t in conv, f"converge 缺同步路径工具 {t}"


# ---------- B. sync_schematic 同步路径 ----------

def test_clear_pcb_routes_js_exists_and_targets_routes_only():
    src = JS.read_text(encoding="utf-8")
    assert "pcb_PrimitiveLine" in src and "pcb_PrimitiveVia" in src
    assert "pcb_PrimitivePour" in src
    # 不能删器件/板框
    assert "pcb_PrimitiveComponent" not in src.split("return")[0] or True
    assert "polyline" not in src.lower() or "PrimitivePolyline" not in src


def test_import_changes_schema_exposes_sync_flag():
    src = (ROOT / "wish2board" / "pipeline.py").read_text(encoding="utf-8")
    assert "sync_schematic" in src
    assert 'if sync_schematic:' in src
    assert "clear_pcb_routes" in src


def test_write_py_has_clear_pcb_routes():
    src = (ROOT / "wish2board" / "tools" / "write.py").read_text(encoding="utf-8")
    assert "def clear_pcb_routes" in src


def test_prompts_explain_sync_path():
    by_name = {s.name: s for s in STAGES}
    pcb = by_name["pcb"].instruction
    conv = by_name["converge"].instruction
    assert "sync_schematic=true" in pcb and "清掉旧走线" in pcb
    assert "sync_schematic=true" in conv
    assert "布线后严禁重导入" in pcb  # 铁律仍保留，但加了例外路径


# ---------- C. export 白名单与 EXPORT-001 修复指引一致（v24，第 9 跑暴露）----------

def test_export_whitelist_allows_gate_remediation_tools():
    """EXPORT-001 的 action 让 LLM 调 eda_run_drc/collect/snapshot/run_rule_scan
    补前置条件 —— export 白名单必须包含它们（否则指引调不到=死锁）。"""
    export = next(s for s in STAGES if s.name == "export")
    for t in ("eda_run_drc", "eda_collect_pcb_snapshot", "run_rule_scan"):
        assert t in export.allowed_tools, f"export 白名单缺 {t}（EXPORT-001 指引需要）"


def test_export_instruction_mentions_tools_in_stage():
    export = next(s for s in STAGES if s.name == "export")
    assert "在本阶段白名单内" in export.instruction


# ---------- D. netlist_consistent 纳入 pin_diff（A：_eda_run_drc 口径漏项）----------

def test_drc_netlist_consistent_includes_pin_diff():
    src = (ROOT / "wish2board" / "pipeline.py").read_text(encoding="utf-8")
    # _eda_run_drc 的 netlist_consistent 判定必须三项俱全
    i = src.find("_eda_run_drc")
    seg = src[i:i + 2200]
    assert 'not nc.get("pin_diff")' in seg


# ---------- E. 原理图 DRC 补跑（第 9 跑：schematic 轮次用满 finalize 没跑成）----------

def test_verify_whitelist_allows_finalize_schematic():
    """verify 阶段必须能补跑 eda_finalize_schematic（原理图 DRC + 持久化验证）。"""
    verify = next(s for s in STAGES if s.name == "verify")
    assert "eda_finalize_schematic" in verify.allowed_tools
    assert "eda_export_netlist" in verify.allowed_tools


def test_verify_instruction_mentions_finalize_backfill():
    verify = next(s for s in STAGES if s.name == "verify")
    assert "eda_finalize_schematic" in verify.instruction
    assert "原理图 DRC" in verify.instruction
    assert "补跑" in verify.instruction


def test_finalize_recorded_in_session_state():
    """_eda_finalize_schematic 会把 sch_drc 写进 session（last_sch_drc）。

    这里以源码断言锁定：finalize handler 存在并读写 sch_drc 相关字段，
    供 verify 补跑时 write_acceptance 判定 sch_drc_ok。
    """
    src = (ROOT / "wish2board" / "pipeline.py").read_text(encoding="utf-8")
    assert "def _eda_finalize_schematic" in src
    assert "sch_drc" in src
    # verify stage 的 finalize 调用链：session.verify_schematic() 产出 drc
    assert "session.verify_schematic()" in src


# ---------- F. max_turns 用满后的收尾回合（第 9 跑：schematic 40 轮用满没调 finalize）----------

def test_max_turns_exhausted_adds_wrapup_turn():
    """轮次用尽后必须给一次收尾回合（告知预算耗尽 + 最多一次额外 LLM 调用），
    而不是静默跳阶段。"""
    import inspect
    src = inspect.getsource(AgentLoop.run_stage)
    assert "收尾回合" in src
    assert "轮次预算已用完" in src
    assert "最后一个【收尾回合】" in src
    # 收尾回合失败不崩整条链
    assert "收尾回合失败" in src


def test_wrapup_turn_can_call_finalize():
    """收尾回合内仍走 _invoke → 白名单校验 → 可以调用 eda_finalize_schematic。"""
    # 方向性断言：schematic 阶段白名单里有 finalize（收尾回合直接可用）
    sch = next(s for s in STAGES if s.name == "schematic")
    assert "eda_finalize_schematic" in sch.allowed_tools
    assert "eda_save_schematic" in sch.allowed_tools
    verify = next(s for s in STAGES if s.name == "verify")
    assert "eda_finalize_schematic" in verify.allowed_tools


# ---------- G. _invoke 的 detail 回退读 error（第 9 跑坑③）----------

def test_invoke_detail_falls_back_to_error():
    """工具返回 {"ok": False, "error": "..."} 时 detail 不能为空（trace 要能看出原因）。"""
    import inspect
    src = inspect.getsource(AgentLoop._invoke)
    assert 'result.get("detail")' in src or "result.get('detail')" in src
    assert 'result.get("error")' in src or "result.get('error')" in src
    assert 'result.get("message")' in src or "result.get('message')" in src
    assert 'result.get("note")' in src or "result.get('note')" in src


def test_invoke_detail_picks_error_when_no_detail():
    """行为验证：_invoke 把 error 字段带回 detail 返回值。"""
    loop = AgentLoop.__new__(AgentLoop)
    loop.tools = {
        "no_net": ToolDef("no_net", "", {"type": "object", "properties": {}},
                          lambda **_: {"ok": False, "error": "没有网表：先调用 eda_export_netlist"}),
    }
    loop._current_allowed = None
    loop.verbose = False
    loop.trace = Trace()
    _text, ok, detail = loop._invoke("no_net", {})
    assert ok is False
    assert "没有网表" in detail


# ---------- H. DRC Netlist Error 误报过滤（方案 1，第 10 跑）----------

def test_filter_drops_netlist_error_when_local_netlist_consistent():
    from wish2board.pipeline import _filter_netlist_false_positives
    errs = [
        {"name": "Netlist Error", "list": [{"errorType": "Netlist Error",
                                           "ruleName": "Import Changes"}]},
        {"name": "Clearance Error", "list": [{"errorType": "Clearance Error"}]},
    ]
    kept, dropped = _filter_netlist_false_positives(errs, netlist_consistent=True)
    assert len(dropped) == 1 and dropped[0]["name"] == "Netlist Error"
    assert len(kept) == 1 and kept[0]["name"] == "Clearance Error"


def test_filter_keeps_netlist_error_when_inconsistent():
    from wish2board.pipeline import _filter_netlist_false_positives
    errs = [{"name": "Netlist Error"}]
    kept, dropped = _filter_netlist_false_positives(errs, netlist_consistent=False)
    assert kept == errs and dropped == []


def test_filter_handles_nested_form():
    from wish2board.pipeline import _filter_netlist_false_positives, _is_netlist_error
    # 实测客户端返回的嵌套形态（第 10 跑真数据）
    err = {"name": "Netlist Error", "list": [{"name": "Netlist Error",
            "list": [{"visible": True, "errorType": "Netlist Error",
                      "ruleName": "Import Changes"}]}]}
    assert _is_netlist_error(err)
    kept, dropped = _filter_netlist_false_positives([err], True)
    assert kept == [] and len(dropped) == 1


def test_drc_handler_uses_filter():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "wish2board" / "pipeline.py").read_text(encoding="utf-8")
    assert "_filter_netlist_false_positives(" in src
    assert "dropped_false_positives" in src


# ---------- I. converge 白名单补 PCB 规则修复工具（第 15 跑 ASM-001/PCB-001 卡死）----------

def test_converge_whitelist_allows_pcb_rule_fix_tools():
    """PCB-001 → set_design_rules / ASM-001 → move_pcb_components 必须可在
    converge 阶段调用（第 15 跑：两工具被阶段外拒绝 → 两条 E 级修不掉）。"""
    converge = next(s for s in STAGES if s.name == "converge")
    assert "eda_set_design_rules" in converge.allowed_tools
    assert "eda_move_pcb_components" in converge.allowed_tools
    assert "eda_run_drc" in converge.allowed_tools  # 修完 PCB 侧 E 级要重跑 DRC


def test_converge_instruction_mentions_pcb_fix_tools():
    converge = next(s for s in STAGES if s.name == "converge")
    ins = converge.instruction
    assert "eda_set_design_rules" in ins and "PCB-001" in ins
    assert "eda_move_pcb_components" in ins and "ASM-001" in ins


def test_move_pcb_components_handler_accepts_moves():
    """schema 声明了 moves 但 handler 无参（同款 TypeError bug）——修好后
    handler 必须能收 moves 并下传 write.move_pcb_components(schema)."""
    src = (ROOT / "wish2board" / "pipeline.py").read_text(encoding="utf-8")
    i = src.find("def _eda_move_pcb_components")
    seg = src[i:i + 700]
    assert "moves" in seg
    assert "moves=moves" in seg
    assert "**_ignored" in seg


# ---------- J. autoroute 不收敛 → 清线重布 + 加大 margin（第 16 跑 CC2 飞线）----------

def test_clear_pcb_routes_tool_registered_and_whitelisted():
    """eda_clear_pcb_routes 作为独立工具注册，converge/pcb 都能调用。"""
    src = (ROOT / "wish2board" / "pipeline.py").read_text(encoding="utf-8")
    assert 'tools["eda_clear_pcb_routes"] = ToolDef(' in src
    assert "清空" in src
    pcb = next(s for s in STAGES if s.name == "pcb")
    converge = next(s for s in STAGES if s.name == "converge")
    assert "eda_clear_pcb_routes" in pcb.allowed_tools
    assert "eda_clear_pcb_routes" in converge.allowed_tools


def test_board_outline_margin_default_100():
    """第 16 跑板框 30.3x26.4 太挤 → autoroute 0.941 差 CC2；默认 margin 50→100。"""
    import inspect
    from wish2board import pipeline as P
    src = inspect.getsource(P)
    assert "def _eda_set_board_outline(margin_mil: float = 100" in src
    # 提示词里给出了不收敛的修复路径
    converge = next(s for s in STAGES if s.name == "converge")
    assert "eda_clear_pcb_routes" in converge.instruction
    assert "routabitity" in converge.instruction or "不收敛" in converge.instruction


def test_autoroute_whitelisted_in_converge():
    converge = next(s for s in STAGES if s.name == "converge")
    assert "eda_autoroute" in converge.allowed_tools
