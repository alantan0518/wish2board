"""draw 命令（Agent 自主画工程化原理图）的确定性回归测试。

不依赖 EDA 客户端 / LLM：只验证设计意图数据、阶段链、
几何约束（短桩必须水平/垂直、栅格对齐、器件落在分区框内）、
网表审计中「NC 脚不算缺陷」的分类规则，以及**功能闭环硬闸门**
（每个网名≥2端点 / 电源网有源器件 / ADC 有接收脚 / USB 直通）。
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
    assert len(ids) == 6
    parts = CASE_USB_AMMETER["parts"]
    refs: set[str] = set()
    for m in CASE_USB_AMMETER["modules"]:
        for b in m["bom"]:
            assert b["lcsc"] in parts, f"{m['id']}/{b['ref']} 用了未验证编号"
            assert b["ref"] not in refs, f"位号重复：{b['ref']}"
            refs.add(b["ref"])
            # 每个位号都必须有逐脚网名映射（未用脚由工具自动打 X）
            assert b["ref"] in m["pin_nets"]


def test_expand_modules_returns_full_intent():
    mods = expand_modules(["usb_in", "sense"])
    assert [m["id"] for m in mods] == ["usb_in", "sense"]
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
    ids = [m["id"] for m in CASE_USB_AMMETER["modules"]]
    plan = eng._layout(expand_modules(ids), {})
    assert len(plan) == 39
    for item in plan:
        x0, y0 = item["box"]
        assert x0 <= item["x"] <= x0 + BOX_W
        assert y0 <= item["y"] <= y0 + BOX_H
        assert item["x"] in (x0 + 50, x0 + 145, x0 + 240)
    assert {p["ref"] for p in plan} >= {"J1", "J2", "U1", "U4", "R5"}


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


def test_case_intent_every_net_has_two_endpoints():
    """意图层闭环：任何网名都不能只出现在一个引脚上（杜绝单点网名凑图）。"""
    eps: dict[str, list[str]] = {}
    for m in CASE_USB_AMMETER["modules"]:
        for ref, pins in m["pin_nets"].items():
            for pin_no, net in pins.items():
                eps.setdefault(net, []).append(f"{ref}.{pin_no}")
    single = {n: v for n, v in eps.items() if len(v) < 2}
    assert not single, f"单点网名（功能不闭环）：{single}"
    rules = CASE_USB_AMMETER["closure"]
    for net, pin in rules["power_sources"].items():
        assert pin in eps[net], f"电源网 {net} 缺少源脚 {pin}"
    for net, pin in rules["adc_sinks"].items():
        assert pin in eps[net], f"ADC 网 {net} 缺少接收脚 {pin}"
    for net, refs in rules["usb_through"].items():
        hit = [r for r in refs if any(e.startswith(r + ".") for e in eps[net])]
        assert hit == refs, f"USB 直通网 {net} 未同时连接 {refs}"


def test_closure_audit_accepts_real_loop_and_rejects_broken_one():
    rules = {"min_endpoints": 2,
             "power_sources": {"3V3": "U1.5"},
             "adc_sinks": {"ADC_CURRENT": "U4.11"},
             "usb_through": {"USB_D+": ["J1", "J2"]}}
    good = {"by_component": {
        "U1": {"5": "3V3"}, "C3": {"1": "3V3"},
        "U2": {"6": "ADC_CURRENT"}, "U4": {"11": "ADC_CURRENT"},
        "J1": {"A6": "USB_D+"}, "J2": {"3": "USB_D+"},
    }}
    r = SchematicEngineer._closure_audit(good, rules)
    assert r["ok"] is True, r["violations"]
    assert r["net_endpoints"]["3V3"] == 2

    broken = {"by_component": {
        "U1": {"5": "3V3"},                       # 3V3 只剩 1 个端点
        "U2": {"6": "ADC_CURRENT"},               # ADC 无 MCU 接收脚
        "J1": {"A6": "USB_D+"},                  # 无输出连接器
    }}
    bad = SchematicEngineer._closure_audit(broken, rules)
    assert bad["ok"] is False
    kinds = {c["kind"] for c in bad["checks"] if not c["ok"]}
    assert kinds == {"endpoints", "adc_sink", "usb_through"}
    assert any("只有 1 个端点" in v for v in bad["violations"])
