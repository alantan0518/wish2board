"""参考设计知识库（Agent 的「设计意图来源」）。

设计原则：这里只存【意图】——模块划分、位号、立创编号、逐脚网名、对外端口，
不含任何 EDA 坐标 / uuid / 会话信息。坐标与几何一律由 SchematicEngineer 代码算，
LLM 只负责「选哪些模块、叫什么名字、要不要改网名」，这正是防幻觉的结构性边界。

数据来源：docs/evidence/eng-sch-140636/（已实机验证可放置、引脚表已实读），
以及 1.pdf「USB 简易电流表」的模块划分。所有编号均为嘉立创来源库实测可放置料。
"""
from __future__ import annotations

from typing import Any

# 已实机验证可放置的料（检索词按可靠性排序，找不到预定编号时按顺序换料）
VERIFIED_PARTS: dict[str, dict[str, Any]] = {
    "C5123581": {"keywords": ["10k 0603 1%", "10k 0603"], "value": "10kΩ ±0.1%",
                 "desc": "0603 精密电阻"},
    "C56174830": {"keywords": ["100nF 0603"], "value": "100nF", "desc": "0603 去耦电容"},
    "C2904381": {"keywords": ["LMV321"], "value": "LMV321", "desc": "单通道轨到轨运放"},
    "C131913": {"keywords": ["INA199A2DCKR"], "value": "INA199A2DCKR",
                "desc": "电流检测放大器"},
    "C7436384": {"keywords": ["10mΩ 2512", "LRBM25GGER010", "2512 10mR 采样电阻"],
                 "value": "10mΩ", "desc": "2512 采样电阻"},
    "C2895155": {"keywords": ["KF301-2P", "接线端子 2P 5.08", "2P 接线端子"],
                 "value": "KF301-2P", "desc": "2P 接线端子（实测无 ATTRMATCHCODE 警告）"},
}

# 电源/地网名 → 就近放符号；其余网名走短桩 + 网名标签
POWER_NETS = {"3V3", "VBUS", "+5V"}
GROUND_NETS = {"GND"}

CASE_USB_AMMETER: dict[str, Any] = {
    "case_id": "usb_ammeter",
    "title": "USB 简易电流表",
    "reference": "1.pdf USB 简易电流表（A4 横向、9 个矩形功能分区）",
    "note": (
        "本案例按真实工程图的模块化画法组织：每个矩形分区框内只画模块内短桩，"
        "模块之间完全靠同名网络 / 菱形端口对接，不画跨模块长线。"
        "电源与地用就近符号，未使用引脚一律打 X。"
        "主控 / Type-C / LDO 的实体芯片在本版以「接口端子 + 网名端口」表达模块边界，"
        "其内部电路在子页展开（与真实图里 MCU 每脚直接标网名的做法是同一层抽象）。"
    ),
    "parts": VERIFIED_PARTS,
    "modules": [
        {
            "id": "power",
            "title": "USB 输入与电源  USB INPUT & POWER",
            "note": "VBUS 输入 / CC 下拉 / 输入输出去耦；VBUS→3V3 LDO 本体在电源子页展开",
            "bom": [
                {"ref": "J1", "lcsc": "C2895155", "role": "USB VBUS 输入接口"},
                {"ref": "R1", "lcsc": "C5123581", "role": "CC1 下拉"},
                {"ref": "R2", "lcsc": "C5123581", "role": "CC2 下拉"},
                {"ref": "C1", "lcsc": "C56174830", "role": "VBUS 输入去耦"},
                {"ref": "C2", "lcsc": "C56174830", "role": "3V3 输出去耦"},
                {"ref": "J2", "lcsc": "C2895155", "role": "LDO 电源子页接口"},
            ],
            "pin_nets": {
                "J1": {"1": "VBUS", "2": "GND"},
                "R1": {"1": "CC1", "2": "GND"},
                "R2": {"1": "CC2", "2": "GND"},
                "C1": {"1": "VBUS", "2": "GND"},
                "C2": {"1": "3V3", "2": "GND"},
                "J2": {"1": "VBUS", "2": "GND"},
            },
            "ports": ["VBUS", "CC1", "CC2", "3V3"],
        },
        {
            "id": "vref",
            "title": "1.65V 参考电压  VREF",
            "note": "10k 分压 → LMV321 电压跟随，给电流检测放大器提供 REF",
            "bom": [
                {"ref": "R3", "lcsc": "C5123581", "role": "分压上臂"},
                {"ref": "R4", "lcsc": "C5123581", "role": "分压下臂"},
                {"ref": "U1", "lcsc": "C2904381", "role": "参考电压跟随器"},
                {"ref": "C3", "lcsc": "C56174830", "role": "U1 去耦"},
            ],
            "pin_nets": {
                "R3": {"1": "3V3", "2": "VREF_1V65"},
                "R4": {"1": "VREF_1V65", "2": "GND"},
                "U1": {"1": "VREF_1V65", "3": "VREF_BUF", "4": "VREF_BUF",
                       "5": "3V3", "2": "GND"},
                "C3": {"1": "3V3", "2": "GND"},
            },
            "ports": ["VREF_BUF"],
        },
        {
            "id": "sense",
            "title": "电流 / 电压采样  CURRENT & VOLTAGE SENSE",
            "note": "10mΩ 采样电阻 → INA199A2 → ADC_CURRENT；电阻分压 → ADC_VOLTAGE",
            "bom": [
                {"ref": "R5", "lcsc": "C7436384", "role": "10mΩ 采样电阻"},
                {"ref": "U2", "lcsc": "C131913", "role": "电流检测放大器"},
                {"ref": "C4", "lcsc": "C56174830", "role": "U2 去耦"},
                {"ref": "R6", "lcsc": "C5123581", "role": "电压分压上臂"},
                {"ref": "R7", "lcsc": "C5123581", "role": "电压分压下臂"},
                {"ref": "C5", "lcsc": "C56174830", "role": "ADC 滤波"},
            ],
            "pin_nets": {
                "R5": {"1": "IN_PLUS", "2": "IN_MINUS"},
                "U2": {"1": "GND", "2": "GND", "3": "3V3", "4": "IN_PLUS",
                       "5": "IN_MINUS", "6": "ADC_CURRENT"},
                "C4": {"1": "3V3", "2": "GND"},
                "R6": {"1": "VBUS_SENSE", "2": "ADC_VOLTAGE"},
                "R7": {"1": "ADC_VOLTAGE", "2": "GND"},
                "C5": {"1": "ADC_VOLTAGE", "2": "GND"},
            },
            "ports": ["IN_PLUS", "IN_MINUS", "ADC_CURRENT", "VBUS_SENSE", "ADC_VOLTAGE"],
        },
        {
            "id": "mcu",
            "title": "主控 / 显示 / 按键  MCU & OLED",
            "note": "MCU 本体在子页展开；U3 为预留运放，5 个未用脚全部打 X 覆盖",
            "bom": [
                {"ref": "J3", "lcsc": "C2895155", "role": "MCU 电源接口"},
                {"ref": "J4", "lcsc": "C2895155", "role": "ADC 采样接口"},
                {"ref": "J5", "lcsc": "C2895155", "role": "OLED I2C 接口"},
                {"ref": "R8", "lcsc": "C5123581", "role": "按键上拉"},
                {"ref": "C6", "lcsc": "C56174830", "role": "MCU 去耦"},
                {"ref": "U3", "lcsc": "C2904381", "role": "预留运放（未用脚全部 NC X）"},
            ],
            "pin_nets": {
                "J3": {"1": "3V3", "2": "GND"},
                "J4": {"1": "ADC_CURRENT", "2": "ADC_VOLTAGE"},
                "J5": {"1": "OLED_SDA", "2": "OLED_SCL"},
                "R8": {"1": "KEY", "2": "GND"},
                "C6": {"1": "3V3", "2": "GND"},
            },
            "ports": ["ADC_CURRENT", "ADC_VOLTAGE", "OLED_SDA", "OLED_SCL", "KEY"],
        },
    ],
}


def get_case(case_id: str = "usb_ammeter") -> dict[str, Any]:
    """返回参考设计（供 case_library 工具调用）。"""
    if case_id != CASE_USB_AMMETER["case_id"]:
        return {"ok": False, "error": f"未知案例 {case_id}",
                "available": [CASE_USB_AMMETER["case_id"]]}
    return {"ok": True, "case": CASE_USB_AMMETER}


def expand_modules(module_ids: list[str]) -> list[dict[str, Any]]:
    """把 LLM 选中的模块 id 展开成完整设计意图（BOM / 逐脚网名 / 端口）。"""
    by_id = {m["id"]: m for m in CASE_USB_AMMETER["modules"]}
    out: list[dict[str, Any]] = []
    for mid in module_ids:
        m = by_id.get(mid)
        if not m:
            raise ValueError(f"未知模块 id '{mid}'，可选：{sorted(by_id)}")
        out.append(dict(m))          # 浅拷贝，engineer 只做只读展开
    return out
