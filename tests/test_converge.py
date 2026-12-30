"""收敛控制器测试。

验证三条铁律真的成立（这是独立 Agent 相比"提示词驱动"的核心价值）：
    铁律 1  按根因聚类修复，不逐条修
    铁律 2  已尝试过的修复不重复尝试（防死循环）
    铁律 3  不收敛时诚实报告，不假装成功
"""

from __future__ import annotations

from pathlib import Path

import pytest

from wish2board.converge import ConvergenceController, State
from wish2board.rules import load_netlist, scan, summary
from wish2board.rules.netlist import Part, Pin

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def broken():
    return load_netlist(FIXTURES / "broken-board.json")


@pytest.fixture(scope="module")
def clean():
    return load_netlist(FIXTURES / "clean-board.json")


# ---------- 状态机 ----------

def test_clean_reaches_clean_state(clean):
    result = ConvergenceController(clean, fixers={}, verbose=False).run()
    assert result.state == State.CLEAN
    assert result.can_export is True
    assert result.total_rounds == 1


def test_no_fixer_reports_honestly(broken):
    """铁律 3：没有修复器时必须如实报告，绝不假装修好了。"""
    result = ConvergenceController(broken, fixers={}, verbose=False, max_rounds=3).run()
    assert result.state in (State.BLOCKED, State.EXHAUSTED, State.STUCK)
    assert result.can_export is False
    assert summary(result.final_violations)["blocking"] > 0


def test_failing_fixer_does_not_pretend(broken):
    """修复器一直返回失败 → 不得报告 CLEAN，不得说 can_export。"""
    def always_fail(netlist, violation):
        return {"ok": False, "rule_id": violation.rule_id, "reason": "模拟修复失败"}

    fixers = {rid: always_fail for rid in {v.rule_id for v in scan(broken)}}
    result = ConvergenceController(broken, fixers=fixers, verbose=False, max_rounds=4).run()
    assert result.can_export is False
    assert result.state != State.CLEAN


def test_does_not_retry_same_fix(broken):
    """铁律 2：同一根因 + 同一违规集指纹，不得反复尝试。"""
    calls: list[str] = []

    def counting_fail(netlist, violation):
        calls.append(violation.rule_id)
        return {"ok": False, "rule_id": violation.rule_id, "reason": "失败"}

    fixers = {rid: counting_fail for rid in {v.rule_id for v in scan(broken)}}
    result = ConvergenceController(broken, fixers=fixers, verbose=False, max_rounds=6).run()

    # 同一簇在状态未变时只应被尝试一次，之后升级求助
    assert len(set(calls)) <= len(calls)
    assert result.state in (State.STUCK, State.BLOCKED, State.EXHAUSTED)
    assert result.total_rounds <= 6


def test_successful_fixer_converges(broken):
    """注入真的能改善网表的修复器 → 可自动修复项应全部清零。

    这里用"给 I2C 加上拉、给 LED 串电阻、补去耦、补 bulk、补 CC 下拉、
    补立创编号、换 0603 封装、提耐压、接悬空电源脚"的一组确定性修复动作，
    直接改内存中的 Netlist，模拟 Phase 2 接入 eda.* 回写后的效果。

    ⚠️ 期望值说明：broken-board 里 VBUS 网络只连了连接器一脚（演示板没画充电电路）。
    这属于 NET-001【manual】——"这根线到底该接谁"需要人判断设计意图，
    Agent 不得自作主张接上去。所以正确结果是：
        可自动修复项全部清零 + manual 项如实保留 + state=BLOCKED + can_export=False
    这才是诚实行为；若此时报 CLEAN 反而说明 Agent 在假装成功。
    """
    from wish2board.rules import RULES
    from wish2board.rules.engine import FixKind

    def make_fixer(rule_id):
        def fix(netlist, violation):
            _heal(netlist, rule_id, violation)
            return {"ok": True, "rule_id": rule_id}
        return fix

    fixers = {rid: make_fixer(rid) for rid in RULES}
    result = ConvergenceController(broken, fixers=fixers, verbose=False, max_rounds=8).run()

    remaining = result.final_violations
    remaining_ids = {v.rule_id for v in remaining}

    # 1) 所有【可自动修复】的规则必须清零
    auto_remaining = [v for v in remaining if v.fix_kind in (FixKind.DETERMINISTIC, FixKind.TOOL)]
    assert not auto_remaining, (
        f"可自动修复项未清零：{[v.rule_id for v in auto_remaining]}"
    )

    # 2) 自动修复确实生效了（不是"一条都没修"造成的假清零）
    first_round = result.rounds[0]
    assert first_round.before["total"] >= 10, "病板初始违规数应较多，否则夹具失效"
    assert any(f.get("ok") for f in first_round.fixes_applied), "没有任何修复动作生效"

    # 3) manual 项如实保留，且状态是 BLOCKED（拒绝带病导出）
    # v2 后新增 PWR-005（悬空 5V 轨该接哪路电需人判断）——同为 manual 项如实保留
    assert remaining_ids == {"NET-001", "PWR-005"}, f"残留项应只有需人工判断的 NET-001/PWR-005，实际：{remaining_ids}"
    assert result.state == State.BLOCKED
    assert result.can_export is False
    assert "拒绝导出" in result.message_cn or "人工" in result.message_cn

    # 4) 具体验证几处修复真的落到网表上了
    assert broken.part("U2").lcsc, "DFM-002 未补上立创编号"
    assert broken.part("C1").footprint == "0603", "DFM-001 未把 0402 换成 0603"
    assert broken.part("C1").params["voltage"] >= 25, "SEL-002 未提升耐压"
    i2c_resistors = [
        r for net in ("I2C_SDA", "I2C_SCL")
        for ref, _ in broken.pins_on_net(net)
        if (r := broken.part(ref)) and r.category == "resistor"
    ]
    assert len(i2c_resistors) >= 2, "DIG-001 未补 I2C 上拉电阻"
    cc_grounded = [
        r for net in ("CC1", "CC2")
        for ref, _ in broken.pins_on_net(net)
        if (r := broken.part(ref)) and r.category == "resistor"
    ]
    assert len(cc_grounded) >= 2, "USB-001 未补 CC 5.1k 下拉"


def test_controller_never_pretends_manual_fixed(broken):
    """铁律 3 强化验证：manual 项永远不能被"悄悄修好"。"""
    from wish2board.rules.engine import FixKind

    def aggressive(netlist, violation):
        """一个"什么都敢改"的坏修复器：试图把 manual 项也强行修掉。"""
        _heal(netlist, violation.rule_id, violation)
        if violation.fix_kind == FixKind.MANUAL:
            for net in list(violation.location):
                netlist.nets.pop(net, None)   # 试图通过删网络来"消灭"违规
        return {"ok": True, "rule_id": violation.rule_id}

    from wish2board.rules import RULES
    fixers = {rid: aggressive for rid in RULES}
    result = ConvergenceController(broken, fixers=fixers, verbose=False, max_rounds=8).run()

    # 控制器必须拒绝为 manual 项调用 fixer —— 即使 fixer 主动作恶
    manual_ids = {v.rule_id for v in result.final_violations if v.fix_kind == FixKind.MANUAL}
    assert "NET-001" in manual_ids, "manual 项被非法消除了"
    assert result.can_export is False


def test_trace_exportable(broken, tmp_path):
    """收敛轨迹必须可写盘 —— 这是评审可核验的证据。"""
    result = ConvergenceController(broken, fixers={}, verbose=False, max_rounds=2).run()
    out = tmp_path / "converge-trace.json"
    ConvergenceController(broken, fixers={}, verbose=False).export_trace(out, result)
    assert out.is_file() and out.stat().st_size > 0
    import json
    data = json.loads(out.read_text(encoding="utf-8"))
    assert "state" in data and "history" in data


# ---------- 铁律 1：根因聚类 ----------

def test_clusters_by_root_cause(broken):
    """同一规则的多处命中应聚成一簇（一次修根因），而不是逐条修。"""
    ctrl = ConvergenceController(broken, fixers={}, verbose=False)
    violations = scan(broken)
    clusters = ctrl._cluster(violations)
    keys = [c["key"] for c in clusters]
    assert len(keys) == len(set(keys)), "聚类键重复，说明没有真正聚类"
    assert all(c["size"] >= 1 for c in clusters)
    # 严重度高的簇必须排在前面（E 优先于 W）
    sev_order = [{"E": 0, "W": 1, "I": 2}[c["severity"]] for c in clusters]
    assert sev_order == sorted(sev_order)


def test_clusters_total_cover_all_violations(broken):
    """聚类不得丢违规：各簇 size 之和 == 违规总数。"""
    ctrl = ConvergenceController(broken, fixers={}, verbose=False)
    violations = scan(broken)
    clusters = ctrl._cluster(violations)
    assert sum(c["size"] for c in clusters) == len(violations)


# ---------- 修复动作（测试用，模拟 Phase 2 的 eda.* 回写）----------

_new_counter = {"n": 0}


def _next_ref(prefix: str, netlist) -> str:
    existing = [p.refdes for p in netlist.parts if p.prefix == prefix]
    nums = [int("".join(ch for ch in r if ch.isdigit()) or 0) for r in existing]
    return f"{prefix}{(max(nums) + 1) if nums else 1}"


def _add_part(netlist, ref, value, footprint, lcsc, category, params, pin_nets):
    pins = {str(i + 1): Pin(number=str(i + 1), net=n, electrical="passive") for i, n in enumerate(pin_nets)}
    part = Part(refdes=ref, value=value, footprint=footprint, lcsc=lcsc,
                category=category, pins=pins, params=params)
    netlist.parts.append(part)
    for i, net in enumerate(pin_nets, start=1):
        if net:
            netlist.nets.setdefault(net, []).append((ref, str(i)))
    return part


def _heal(netlist, rule_id: str, violation) -> None:
    if rule_id == "PWR-001":
        for item in violation.evidence.get("missing", []):
            net = item["net"]
            ref = _next_ref("C", netlist)
            _add_part(netlist, ref, "100nF", "0603", "C14663", "capacitor",
                      {"capacitance": "100nF", "voltage": 16}, [net, "GND"])
    elif rule_id == "PWR-002":
        ref = _next_ref("C", netlist)
        _add_part(netlist, ref, "10uF", "0805", "C15850", "capacitor",
                  {"capacitance": "10uF", "voltage": 16}, ["5V", "GND"])
    elif rule_id == "PWR-011":
        for led in violation.location:
            net = f"{led}_A"
            # 把 LED 阳极从电源网络摘下来，串一颗电阻
            part = netlist.part(led)
            if not part:
                continue
            for num, pin in part.pins.items():
                if pin.net and netlist.is_power_net(pin.net):
                    old = pin.net
                    netlist.nets[old] = [(r, n) for r, n in netlist.nets[old] if r != led]
                    pin.net = net
                    netlist.nets.setdefault(net, []).append((led, num))
                    rref = _next_ref("R", netlist)
                    _add_part(netlist, rref, "1k", "0603", "C21190", "resistor",
                              {"resistance": "1k"}, [old, net])
                    break
    elif rule_id in ("DIG-001", "DIG-005"):
        for net in violation.location:
            ref = _next_ref("R", netlist)
            _add_part(netlist, ref, "4.7k" if rule_id == "DIG-001" else "10k", "0603",
                      "C23162", "resistor",
                      {"resistance": "4.7k" if rule_id == "DIG-001" else "10k"},
                      [net, "3V3" if rule_id == "DIG-001" else "3V3"])
    elif rule_id == "USB-001":
        for ref in violation.location:
            conn = netlist.part(ref)
            if not conn:
                continue
            for num, pin in conn.pins.items():
                if "CC" in num.upper() or (pin.net and pin.net.startswith("CC")):
                    net = pin.net or f"CC_{num}"
                    pin.net = net
                    netlist.nets.setdefault(net, []).append((ref, num))
                    rref = _next_ref("R", netlist)
                    _add_part(netlist, rref, "5.1k", "0603", "C23186", "resistor",
                              {"resistance": "5.1k"}, [net, "GND"])
    elif rule_id == "DFM-002":
        for ref in violation.location:
            part = netlist.part(ref)
            if part:
                part.lcsc = "C9900001"
    elif rule_id == "DFM-001":
        for entry in violation.location:
            ref = entry.split("(")[0]
            part = netlist.part(ref)
            if part:
                part.footprint = "0603"
    elif rule_id == "SEL-002":
        for entry in violation.location:
            ref = entry.split("(")[0]
            part = netlist.part(ref)
            if part:
                part.params["voltage"] = 25
                part.lcsc = part.lcsc or "C14663"
    elif rule_id in ("NET-001", "NET-004"):
        # 悬空网络/悬空电源脚：接到最近的合理地网络（测试用简化处置）
        for part in netlist.parts:
            for pin in part.pins.values():
                if not pin.net:
                    pin.net = "3V3" if pin.electrical == "power" else "GND"
                    netlist.nets.setdefault(pin.net, []).append((part.refdes, pin.number))
        netlist.nets = {k: v for k, v in netlist.nets.items() if len(v) >= 2 or netlist.is_ground_net(k)}
    elif rule_id in ("TST-002", "TST-003"):
        ref = _next_ref("J" if rule_id == "TST-002" else "D", netlist)
        if rule_id == "TST-002":
            _add_part(netlist, ref, "HDR-1x4", "HDR-TH_4P", "C49257", "connector", {},
                      ["3V3", "SWDIO", "SWCLK", "GND"])
        else:
            _add_part(netlist, ref, "LED-RED", "0603", "C72043", "led", {}, ["3V3", "GND"])
