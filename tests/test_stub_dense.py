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
