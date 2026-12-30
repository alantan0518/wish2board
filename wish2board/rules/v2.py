"""规则库 v2 增补 —— 设计目录 62 条中剩余可程序化判定的 18 条实装为校验器。

为什么单独一个模块（而不是塞进 engine.py）：
    engine.py 是 v1 的 14 条 + 辅助函数，已经 667 行；一次补 18 条会把单文件
    推到千行级。v2 规则大量复用 engine 的辅助函数（阻容值解析、电源轨电压、
    I²C 网识别），单独文件 + import 复用更清晰；注册表仍是同一个 RULES ——
    引擎 / 报告 / 闸门对规则总量无感知（scan/summary/EXPORT-001 自动生效）。

实装原则（与 v1 完全一致）：
    · 每条规则 = 返回 list[Violation] 的纯函数，@rule 注册
    · 判据只依赖归一化 Netlist，不碰厂商格式
    · 「读不到就跳过」而非「读不到就告警」—— 不臆造数据、不虚报
      （如 SEL-001 只在能识别主控类别时才检查）
    · [S] 半自动规则实装其【确定性子集】：LLM 负责识别（识别结果落在
      params / value / 网络名里），代码负责判定 —— 分工写进各规则 docstring
    · 布局类规则（GND-002/003/004、DIG-010、DFM-006、USB-003/005、PWR-012）
      依赖坐标数据，网表阶段无法判定 → 不在本模块，属于 PCB 快照侧 v3 范畴

v2 新增 18 条（网表侧）；实装总数 = 14 + 18 = 32 网表侧 + 2 PCB 侧 = 34。
"""

from __future__ import annotations

from ..rules.engine import (
    FixKind,
    Violation,
    _cap_value_uF,
    _is_i2c_net,
    _is_typec,
    _parse_component_value,
    _rail_voltages,
    _res_value_k,
    rule,
)
from ..rules.netlist import Netlist, Part


# ================= 识别辅助 =================

_REGULATOR_KEYWORDS = (
    "LDO", "1117", "HT73", "ME62", "XC62", "SPX3819", "AP2112",
    "RT9013", "MIC52", "TLV7", "TLV6", "BUCK", "DC-DC", "DCDC",
    "MP1584", "MP2315", "TPS54", "SY8088", "MT2492", "SX1308",
)
_BUCK_KEYWORDS = ("BUCK", "DC-DC", "DCDC", "MP1584", "MP2315",
                  "TPS54", "SY8088", "MT2492", "SX1308")


def _part_text(part: Part) -> str:
    return f"{part.value} {' '.join(str(v) for v in part.params.values())}".upper()


def _is_regulator(part: Part) -> bool:
    return any(k in _part_text(part) for k in _REGULATOR_KEYWORDS)


def _is_buck(part: Part) -> bool:
    return any(k in _part_text(part) for k in _BUCK_KEYWORDS)


def _nets_of(part: Part, electrical: str) -> set[str]:
    return {p.net for p in part.pins.values() if p.net and p.electrical == electrical}


def _has_cap_on(netlist: Netlist, net: str) -> bool:
    return any(
        (c := netlist.part(ref)) and c.category == "capacitor"
        for ref, _ in netlist.pins_on_net(net)
    )


def _has_res_on(netlist: Netlist, net: str) -> bool:
    return any(
        (r := netlist.part(ref)) and r.category == "resistor"
        for ref, _ in netlist.pins_on_net(net)
    )


def _res_between(net: str, other: str, netlist: Netlist) -> list[Part]:
    """两端分别接在 net 与 other 上的电阻（判定上拉/下拉/分压用）。"""
    out = []
    for ref, _ in netlist.pins_on_net(net):
        r = netlist.part(ref)
        if not r or r.category != "resistor":
            continue
        other_nets = {p.net for p in r.pins.values() if p.net and p.net != net}
        if other in other_nets:
            out.append(r)
    return out


# ================= A 类：电源完整性（6 条）=================

@rule("PWR-003")
def pwr_regulator_in_out_caps(netlist: Netlist) -> list[Violation]:
    """LDO/DC-DC 输入端和输出端各需至少一颗电容。

    判据：稳压器除地外的网络里，输入网络（VIN 特征 / 电源轨）与
    输出网络（VOUT 特征 / 非标准电源名）都应挂电容。
    识别不了输出网络时跳过该器件（不臆造）。
    """
    problems: list[str] = []
    for part in netlist.parts:
        if not _is_regulator(part):
            continue
        gnd = _nets_of(part, "ground")
        live = {p.net for p in part.pins.values() if p.net} - gnd
        if not live:
            continue
        in_net = next((n for n in live if "VIN" in n.upper()
                       or "IN" in n.upper() and netlist.is_power_net(n)), None) \
            or next((n for n in live if netlist.is_power_net(n)), None)
        out_net = next((n for n in live if "VOUT" in n.upper() or "OUT" in n.upper()), None)
        if out_net is None:
            if in_net is not None and len(live) == 2:
                # LDO 典型形态：非地网络恰好两个（VIN + VOUT）——
                # 输入之外的必然是输出（3V3 既是电源轨也是稳压器输出）
                out_net = next(n for n in live if n != in_net)
            elif in_net is not None:
                rest = [n for n in live if n != in_net and not netlist.is_power_net(n)]
                out_net = rest[0] if len(rest) == 1 else None
        for label, net in (("输入", in_net), ("输出", out_net)):
            if net and not _has_cap_on(netlist, net):
                problems.append(f"{part.refdes} 的 {label}端（{net} 网络）")
    if problems:
        return [Violation(
            rule_id="PWR-003", severity="E",
            message_cn=(
                f"稳压器的电容配置有问题：{'; '.join(problems[:5])}。"
                f"缺输入电容，上电瞬间的电压过冲可能直接击穿芯片；"
                f"缺输出电容，稳压环路会振荡，输出电压忽高忽低。"
            ),
            location=[p.split()[0] for p in problems],
            suggested_fix="输入端 1µF + 输出端 10µF 起步（按器件手册推荐值补齐）",
            fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


@rule("PWR-004")
def pwr_ldo_dropout(netlist: Netlist) -> list[Violation]:
    """LDO 压差校验：Vin - Vout ≥ 最小 dropout，Vin ≤ 最大耐压。

    [S] 的确定性子集：电压轨从网络名推导（_rail_voltages），
    dropout 阈值按常见 LDO 典型值 0.3V（保守），可由 params.drop 修正。
    无稳压器或电压读不出 → 跳过。
    """
    rails = _rail_voltages(netlist)
    if not rails:
        return []
    drop_min = 0.3
    problems: list[str] = []
    for part in netlist.parts:
        if not _is_regulator(part) or _is_buck(part):
            continue
        gnd = _nets_of(part, "ground")
        live = {p.net for p in part.pins.values() if p.net} - gnd
        volts = {rails[n] for n in live if n in rails}
        if len(volts) < 2:
            continue  # 两侧电压轨读不全，跳过不判
        vin, vout = max(volts), min(volts)
        if vin - vout < drop_min - 1e-9:
            problems.append(
                f"{part.refdes}：{vin:g}V→{vout:g}V 压差 {vin - vout:g}V，"
                f"小于 LDO 最小压差（典型 {drop_min:g}V）")
        if vin > 15.0:
            problems.append(f"{part.refdes}：输入 {vin:g}V 超过常见 LDO 耐压")
    if problems:
        return [Violation(
            rule_id="PWR-004", severity="E",
            message_cn=(
                f"稳压器压差不满足：{'; '.join(problems[:5])}。"
                f"压差不够时输出电压根本稳不住（比目标低一截）；"
                f"输入超耐压则通电即烧。"
            ),
            location=[p.split("：")[0] for p in problems],
            suggested_fix="换低 dropout 型号，或调整输入电压（保证压差 ≥0.3V 且不超耐压）",
            fix_kind=FixKind.TOOL,
        )]
    return []


@rule("PWR-005")
def pwr_power_tree(netlist: Netlist) -> list[Violation]:
    """电源树完整性：每一路电源网络必须可追溯到源头（连接器/稳压器），无悬空电源轨。

    判据：非主轨（非 VBUS/VIN 直连）的电源网络，必须由稳压器输出、
    或与稳压器/连接器同网。孤立的电源轨 = 断点。
    """
    rails = {n for n in netlist.all_nets() if netlist.is_power_net(n)}
    if not rails:
        return []
    # 源头：稳压器输出网络 + 连接器上的电源网络
    sources: set[str] = set()
    for part in netlist.parts:
        if _is_regulator(part):
            gnd = _nets_of(part, "ground")
            sources |= {p.net for p in part.pins.values()
                        if p.net and p.net not in gnd}
        if part.category == "connector":
            sources |= {p.net for p in part.pins.values()
                        if p.net and netlist.is_power_net(p.net)}
    orphans = sorted(rails - sources)
    if orphans:
        return [Violation(
            rule_id="PWR-005", severity="E",
            message_cn=(
                f"有 {len(orphans)} 路电源网络找不到来源（悬空电源轨）：{', '.join(orphans[:6])}。"
                f"这路电既不是稳压器输出的、也不是接口引进来的——"
                f"挂着它的芯片永远不会通电，整块板局部不工作。"
            ),
            location=orphans,
            suggested_fix="为悬空电源轨补稳压器（或接到对应电压的既有轨上）",
            fix_kind=FixKind.MANUAL,
        )]
    return []


@rule("PWR-007")
def pwr_decoupling_not_shared(netlist: Netlist) -> list[Violation]:
    """同一 IC 的多个电源域不共用去耦电容（每域独立去耦）。"""
    shared: list[str] = []
    for part in netlist.parts:
        if part.category != "ic":
            continue
        pwr_nets = {p.net for p in part.pins.values()
                    if p.electrical == "power" and p.net}
        if len(pwr_nets) < 2:
            continue
        for cap_ref in {ref for net in pwr_nets
                        for ref, _ in netlist.pins_on_net(net)}:
            cap = netlist.part(cap_ref)
            if not cap or cap.category != "capacitor":
                continue
            # 该电容同时接在两个以上电源域 → 共用
            cap_nets = {p.net for p in cap.pins.values() if p.net}
            if len(cap_nets & pwr_nets) >= 2:
                shared.append(f"{cap.refdes} 同时挂在 {part.refdes} 的多路电源上")
    if shared:
        return [Violation(
            rule_id="PWR-007", severity="W",
            message_cn=(
                f"去耦电容被共用：{'; '.join(shared[:5])}。一颗电容跨两个电源域，"
                f"两个域的噪声会互相串扰，去耦效果大打折扣。"
            ),
            location=[s.split()[0] for s in shared],
            suggested_fix="每个电源域各配独立去耦电容（100nF 一颗一路）",
            fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


@rule("PWR-008")
def pwr_buck_three_piece(netlist: Netlist) -> list[Violation]:
    """Buck 三件套齐全：电感 +（续流二极管或同步管）+ 反馈分压电阻 + 自举电容。

    自举电容判据（BOOT 网络上有电容）单列 PWR-010。
    """
    problems: list[str] = []
    for part in netlist.parts:
        if not _is_buck(part):
            continue
        gnd = _nets_of(part, "ground")
        live = {p.net for p in part.pins.values() if p.net} - gnd
        # 电感：位号 L* 且挂在 Buck 的任一非地网络上
        has_l = any(
            (l := netlist.part(ref)) and l.category == "inductor"
            for net in live for ref, _ in netlist.pins_on_net(net)
        )
        if not has_l:
            problems.append(f"{part.refdes}：找不到配套电感（Buck 输出必需）")
        # 反馈分压：FB/COMP 特征网络上有电阻
        fb_net = next((n for n in live if "FB" in n.upper() or "FEEDBACK" in n.upper()), None)
        if fb_net and not _has_res_on(netlist, fb_net):
            problems.append(f"{part.refdes}：反馈网络 {fb_net} 上没有分压电阻")
        # 续流：二极管或第二颗功率管（异步 Buck 必需，同步可免）
        has_diode = any(
            (d := netlist.part(ref)) and d.category == "diode"
            for net in live for ref, _ in netlist.pins_on_net(net)
        )
        sync_text = _part_text(part)
        is_sync = "SYN" in sync_text or "SY8088" in sync_text or "MP2315" in sync_text
        if not has_diode and not is_sync:
            problems.append(f"{part.refdes}：未见续流二极管（若是同步整流请忽略）")
    if problems:
        return [Violation(
            rule_id="PWR-008", severity="E",
            message_cn=(
                f"Buck 电路配套器件缺失：{'; '.join(problems[:5])}。"
                f"缺电感无法降压；缺反馈电阻输出电压会飘到不明值；"
                f"缺续流管电流断续时输出会剧烈振荡。"
            ),
            location=[p.split("：")[0] for p in problems],
            suggested_fix="按 Buck 拓扑补齐：电感 + 续流二极管/同步管 + 反馈分压电阻",
            fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


@rule("PWR-010")
def pwr_bootstrap_cap(netlist: Netlist) -> list[Violation]:
    """Buck 自举电容（BOOT/SW 网络上的电容）不可遗漏，典型 100nF。"""
    problems: list[str] = []
    for part in netlist.parts:
        if not _is_buck(part):
            continue
        boot = next((n for n in netlist.all_nets()
                     if "BOOT" in n.upper() or "BST" in n.upper()), None)
        if boot and not _has_cap_on(netlist, boot):
            problems.append(f"{part.refdes} 的 BOOT 网络 {boot}")
    if problems:
        return [Violation(
            rule_id="PWR-010", severity="E",
            message_cn=(
                f"Buck 自举电容缺失：{'; '.join(problems[:5])}。"
                f"高侧管没有自举电容就打不开，Buck 根本无输出——"
                f"板子表现为主芯片永远上不了电。"
            ),
            location=[p.split(" 的")[0] for p in problems],
            suggested_fix="BOOT 到 SW 之间补一颗 100nF 自举电容（按手册推荐值）",
            fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


# ================= B 类：数字接口（5 条）=================

@rule("DIG-002")
def dig_i2c_addr_conflict(netlist: Netlist) -> list[Violation]:
    """I²C 同总线地址冲突检测。

    [S] 的确定性子集：地址从器件 params/描述里的 7bit 地址字段读
    （LLM 选型时写入）；读不到 → 跳过该器件。
    """
    addr_map: dict[str, list[str]] = {}
    i2c_nets = [n for n in netlist.all_nets() if _is_i2c_net(n)]
    if not i2c_nets:
        return []
    for part in netlist.parts:
        if part.category not in ("ic", "sensor"):
            continue
        on_bus = any(
            p.net in i2c_nets for p in part.pins.values()
        )
        if not on_bus:
            continue
        addr = (part.params.get("i2c_addr")
                or part.params.get("address") or "").strip()
        if addr:
            addr_map.setdefault(addr.upper(), []).append(part.refdes)
    conflicts = {a: refs for a, refs in addr_map.items() if len(refs) > 1}
    if conflicts:
        detail = "；".join(f"{a}：{', '.join(r)}" for a, r in list(conflicts.items())[:3])
        return [Violation(
            rule_id="DIG-002", severity="E",
            message_cn=(
                f"I²C 总线上有地址冲突（{detail}）。两个器件用同一个地址，"
                f"主控一发指令两边同时应答，数据全乱——谁也读不到对的数据。"
            ),
            location=[r for refs in conflicts.values() for r in refs],
            suggested_fix="改其中一个器件的地址引脚（A0/A1 接高或接低）换地址",
            fix_kind=FixKind.MANUAL,
        )]
    return []


@rule("DIG-003")
def dig_spi_cs_pullup(netlist: Netlist) -> list[Violation]:
    """SPI 片选 CS 必须有上拉（防上电误选）。"""
    cs_nets = [n for n in netlist.all_nets() if _is_cs_net(n)]
    missing = [n for n in cs_nets if not _has_res_on(netlist, n)]
    if missing:
        return [Violation(
            rule_id="DIG-003", severity="W",
            message_cn=(
                f"SPI 片选信号 {', '.join(missing[:5])} 没有上拉电阻。"
                f"上电瞬间主控脚电平未定时，从设备可能被误选中，"
                f"总线冲突会烧坏芯片的输出驱动管。"
            ),
            location=missing,
            suggested_fix="每个 CS 各加一颗 10kΩ 上拉到 VDD",
            fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


def _is_cs_net(net: str) -> bool:
    up = net.upper().replace("-", "_")
    return up in ("CS", "CSN", "NSS", "CS0", "CS1") or "_CS" in up or up.endswith("CS")


@rule("DIG-006")
def dig_boot_pin_level(netlist: Netlist) -> list[Violation]:
    """BOOT/模式选择引脚必须接固定电平，不可浮空。

    [S] 的确定性子集：浮空判定是确定的（网络缺失/单端悬空），
    接高/接低是否正确由 LLM 对照手册复核（人工环节保留）。

    识别口径：引脚名（number 字段，真实网表里是 A5/B2 之类）或
    网络名带 BOOT/MODE/IO0 特征 → 视为启动模式脚。
    """
    floats: list[str] = []
    for part in netlist.parts:
        if part.category != "ic":
            continue
        for num, pin in part.pins.items():
            # 识别口径：引脚名（pin.number，真实网表为 A5/BOOT 之类）或网络名
            name = str(pin.number or num).upper()
            net_up = (pin.net or "").upper()
            is_boot = ("BOOT" in name or "MODE" in name
                       or name in ("IO0", "GPIO0")
                       or "BOOT" in net_up or "MODE" in net_up)
            if not is_boot:
                continue
            if not pin.net or len(netlist.pins_on_net(pin.net)) < 2:
                floats.append(f"{part.refdes}.{name}")
    if floats:
        return [Violation(
            rule_id="DIG-006", severity="E",
            message_cn=(
                f"启动模式引脚悬空：{', '.join(floats[:6])}。"
                f"这类脚悬空时电平随静电乱漂，芯片可能进错启动模式——"
                f"烧录不进、程序不跑，板子'点不亮'却查不出任何硬件故障。"
            ),
            location=floats,
            suggested_fix="按芯片手册的启动模式表接固定电平（通常 10kΩ 上拉或下拉）",
            fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


@rule("DIG-004")
def dig_onewire_pullup(netlist: Netlist) -> list[Violation]:
    """单总线（1-Wire，如 DS18B20）数据线必须上拉（典型 4.7kΩ）。"""
    ow_nets = [n for n in netlist.all_nets() if _is_onewire_net(n)]
    missing = [n for n in ow_nets if not _has_res_on(netlist, n)]
    if missing:
        return [Violation(
            rule_id="DIG-004", severity="E",
            message_cn=(
                f"单总线 {', '.join(missing[:5])} 没有上拉电阻。"
                f"1-Wire 器件靠这根线取电兼通信，没有上拉，"
                f"器件完全失联——温度永远读不出来。"
            ),
            location=missing,
            suggested_fix="单总线加一颗 4.7kΩ 上拉到 VDD",
            fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


def _is_onewire_net(net: str) -> bool:
    up = net.upper()
    return "DQ" in up or "1WIRE" in up or "ONE_WIRE" in up or "ONEWIRE" in up


@rule("DIG-008")
def dig_cross_domain_direct(netlist: Netlist) -> list[Violation]:
    """UART TX/RX 不可跨电压域直连（3.3V↔5V 需电平转换）。

    [S] 的确定性子集：TX/RX 网识别 + 器件电源域推导是确定的；
    "是否允许直连"按 3.3V 器件不耐受 5V 的保守默认。
    """
    rails = _rail_voltages(netlist)
    if len(rails) < 2:
        return []
    lo_rails = {n for n, v in rails.items() if v <= 3.6}
    hi_rails = {n for n, v in rails.items() if v >= 4.5}
    if not lo_rails or not hi_rails:
        return []
    problems: list[str] = []
    for net in netlist.all_nets():
        up = net.upper()
        if not (("TX" in up or "RX" in up) and "UART" in up) and up not in ("TX", "RX"):
            continue
        # 该网络上器件的电源轨
        domains: set[float] = set()
        for ref, _ in netlist.pins_on_net(net):
            part = netlist.part(ref)
            if not part:
                continue
            for p in part.pins.values():
                if p.electrical == "power" and p.net in rails:
                    domains.add(rails[p.net])
        if len(domains) >= 2 and max(domains) >= 4.5 and min(domains) <= 3.6:
            problems.append(f"{net}（{min(domains):g}V ↔ {max(domains):g}V 直连）")
    if problems:
        return [Violation(
            rule_id="DIG-008", severity="W",
            message_cn=(
                f"跨电压域直连：{'; '.join(problems[:5])}。5V 信号直接打进 3.3V 芯片，"
                f"轻则通信乱码，重则击穿 IO 口——这是烧芯片最常见的方式之一。"
            ),
            location=[p.split("（")[0] for p in problems],
            suggested_fix="加电平转换（分立 10k/20k 分压，或 TXS0108/PCA9306 等转换芯片）",
            fix_kind=FixKind.TOOL,
        )]
    return []


# ================= C 类：USB（2 条）=================

@rule("USB-002")
def usb_host_cc_pullup(netlist: Netlist) -> list[Violation]:
    """USB-C 作主机/供电端时 CC 需上拉（56kΩ 到 VBUS 等方案）。

    判据（保守）：仅当板上有明显主机特征（VBUS 侧有 5V 输出、CC 有上拉到 VBUS
    的电阻）时才要求；无法判定角色时跳过，避免对受电板误报。
    本项目主链路生成的是受电板（USB-001 管），本条只在 params 标注
    role=host 或检测到 CC 上拉到 5V 轨的电阻时才介入。
    """
    if str(netlist.meta.get("usb_role", "")).lower() != "host":
        return []
    typec = [p for p in netlist.parts if _is_typec(p)]
    problems: list[str] = []
    for conn in typec:
        for num, pin in conn.pins.items():
            net = (pin.net or "").upper()
            if net not in ("CC1", "CC2", "CC"):
                continue
            pulls = [
                r for r in (netlist.part(ref) for ref, _ in netlist.pins_on_net(net))
                if r and r.category == "resistor"
                and any(netlist.is_power_net(p.net) for p in r.pins.values())
            ]
            if not pulls:
                problems.append(f"{conn.refdes} 的 {net} 无上拉")
    if problems:
        return [Violation(
            rule_id="USB-002", severity="E",
            message_cn=(
                f"USB-C 主机端 CC 配置错误：{'; '.join(problems[:5])}。"
                f"主机端 CC 不上拉，设备端识别不到电源角色，"
                f"供电协商永远失败——插上没反应。"
            ),
            location=[p.split(" 的")[0] for p in problems],
            suggested_fix="CC1/CC2 各经 56kΩ 上拉到 VBUS（或按 Rp 规范接 22kΩ 方案）",
            fix_kind=FixKind.DETERMINISTIC,
        )]
    return []


@rule("USB-006")
def usb_vbus_power_budget(netlist: Netlist) -> list[Violation]:
    """USB 供电时 VBUS→后级 LDO 的压差功耗校验（散热）。"""
    rails = _rail_voltages(netlist)
    vbus = next((v for n, v in rails.items() if "VBUS" in n.upper()), None)
    out_rail = next((v for n, v in rails.items() if abs(v - 3.3) < 0.3), None)
    if vbus is None or out_rail is None or vbus <= out_rail:
        return []
    load_ma = 100.0  # 保守默认负载：100mA 起判
    for part in netlist.parts:
        if _is_regulator(part) and not _is_buck(part):
            # 粗估：全板电容/器件规模带来的典型负载，从 meta 读更准
            load_ma = float(netlist.meta.get("load_ma", 100.0) or 100.0)
            watts = (vbus - out_rail) * load_ma / 1000.0
            if watts > 0.5:
                return [Violation(
                    rule_id="USB-006", severity="W",
                    message_cn=(
                        f"USB 5V→{out_rail:g}V 用 LDO，压差 {vbus - out_rail:g}V × "
                        f"{load_ma:g}mA ≈ {watts:g}W 全变成热。SOT-23 封装稳不住"
                        f"这个功耗，芯片过热保护反复启停——板子'用一会儿就断电'。"
                    ),
                    location=[part.refdes],
                    suggested_fix="改用 Buck（如 SY8088），效率 85%+ 几乎不发热",
                    fix_kind=FixKind.TOOL,
                )]
    return []


# ================= G 类：选型（2 条）=================

@rule("SEL-001")
def sel_mcu_module_form(netlist: Netlist) -> list[Violation]:
    """主控优先模组化（含晶振/Flash/天线），小白避免裸片方案。

    [S] 规则的完整语义需要知道「用户是不是小白 + 是否接受裸片调试」，
    这属于设计意图。确定性子集的边界：仅当用户在规格书里显式标注
    beginner 且标注 prefer_module（引导式访谈的输出）时才检查 ——
    没说就默认用户知道自己在干什么（CH32 内置 RC 这类合法裸片设计
    不该被打扰）。误报一次的代价是用户对整个引擎失去信任。
    """
    if str(netlist.meta.get("prefer_module", "")).lower() not in ("1", "true", "yes"):
        return []
    mcus = [p for p in netlist.parts if _is_mcu_bare(p)]
    if mcus:
        return [Violation(
            rule_id="SEL-001", severity="W",
            message_cn=(
                f"主控 {', '.join(m.refdes for m in mcus)} 是裸片方案，"
                f"而你要求了模组化。裸片要自己配晶振、Flash、天线，"
                f"任何一颗漏/错都点不亮；模组已内置这些，出错面小 90%。"
            ),
            location=[m.refdes for m in mcus],
            suggested_fix="换模组化方案（如 ESP32-WROOM 系列）",
            fix_kind=FixKind.TOOL,
        )]
    return []


def _is_beginner_project(netlist: Netlist) -> bool:
    v = netlist.meta.get("beginner", True)
    return str(v).lower() in ("1", "true", "yes")


def _is_mcu_bare(part: Part) -> bool:
    """裸片主控识别：QFN/LQFP 封装的 MCU 型号且非模组关键词。"""
    text = _part_text(part)
    if "MODULE" in text or "WROOM" in text or "ESP32" in text:
        return False
    fp = (part.footprint or "").upper()
    if not any(k in fp for k in ("QFN", "LQFP", "QFP", "UQFN")):
        return False
    return any(k in text for k in ("CH32", "STM32", "GD32", "ATMEGA", "NRF52", "RP2040"))


@rule("SEL-004")
def sel_package_uniformity(netlist: Netlist) -> list[Violation]:
    """同类型阻容封装尽量统一（减少备料/贴片种类）。"""
    from collections import Counter
    by_cat: dict[str, Counter] = {}
    for p in netlist.parts:
        if p.category not in ("resistor", "capacitor"):
            continue
        fp = _norm_package(p.footprint)
        if fp:
            by_cat.setdefault(p.category, Counter())[fp] += 1
    problems = []
    for cat, counter in by_cat.items():
        if len(counter) < 2:
            continue
        total = sum(counter.values())
        dominant, n = counter.most_common(1)[0]
        if total >= 5 and n < total * 0.7:
            spread = ", ".join(f"{k}×{v}" for k, v in counter.most_common())
            problems.append(f"{cat}：{spread}")
    if problems:
        return [Violation(
            rule_id="SEL-004", severity="I",
            message_cn=(
                f"阻容封装不统一：{'; '.join(problems[:4])}。封装种类越多，"
                f"贴片/备料越乱，成本和出错率都上升——建议归一到主力封装。"
            ),
            location=[p.split("：")[0] for p in problems],
            suggested_fix="同参数料统一到同一封装（全板 0603 或全板 0805）",
            fix_kind=FixKind.TOOL,
        )]
    return []


def _norm_package(footprint: str) -> str:
    fp = (footprint or "").upper().replace(" ", "")
    for size in ("01005", "0201", "0402", "0603", "0805", "1206"):
        if size in fp:
            return size
    return ""


# ================= E 类：测试点（1 条）=================

@rule("TST-001")
def tst_power_testpoints(netlist: Netlist) -> list[Violation]:
    """关键电源网络（VCC/3V3/5V/GND）建议留测试点。

    只在项目显式要求测试点（meta.need_testpoints）或 meta.beginner
    且无调试排针（TST-002 已单独管排针）时提示；J1/SWD 排针上的
    电源/GND 脚本身即可当测试点用 → 有调试排针就不算缺。
    """
    rails = [n for n in netlist.all_nets()
             if netlist.is_power_net(n) or netlist.is_ground_net(n)]
    if not rails:
        return []
    has_tp = any(p.category == "testpoint" for p in netlist.parts)
    if has_tp:
        return []
    # 调试排针带电源/GND 脚 → 可量电压，视为已有测试点
    for p in netlist.parts:
        if p.category != "connector":
            continue
        if any(pin.net and (netlist.is_power_net(pin.net) or netlist.is_ground_net(pin.net))
               for pin in p.pins.values()):
            return []
    if not _is_beginner_project(netlist):
        return []
    return [Violation(
        rule_id="TST-001", severity="W",
        message_cn=(
            f"整板没有测试点。VCC/3V3/5V/GND（{len(rails)} 路关键网络）"
            f"无法用万用表直接量——排查'哪路电没到'时，你只能拿表笔去戳焊盘，"
            f"极易滑针短路，二次烧板。"
        ),
        location=rails[:5],
        suggested_fix="在每路电源与 GND 上各加一个测试点焊盘（TP 器件即可）",
        fix_kind=FixKind.DETERMINISTIC,
    )]


# ================= H 类：网表核验（1 条）=================

@rule("NET-003")
def net_name_voltage_mismatch(netlist: Netlist) -> list[Violation]:
    """网络命名与连接一致：名为 3V3 的网络不可混入 5V 器件的电源脚。

    判据：网络名推导的电压 vs 该网络上器件电源脚所在其他网络推导的
    电压不一致 → 名实不符。
    """
    rails = _rail_voltages(netlist)
    if not rails:
        return []
    problems: list[str] = []
    for net, volts in rails.items():
        for ref, _ in netlist.pins_on_net(net):
            part = netlist.part(ref)
            if not part:
                continue
            other_rails = {rails[p.net] for p in part.pins.values()
                           if p.electrical == "power" and p.net and p.net != net
                           and p.net in rails}
            for ov in other_rails:
                if abs(ov - volts) > 0.8:
                    problems.append(
                        f"{ref} 同时接 {net}({volts:g}V) 与 {volts:g}V 域电源脚"
                        if ov == volts else
                        f"{ref}：{net}({volts:g}V) 与其电源脚所在 {ov:g}V 域混连")
    if problems:
        return [Violation(
            rule_id="NET-003", severity="W",
            message_cn=(
                f"网络名与实际电压域不符：{'; '.join(sorted(set(problems))[:5])}。"
                f"名为 3V3 的网里混进 5V 器件的电源脚，读到的是'看起来对'的连线，"
                f"上电就是过压——这类错误靠肉眼核对网表几乎必漏。"
            ),
            location=sorted({p.split("：")[0].split(" 同")[0] for p in problems})[:10],
            suggested_fix="核对涉事器件的电源脚归属，把 5V 脚改接 5V 网络",
            fix_kind=FixKind.MANUAL,
        )]
    return []


# ================= D 类：可制造性（1 条）=================

@rule("DFM-003")
def dfm_value_footprint_match(netlist: Netlist) -> list[Violation]:
    """封装与实物匹配：型号值与封装尺寸特征交叉校验。

    确定性子集：阻值×封装功率常识（如 0402 最大 1/16W）无法从网表判定，
    本条实装「同位号类别 × 封装突变」检测——同类别阻容里出现
    与主力封装明显不同的料（如全 0603 里突然一颗 1206）时提示核对，
    而非阻断。
    """
    from collections import Counter
    for cat in ("resistor", "capacitor"):
        pkgs = Counter()
        detail: dict[str, str] = {}
        for p in netlist.parts:
            if p.category != cat:
                continue
            fp = _norm_package(p.footprint)
            if fp:
                pkgs[fp] += 1
                detail[p.refdes] = fp
        if sum(pkgs.values()) < 4 or len(pkgs) < 2:
            continue
        dominant = pkgs.most_common(1)[0][0]
        odd = [(r, f) for r, f in detail.items() if f != dominant]
        if 0 < len(odd) <= 2:
            return [Violation(
                rule_id="DFM-003", severity="W",
                message_cn=(
                    f"{cat} 里混入与主力封装 {dominant} 不同的料："
                    f"{', '.join(f'{r}({f})' for r, f in odd)}。"
                    f"多半是换料时封装没同步——实物比焊盘大/小都焊不上，"
                    f"贴片厂会直接停线。"
                ),
                location=[r for r, _ in odd],
                suggested_fix="核对该料的封装与 BOM 型号是否匹配",
                fix_kind=FixKind.TOOL,
            )]
    return []
