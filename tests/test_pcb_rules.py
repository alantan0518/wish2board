"""J 类 PCB 侧规则单测 —— 锁住 2 条新规则 + 62/42 统计口径。

对应规则库新增：rules/规则库v1.md J 类（PCB-001 / ASM-001），
来源为 2026 初级证书考试《DAPLink 调试器项目考试说明》。
"""

from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest
import yaml

from wish2board.config import Config, rules_search_paths
from wish2board.rules import (
    PCB_RULES,
    RULES,
    parse_normalized,
    parse_pcb,
    registered_total,
    scan_all,
    scan_pcb,
)
from wish2board.rules.report import design_catalog_total, render

ROOT = Path(__file__).resolve().parents[1]
RULES_MD = ROOT / "rules" / "规则库v1.md"
RULES_YAML = ROOT / "rules" / "rules_v1.yaml"


def good() -> dict:
    """一份完全合规的考试快照（70×40mm 板框、PWR 规则、全部锁定）。"""
    return {
        "design_rules": {
            "clearance_mil": 6, "min_width_mil": 8, "default_width_mil": 8,
            "power_rule_name": "PWR", "power_rule_width_mil": 20,
            "power_rule_min_width_mil": 8, "power_class_name": "PWR_Class",
            "power_class_nets": ["3V3", "5V", "VBUS"],
            "via_outer_mil": 24, "via_inner_mil": 12,
        },
        "tracks": [
            {"net": "3V3", "width_mil": 20, "layer": 1},
            {"net": "5V", "width_mil": 20, "layer": 1},
            {"net": "SWDIO", "width_mil": 8, "layer": 1},
        ],
        "parts": [
            {"refdes": "U7", "layer": "top", "x_mm": 35, "y_mm": 20,
             "w_mm": 8, "h_mm": 8, "rotation_deg": 0, "locked": True},
            {"refdes": "H1", "layer": "top", "x_mm": 66, "y_mm": 20,
             "w_mm": 3, "h_mm": 12, "rotation_deg": 90, "locked": True},
            {"refdes": "SCREW1", "layer": "top", "x_mm": 3, "y_mm": 37,
             "w_mm": 4, "h_mm": 4, "locked": True},
        ],
        "outline": {"w_mm": 70, "h_mm": 40, "fillet_mm": 3,
                    "origin": "bottom-left", "locked": True},
        "required_positions": {
            "H1": {"x": 66, "y": 20, "rotation": 90},
            "U7": {"x": 35, "y": 20},
            "SCREW1": {"x": 3, "y": 37},
        },
        "power_nets": ["3V3", "5V", "VBUS"],
        "expected_outline": {"w_mm": 70, "h_mm": 40,
                             "fillet_mm": 3, "origin": "bottom-left"},
    }


def snap(**overrides):
    """深拷贝合规快照并覆盖顶层字段。"""
    data = copy.deepcopy(good())
    data.update(overrides)
    return parse_pcb(data)


def hits(rule_id: str, snapshot):
    return scan_pcb(snapshot, only=[rule_id])


# ================= 统计口径（防止再出现虚标）=================

def test_catalog_is_62_rules_with_42_auto():
    text = RULES_MD.read_text(encoding="utf-8")
    rows = re.findall(
        r"^\|\s*((?:PWR|DIG|USB|DFM|TST|GND|SEL|NET|ARC|PCB|ASM)-\d+)\s*\|"
        r"[^|]*\|\s*\[([ASH])\]\s*\|\s*([EWI])\s*\|",
        text, re.M,
    )
    ids = [r[0] for r in rows]
    assert len(ids) == 62 and len(set(ids)) == 62
    assert sum(1 for r in rows if r[1] == "A") == 42
    assert sum(1 for r in rows if r[1] == "S") == 13
    assert sum(1 for r in rows if r[1] == "H") == 7
    assert ("PCB-001", "A", "E") in rows
    assert ("ASM-001", "A", "E") in rows


def test_yaml_schema_matches_catalog_and_total_helper():
    catalog = yaml.safe_load(RULES_YAML.read_text(encoding="utf-8"))["rules"]
    ids = {str(r["id"]) for r in catalog}
    assert len(catalog) == 14 and {"PCB-001", "ASM-001"} <= ids
    text = RULES_MD.read_text(encoding="utf-8")
    md_ids = set(re.findall(r"^\|\s*([A-Z]+-\d+)\s*\|", text, re.M))
    assert ids <= md_ids
    # 报告用的目录总数必须来自 md，而不是 yaml 节选的 14 条
    assert design_catalog_total(rules_search_paths(Config())) == 62


def test_registered_validators_are_34():
    """v2 增补后：32 网表侧 + 2 PCB 侧 = 34 可执行校验器。"""
    assert len(RULES) == 32
    assert set(PCB_RULES) == {"PCB-001", "ASM-001"}
    assert registered_total() == 34
    # 62 = 34 校验器 + 5 工具形态 + 23 未实现（布局/人工类）
    assert 34 + 5 + 23 == 62
    # [A] 42 = 34 校验器中 [A] 子集 + 工具形态[A] + 未实现[A]
    # （校验器已含部分 [S]/[W] 确定性子集，见 v2.py 模块说明）


def test_report_states_62_catalog_rules():
    netlist = parse_normalized({
        "parts": [{"refdes": "C1", "category": "capacitor", "params": {},
                   "pins": {"1": {"net": "3V3"}, "2": {"net": "GND"}}}],
        "nets": {"3V3": [["C1", "1"]], "GND": [["C1", "2"]]},
    })
    text = render(netlist, [], catalog_total=62)
    assert "62 条" in text


# ================= PCB-001 =================

def test_clean_snapshot_has_no_violations():
    assert scan_pcb(snap()) == []


@pytest.mark.parametrize("field,value,label", [
    ("clearance_mil", 4, "导线间距"),
    ("min_width_mil", 6, "最小线宽"),
    ("default_width_mil", 6, "默认线宽"),
    ("power_rule_width_mil", 12, "PWR 规则默认线宽"),
    ("power_rule_min_width_mil", 6, "PWR 规则最小线宽"),
    ("via_outer_mil", 20, "过孔外直径"),
    ("via_inner_mil", 10, "过孔内直径"),
])
def test_pcb001_design_rule_thresholds(field, value, label):
    data = copy.deepcopy(good())
    data["design_rules"][field] = value
    v = hits("PCB-001", parse_pcb(data))
    assert len(v) == 1 and v[0].rule_id == "PCB-001" and v[0].severity == "E"
    assert any(label in p["issue"] for p in v[0].evidence["problems"])


def test_pcb001_missing_pwr_rule_and_class():
    data = copy.deepcopy(good())
    data["design_rules"]["power_rule_name"] = ""
    data["design_rules"]["power_class_name"] = ""
    v = hits("PCB-001", parse_pcb(data))
    assert len(v) == 1
    issues = " ".join(p["issue"] for p in v[0].evidence["problems"])
    assert "PWR 的电源导线规则" in issues and "PWR_Class" in issues


def test_pcb001_power_net_missing_from_class():
    data = copy.deepcopy(good())
    data["design_rules"]["power_class_nets"] = ["3V3", "5V"]   # 漏 VBUS
    v = hits("PCB-001", parse_pcb(data))
    assert len(v) == 1
    assert any("VBUS" in p["issue"] for p in v[0].evidence["problems"])


def test_pcb001_power_track_below_8mil_is_blocking():
    data = copy.deepcopy(good())
    data["tracks"].append({"net": "3V3", "width_mil": 6, "layer": 1})
    v = hits("PCB-001", parse_pcb(data))
    assert len(v) == 1
    assert any("6mil" in p["issue"] for p in v[0].evidence["problems"])


def test_pcb001_neck_8_to_20mil_is_allowed():
    """考试明文「局部可缩到 8mil」—— 不得误判为违规。"""
    data = copy.deepcopy(good())
    data["tracks"].append({"net": "3V3", "width_mil": 12, "layer": 1})
    assert hits("PCB-001", parse_pcb(data)) == []


def test_pcb001_track_on_third_layer_is_blocking():
    data = copy.deepcopy(good())
    data["tracks"].append({"net": "3V3", "width_mil": 20, "layer": 3})
    v = hits("PCB-001", parse_pcb(data))
    assert len(v) == 1 and any("第 3 层" in p["issue"] for p in v[0].evidence["problems"])


def test_pcb001_blank_snapshot_reports_missing_rules():
    """空设计规则不能静默通过 —— 必须报「未设置」。"""
    v = hits("PCB-001", parse_pcb({}))
    assert len(v) == 1
    assert any("未设置" in p["issue"] for p in v[0].evidence["problems"])


# ================= ASM-001 =================

def test_asm001_bottom_layer_part():
    data = copy.deepcopy(good())
    data["parts"][0]["layer"] = "bottom"
    v = hits("ASM-001", parse_pcb(data))
    assert len(v) == 1 and any("U7" in p["issue"] for p in v[0].evidence["problems"])


def test_asm001_overlapping_parts():
    data = copy.deepcopy(good())
    data["parts"][1]["x_mm"] = 35     # H1 压到 U7 上
    data["parts"][1]["y_mm"] = 20
    data["required_positions"] = {}  # 只测重叠，不测坐标
    v = hits("ASM-001", parse_pcb(data))
    assert len(v) == 1 and any("重叠" in p["issue"] for p in v[0].evidence["problems"])


def test_asm001_part_outside_board():
    data = copy.deepcopy(good())
    data["parts"][0]["x_mm"] = 69    # 8mm 宽 → x1=73 > 70
    data["required_positions"] = {}
    v = hits("ASM-001", parse_pcb(data))
    assert len(v) == 1 and any("超出板框" in p["issue"] for p in v[0].evidence["problems"])


def test_asm001_wrong_required_position_and_unlocked():
    data = copy.deepcopy(good())
    data["parts"][1]["x_mm"] = 60
    data["parts"][1]["locked"] = False
    v = hits("ASM-001", parse_pcb(data))
    assert len(v) == 1
    issues = " ".join(p["issue"] for p in v[0].evidence["problems"])
    assert "X=60mm" in issues and "未锁定" in issues


def test_asm001_outline_not_locked_and_wrong_size():
    data = copy.deepcopy(good())
    data["outline"]["locked"] = False
    data["outline"]["h_mm"] = 38
    v = hits("ASM-001", parse_pcb(data))
    assert len(v) == 1
    issues = " ".join(p["issue"] for p in v[0].evidence["problems"])
    assert "板框未锁定" in issues and "高度" in issues


def test_asm001_missing_outline():
    data = copy.deepcopy(good())
    data.pop("outline")
    v = hits("ASM-001", parse_pcb(data))
    assert len(v) == 1 and any("没有板框" in p["issue"] for p in v[0].evidence["problems"])


def test_asm001_missing_required_part():
    data = copy.deepcopy(good())
    data["required_positions"]["SCREW4"] = {"x": 67, "y": 3}
    v = hits("ASM-001", parse_pcb(data))
    assert len(v) == 1 and any("找不到" in p["issue"] for p in v[0].evidence["problems"])


def test_asm001_optional_checks_can_be_disabled():
    """非考试场景：关掉锁定要求、不指定坐标/板框期望时不应误报。"""
    data = copy.deepcopy(good())
    data["required_positions"] = {}
    data["expected_outline"] = None
    data["params"] = {"require_locked": False, "require_outline_locked": False}
    data["outline"]["locked"] = False
    data["parts"][1]["locked"] = False
    assert hits("ASM-001", parse_pcb(data)) == []


# ================= 入口行为 =================

def test_scan_pcb_only_filter():
    data = copy.deepcopy(good())
    data["parts"][0]["layer"] = "bottom"
    assert [v.rule_id for v in scan_pcb(parse_pcb(data), only=["ASM-001"])] == ["ASM-001"]
    assert scan_pcb(parse_pcb(data), only=["NOPE"]) == []


def test_scan_all_without_snapshot_does_not_run_pcb_rules(monkeypatch):
    """没给 PCB 快照时，PCB 规则绝不能被虚报为已执行。"""
    def boom(_snapshot):
        raise AssertionError("PCB rules must not run without a snapshot")

    monkeypatch.setitem(PCB_RULES, "PCB-001", boom)
    netlist = parse_normalized({"parts": [], "nets": {}})
    out = scan_all(netlist)
    assert all(v.rule_id in RULES for v in out)
    # 显式给快照才执行：boom 被 scan_pcb 的兜底捕获，转成 I 级「执行出错」提示
    out2 = scan_all(netlist, pcb_snapshot=snap())
    assert any(v.rule_id == "PCB-001" and "执行出错" in v.message_cn for v in out2)


def test_violations_have_chinese_explanation_and_fix():
    data = copy.deepcopy(good())
    data["design_rules"]["clearance_mil"] = 4
    data["parts"][0]["layer"] = "bottom"
    v = scan_pcb(parse_pcb(data))
    assert {x.rule_id for x in v} == {"PCB-001", "ASM-001"}
    for x in v:
        assert x.severity == "E" and x.message_cn and x.suggested_fix
        assert x.fix_kind == "tool" and x.auto_fixable
        assert x.evidence["problems"]
