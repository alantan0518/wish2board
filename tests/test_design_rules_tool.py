"""eda_set_design_rules 工具 schema 契约测试（2026-12-30）。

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
