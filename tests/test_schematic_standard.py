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
    """翻车 #14：一行 10 颗会推到 x=1820 超出 A4；改每行 5 颗后 x<=920。"""
    import wish2board.tools.session as mod
    src = Path(mod.__file__).read_text(encoding="utf-8")
    assert "row, col = divmod(n, 5)" in src
    # 第 12 颗：row=2, col=1 → x=380
    n = 12
    row, col = divmod(n, 5)
    assert 200 + col * 180 <= 920
    assert row == 2


def test_l_wire_midpoint_is_grid_aligned():
    """翻车 #15：(235+360)/2=297.5 会触发 NETOBJECTONGRID，须对齐 10mil。"""
    s, w = _session()
    s._pin_point = MagicMock(side_effect=[
        {"x": 235, "y": 165, "pinNumber": "8"},
        {"x": 360, "y": 150, "pinNumber": "1"},
    ])
    r = s.connect_pins("U1", "VCC", "R1", "1", "VBUS_5V")
    line = r["line"]
    assert line[1][0] % 10 == 0, f"拐点未对齐栅格: {line[1][0]}"
    assert line[2][0] == line[1][0]
    assert s.used_pins == {("U1", "8"), ("R1", "1")}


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
