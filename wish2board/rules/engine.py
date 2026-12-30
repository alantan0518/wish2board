"""规则引擎 —— 确定性校验器，不走 LLM。

为什么必须是确定性代码而不是让 LLM 检查：
    - 可复现：同样输入必同样输出（对应官方"不得用预设假结果代替实际运行"）
    - 快：设计目录 62 条规则毫秒级跑完，不烧 token
    - 可测试：能写单元测试，评审能验证
    - 可信：用 LLM 检查 LLM 的产出 = 用不可靠验证不可靠

本模块实现"设计后"的 H 类网表核验 + A 类电源完整性等高价值规则。
每条规则 = 一个返回 list[Violation] 的纯函数，注册到 RULES 表。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .netlist import GROUND_NET_HINTS, Netlist, Part


class FixKind:
    """修复方式三分类 —— 决定收敛控制器如何处置一条命中。

    deterministic  纯规则级确定性修复，引擎直接改网表（补去耦电容、串限流电阻）
    tool           需回调工具层（lib.* 实查立创编号 / eda.* 连线回写），Agent 能做但
                   不是纯本地计算
    manual         需人判断设计意图（如"这根线到底该接到谁"），Agent 不得自作主张，
                   必须升级求助用户并如实写进报告

    只有 manual 永不自动修复；deterministic 与 tool 都会派发给已注册的 fixer。
    """

    DETERMINISTIC = "deterministic"
    TOOL = "tool"
    MANUAL = "manual"


@dataclass
class Violation:
    """一条规则命中。"""

    rule_id: str
    severity: str                 # E 阻断 / W 警告 / I 提示
    message_cn: str               # 给小白看的"人话"，必须说后果不说术语
    location: list[str] = field(default_factory=list)   # 涉事位号/网络
    evidence: dict[str, Any] = field(default_factory=dict)
    suggested_fix: str = ""
    fix_kind: str = FixKind.MANUAL
    auto_fixable: bool = False    # 兼容字段：由 fix_kind 派生，勿直接赋值

    def __post_init__(self) -> None:
        # auto_fixable 始终与 fix_kind 保持一致，避免两处声明互相矛盾
        self.auto_fixable = self.fix_kind in (FixKind.DETERMINISTIC, FixKind.TOOL)

    @property
    def needs_human(self) -> bool:
        return self.fix_kind == FixKind.MANUAL

    def as_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "message_cn": self.message_cn,
            "location": self.location,
            "evidence": self.evidence,
            "suggested_fix": self.suggested_fix,
            "fix_kind": self.fix_kind,
            "auto_fixable": self.auto_fixable,
        }


RuleFn = Callable[[Netlist], list[Violation]]
RULES: dict[str, RuleFn] = {}


def rule(rule_id: str):
    def deco(fn: RuleFn) -> RuleFn:
        RULES[rule_id] = fn
        return fn
    return deco


# ================= H 类：网表核验（最高价值，替代官方教程的人工核对）=================

@rule("NET-001")
def net_single_end(netlist: Netlist) -> list[Violation]:
    """悬空网络：有电气意义的网络至少连 2 个引脚。"""
    bad = []
    for net, pins in netlist.nets.items():
        if len(pins) < 2 and not netlist.is_ground_net(net):
            bad.append(net)
    if bad:
        return [Violation(
            rule_id="NET-001", severity="E",
            message_cn=(
                f"有 {len(bad)} 个网络只连了 1 个引脚（单端悬空）：{', '.join(bad[:8])}"
                f"{'…' if len(bad) > 8 else ''}。悬空的信号线要么是没连上，要么是忘了接，"
                f"板子做出来会出现功能时有时无、甚至完全不通。"
            ),
            location=bad, suggested_fix="逐个确认这些网络的另一端应接到哪个引脚",
            fix_kind=FixKind.MANUAL,
        )]
    return []


@rule("NET-002")
def net_power_ground_short(netlist: Netlist) -> list[Violation]:
    """电源-地短接：直接阻断导出。

    判据【不依赖网络命名】：同一网络上同时挂了 electrical=power 的引脚
    和 electrical=ground 的引脚 → 电源对地短路。
    （正常设计里电源脚只接电源网络、地脚只接地网络，两者绝不会同网络；
      依赖"网络名看起来像电源"会漏掉命名随意的短接，如 SHORTED / NET1。）
    """
    shorts = []
    for net, pins in netlist.nets.items():
        pwr_refs, gnd_refs = [], []
        for ref, pin_num in pins:
            part = netlist.part(ref)
            if not part:
                continue
            pin = part.pins.get(pin_num)
            if not pin:
                continue
            if pin.electrical == "power":
                pwr_refs.append(f"{ref}.{pin_num}")
            elif pin.electrical == "ground":
                gnd_refs.append(f"{ref}.{pin_num}")
        if pwr_refs and gnd_refs:
            shorts.append({
                "net": net,
                "power_pins": pwr_refs,
                "ground_pins": gnd_refs,
            })
    if shorts:
        names = ", ".join(s["net"] for s in shorts[:5])
        detail = "；".join(
            f"网络 {s['net']}：电源脚 {','.join(s['power_pins'][:3])} 与地脚 {','.join(s['ground_pins'][:3])} 连在了一起"
            for s in shorts[:3]
        )
        return [Violation(
            rule_id="NET-002", severity="E",
            message_cn=(
                f"检测到电源与地短接（{names}）！{detail}。"
                f"如果就这样下单，板子回来一通电就会烧，甚至冒烟。必须修复后才能出板。"
            ),
            location=[s["net"] for s in shorts],
            evidence={"blocked_export": True, "shorts": shorts},
            suggested_fix="定位短接位置（通常是电容放反、连线画错，或封装引脚序号与原理图不符）",
            fix_kind=FixKind.MANUAL,
        )]
    return []


@rule("NET-004")
def net_power_pin_count(netlist: Netlist) -> list[Violation]:
    """IC 的电源引脚数应与封装定义一致，不可漏接。"""
    problems = []
    for part in netlist.parts:
        if part.category != "ic":
            continue
        unconnected_pwr = [n for n, p in part.pins.items() if p.electrical == "power" and not p.net]
        if unconnected_pwr:
            problems.append((part.refdes, unconnected_pwr))
    if problems:
        return [Violation(
            rule_id="NET-004", severity="E",
            message_cn=(
                f"以下 IC 有电源引脚没接：{'；'.join(f'{r}(引脚{pins})' for r, pins in problems[:5])}。"
                f"电源脚悬空的芯片不会工作，上电还可能烧毁。"
            ),
            location=[r for r, _ in problems],
            suggested_fix="把每个电源引脚接到该 IC 其余电源脚所在的电压轨",
            fix_kind=FixKind.TOOL,
        )]
    return []


# ================= A 类：电源完整性 =================

@rule("PWR-001")
def pwr_decoupling(netlist: Netlist) -> list[Violation]:
    """每个 IC 的电源脚就近有去耦电容。

    判据（确定性）：IC 的每个 power 引脚所在电源网络上，必须至少挂一颗电容。
    注意"就近"属于布局阶段，网表阶段只能验"有没有"，布局距离由 PCB 阶段复检。
    """
    missing = []
    for part in netlist.parts:
        if part.category != "ic":
            continue
        pwr_nets = {p.net for p in part.pins.values() if p.electrical == "power" and p.net}
        for net in pwr_nets:
            caps_on_net = [
                ref for ref, _ in netlist.pins_on_net(net)
                if (c := netlist.part(ref)) and c.category == "capacitor"
            ]
            if not caps_on_net:
                missing.append((part.refdes, net))
    if missing:
        detail = "；".join(f"{r} 的 {n} 网络" for r, n in missing[:6])
        return [Violation(
            rule_id="PWR-001", severity="E",
            message_cn=(
                f"以下电源引脚附近没有去耦电容：{detail}"
                f"{'…' if len(missing) > 6 else ''}。没有去耦电容，芯片会因电源噪声随机死机或复位"
                f"——这是新手板子'时好时坏'最常见的原因。"
            ),
            location=[r for r, _ in missing],
            suggested_fix="为每个缺失的电源网络加一颗 100nF 去耦电容（另一端接 GND）",
            fix_kind=FixKind.DETERMINISTIC, evidence={"missing": [{"refdes": r, "net": n} for r, n in missing]},
        )]
    return []


@rule("PWR-002")
def pwr_bulk_cap(netlist: Netlist) -> list[Violation]:
    """电源入口需有大容量 bulk 电容（>=10uF 量级）。"""
    caps = netlist.parts_by_category("capacitor")
    has_bulk = any(_cap_value_uF(c) >= 10 for c in caps)
    power_nets = [n for n in netlist.all_nets() if netlist.is_power_net(n)]
    if power_nets and not has_bulk:
        return [Violation(
            rule_id="PWR-002", severity="W",
            message_cn=(
                "整板没有大容量储能电容（≥10µF）。小电容滤高频、大电容滤低频并抗浪涌，"
                "只有小电容时，负载突变（比如电机启动、LED 全亮）会让电源电压瞬间跌落导致复位。"
            ),
            location=power_nets[:5],
            suggested_fix="在电源入口补一颗 10µF~47µF 电容", fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


@rule("PWR-011")
def pwr_led_resistor(netlist: Netlist) -> list[Violation]:
    """LED 必须有限流电阻，不可直连电源。"""
    bad = []
    for led in netlist.parts_by_category("led"):
        anode_net = None
        for pin in led.pins.values():
            if pin.net and netlist.is_power_net(pin.net):
                anode_net = pin.net
                break
        if not anode_net:
            continue
        # 该 LED 回路中是否串了电阻：LED 的阴极网络或阳极网络上存在 resistor
        related_nets = {p.net for p in led.pins.values() if p.net}
        has_series_r = any(
            (r := netlist.part(ref)) and r.category == "resistor"
            for net in related_nets
            for ref, _ in netlist.pins_on_net(net)
        )
        if not has_series_r:
            bad.append(led.refdes)
    if bad:
        return [Violation(
            rule_id="PWR-011", severity="E",
            message_cn=(
                f"LED {', '.join(bad)} 直接接到了电源上，没有限流电阻。"
                f"通电瞬间 LED 就会烧毁，严重时还会烧坏电源芯片。"
            ),
            location=bad,
            suggested_fix="串联限流电阻，按 (Vin - Vf) / If 计算，目标电流 1~3mA（典型 1kΩ）",
            fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


# ================= B 类：数字接口 =================

@rule("DIG-001")
def dig_i2c_pullup(netlist: Netlist) -> list[Violation]:
    """I²C 的 SDA/SCL 必须有上拉电阻。"""
    i2c_nets = [n for n in netlist.all_nets() if _is_i2c_net(n)]
    missing = []
    for net in i2c_nets:
        has_pullup = any(
            (r := netlist.part(ref)) and r.category == "resistor"
            for ref, _ in netlist.pins_on_net(net)
        )
        if not has_pullup:
            missing.append(net)
    if missing:
        return [Violation(
            rule_id="DIG-001", severity="E",
            message_cn=(
                f"I²C 总线 {', '.join(missing)} 没有上拉电阻。I²C 是开漏输出，"
                f"没有上拉电阻总线永远读不出数据——代码没错，但板子就是不通。"
            ),
            location=missing,
            suggested_fix="SDA/SCL 各加一颗 4.7kΩ 上拉电阻到对应 VDD（高速率用 2.2kΩ）",
            fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


@rule("DIG-005")
def dig_reset_pullup(netlist: Netlist) -> list[Violation]:
    """复位引脚需上拉到 VDD，并建议加 100nF 到 GND 滤波。"""
    reset_nets = [n for n in netlist.all_nets() if _is_reset_net(n)]
    missing = []
    for net in reset_nets:
        has_r = any(
            (r := netlist.part(ref)) and r.category == "resistor"
            for ref, _ in netlist.pins_on_net(net)
        )
        if not has_r:
            missing.append(net)
    if missing:
        return [Violation(
            rule_id="DIG-005", severity="W",
            message_cn=(
                f"复位信号 {', '.join(missing)} 没有上拉电阻。上电瞬间复位脚电平不确定，"
                f"芯片可能一直卡在复位状态无法启动，表现为'板子完全没反应'。"
            ),
            location=missing,
            suggested_fix="加 10kΩ 上拉到 VDD，并建议加 100nF 到 GND 滤波", fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


# ================= C 类：USB Type-C（小白最容易翻车）=================

@rule("USB-001")
def usb_cc_pulldown(netlist: Netlist) -> list[Violation]:
    """USB-C 作受电端时 CC1/CC2 必须各接 5.1kΩ 下拉到 GND。

    CC 引脚识别：真实封装的引脚编号是 A5/B5（不含 "CC" 字样），
    所以必须【按网络名】识别，同时兼容引脚名/引脚号里带 CC 的库。
    """
    typec = [p for p in netlist.parts if _is_typec(p)]
    if not typec:
        return []

    problems = []
    for conn in typec:
        cc_pins = _find_cc_pins(conn)
        if not cc_pins:
            problems.append((conn.refdes, "找不到 CC 引脚（连接器库可能缺 CC1/CC2 网络）"))
            continue
        missing_cc = []
        for pin in cc_pins:
            net = conn.pins[pin].net
            if not net:
                missing_cc.append(f"CC({pin}) 悬空")
                continue
            # 判据加严：必须是【另一端接 GND】的电阻，串在信号上的电阻不算下拉
            pulldowns = [
                r for r in (netlist.part(ref) for ref, _ in netlist.pins_on_net(net))
                if r and r.category == "resistor" and _other_end_grounded(r, net, netlist)
            ]
            if not pulldowns:
                missing_cc.append(f"CC({pin}) 无下拉到 GND")
            elif not any(abs(_res_value_k(r) - 5.1) < 0.5 for r in pulldowns):
                values = ", ".join(f"{_res_value_k(r):g}k" for r in pulldowns[:3])
                missing_cc.append(f"CC({pin}) 下拉阻值非 5.1k（实为 {values}）")
        if missing_cc:
            problems.append((conn.refdes, ", ".join(missing_cc)))

    if problems:
        detail = "；".join(f"{r}: {why}" for r, why in problems)
        return [Violation(
            rule_id="USB-001", severity="E",
            message_cn=(
                f"USB Type-C 的 CC 引脚有问题（{detail}）。少了 5.1kΩ 下拉电阻，"
                f"用 C-to-C 线连接时充电器根本不给电——板子看起来'完全没反应'，"
                f"新手会以为整块板子废了。"
            ),
            location=[r for r, _ in problems],
            evidence={"detail": [{"refdes": r, "problem": why} for r, why in problems]},
            suggested_fix="CC1、CC2 各接一颗 5.1kΩ 下拉电阻到 GND（5.1k = Rd，标准受电端标识）",
            fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


def _find_cc_pins(conn: Part) -> list[str]:
    """找出 Type-C 连接器的 CC1/CC2 引脚编号。

    优先按网络名匹配（CC1/CC2/CC），其次按引脚名/引脚号匹配。
    """
    hits: list[str] = []
    for num, pin in conn.pins.items():
        net = (pin.net or "").upper().replace("_", "").replace("-", "")
        if net in ("CC1", "CC2", "CC") or net.startswith("CC"):
            hits.append(num)
            continue
        if "CC" in num.upper():
            hits.append(num)
    return hits


def _other_end_grounded(resistor: Part, net: str, netlist: Netlist) -> bool:
    """判断电阻的另一端是否接到地（两脚器件：非本网络的那一脚）。"""
    for pin in resistor.pins.values():
        if not pin.net or pin.net == net:
            continue
        if netlist.is_ground_net(pin.net):
            return True
    return False


# ================= D / G 类：封装与选型 =================

@rule("DFM-002")
def dfm_lcsc_and_stock(netlist: Netlist) -> list[Violation]:
    """每颗料必须有立创编号（官方验收硬指标：全立创编号且有货）。"""
    missing = [p.refdes for p in netlist.parts if not p.lcsc]
    if missing:
        return [Violation(
            rule_id="DFM-002", severity="E",
            message_cn=(
                f"有 {len(missing)} 个器件缺少立创编号：{', '.join(missing[:10])}"
                f"{'…' if len(missing) > 10 else ''}。这样导出的 BOM 无法直接下单贴片，"
                f"你得自己一个个找替代料。"
            ),
            location=missing,
            suggested_fix="调用 lib.search() 实查立创编号，缺货源器件用 alternatives() 换料",
            fix_kind=FixKind.TOOL,
        )]
    return []


@rule("DFM-001")
def dfm_hand_solder_package(netlist: Netlist) -> list[Violation]:
    """手焊场景优先 0603 及以上，避免 0201/0402。"""
    if not netlist.meta.get("hand_solder", True):
        return []
    too_small = []
    for p in netlist.parts:
        if p.category not in ("resistor", "capacitor"):
            continue
        fp = (p.footprint or "").upper().replace(" ", "")
        if any(s in fp for s in ("0201", "0402", "01005")):
            too_small.append(f"{p.refdes}({p.footprint})")
    if too_small:
        return [Violation(
            rule_id="DFM-001", severity="W",
            message_cn=(
                f"有 {len(too_small)} 颗阻容封装过小：{', '.join(too_small[:8])}"
                f"{'…' if len(too_small) > 8 else ''}。0402 及以下手焊极易立碑、飞件、连锡，"
                f"新手基本焊不上，建议放大到 0603。"
            ),
            location=too_small[:20],
            suggested_fix="把 0402/0201 阻容换成 0603 同参数料", fix_kind=FixKind.TOOL,
        )]
    return []


@rule("SEL-002")
def sel_voltage_rating(netlist: Netlist) -> list[Violation]:
    """电容耐压必须 >= 工作电压 ×1.5。"""
    rail_volts = _rail_voltages(netlist)
    if not rail_volts:
        return []
    max_v = max(rail_volts.values())
    bad = []
    for c in netlist.parts_by_category("capacitor"):
        rating = float(c.params.get("voltage", 0) or 0)
        if rating and rating < max_v * 1.5:
            bad.append(f"{c.refdes}(耐压{rating:g}V < {max_v * 1.5:g}V)")
    if bad:
        return [Violation(
            rule_id="SEL-002", severity="E",
            message_cn=(
                f"以下电容耐压不足：{', '.join(bad[:8])}。耐压不够的电容会击穿短路，"
                f"轻则板子不工作，重则冒烟起火。"
            ),
            location=bad[:20],
            suggested_fix=f"换成耐压 ≥ {max_v * 1.5:g}V 的同容值电容", fix_kind=FixKind.TOOL,
        )]
    return []


# ================= E 类：测试点与调试 =================

@rule("TST-002")
def tst_debug_header(netlist: Netlist) -> list[Violation]:
    """调试接口（SWD/JTAG/UART）必须引出排针。"""
    has_connector = any(p.category == "connector" for p in netlist.parts)
    has_mcu = any(p.category == "ic" for p in netlist.parts)
    debug_nets = [n for n in netlist.all_nets() if _is_debug_net(n)]
    if has_mcu and not debug_nets and not has_connector:
        return [Violation(
            rule_id="TST-002", severity="E",
            message_cn=(
                "板子上没有任何调试接口（SWD/JTAG/UART 排针）。"
                "没有它你无法烧录固件、也无法看串口打印——板子做出来就是个黑盒，点不亮都不知道为什么。"
            ),
            location=[], suggested_fix="至少引出 SWDIO/SWCLK/GND/3V3 四针排针", fix_kind=FixKind.TOOL,
        )]
    return []


@rule("TST-003")
def tst_power_led(netlist: Netlist) -> list[Violation]:
    """电源指示 LED 必须有（小白第一判断'通电了没'）。"""
    leds = netlist.parts_by_category("led")
    if not leds:
        return [Violation(
            rule_id="TST-003", severity="W",
            message_cn=(
                "板子上没有电源指示 LED。通电后你无法第一眼判断'到底有没有电'，"
                "排查问题时会绕很多弯路。"
            ),
            location=[], suggested_fix="加一颗电源指示 LED + 1kΩ 限流电阻", fix_kind=FixKind.TOOL,
        )]
    return []


# ================= 辅助函数 =================

def _is_i2c_net(net: str) -> bool:
    up = net.upper()
    return "SDA" in up or "SCL" in up or up.endswith("_SDA") or up.endswith("_SCL")


def _is_reset_net(net: str) -> bool:
    up = net.upper()
    return "RST" in up or "RESET" in up or "NRST" in up


def _is_debug_net(net: str) -> bool:
    up = net.upper()
    return any(k in up for k in ("SWDIO", "SWCLK", "SWD", "JTAG", "TMS", "TCK", "UART", "TX", "RX"))


def _is_typec(part: Part) -> bool:
    text = f"{part.value} {part.footprint} {part.category}".upper()
    return "TYPE-C" in text or "TYPEC" in text or "USB-C" in text or "USBC" in text


def _cap_value_uF(part: Part) -> float:
    """把电容值统一换算成 µF。支持 100nF / 10uF / 0.1uF / 1e-7 等写法。"""
    raw = part.params.get("capacitance") or part.value or ""
    return _parse_component_value(str(raw), default_unit="F") * 1e6


def _res_value_k(part: Part) -> float:
    """把电阻值统一换算成 kΩ。支持 5.1k / 4700 / 4K7 等写法。"""
    raw = part.params.get("resistance") or part.value or ""
    return _parse_component_value(str(raw), default_unit="Ω") / 1e3


# 单位前缀【大小写敏感】—— EIA 惯例：M=mega(1e6)、m=milli(1e-3)，混淆会导致
# 100nF 被算成 100F 这类数量级错误，进而让耐压/bulk 电容等规则全部误判。
_UNITS = {
    "p": 1e-12, "P": 1e-12,      # pico
    "n": 1e-9,  "N": 1e-9,       # nano
    "u": 1e-6,  "U": 1e-6, "µ": 1e-6,   # micro
    "m": 1e-3,                   # milli（小写）
    "k": 1e3,   "K": 1e3,        # kilo
    "M": 1e6,                    # mega（大写）
    "G": 1e9, "T": 1e12,
}
_UNIT_BASE = {"F": 1.0, "f": 1.0, "Ω": 1.0, "R": 1.0, "": 1.0}


def _parse_component_value(text: str, default_unit: str = "") -> float:
    """解析阻容值。容错常见写法：100nF / 10uF / 5.1k / 4K7 / 470 / 1M。

    ⚠️ 不得对整串做 upper()：大小写承载单位语义（M vs m 差 10^9 倍）。
    仅把 "OHM"/"ohm" 归一为 Ω，并把独立的 R 视为 Ω。
    """
    if not text:
        return 0.0
    s = text.strip().replace("OHM", "Ω").replace("ohm", "Ω").replace("Ohm", "Ω")
    if not s:
        return 0.0

    # 形如 4K7 / 4k7 → 4.7K（EIA 简写：单位夹在数字中间）
    if len(s) >= 3 and s[0].isdigit() and s[-1].isdigit() and s[1] in _UNITS:
        s = s[0] + "." + s[2:] + s[1]

    num, unit = "", ""
    for ch in s:
        if ch.isdigit() or ch == ".":
            num += ch
        elif not unit and (ch in _UNITS or ch in _UNIT_BASE):
            unit = ch
    if not num:
        return 0.0
    try:
        value = float(num)
    except ValueError:
        return 0.0
    mult = _UNITS.get(unit, 1.0) if unit else 1.0
    return value * mult


def _rail_voltages(netlist: Netlist) -> dict[str, float]:
    """从电源网络名推断电压（3V3→3.3, 5V→5, 1V8→1.8, 3V6→3.6, VBUS→5）。

    v2 扩展（2026-12-30）：补齐数字电压的完整模式——
    · 末尾 V 模式："5V" / "12V" / "3.3V"
    · 中缀 V 模式："3V3" / "1V8" / "3V6"（数字V数字，按 X.Y 解析）
    · 命名电源：VBUS / VCC5V / VCC3V3 等带已知电压语义的复合名
    顺序固定：显式电压（XnVn / nV）优先于语义名（VBUS→5V），
    避免依赖字符串包含顺序导致的漏配。
    """
    out: dict[str, float] = {}
    for net in netlist.all_nets():
        if not netlist.is_power_net(net):
            continue
        up = net.upper().replace("_", "").replace("-", "")
        volts = 0.0
        # 中缀模式：3V3 / 1V8 / 3V6（v2：之前只匹配了几个特例字面量）
        infix = up.split("V")
        if len(infix) == 2 and all(s.isdigit() for s in infix if s) and all(infix):
            volts = float(f"{infix[0]}.{infix[1]}")
        # 末尾 V 模式：5V / 12V / 3.3V
        if not volts and up.endswith("V"):
            tail = up[:-1]
            if tail.replace(".", "").isdigit():
                volts = float(tail)
        # 语义名（v2：VBUS 归 USB 5V）
        if not volts:
            if "VBUS" in up:
                volts = 5.0
            elif "5V" in up or "VCC5" in up:
                volts = 5.0
            elif "12V" in up:
                volts = 12.0
        if volts:
            out[net] = volts
    return out


# ---------- 对外接口 ----------

def scan(netlist: Netlist, only: list[str] | None = None) -> list[Violation]:
    """跑规则库。only=None 时跑全部已注册规则。"""
    violations: list[Violation] = []
    for rule_id, fn in RULES.items():
        if only and rule_id not in only:
            continue
        try:
            violations.extend(fn(netlist))
        except Exception as exc:  # noqa: BLE001 —— 单条规则异常不能拖垮整个校验
            violations.append(Violation(
                rule_id=rule_id, severity="I",
                message_cn=f"规则 {rule_id} 执行出错，已跳过：{type(exc).__name__}: {exc}",
            ))
    return sorted(violations, key=lambda v: {"E": 0, "W": 1, "I": 2}.get(v.severity, 3))


def summary(violations: list[Violation]) -> dict[str, Any]:
    by_sev = {"E": 0, "W": 0, "I": 0}
    for v in violations:
        by_sev[v.severity] = by_sev.get(v.severity, 0) + 1
    return {
        "total": len(violations),
        "blocking": by_sev.get("E", 0),
        "warning": by_sev.get("W", 0),
        "info": by_sev.get("I", 0),
        "can_export": by_sev.get("E", 0) == 0,
        "rule_ids": [v.rule_id for v in violations],
        "registered_rules": len(RULES),
    }


# ---------- 网表侧 + PCB 侧汇总（J 类规则数据源不同，见 pcb.py 模块说明）----------

def registered_total() -> int:
    """已实装的可执行校验器总数：14 条网表侧 @rule + 2 条 PCB 侧 @pcb_rule。"""
    from . import pcb  # 延迟导入，避免 pcb -> engine 循环
    return len(RULES) + len(pcb.PCB_RULES)


def scan_all(netlist: Netlist, pcb_snapshot=None,
             only: list[str] | None = None) -> list[Violation]:
    """一次跑完两侧规则。

    pcb_snapshot=None 时【只跑网表侧 14 条】，PCB 侧规则不执行、也不虚报；
    只有显式传入 PcbSnapshot 才执行 PCB-001 / ASM-001。
    """
    out = scan(netlist, only=only)
    if pcb_snapshot is not None:
        from . import pcb
        out.extend(pcb.scan_pcb(pcb_snapshot, only=only))
    return sorted(out, key=lambda v: {"E": 0, "W": 1, "I": 2}.get(v.severity, 3))
