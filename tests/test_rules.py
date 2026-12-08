"""规则引擎测试。

验证两件事：
    1. 有病的板子必须被抓出来（不漏报）
    2. 健康的板子不能被误报（不误杀）—— 误报会让用户对整个 Agent 失去信任
"""

from __future__ import annotations

from pathlib import Path

import pytest

from wish2board.rules import RULES, load_netlist, scan, summary
from wish2board.rules.netlist import parse_normalized

FIXTURES = Path(__file__).parent / "fixtures"
BROKEN = FIXTURES / "broken-board.json"
CLEAN = FIXTURES / "clean-board.json"


@pytest.fixture(scope="module")
def broken():
    return load_netlist(BROKEN)


@pytest.fixture(scope="module")
def clean():
    return load_netlist(CLEAN)


# ---------- 基础 ----------

def test_rules_registered():
    """至少注册了首批高价值规则。"""
    assert len(RULES) >= 10
    for rid in ("NET-001", "NET-002", "PWR-001", "USB-001", "DFM-002"):
        assert rid in RULES, f"缺少关键规则 {rid}"


def test_load_netlist(broken):
    stats = broken.stats()
    assert stats["parts"] == 5
    assert stats["nets"] >= 10


# ---------- 健康板：不得误报 ----------

def test_clean_board_no_blocking(clean):
    violations = scan(clean)
    s = summary(violations)
    assert s["blocking"] == 0, (
        f"健康板被误报阻断：{[v.rule_id for v in violations if v.severity == 'E']}"
    )
    assert s["can_export"] is True


def test_clean_board_zero_violations(clean):
    """健康板应当 0 命中（含警告）——这是"不误杀"的硬标准。"""
    violations = scan(clean)
    assert violations == [], [v.as_dict() for v in violations]


# ---------- 病板：必须抓出 ----------

def test_broken_board_has_blocking(broken):
    violations = scan(broken)
    s = summary(violations)
    assert s["blocking"] > 0
    assert s["can_export"] is False


@pytest.mark.parametrize(
    "rule_id,reason",
    [
        ("NET-001", "VBUS/CC1/CC2/NRST 均为单端悬空网络"),
        ("NET-004", "U1 引脚 12 电源脚悬空未接"),
        ("PWR-001", "U2 的 5V 网络没有去耦电容"),
        ("PWR-002", "全板只有 100nF，缺 ≥10µF bulk 电容"),
        ("PWR-011", "D1 直连 5V 无限流电阻"),
        ("DIG-001", "I2C_SDA / I2C_SCL 无上拉电阻"),
        ("DIG-005", "NRST 无上拉电阻"),
        ("USB-001", "Type-C CC1/CC2 缺 5.1k 下拉（经典翻车点）"),
        ("DFM-002", "U2 缺立创编号，BOM 无法下单"),
        ("DFM-001", "C1 用 0402 封装，手焊易立碑"),
        ("SEL-002", "C1 耐压 6.3V < 5V×1.5=7.5V"),
    ],
)
def test_each_rule_fires(broken, rule_id, reason):
    hit = [v for v in scan(broken) if v.rule_id == rule_id]
    assert hit, f"规则 {rule_id} 未命中（预期：{reason}）"
    assert hit[0].message_cn, f"{rule_id} 缺少中文说明"


def test_net002_no_false_short(broken):
    """病板里并未故意做电源-地短接，NET-002 不应误报。"""
    assert not [v for v in scan(broken) if v.rule_id == "NET-002"]


def test_net002_catches_real_short():
    """构造真正的电源-地短接：同一网络上既有 power 脚又有 ground 脚。"""
    data = {
        "meta": {},
        "parts": [
            {
                "refdes": "U1", "value": "X", "footprint": "", "lcsc": "C1", "category": "ic",
                "pins": {
                    "1": {"net": "SHORTED", "electrical": "power"},
                    "2": {"net": "SHORTED", "electrical": "ground"},
                },
            }
        ],
        "nets": {"SHORTED": [["U1", "1"], ["U1", "2"]]},
    }
    netlist = parse_normalized(data)
    hit = [v for v in scan(netlist) if v.rule_id == "NET-002"]
    assert hit, "电源-地短接未被 NET-002 抓到"
    assert hit[0].severity == "E"
    assert hit[0].evidence.get("blocked_export") is True


# ---------- 报告可读性 ----------

def test_messages_explain_consequence(broken):
    """每条命中都必须说明后果（教学属性），而不是只报术语。"""
    keywords = ("烧", "不通", "废", "死机", "复位", "无法", "不会", "焊", "冒烟", "击穿", "黑盒", "绕")
    for v in scan(broken):
        assert any(k in v.message_cn for k in keywords), (
            f"{v.rule_id} 的说明未包含后果描述：{v.message_cn}"
        )


def test_scan_subset(broken):
    """--rules 子集过滤必须生效（供 CI 与单规则调试）。"""
    only = scan(broken, only=["USB-001"])
    assert only and all(v.rule_id == "USB-001" for v in only)


def test_robust_against_bad_rule(broken, monkeypatch):
    """单条规则抛异常不得拖垮整个校验（容错铁律）。"""
    from wish2board.rules import engine

    def boom(netlist):
        raise ValueError("故意炸掉")

    monkeypatch.setitem(engine.RULES, "PWR-001", boom)
    violations = scan(broken)
    info = [v for v in violations if v.rule_id == "PWR-001"]
    assert info and info[0].severity == "I"
    assert "执行出错" in info[0].message_cn
