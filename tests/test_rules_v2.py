"""规则库 v2 增补测试（2026-12-30）。

锁住四件事：
  1. 注册数契约：32 条网表侧（14 v1 + 18 v2），新规则全部在表；
  2. clean 板零命中（不误杀 —— 误报会毁掉用户对引擎的信任）；
  3. broken 板 E 级命中（含 v2 新增的 PWR-005 悬空电源轨）；
  4. 每条 v2 规则的「针对性命中」：用最小构造板逐条点火，
     确保不是注册了但永远不跑的摆设。
"""

from __future__ import annotations

import json
from pathlib import Path

from wish2board.rules import RULES, load_netlist, scan
from wish2board.rules.netlist import parse_normalized

FIXTURES = Path(__file__).parent / "fixtures"

V2_RULES = [
    "PWR-003", "PWR-004", "PWR-005", "PWR-007", "PWR-008", "PWR-010",
    "DIG-002", "DIG-003", "DIG-004", "DIG-006", "DIG-008",
    "USB-002", "USB-006",
    "SEL-001", "SEL-004",
    "TST-001",
    "NET-003", "DFM-003",
]


def _part(refdes, category, value="", footprint="", lcsc="C12345",
          pins=None, params=None, **extra):
    return {
        "refdes": refdes, "category": category, "value": value,
        "footprint": footprint, "lcsc": lcsc,
        "pins": pins or {},
        "params": params or {},
        **extra,
    }


def _pin(net, electrical="passive"):
    return {"net": net, "electrical": electrical}


def _board(parts, meta=None, nets=None):
    data = {"meta": meta or {"beginner": False}, "parts": parts}
    if nets is not None:
        data["nets"] = nets
    return parse_normalized(data)


# ---------- 1. 注册契约 ----------

def test_v2_rules_all_registered():
    assert len(RULES) == 32, f"网表侧应 32 条，实际 {len(RULES)}"
    for rid in V2_RULES:
        assert rid in RULES, f"v2 规则 {rid} 未注册"


# ---------- 2. 双向不误杀 / 不漏报 ----------

def test_clean_board_zero_after_v2():
    clean = load_netlist(FIXTURES / "clean-board.json")
    violations = scan(clean)
    assert violations == [], [v.as_dict() for v in violations]


def test_broken_board_new_pwr005():
    broken = load_netlist(FIXTURES / "broken-board.json")
    hit = [v for v in scan(broken) if v.rule_id == "PWR-005"]
    assert hit and hit[0].severity == "E"
    assert "U2" in json.dumps(hit[0].evidence) or "5V" in hit[0].message_cn


# ---------- 3. v2 规则逐条点火 ----------

def test_pwr003_regulator_missing_out_cap():
    board = _board([
        _part("U3", "ic", "AMS1117-3.3", pins={
            "1": _pin("5V", "power"), "2": _pin("GND", "ground"),
            "3": _pin("3V3", "power")}),
        _part("C1", "capacitor", "10uF", pins={
            "1": _pin("5V"), "2": _pin("GND")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "PWR-003"]
    assert hit and "输出" in hit[0].message_cn


def test_pwr004_ldo_dropout_too_small():
    board = _board([
        _part("U3", "ic", "AMS1117-3.3", pins={
            "1": _pin("3V45", "power"), "3": _pin("3V3", "power"),
            "2": _pin("GND", "ground")}),
        _part("C1", "capacitor", "10uF", pins={"1": _pin("3V45"), "2": _pin("GND")}),
        _part("C2", "capacitor", "10uF", pins={"1": _pin("3V3"), "2": _pin("GND")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "PWR-004"]
    assert hit and "压差" in hit[0].message_cn


def test_pwr005_orphan_rail():
    board = _board([
        _part("U1", "ic", "MCU", pins={
            "1": _pin("3V3", "power"), "2": _pin("GND", "ground")}),
        _part("C1", "capacitor", "100nF", pins={"1": _pin("3V3"), "2": _pin("GND")}),
        _part("C2", "capacitor", "100nF", pins={"1": _pin("1V8"), "2": _pin("GND")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "PWR-005"]
    assert hit and "1V8" in hit[0].message_cn


def test_pwr007_shared_decoupling():
    board = _board([
        _part("U1", "ic", "MCU", pins={
            "1": _pin("3V3", "power"), "2": _pin("5V", "power"),
            "3": _pin("GND", "ground")}),
        # 一颗电容两端同时挂 3V3 和 5V —— 共用去耦
        _part("C1", "capacitor", "100nF", pins={"1": _pin("3V3"), "2": _pin("5V")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "PWR-007"]
    assert hit and "共用" in hit[0].message_cn


def test_pwr008_buck_missing_inductor():
    board = _board([
        _part("U3", "ic", "SY8088 BUCK", pins={
            "1": _pin("5V", "power"), "2": _pin("GND", "ground"),
            "3": _pin("3V3", "power")}),
        _part("C1", "capacitor", "10uF", pins={"1": _pin("5V"), "2": _pin("GND")}),
        _part("C2", "capacitor", "10uF", pins={"1": _pin("3V3"), "2": _pin("GND")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "PWR-008"]
    assert hit and "电感" in hit[0].message_cn


def test_pwr010_missing_bootstrap():
    board = _board([
        _part("U3", "ic", "MP1584 BUCK", pins={
            "1": _pin("5V", "power"), "2": _pin("GND", "ground"),
            "3": _pin("3V3", "power"), "4": _pin("BOOT")}),
        _part("L1", "inductor", "10uH", pins={"1": _pin("3V3"), "2": _pin("SW")}),
        _part("C1", "capacitor", "10uF", pins={"1": _pin("5V"), "2": _pin("GND")}),
        _part("C2", "capacitor", "10uF", pins={"1": _pin("3V3"), "2": _pin("GND")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "PWR-010"]
    assert hit and "BOOT" in hit[0].message_cn


def test_dig002_i2c_addr_conflict():
    board = _board([
        _part("U1", "ic", "MCU", params={"i2c_addr": "0x5A"}, pins={
            "1": _pin("3V3", "power"), "2": _pin("I2C_SDA", "bidirectional"),
            "3": _pin("I2C_SCL", "bidirectional"), "4": _pin("GND", "ground")}),
        _part("U2", "ic", "SensorA", params={"i2c_addr": "0x5A"}, pins={
            "1": _pin("3V3", "power"), "2": _pin("I2C_SDA", "bidirectional"),
            "3": _pin("GND", "ground")}),
        _part("R1", "resistor", "4.7k", pins={"1": _pin("I2C_SDA"), "2": _pin("3V3")}),
        _part("R2", "resistor", "4.7k", pins={"1": _pin("I2C_SCL"), "2": _pin("3V3")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "DIG-002"]
    assert hit and "地址冲突" in hit[0].message_cn


def test_dig003_cs_no_pullup():
    board = _board([
        _part("U1", "ic", "MCU", pins={
            "1": _pin("3V3", "power"), "4": _pin("SPI_CS", "output"),
            "5": _pin("GND", "ground")}),
        _part("U2", "ic", "Flash", pins={
            "1": _pin("SPI_CS", "input"), "2": _pin("GND", "ground"),
            "3": _pin("3V3", "power")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "DIG-003"]
    assert hit and "SPI_CS" in hit[0].message_cn


def test_dig004_onewire_no_pullup():
    board = _board([
        _part("U1", "ic", "MCU", pins={
            "1": _pin("3V3", "power"), "2": _pin("DQ", "bidirectional"),
            "3": _pin("GND", "ground")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "DIG-004"]
    assert hit and "上拉" in hit[0].message_cn


def test_dig006_boot_pin_floating():
    board = _board([
        _part("U1", "ic", "ESP32", pins={
            "1": _pin("3V3", "power"), "2": _pin(None, "input"),
            "3": _pin("GND", "ground")}),
        _part("U1", "ic", "ESP32", pins={  # 位号同名会合并失败——单独一颗即可
        })] if False else [
        _part("U1", "ic", "ESP32", pins={
            "1": _pin("3V3", "power"), "2": _pin(None, "input"),
            "3": _pin("GND", "ground")}),
    ])
    # BOOT 脚识别走引脚名：给 pin 2 一个 BOOT 名字
    board.parts[0].pins["2"].number = "BOOT"
    hit = [v for v in scan(board) if v.rule_id == "DIG-006"]
    assert hit and "悬空" in hit[0].message_cn


def test_dig008_cross_domain_uart():
    board = _board([
        _part("U1", "ic", "MCU", pins={
            "1": _pin("3V3", "power"), "2": _pin("UART_TX", "output"),
            "3": _pin("GND", "ground")}),
        _part("U2", "ic", "5V sensor", pins={
            "1": _pin("5V", "power"), "2": _pin("UART_TX", "input"),
            "3": _pin("GND", "ground")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "DIG-008"]
    assert hit and "直连" in hit[0].message_cn


def test_usb002_host_cc_missing_pullup():
    board = _board([
        _part("J1", "connector", "USB-C-16P", footprint="USB-C-SMD", pins={
            "A4": _pin("VBUS", "power"), "A5": _pin("CC1", "bidirectional"),
            "B5": _pin("CC2", "bidirectional"), "A1": _pin("GND", "ground")}),
    ], meta={"usb_role": "host", "beginner": False})
    hit = [v for v in scan(board) if v.rule_id == "USB-002"]
    assert hit and "CC" in hit[0].message_cn


def test_usb006_ldo_thermal():
    board = _board([
        _part("J1", "connector", "USB-C", footprint="USB-C-SMD", pins={
            "A4": _pin("VBUS", "power"), "A1": _pin("GND", "ground")}),
        _part("U3", "ic", "AMS1117 LDO", pins={
            "1": _pin("VBUS", "power"), "3": _pin("3V3", "power"),
            "2": _pin("GND", "ground")}),
        _part("C1", "capacitor", "10uF", pins={"1": _pin("VBUS"), "2": _pin("GND")}),
        _part("C2", "capacitor", "10uF", pins={"1": _pin("3V3"), "2": _pin("GND")}),
    ], meta={"load_ma": 500, "beginner": False})
    hit = [v for v in scan(board) if v.rule_id == "USB-006"]
    assert hit and "热" in hit[0].message_cn


def test_sel001_module_pref_ignored_without_flag():
    """未声明 prefer_module 时裸片不提示（CH32 内置 RC 是合法设计）。"""
    board = _board([
        _part("U1", "ic", "CH32V203C8T6", footprint="LQFP48", pins={
            "1": _pin("3V3", "power"), "2": _pin("GND", "ground")}),
    ])
    assert not [v for v in scan(board) if v.rule_id == "SEL-001"]


def test_sel001_module_pref_fires_with_flag():
    board = _board([
        _part("U1", "ic", "STM32F103C8T6", footprint="LQFP48", pins={
            "1": _pin("3V3", "power"), "2": _pin("GND", "ground")}),
    ], meta={"prefer_module": True, "beginner": False})
    hit = [v for v in scan(board) if v.rule_id == "SEL-001"]
    assert hit and "模组" in hit[0].message_cn


def test_sel004_package_spread():
    board = _board([
        _part("R1", "resistor", "1k", footprint="0603", pins={"1": _pin("A"), "2": _pin("B")}),
        _part("R2", "resistor", "1k", footprint="0603", pins={"1": _pin("A"), "2": _pin("B")}),
        _part("R3", "resistor", "1k", footprint="0603", pins={"1": _pin("A"), "2": _pin("B")}),
        _part("R4", "resistor", "1k", footprint="0603", pins={"1": _pin("A"), "2": _pin("B")}),
        _part("R5", "resistor", "1k", footprint="0805", pins={"1": _pin("A"), "2": _pin("B")}),
        _part("R6", "resistor", "1k", footprint="0805", pins={"1": _pin("A"), "2": _pin("B")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "SEL-004"]
    assert hit and "0603" in hit[0].message_cn


def test_tst001_no_testpoints():
    board = _board([
        _part("U1", "ic", "MCU", pins={
            "1": _pin("3V3", "power"), "2": _pin("GND", "ground")}),
    ], meta={"beginner": True})
    hit = [v for v in scan(board) if v.rule_id == "TST-001"]
    assert hit and "测试点" in hit[0].message_cn


def test_tst001_connector_counts_as_tp():
    """调试排针带 3V3/GND 脚 → 视为已有测试点，不报。"""
    board = _board([
        _part("U1", "ic", "MCU", pins={
            "1": _pin("3V3", "power"), "2": _pin("GND", "ground")}),
        _part("J2", "connector", "HDR-1x4", pins={
            "1": _pin("3V3"), "2": _pin("GND")}),
    ], meta={"beginner": True})
    assert not [v for v in scan(board) if v.rule_id == "TST-001"]


def test_net003_name_voltage_mismatch():
    board = _board([
        # 5V 器件（内置 5V 电源脚）的脚挂到了名为 3V3 的网
        _part("U2", "ic", "Driver", pins={
            "1": _pin("3V3", "power"), "2": _pin("5V", "power"),
            "3": _pin("GND", "ground")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "NET-003"]
    assert hit, "名实不符未被抓到"


def test_dfm003_odd_package_out():
    board = _board([
        _part("R1", "resistor", "1k", footprint="0603", pins={"1": _pin("A"), "2": _pin("B")}),
        _part("R2", "resistor", "1k", footprint="0603", pins={"1": _pin("A"), "2": _pin("B")}),
        _part("R3", "resistor", "1k", footprint="0603", pins={"1": _pin("A"), "2": _pin("B")}),
        _part("R4", "resistor", "1k", footprint="0603", pins={"1": _pin("A"), "2": _pin("B")}),
        _part("R9", "resistor", "1k", footprint="1206", pins={"1": _pin("A"), "2": _pin("B")}),
    ])
    hit = [v for v in scan(board) if v.rule_id == "DFM-003"]
    assert hit and "R9" in hit[0].message_cn


# ---------- 4. 辅助函数 ----------

def test_parse_component_value_prefixes():
    from wish2board.rules.engine import _parse_component_value
    assert abs(_parse_component_value("4K7") - 4700.0) < 0.1
    assert abs(_parse_component_value("100nF") - 1e-7) < 1e-12
    assert abs(_parse_component_value("10uF") - 1e-5) < 1e-12
    assert abs(_parse_component_value("1M") - 1e6) < 1.0
    # 大小写语义：M ≠ m（数量级差 10^9）
    assert _parse_component_value("1M") > 1e5
