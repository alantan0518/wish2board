"""add_stub 密集引脚判定（v24，2026-12-30）契约测试。

背景（555 第 7 跑根因）：v22b 的密集检测只看「本批 stubs」——connect_pins
每次只传 2 个引脚（对端），U2(TP4056 ESOP-8, 脚距 ≈20mil) 的相邻脚分散在
不同调用里 → dense 永不触发 → 20mil 桩越过相邻脚把 VCC/BAT/CE/EP 串进
GND（NET-002 短接、网表塌缩）。修法：Python 侧按器件全部引脚几何预判
dense 并随 stub 下传；JS 侧 `s.dense === true` 强制走密集画法（10mil 桩
+ NetLabel）。
"""

from __future__ import annotations

from pathlib import Path

from wish2board.tools.session import BoardSession

JS = (Path(__file__).resolve().parents[1]
      / "wish2board" / "tools" / "js" / "add_stub.js")


def test_js_honours_python_dense_flag():
    """JS 必须接受 stub 携带的 dense 标志（否则 Python 预判白做）。"""
    src = JS.read_text(encoding="utf-8")
    assert "s.dense === true" in src
    assert "const dense = s.dense === true || others.length > 0" in src


def test_js_dense_branch_uses_short_stub_and_netlabel():
    """密集模式仍是 10mil 短桩 + NetLabel（v22b 语义不变）。"""
    src = JS.read_text(encoding="utf-8")
    assert "L_DENSE = 10" in src
    assert "addNetLabel" in src


def test_session_connect_pins_sends_dense_flag():
    """connect_pins 构造的 stub 必须带 dense 布尔字段。"""
    src = (Path(__file__).resolve().parents[1]
           / "wish2board" / "tools" / "session.py").read_text(encoding="utf-8")
    assert '"dense": _dense_a' in src
    assert '"dense": _dense_b' in src
    # 邻居判定口径：同器件内 ±25mil 有别的引脚 → 密集
    assert "<= 25" in src and "_pin_neighbors_near" in src


# ---------- v25（12-31 第 11 跑）：EP 类"side 朝本体"的端点碰撞 + 同脚判定 ----------

def test_same_pin_uses_pinnumber_not_identity():
    """对象身份（is）判定同脚在两次 get_pin_geometry 调用间永远为 False
    → 会把自己当邻居（距离 0）→ dense 恒 True / 或逻辑失真。改为按
    pinNumber+pinName 比较。"""
    src = (Path(__file__).resolve().parents[1] / "wish2board" / "tools" / "session.py").read_text(encoding="utf-8")
    assert "_same_pin" in src
    assert 'g.get("pinNumber"' in src
    assert "if g is pin:" not in src


def test_neighbor_check_includes_stub_endpoint_collision():
    """short stub 端点（按 side 外推 20mil）±30mil 内有其它引脚 → dense。
    针对 U2 EP (460,185, side=top) → 端点 (460,165) 与 VCC/CE 同水平线。"""
    src = (Path(__file__).resolve().parents[1] / "wish2board" / "tools" / "session.py").read_text(encoding="utf-8")
    assert '"top": (0, -20)' in src
    assert "<= 30" in src


def test_geom_failure_is_recorded_not_silent():
    """_geom_of 的异常不再完全静默 —— 记 dense_diag 供排查。"""
    src = (Path(__file__).resolve().parents[1] / "wish2board" / "tools" / "session.py").read_text(encoding="utf-8")
    assert "self.dense_diag" in src
    assert "except Exception as exc:" in src


def test_dense_diag_persisted_in_snapshot():
    """v25：dense_diag + dense_last 必须进 snapshot（否则排查时看不到）。"""
    src = (Path(__file__).resolve().parents[1] / "wish2board" / "tools" / "session.py").read_text(encoding="utf-8")
    assert '"dense_diag": self.dense_diag' in src
    assert '"dense_last"' in src
    assert "self.dense_last = {" in src


def test_wire_records_line_matches_dense_span():
    """wire_records 记录的短桩长度必须跟着 dense 走（10 / 20）——
    否则 finalize 的 backfill_wires 会用 20mil line 覆盖画好的 10mil 桩。"""
    src = (Path(__file__).resolve().parents[1] / "wish2board" / "tools" / "session.py").read_text(encoding="utf-8")
    assert "span = 10 if _dense else 20" in src
    # for 循环解包要带 dense
    assert "for p, done, _dense in ((p1, a_done, _dense_a), (p2, b_done, _dense_b)):" in src
