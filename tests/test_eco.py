"""ECO 增量改版审计单测（选题 #1 第 3 段能力锁死）。

场景设计（模拟 PD 5V→12V 增量改版的两个分支）：
  1. 合规增量：输出级器件变更 + 新网络，锁定区（输入级/地）零 diff → 通过；
  2. 越界变更：锁定器件被改值/删除、锁定网络被改名 → 必须拦截。
"""
from __future__ import annotations

import json
from pathlib import Path

from wish2board.eco import diff_netlists, run_eco_audit
from wish2board.rules.netlist import parse_normalized


def _nl(parts: list[dict], nets: dict[str, list[tuple[str, str]]]) -> object:
    return parse_normalized({"parts": parts, "nets": nets})


def _part(ref: str, value: str = "", pins: dict[str, str] | None = None) -> dict:
    # parse_normalized 的 pins 是 dict：{"1": {"net": "..."}}
    return {"refdes": ref, "value": value,
            "pins": {n: {"net": net} for n, net in (pins or {}).items()}}


def test_increment_in_scope_locked_untouched(tmp_path: Path) -> None:
    """合规增量：只动输出级，锁定输入级/地完整保留。"""
    before = _nl(
        parts=[
            _part("J1", "TYPE-C", {"VBUS": "VBUS", "GND": "GND"}),
            _part("U1", "LDO-5V", {"IN": "VBUS", "OUT": "+5V", "GND": "GND"}),
            _part("R1", "10k", {"1": "+5V", "2": "GND"}),
        ],
        nets={"VBUS": [("J1", "VBUS"), ("U1", "IN")],
              "+5V": [("U1", "OUT"), ("R1", "1")],
              "GND": [("J1", "GND"), ("U1", "GND"), ("R1", "2")]},
    )
    after = _nl(
        parts=[
            _part("J1", "TYPE-C", {"VBUS": "VBUS", "GND": "GND"}),        # 锁定：不动
            _part("U1", "LDO-12V", {"IN": "VBUS", "OUT": "+12V", "GND": "GND"}),  # 换 LDO
            _part("R1", "10k", {"1": "+12V", "2": "GND"}),                # 改挂 12V
        ],
        nets={"VBUS": [("J1", "VBUS"), ("U1", "IN")],
              "+12V": [("U1", "OUT"), ("R1", "1")],
              "GND": [("J1", "GND"), ("U1", "GND"), ("R1", "2")]},
    )
    d = diff_netlists(before, after, locked_refs={"J1"}, locked_nets={"GND", "VBUS"})
    assert d.is_in_scope, f"锁定区不该有 diff：{d.locked_violations}"
    assert d.parts_changed["U1"]["value"] == ("LDO-5V", "LDO-12V")
    assert "+12V" in d.nets_added and "+5V" in d.nets_removed
    assert "R1" in d.pin_rewired  # 1: +5V -> +12V
    # J1 零变更（锁定的意义）
    assert "J1" not in d.parts_changed and "J1" not in d.pin_rewired


def test_out_of_scope_change_is_blocked(tmp_path: Path) -> None:
    """越界变更：锁定器件被改 / 锁定网络被删 → 必须拦截。"""
    before = _nl(
        parts=[_part("J1", "TYPE-C", {"VBUS": "VBUS", "GND": "GND"}),
               _part("U2", "MCU", {"VDD": "+5V", "GND": "GND"})],
        nets={"VBUS": [("J1", "VBUS")], "+5V": [("U2", "VDD")],
              "GND": [("J1", "GND"), ("U2", "GND")]},
    )
    after = _nl(
        parts=[_part("J1", "TYPE-C-X", {"VBUS": "VBUS", "GND": "GND"}),   # 锁定器件被改值！
               _part("U2", "MCU", {"VDD": "+3V3"})],                     # GND 脚被删！
        nets={"VBUS": [("J1", "VBUS")], "+3V3": [("U2", "VDD")]},        # GND 网被删！
    )
    d = diff_netlists(before, after, locked_refs={"J1"}, locked_nets={"GND"})
    assert not d.is_in_scope
    assert any("J1" in v for v in d.locked_violations), "锁定器件变更必须报"
    assert any("GND" in v for v in d.locked_violations), "锁定网络删除必须报"


def test_cli_eco_end_to_end(tmp_path: Path, capsys) -> None:
    """CLI 全链路：文件 → 报告 + 日志 + 退出码。"""
    before_f = tmp_path / "before.json"
    after_f = tmp_path / "after.json"
    before_f.write_text(json.dumps({
        "parts": [{"refdes": "J1", "value": "TYPE-C",
                   "pins": {"1": {"net": "VBUS"}}}],
        "nets": {"VBUS": [("J1", "1")]}}, ensure_ascii=False), encoding="utf-8")
    after_f.write_text(json.dumps({
        "parts": [{"refdes": "J1", "value": "TYPE-C",
                   "pins": {"1": {"net": "VBUS"}}},
                  {"refdes": "U9", "value": "NEW",
                   "pins": {"1": {"net": "VBUS"}}}],
        "nets": {"VBUS": [("J1", "1"), ("U9", "1")]}}, ensure_ascii=False),
        encoding="utf-8")
    out = tmp_path / "report"
    result = run_eco_audit(before_f, after_f, out, locked_refs={"J1"},
                           locked_nets={"VBUS"}, change_desc="追加一颗器件")
    assert result["ok"] and result["in_scope"]
    assert "U9" in result["parts_added"]
    # 报告与日志产物
    assert Path(result["report"]).exists()
    log = json.loads((out / "eco-log.md").read_text(encoding="utf-8"))
    assert log[-1]["change"] == "追加一颗器件"
    assert log[-1]["in_scope"] is True
