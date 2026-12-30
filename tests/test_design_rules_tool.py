"""PCB 工具 schema 契约测试（2026-12-30）：eda_set_design_rules / eda_set_board_outline。

背景（555 呼吸灯首跑暴露）：handler 写成无参 + schema 空 properties，
LLM 按描述传 clearance_mil / power_rule_name → TypeError →
PCB-001 的修复路径（建 PWR 规则 / PWR_Class）永远走不通。
锁定：schema 声明参数、handler 接收关键字、未知别名参数宽容不崩。
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import MagicMock

from wish2board.pipeline import build_tools


def _make(tmp_path: Path):
    cfg = MagicMock()
    cfg.component_whitelist = tmp_path / "wl.json"
    cfg.rules_path = None
    session = MagicMock()
    session.placed = []
    session.wires = 0
    session.no_connect_pins = []
    session.last_sch_drc = {}
    session.artifacts_dir = tmp_path
    session.project_name = "rules-board"
    session.require_project.return_value = "proj-1"
    session.ensure_session.return_value = MagicMock()
    return build_tools(cfg, MagicMock(), MagicMock(), session, tmp_path)


def test_schema_declares_parameters():
    """schema 的 properties 必须声明 5 个真实参数（不再是空对象）。"""
    with tempfile.TemporaryDirectory() as d:
        tools, _ = _make(Path(d))
        schema = tools["eda_set_design_rules"].openai_schema()
        props = schema["function"]["parameters"].get("properties", {})
        for key in ("min_track_mil", "min_clearance_mil",
                    "via_outer_mil", "via_inner_mil", "power_nets"):
            assert key in props, f"schema 缺参数 {key}"


def test_handler_accepts_keyword_arguments():
    """LLM 传参不再 TypeError（之前 run_555 实测炸点）。"""
    with tempfile.TemporaryDirectory() as d:
        tools, _ = _make(Path(d))
        w = tools["eda_set_design_rules"]
        res = w.run(min_track_mil=8, min_clearance_mil=6,
                    via_outer_mil=24, via_inner_mil=12,
                    power_nets=["VBUS", "VBAT"])
        # session mock 的 set_design_rules 返回 mock dict —— 只要没 TypeError 就算过
        assert res is not None


def test_handler_tolerates_unknown_alias_arguments():
    """LLM 臆造的别名参数（power_rule_name/rule_name/clearance_mil）不崩。"""
    with tempfile.TemporaryDirectory() as d:
        tools, _ = _make(Path(d))
        res = tools["eda_set_design_rules"].run(
            clearance_mil=6, power_rule_name="PWR", rule_name="PWR")
        assert res is not None


def test_defaults_match_exam_thresholds():
    """缺省值 = 考试阈值 8/6/24/12mil（与 PCB-001 参数一致）。"""
    import inspect
    with tempfile.TemporaryDirectory() as d:
        tools, _ = _make(Path(d))
        sig = inspect.signature(tools["eda_set_design_rules"].handler)
        assert sig.parameters["min_track_mil"].default == 8
        assert sig.parameters["min_clearance_mil"].default == 6
        assert sig.parameters["via_outer_mil"].default == 24
        assert sig.parameters["via_inner_mil"].default == 12


# ================= eda_set_board_outline（同款 bug，555 第 5 次重跑暴露）=================

def test_outline_schema_declares_margin():
    with tempfile.TemporaryDirectory() as d:
        tools, _ = _make(Path(d))
        props = tools["eda_set_board_outline"].openai_schema()["function"]["parameters"]["properties"]
        assert "margin_mil" in props


def test_outline_tolerates_width_arguments():
    """LLM 传 width_mm/height_mm/width/height → 不崩，照常画框并告知已忽略。"""
    with tempfile.TemporaryDirectory() as d:
        tools, _ = _make(Path(d))
        res1 = tools["eda_set_board_outline"].run(width_mm=40, height_mm=30)
        res2 = tools["eda_set_board_outline"].run(width=40, height=30)
        assert res1 is not None and res2 is not None
        assert "已忽略" in (res1.get("note") or "")
        assert "已忽略" in (res2.get("note") or "")


def test_outline_description_states_no_custom_size():
    """描述必须明说"不支持指定宽高"，从源头减少 LLM 臆造。"""
    with tempfile.TemporaryDirectory() as d:
        tools, _ = _make(Path(d))
        assert "不支持指定宽高" in tools["eda_set_board_outline"].description


# ================= 提示词契约：单脚单网铁律（555 第 6 次重跑暴露）=================

def test_wire_prompt_bans_anchor_pin():
    """eda_wire 描述与 schematic 阶段提示词都必须带「单脚单网/禁止万能锚点」。"""
    from wish2board.pipeline import STAGES
    with tempfile.TemporaryDirectory() as d:
        tools, _ = _make(Path(d))
        desc = tools["eda_wire"].description
        assert "单脚单网" in desc and "万能锚点" in desc
    sch = next(s for s in STAGES if s.name == "schematic")
    assert "单脚单网" in sch.instruction
    assert "万能锚点" in sch.instruction or "万能接地" in sch.instruction
