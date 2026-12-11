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
from wish2board.tools.engineer import (CELL_PAD, FLAG_DIR, FLAG_ROT, HEADER_H,
                                       SYMBOL_BBOX, SchematicEngineer, flag_rect)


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
    mods = expand_modules([m["id"] for m in CASE_USB_AMMETER["modules"]])
    plan = eng._layout(mods, {})
    assert len(plan) == 39
    expect = [(m["layout"]["box"], b["ref"]) for m in mods for b in m["bom"]]
    for item, (box, ref) in zip(plan, expect):
        assert item["ref"] == ref
        x0, y0, w, h = box
        assert x0 <= item["x"] <= x0 + w, f"{ref} x 超出分区框"
        assert y0 <= item["y"] <= y0 + h, f"{ref} y 超出分区框"
    # 单元装不下符号时 _layout 会记警告（静默失败是翻车根源）
    assert not eng.log.get("layout_warnings"), eng.log["layout_warnings"]


def test_layout_cells_never_overlap_and_fit_symbols():
    """2026-12-09 用户反馈「元器件都重叠了」的离线回归：

    1) 同一模块内任意两颗器件的单元矩形不相交（符号本体因此不会互相压住）
    2) 每个单元宽高都装得下符号本体（SYMBOL_BBOX 为 lib_Symbol.getGeometry 实测值）
    """
    eng = SchematicEngineer.__new__(SchematicEngineer)
    eng.log = {}
    mods = expand_modules([m["id"] for m in CASE_USB_AMMETER["modules"]])
    for m in mods:
        lay = m["layout"]
        x0, y0, w, h = lay["box"]
        cw = (w - 2 * CELL_PAD) / lay["cols"]
        ch = (h - 2 * CELL_PAD - HEADER_H) / lay["rows"]
        rects: list[tuple] = []
        for b in m["bom"]:
            cell = b["cell"]
            c, r = cell[0], cell[1]
            cs = cell[2] if len(cell) > 2 else 1
            rs = cell[3] if len(cell) > 3 else 1
            rx0 = x0 + CELL_PAD + c * cw
            ry1 = y0 + h - HEADER_H - CELL_PAD - r * ch
            rects.append((b["ref"], rx0, ry1 - rs * ch, rx0 + cs * cw, ry1))
            hw, hh = SYMBOL_BBOX[b["lcsc"]]
            assert 2 * hw <= cs * cw, f"{b['ref']} 宽 {2 * hw} 装不进单元 {cs * cw:.0f}"
            assert 2 * hh <= rs * ch, f"{b['ref']} 高 {2 * hh} 装不进单元 {rs * ch:.0f}"
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                a, b2 = rects[i], rects[j]
                ox = min(a[3], b2[3]) - max(a[1], b2[1])
                oy = min(a[4], b2[4]) - max(a[2], b2[2])
                # 单元相邻时边界相接不算重叠（浮点会给出 1e-13 量级）
                assert ox <= 1e-6 or oy <= 1e-6, \
                    f"{a[0]} 与 {b2[0]} 的单元重叠（{m['id']}）"


def test_module_boxes_stay_inside_a4_content_area():
    """分区框必须落在 A4 图框内容区（y>=280 避开右下标题栏，x 留 40mil 边距）。"""
    for m in CASE_USB_AMMETER["modules"]:
        x0, y0, w, h = m["layout"]["box"]
        assert 40 <= x0 and x0 + w <= 1170 - 40, m["id"]
        assert 280 <= y0 and y0 + h <= 825 - 30, m["id"]


def test_module_boxes_do_not_overlap_each_other():
    boxes = [(m["id"], m["layout"]["box"]) for m in CASE_USB_AMMETER["modules"]]
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            (na, a), (nb, b) = boxes[i], boxes[j]
            ox = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
            oy = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
            assert ox <= 0 or oy <= 0, f"分区框 {na} 与 {nb} 重叠"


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


# ---------- 电源/地符号（NetFlag）几何：2026-12-09 隔离实测 ----------
def test_flag_rect_points_away_from_component_on_every_side():
    """符号必须沿短桩方向继续往外画，绝不能压回器件本体。

    2026-12-09 实测（run/probe-flag12-1209.py）：Power rot0=上/90=左/180=下/270=右，
    Ground 方向相反（rot0=下/90=右/180=上/270=左）。判据用「符号重心在外侧」：
    left 侧重心 x < 500，right 侧 > 500，top 侧 y > 500，bottom 侧 y < 500。
    （不用「整体越界」判据：Power 的网名文字实测会越过锚点约 5mil，
    见 docs/evidence/agent-symbols-1209/pw4.png，属 EDA 固有画法。）
    """
    for side, expect in (("left", -1), ("right", 1), ("top", 1), ("bottom", -1)):
        for kind in ("Power", "Ground"):
            rot = FLAG_ROT[side][kind]
            x0, y0, x1, y1 = flag_rect(kind, rot, 500, 500)
            if side in ("left", "right"):
                centre = (x0 + x1) / 2 - 500
            else:
                centre = (y0 + y1) / 2 - 500
            assert centre * expect > 0, (side, kind, rot, centre)


def test_flag_rect_stays_within_measured_footprint():
    """符号占位不得小于实测值（否则避让判断会漏，放出来的符号又会压叠）。"""
    for side in ("left", "right", "top", "bottom"):
        for kind, (a_lo, a_hi), (p_lo, p_hi) in (
                ("Power", (-5.0, 16.0), (-8.0, 8.0)),
                ("Ground", (-4.0, 22.0), (-12.0, 12.0))):
            rot = FLAG_ROT[side][kind]
            x0, y0, x1, y1 = flag_rect(kind, rot, 500, 500)
            along = (x1 - x0) if side in ("left", "right") else (y1 - y0)
            perp = (y1 - y0) if side in ("left", "right") else (x1 - x0)
            assert along >= (a_hi - a_lo) - 0.01, (side, kind, rot, along)
            assert perp >= (p_hi - p_lo) - 0.01, (side, kind, rot, perp)


def test_flag_rot_table_matches_measured_directions():
    """FLAG_ROT 必须与实测的 FLAG_DIR 一致：符号朝外，不朝器件。"""
    for side, out in (("left", (-1, 0)), ("right", (1, 0)), ("top", (0, 1)), ("bottom", (0, -1))):
        for kind in ("Power", "Ground"):
            assert FLAG_DIR[(kind, FLAG_ROT[side][kind])] == out, (side, kind)


# ---------- 有符号的线不再写网名（用户 2026-12-09 要求）----------
class _FakeWriter:
    """记录 add_wire 的 net 参数，用于离线验证「网名写不写进导线」。"""

    def __init__(self):
        self.wires: list[dict] = []

    def add_wire(self, project_id, schematic_name, page_name, line, net=None,
                 page_uuid=None):
        self.wires.append({"line": line, "net": net})
        return {"wireId": f"w{len(self.wires)}"}


class _FakeSession:
    project_uuid = "P"
    schematic_name = "Schematic1"
    page_name = "P1"


def _engineer_for_stub_test():
    eng = SchematicEngineer.__new__(SchematicEngineer)
    eng.log = {}
    eng.s = _FakeSession()
    return eng


def test_power_ground_pins_symbol_on_end_wire_net_by_symbol():
    """v8 语义（12-09 用户验收标准回归）：

    符号**贴在短桩端点**（视觉相连）；落了符号的脚导线**不带网名**
    （符号承载网络，图面不重复出现网名文字——probe-flag13/14 实测并网）；
    没落符号的脚导线带 net 兜底。add_wire 内部双写保证持久化。
    """
    eng = _engineer_for_stub_test()
    w = _FakeWriter()
    plan = [
        {"ref": "C1", "lcsc": "C56174830", "x": 200, "y": 600,
         "stub_room": (40, 40), "pin_nets": {"1": "3V3", "2": "GND"}},
        {"ref": "C2", "lcsc": "C56174830", "x": 400, "y": 600,
         "stub_room": (40, 40), "pin_nets": {"1": "GND", "2": "ADC_CURRENT"}},
    ]
    tables = {
        "C1": [{"pinNumber": "1", "pinName": "1", "side": "left",
                "x": 180.0, "y": 600.0, "pinId": "p1"},
               {"pinNumber": "2", "pinName": "2", "side": "right",
                "x": 220.0, "y": 600.0, "pinId": "p2"}],
        "C2": [{"pinNumber": "1", "pinName": "1", "side": "left",
                "x": 380.0, "y": 600.0, "pinId": "p3"},
               {"pinNumber": "2", "pinName": "2", "side": "right",
                "x": 420.0, "y": 600.0, "pinId": "p4"}],
    }
    placed = {"C1": {"primitiveId": "i1"}, "C2": {"primitiveId": "i2"}}
    stubs, ops, stat = eng._draw_stubs(plan, placed, tables, w, [])

    by_pin = {(s["ref"], s["pin"]): s for s in stubs}
    # 12-11 终案：Source 线一律带 net（网表权威承载）；NetFlag/NetLabel 视觉双保险
    for key, net in ((("C1", "1"), "3V3"), (("C1", "2"), "GND"),
                     (("C2", "1"), "GND")):
        s = by_pin[key]
        assert s["net_on_wire"] == net, f"{key} Source 线必须带 net"
        # 网名必须在 Flag 或 Label
        carrier = [o for o in ops if (o["kind"] in ("flag", "label"))
                   and o["net"] == net]
        assert carrier, f"{key} 网名 {net} 必须有 NetFlag/NetLabel 承载"
        if s["net_by_symbol"]:
            # 符号贴在折线终点（视觉相连）
            flag = next(o for o in ops if o["kind"] == "flag" and
                        o["tag"].startswith(f"{s['ref']}.{s['pin']}/"))
            end = s["line"][-1]
            assert (round(flag["x"]), round(flag["y"])) == (
                round(end[0]), round(end[1])), f"{key} 符号必须贴折线终点"
    # 信号脚：Source 线带 net；NetLabel 仍加（视觉+双保险）
    s = by_pin[("C2", "2")]
    assert s["net_on_wire"] == "ADC_CURRENT"
    labels = [o for o in ops if o["kind"] == "label" and o["net"] == "ADC_CURRENT"]
    assert labels, "信号网 NetLabel 仍应存在（视觉标注）"
    # 长度约束：折线总长就近（L 形两段合计 ≤60mil；点统一转 list）
    for s in stubs:
        line = [[p[0], p[1]] for p in s["line"]]
        total = sum(abs(line[i + 1][0] - line[i][0]) + abs(line[i + 1][1] - line[i][1])
                    for i in range(len(line) - 1))
        assert total <= 60, f"{s['ref']}.{s['pin']} 折线总长 {total}mil 超 60"


def test_flag_skip_falls_back_to_wire_net():
    """符号放不下（避让/防吞网失败）时导线带 net 兜底——电气永远不丢。"""
    eng = _engineer_for_stub_test()
    w = _FakeWriter()
    plan = [
        {"ref": "C1", "lcsc": "C56174830", "x": 200, "y": 600,
         "stub_room": (40, 40), "pin_nets": {"1": "3V3"}},
    ]
    tables = {
        "C1": [{"pinNumber": "1", "pinName": "1", "side": "left",
                "x": 180.0, "y": 600.0, "pinId": "p1"},
               {"pinNumber": "2", "pinName": "2", "side": "right",
                "x": 220.0, "y": 600.0, "pinId": "p2"}],
    }
    placed = {"C1": {"primitiveId": "i1"}}
    stubs, ops, stat = eng._draw_stubs(plan, placed, tables, w, [])
    s = {(x["ref"], x["pin"]): x for x in stubs}[("C1", "1")]
    # 12-11 终案：Source 线一律带 net
    assert s["net_on_wire"] == "3V3"
    flags = [o for o in ops if o["kind"] == "flag" and o["tag"].startswith("C1.1/")]
    assert flags and flags[0]["net"] == "3V3", "电源脚必须有 NetFlag 承载网名"

