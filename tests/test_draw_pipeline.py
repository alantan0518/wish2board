"""draw 命令（Agent 自主画工程化原理图）的确定性回归测试。

不依赖 EDA 客户端 / LLM：只验证设计意图数据、阶段链、
几何约束（短桩必须水平/垂直、栅格对齐、器件落在分区框内）
与网表审计中「NC 脚不算缺陷」的分类规则。
"""
from __future__ import annotations

import json

import pytest

from wish2board.cases import CASE_USB_AMMETER, expand_modules, get_case
from wish2board.pipeline import STAGES_DRAW
from wish2board.tools.engineer import BOX_H, BOX_W, BOX_X0, BOX_Y0, SchematicEngineer


def test_case_module_ids_unique_and_bom_verified():
    ids = [m["id"] for m in CASE_USB_AMMETER["modules"]]
    assert len(ids) == len(set(ids))
    parts = CASE_USB_AMMETER["parts"]
    for m in CASE_USB_AMMETER["modules"]:
        for b in m["bom"]:
            assert b["lcsc"] in parts, f"{m['id']}/{b['ref']} 用了未验证编号"
            # 每个位号都必须在 pin_nets 里（除非故意留作 NC 展示）
            assert b["ref"] in m["pin_nets"] or b["ref"] == "U3"


def test_expand_modules_returns_full_intent():
    mods = expand_modules(["power", "sense"])
    assert [m["id"] for m in mods] == ["power", "sense"]
    assert mods[0]["bom"] and mods[0]["pin_nets"] and mods[0]["ports"]
    assert mods[1]["pin_nets"]["U2"]["6"] == "ADC_CURRENT"


def test_expand_modules_rejects_unknown():
    with pytest.raises(ValueError, match="未知模块"):
        expand_modules(["not_exist"])


def test_case_library_available():
    r = get_case("usb_ammeter")
    assert r["ok"] is True
    assert r["case"]["title"] == "USB 简易电流表"
    assert not get_case("nope")["ok"]


def test_draw_stages_expose_new_tools():
    assert [s.name for s in STAGES_DRAW] == ["clarify", "design", "schematic"]
    allowed = {t for s in STAGES_DRAW for t in s.allowed_tools}
    assert "case_library" in allowed
    assert "eda_engineer_schematic" in allowed
    # draw 链路绝不暴露 PCB / Gerber 工具
    assert not (allowed & {"eda_autoroute", "eda_export_gerber", "eda_run_drc"})


def test_stub_end_never_diagonal():
    """翻车 #21：短桩必须严格水平/垂直，否则 WIRE_GEOMETRY_INVALID。"""
    px, py = 143.0, 717.0
    for side in ("left", "right", "top", "bottom"):
        ex, ey = SchematicEngineer._stub_end(px, py, side)
        assert ex == px or ey == py, f"{side} 产生了斜线：({px},{py})->({ex},{ey})"
        axis = ex if ey == py else ey
        assert axis % 10 == 0, f"{side} 主轴未 10mil 栅格对齐：{axis}"


def test_stub_end_side_gradient_keeps_axis():
    """同一侧多脚短桩错开 30mil 梯度后仍必须保持水平/垂直。"""
    px, py = 200.0, 560.0
    for k in range(4):
        ex, ey = SchematicEngineer._stub_end(px, py, "left", length=40 + 30 * k)
        assert ey == py and ex < px
        assert ex % 10 == 0


def test_layout_every_component_inside_its_box():
    eng = SchematicEngineer.__new__(SchematicEngineer)
    eng.log = {}
    plan = eng._layout(expand_modules(["power", "vref", "sense", "mcu"]), {})
    assert len(plan) == 22
    for item in plan:
        x0, y0 = item["box"]
        assert x0 <= item["x"] <= x0 + BOX_W
        assert y0 <= item["y"] <= y0 + BOX_H
        assert item["x"] in (x0 + 110, x0 + 350)
    assert {p["ref"] for p in plan} >= {"U3", "U2", "R5"}


def test_net_overrides_apply_to_pin_nets():
    eng = SchematicEngineer.__new__(SchematicEngineer)
    eng.log = {}
    plan = eng._layout(expand_modules(["sense"]), {"ADC_CURRENT": "I_OUT"})
    nets = {n for p in plan for n in p["pin_nets"].values()}
    assert "I_OUT" in nets and "ADC_CURRENT" not in nets


def test_netlist_audit_excludes_no_connect_pins():
    """NC 脚本来就无网名，属合规，不能被误判成「有点位没有网络」。"""
    netlist = {"text": json.dumps({
        "components": {
            "c1": {"props": {"Designator": "U1"},
                   "pinInfoMap": {"1": {"net": "3V3"}, "2": {"net": ""}}},
            "c2": {"props": {"Designator": "U3"},
                   "pinInfoMap": {"1": {"net": ""}, "2": {"net": ""}}},
        }
    })}
    audit = SchematicEngineer._netlist_audit(netlist, ["U3.1", "U3.2"])
    assert audit["pins_without_net"] == ["U1.2"]
    assert audit["nc_confirmed"] == ["U3.1", "U3.2"]
    assert audit["total_pins"] == 4
