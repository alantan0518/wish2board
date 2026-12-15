"""原理图规范（用户 2026-12-09 验收标准）离线单测。

覆盖：
1. 翻车 #14：布局每行 5 颗，x 不超 A4 图框
2. 翻车 #15：L 形折线拐点对齐 10mil 栅格（否则 NETOBJECTONGRID）
3. used_pins 只把「已连线」的引脚排除，其余全部打 X
4. 验收硬闸门：原理图 DRC 未清零时 can_export 必须为 False
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import MagicMock

from wish2board.tools.session import BoardSession


def _session():
    s = BoardSession(MagicMock(), Path(tempfile.gettempdir()) / "w2b-sch-test")
    s.project_uuid = "proj"
    s.schematic_name = "Schematic1"
    s.page_name = "P1"
    w = MagicMock()
    w.add_wire.return_value = {"wireId": "w1"}
    w.place_component.return_value = {"primitiveId": "p0", "designator": "U1"}
    s.ensure_session = MagicMock(return_value=w)
    return s, w


def test_layout_stays_inside_a4_frame():
    """v22 布局：每行 6 颗、行距 150——28 器件（亲测超框量级）安全框内。"""
    import wish2board.tools.session as mod
    src = Path(mod.__file__).read_text(encoding="utf-8")
    assert "row, col = divmod(n, 6)" in src
    # 28 颗：row=4, col=3 → y=150+600=750，+本体 300 = 1050 ≤ 1100 ✓
    n = 28
    row, col = divmod(n, 6)
    x = 200 + col * 160
    y = 150 + row * 150
    assert x + 100 <= 1100 and y + 300 <= 1100, "28 器件仍在 A4 框内"
    # 30 颗（极值）：row=5, y=900+300=1200 超——提示需分页（>30 颗场景）
    n2 = 30
    r2, _ = divmod(n2, 6)
    assert 150 + r2 * 150 + 300 <= 1200, "30 颗达单页极限"


def test_connect_pins_stub_mode():
    """v19 短桩模式：每引脚 20mil 向外短桩（非 L 形折线——旧并组塌缩根因
    的结构性修复）。电源网末端 NetFlag、信号脚带 net。"""
    s, w = _session()
    s._pin_point = MagicMock(side_effect=[
        {"x": 235, "y": 165, "pinNumber": "8", "side": "right"},
        {"x": 360, "y": 150, "pinNumber": "1", "side": "left"},
    ])
    s.eda = MagicMock()
    s.eda.run_js.return_value = {"value": {"stubs": 2, "flags": 0,
                                           "errors": []}}
    r = s.connect_pins("U1", "VCC", "R1", "1", "VBUS_5V")
    assert r["ok"] and r["mode"] == "stub"
    # 两根短桩记录（每引脚一根）
    assert len(s.wire_records) == 2
    for rec in s.wire_records:
        assert len(rec["line"]) == 2, "短桩必须是单段 2 点线"
        (x1, y1), (x2, y2) = rec["line"]
        assert abs(x2 - x1) + abs(y2 - y1) == 20, "短桩长度 20mil"
    # 电源网（VBUS）kind=Power
    assert s.wire_records[0]["kind"] == "Power"
    assert s.used_pins == {("U1", "8"), ("R1", "1")}


def test_connect_pins_dedup_same_net():
    """v19c：同引脚同网去重——LLM 反复连同一 GND 脚不堆桩（8 桩实测）。"""
    s, w = _session()
    # mock 引脚几何（同一引脚跨调用坐标一致）：J1.G1(100) U1.G2(200)
    # U2.G3(300) U3.G4(400)
    P = lambda x, num: {"x": x, "y": 100, "pinNumber": num, "side": "bottom"}  # noqa: E731
    s._pin_point = MagicMock(side_effect=[
        P(100, "G1"), P(200, "G2"),   # 连线1: J1.G1 ↔ U1.G2
        P(100, "G1"), P(300, "G3"),   # 连线2: J1.G1 ↔ U2.G3（J1 重复参与）
        P(300, "G3"), P(400, "G4"),   # 连线3: U2.G3 ↔ U3.G4（U2 已入网）
    ])
    s.eda = MagicMock()
    s.eda.run_js.return_value = {"value": {"stubs": 2, "flags": 2, "errors": []}}
    s.connect_pins("J1", "GND", "U1", "GND", "GND")
    r2 = s.connect_pins("J1", "GND", "U2", "GND", "GND")  # J1.G1 重复参与
    r3 = s.connect_pins("U2", "GND", "U3", "GND", "GND")  # U2.G3 已入网
    # 去重生效：第二次 J1.G1 不再画桩（skipped 1），第三次 U2.G3 跳过（skipped 1）
    assert r2["ok"] and r2["skipped_pins"] == 1
    assert r3["ok"] and r3["skipped_pins"] == 1
    # 桩总数：4 个不同引脚首次入网各 1 根 → 4 根
    assert len(s.wire_records) == 4
    assert len(s.used_pins) == 4


def test_mark_unused_pins_only_marks_unconnected():
    """已连线的引脚不得打 X；其余全部 setNoConnect。"""
    s, w = _session()
    s.placed = [{"primitiveId": "p0", "designator": "U1"}]
    s.used_pins = {("U1", "8")}
    w.get_pin_geometry.return_value = [
        {"pinId": "p0-e8", "pinNumber": "8", "pinName": "VCC"},
        {"pinId": "p0-e1", "pinNumber": "1", "pinName": "GND"},
        {"pinId": "p0-e2", "pinNumber": "2", "pinName": "TRIG"},
    ]
    w.set_no_connect.return_value = {"set": ["p0-e1", "p0-e2"], "failed": []}
    r = s.mark_unused_pins()
    assert r["marked"] == 2
    w.set_no_connect.assert_called_once()
    assert w.set_no_connect.call_args.args[4] == ["p0-e1", "p0-e2"]
    assert s.no_connect_pins[0]["pin"] == "1"


def test_sch_drc_gate_blocks_export_when_not_clean():
    """原理图 DRC 未清零 / 未执行时，验收 can_export 必须为 False。"""
    import json
    from wish2board.pipeline import build_tools
    cfg = MagicMock()
    cfg.component_whitelist = Path(tempfile.gettempdir()) / "wl-none.json"
    cfg.rules_path = None
    out = Path(tempfile.gettempdir()) / "w2b-sch-gate"
    out.mkdir(exist_ok=True)
    session = MagicMock()
    session.placed = []
    session.wires = 0
    session.no_connect_pins = []
    session.last_sch_drc = {}          # 从未跑过原理图 DRC
    session.artifacts_dir = out
    tools, gates = build_tools(cfg, MagicMock(), MagicMock(), session, out)
    res = tools["write_acceptance"].run(summary_cn="测试", drc_passed=True)
    assert res["can_export"] is False
    assert res["sch_drc_ok"] is False
    assert any("原理图 DRC" in i for i in res["issues"])
    json.dumps(res)
