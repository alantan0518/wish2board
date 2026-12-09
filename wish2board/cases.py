"""参考设计知识库（Agent 的「设计意图来源」）。

设计原则：这里只存【意图】——模块划分、位号、立创编号、逐脚网名、对外端口，
不含任何 EDA 坐标 / uuid / 会话信息。坐标与几何一律由 SchematicEngineer 代码算，
LLM 只负责「选哪些模块、叫什么名字、要不要改网名」，这正是防幻觉的结构性边界。

数据来源：
  - 1.pdf「USB 简易电流表」真实原理图（2026-11-04，V1.0，A4 单页 9 分区）
  - docs/evidence/minloop-parts-probe-*.json / minloop-pins2-*.json
    所有立创编号均已实查可放置，引脚表均已实读（不靠猜）。

与旧版的区别（用户 2026-12-09 验收质疑后重做）：
  旧版是「模块接口定义图」——MCU / Type-C / LDO 都是 2P 端子占位，3V3 无源、
  ADC 无人读、USB 无输出直通，DRC 能过但功能不成立。
  本版是**最小可用闭环**：LDO 实体产生 3V3、MCU 实体 PA1/PA2 接 ADC、
  Type-C 输入经 10mΩ 采样电阻直通 USB-A 输出、D+/D- 直通；
  每个网名至少 2 个端点。闭环由 engineer._closure_audit 硬校验，不信 DRC。
"""
from __future__ import annotations

from typing import Any

# 已实机验证可放置的料（检索词按可靠性排序，找不到预定编号时按顺序换料）
# 关键词第一项必须是「唯一命中」的精确型号/参数，避免库搜索波动换错料。
VERIFIED_PARTS: dict[str, dict[str, Any]] = {
    # ---- 阻容 ----
    "C5123581": {"keywords": ["10k 0603 1%", "10k 0603"], "value": "10kΩ ±0.1%",
                 "desc": "0603 精密电阻"},
    "C5123587": {"keywords": ["5.1k 0603"], "value": "5.1kΩ", "desc": "CC 下拉电阻"},
    "C2912579": {"keywords": ["100k 0603 1%"], "value": "100kΩ ±1%",
                 "desc": "电压分压上臂"},
    "C2904521": {"keywords": ["4.7k 0603"], "value": "4.7kΩ ±1%",
                 "desc": "I2C 上拉电阻"},
    "C7436384": {"keywords": ["LRBM25GGER010", "10mΩ 2512", "2512 10mR 采样电阻"],
                 "value": "10mΩ", "desc": "2512 采样电阻"},
    "C56174830": {"keywords": ["100nF 0603"], "value": "100nF", "desc": "0603 去耦电容"},
    "C466771": {"keywords": ["1uF 0603 X5R"], "value": "1uF", "desc": "0603 LDO 输入输出电容"},
    "C1853149": {"keywords": ["CC0603FRNPO8BN120", "12pF NPO 0603"],
                 "value": "12pF", "desc": "0603 晶振负载电容"},
    # ---- 芯片 ----
    "C485517": {"keywords": ["TLV75733PDBVR"], "value": "TLV75733PDBVR",
                "desc": "3.3V LDO（+5V→3V3，SOT-23-5）"},
    "C2904381": {"keywords": ["LMV321"], "value": "LMV321", "desc": "单通道轨到轨运放"},
    "C131913": {"keywords": ["INA199A2DCKR"], "value": "INA199A2DCKR",
                "desc": "电流检测放大器"},
    "C8734": {"keywords": ["STM32F103C8T6"], "value": "STM32F103C8T6",
              "desc": "主控 MCU（LQFP48）"},
    # ---- 连接器 / 保护 / 机电 ----
    "C165948": {"keywords": ["TYPE-C-31-M-12"], "value": "TYPE-C-31-M-12",
                "desc": "Type-C 16P 输入母座"},
    "C456018": {"keywords": ["AF 90 WJDG"], "value": "AF 90 WJDG",
                "desc": "USB Type-A 母座输出"},
    "C883134": {"keywords": ["BSMD1206-200-6V"], "value": "BSMD1206-200-6V",
                "desc": "VBUS 自恢复保险丝"},
    "C2985633": {"keywords": ["SMF5.0CA"], "value": "SMF5.0CA", "desc": "VBUS TVS"},
    "C42448903": {"keywords": ["8MHz 无源晶振"], "value": "8MHz", "desc": "MCU 主晶振"},
    "C393942": {"keywords": ["TS24CA"], "value": "TS24CA", "desc": "轻触按键"},
    "C492403": {"keywords": ["HDR-M-2.54_1x4"], "value": "1x4 2.54",
                "desc": "SWD / OLED 接口排针"},
    "C2895155": {"keywords": ["KF301-2P"], "value": "KF301-2P",
                 "desc": "2P 接线端子（旧版占位料，本版未使用）"},
}

# 电源/地网名 → 就近放符号；其余网名走短桩 + 网名标签
POWER_NETS = {"3V3", "VBUS", "+5V"}
GROUND_NETS = {"GND"}

CASE_USB_AMMETER: dict[str, Any] = {
    "case_id": "usb_ammeter",
    "title": "USB 简易电流表",
    "reference": "1.pdf USB 简易电流表（2026-11-04 V1.0，A4 单页 9 分区）",
    "note": (
        "最小可用闭环：VBUS→F1→+5V→TLV75733PDBVR→3V3（LDO 实体供电）；"
        "10mΩ 采样电阻串在 IN+ / IN- 之间，IN- 直连 USB-A 输出 VCC，D+/D- 直通；"
        "INA199 → ADC_CURRENT → MCU PA1，电压分压 → ADC_VOLTAGE → MCU PA2；"
        "MCU STM32F103C8T6 含晶振/复位/BOOT0/SWD 最小系统；"
        "OLED I2C 上拉与 MODE 按键接 MCU GPIO。每个网名至少 2 个端点。"
        "未用脚一律打 X。不再使用无电气作用的菱形装饰图形。"
    ),
    "parts": VERIFIED_PARTS,
    # ---- 功能闭环硬约束（engineer._closure_audit 逐条校验，不信 DRC）----
    "closure": {
        "min_endpoints": 2,
        "power_sources": {"3V3": "U1.5", "+5V": "F1.2", "VBUS": "J1.A4B9"},
        "adc_sinks": {"ADC_CURRENT": "U4.11", "ADC_VOLTAGE": "U4.12"},
        "usb_through": {
            "USB_D+": ["J1", "J2"],
            "USB_D-": ["J1", "J2"],
            "IN-": ["R5", "J2"],
        },
    },
    "modules": [
        {
            "id": "usb_in",
            "title": "① USB Type-C 输入",
            "note": "VBUS→F1→+5V；CC1/CC2 5.1k 下拉；D+/D- 直通到输出",
            "interface": "VBUS → ② LDO  |  USB_D± → ④ 输出  |  +5V → ②/③",
            # 版面：A4 图框内矩形框 + cols×rows 单元网格；cell=(col,row,跨列,跨行)。
            # 坐标由 engineer 代码换算，LLM 不碰几何（2026-12-09 修重叠：按符号真实尺寸分格）
            "layout": {"box": [100, 600, 400, 190], "cols": 5, "rows": 3},
            "bom": [
                {"ref": "J1", "lcsc": "C165948", "role": "Type-C 16P 输入母座",
                 "cell": [0, 0, 3, 3]},
                {"ref": "R1", "lcsc": "C5123587", "role": "CC1 5.1k 下拉",
                 "cell": [3, 0]},
                {"ref": "R2", "lcsc": "C5123587", "role": "CC2 5.1k 下拉",
                 "cell": [4, 0]},
                {"ref": "F1", "lcsc": "C883134", "role": "VBUS 保险丝 → +5V",
                 "cell": [3, 1]},
                {"ref": "D1", "lcsc": "C2985633", "role": "+5V TVS 保护",
                 "cell": [4, 1]},
                {"ref": "C1", "lcsc": "C56174830", "role": "VBUS 输入去耦",
                 "cell": [3, 2]},
            ],
            "pin_nets": {
                "J1": {"A4B9": "VBUS", "B4A9": "VBUS", "A1B12": "GND", "B1A12": "GND",
                       "A5": "CC1", "B5": "CC2", "A6": "USB_D+", "B6": "USB_D+",
                       "A7": "USB_D-", "B7": "USB_D-",
                       "1": "GND", "2": "GND", "3": "GND", "4": "GND"},
                # A8 / B8（SBU1/SBU2）故意不写 → 自动打 X
                "R1": {"1": "CC1", "2": "GND"},
                "R2": {"1": "CC2", "2": "GND"},
                "F1": {"1": "VBUS", "2": "+5V"},
                "D1": {"1": "+5V", "2": "GND"},
                "C1": {"1": "VBUS", "2": "GND"},
            },
            "ports": ["VBUS", "+5V", "CC1", "CC2", "USB_D+", "USB_D-"],
        },
        {
            "id": "ldo",
            "title": "② LDO 电源（+5V → 3V3）",
            "note": "TLV75733PDBVR：IN/EN 接 +5V，OUT 产生 3V3；4 脚 NC 打 X",
            "interface": "3V3 → ③ 采样 / ⑤ MCU / ⑥ 显示",
            "layout": {"box": [510, 600, 230, 190], "cols": 3, "rows": 2},
            "bom": [
                {"ref": "U1", "lcsc": "C485517", "role": "3.3V LDO（电源网有源器件）",
                 "cell": [0, 0]},
                {"ref": "C2", "lcsc": "C466771", "role": "LDO 输入 1uF",
                 "cell": [1, 0]},
                {"ref": "C3", "lcsc": "C466771", "role": "LDO 输出 1uF",
                 "cell": [2, 0]},
            ],
            "pin_nets": {
                "U1": {"1": "+5V", "2": "GND", "3": "+5V", "5": "3V3"},  # 4=NC → X
                "C2": {"1": "+5V", "2": "GND"},
                "C3": {"1": "3V3", "2": "GND"},
            },
            "ports": ["+5V", "3V3"],
        },
        {
            "id": "sense",
            "title": "③ 电流 / 电压采样",
            "note": "10mΩ → INA199 → ADC_CURRENT；LMV321 跟随 1.65V REF；100k/10k 分压 → ADC_VOLTAGE",
            "interface": "ADC_CURRENT → ⑤ PA1  |  ADC_VOLTAGE → ⑤ PA2  |  IN- → ④ VCC",
            "layout": {"box": [750, 600, 370, 190], "cols": 4, "rows": 3},
            "bom": [
                {"ref": "R5", "lcsc": "C7436384", "role": "10mΩ 采样电阻（串在 VBUS 路径）",
                 "cell": [0, 0]},
                {"ref": "U2", "lcsc": "C131913", "role": "INA199A2 电流检测放大器",
                 "cell": [1, 0]},
                {"ref": "C4", "lcsc": "C56174830", "role": "U2 去耦",
                 "cell": [3, 0]},
                {"ref": "U3", "lcsc": "C2904381", "role": "LMV321 1.65V 参考跟随",
                 "cell": [2, 0, 1, 2]},
                {"ref": "R3", "lcsc": "C5123581", "role": "参考分压上臂 10k",
                 "cell": [0, 1]},
                {"ref": "R4", "lcsc": "C5123581", "role": "参考分压下臂 10k",
                 "cell": [1, 1]},
                {"ref": "C5", "lcsc": "C56174830", "role": "U3 去耦",
                 "cell": [3, 1]},
                {"ref": "R6", "lcsc": "C2912579", "role": "电压分压上臂 100k",
                 "cell": [0, 2]},
                {"ref": "R7", "lcsc": "C5123581", "role": "电压分压下臂 10k",
                 "cell": [1, 2]},
                {"ref": "C6", "lcsc": "C56174830", "role": "ADC_VOLTAGE 滤波",
                 "cell": [3, 2]},
            ],
            "pin_nets": {
                "R5": {"1": "IN+", "2": "IN-"},
                # INA199 真实脚位：1 REF / 2 GND / 3 V+ / 4 IN+ / 5 IN- / 6 OUT
                "U2": {"1": "VREF_BUF", "2": "GND", "3": "3V3",
                       "4": "IN+", "5": "IN-", "6": "ADC_CURRENT"},
                "C4": {"1": "3V3", "2": "GND"},
                # LMV321 真实脚位：1 IN+ / 2 GND / 3 IN- / 4 OUT / 5 VCC+
                "U3": {"1": "VREF_1V65", "2": "GND", "3": "VREF_BUF",
                       "4": "VREF_BUF", "5": "3V3"},
                "R3": {"1": "3V3", "2": "VREF_1V65"},
                "R4": {"1": "VREF_1V65", "2": "GND"},
                "C5": {"1": "3V3", "2": "GND"},
                "R6": {"1": "+5V", "2": "ADC_VOLTAGE"},
                "R7": {"1": "ADC_VOLTAGE", "2": "GND"},
                "C6": {"1": "ADC_VOLTAGE", "2": "GND"},
            },
            "ports": ["IN+", "IN-", "ADC_CURRENT", "ADC_VOLTAGE", "VREF_BUF"],
        },
        {
            "id": "usb_out",
            "title": "④ USB Type-A 输出",
            "note": "VCC 接 IN-（采样电阻之后），D+/D- 与输入直通，完成电流表串联",
            "interface": "IN- ← ③ 采样电阻  |  USB_D± ← ① 输入",
            "layout": {"box": [100, 470, 340, 110], "cols": 1, "rows": 1},
            "bom": [
                {"ref": "J2", "lcsc": "C456018", "role": "USB-A 母座输出",
                 "cell": [0, 0]},
            ],
            "pin_nets": {
                "J2": {"1": "IN-", "2": "USB_D-", "3": "USB_D+",
                       "4": "GND", "5": "GND"},
            },
            "ports": ["IN-", "USB_D+", "USB_D-"],
        },
        {
            "id": "mcu",
            "title": "⑤ 主控 MCU（STM32F103C8T6）",
            "note": "PA1/PA2 读 ADC；PA6/PA7 I2C；PA11 MODE；PA13/14 SWD；晶振/复位/BOOT0 最小系统",
            "interface": "ADC_CURRENT ← ③  |  ADC_VOLTAGE ← ③  |  I2C1_SCL/SDA → ⑥",
            "layout": {"box": [450, 280, 670, 310], "cols": 5, "rows": 4},
            "bom": [
                {"ref": "U4", "lcsc": "C8734", "role": "STM32F103C8T6 主控（48 脚，未用脚打 X）",
                 "cell": [0, 0, 2, 4]},
                {"ref": "C7", "lcsc": "C56174830", "role": "VDDA 去耦",
                 "cell": [2, 0]},
                {"ref": "C8", "lcsc": "C56174830", "role": "VDD_1 去耦",
                 "cell": [3, 0]},
                {"ref": "C9", "lcsc": "C56174830", "role": "VDD_2 去耦",
                 "cell": [4, 0]},
                {"ref": "C10", "lcsc": "C56174830", "role": "VDD_3 去耦",
                 "cell": [2, 1]},
                {"ref": "X1", "lcsc": "C42448903", "role": "8MHz 主晶振",
                 "cell": [3, 1]},
                {"ref": "C11", "lcsc": "C1853149", "role": "OSC_IN 负载 12pF",
                 "cell": [4, 1]},
                {"ref": "C12", "lcsc": "C1853149", "role": "OSC_OUT 负载 12pF",
                 "cell": [2, 2]},
                {"ref": "R8", "lcsc": "C5123581", "role": "NRST 10k 上拉",
                 "cell": [3, 2]},
                {"ref": "C13", "lcsc": "C56174830", "role": "NRST 消抖 100nF",
                 "cell": [4, 2]},
                {"ref": "R9", "lcsc": "C5123581", "role": "BOOT0 10k 下拉",
                 "cell": [2, 3]},
                {"ref": "SW1", "lcsc": "C393942", "role": "NRST 复位按键",
                 "cell": [3, 3]},
                {"ref": "H2", "lcsc": "C492403", "role": "SWD 下载接口 1x4",
                 "cell": [4, 3]},
            ],
            "pin_nets": {
                "U4": {"1": "3V3", "5": "OSC_IN", "6": "OSC_OUT", "7": "NRST",
                       "8": "GND", "9": "3V3", "11": "ADC_CURRENT", "12": "ADC_VOLTAGE",
                       "16": "I2C1_SCL", "17": "I2C1_SDA", "23": "GND", "24": "3V3",
                       "32": "MODE", "34": "SWDIO", "35": "GND", "36": "3V3",
                       "37": "SWCLK", "44": "BOOT0", "47": "GND", "48": "3V3"},
                # 其余 28 脚（PA0/PA3-5/PB*/PA8-10/PA12/PA15 等）自动打 X
                "C7": {"1": "3V3", "2": "GND"},
                "C8": {"1": "3V3", "2": "GND"},
                "C9": {"1": "3V3", "2": "GND"},
                "C10": {"1": "3V3", "2": "GND"},
                "X1": {"1": "OSC_IN", "2": "OSC_OUT"},
                "C11": {"1": "OSC_IN", "2": "GND"},
                "C12": {"1": "OSC_OUT", "2": "GND"},
                "R8": {"1": "3V3", "2": "NRST"},
                "C13": {"1": "NRST", "2": "GND"},
                "R9": {"1": "BOOT0", "2": "GND"},
                "SW1": {"1": "NRST", "2": "GND", "3": "GND", "4": "GND"},
                "H2": {"1": "3V3", "2": "GND", "3": "SWCLK", "4": "SWDIO"},
            },
            "ports": ["ADC_CURRENT", "ADC_VOLTAGE", "I2C1_SCL", "I2C1_SDA",
                      "MODE", "SWDIO", "SWCLK", "OSC_IN", "OSC_OUT", "NRST", "BOOT0"],
        },
        {
            "id": "hmi",
            "title": "⑥ 屏幕接口 / 按键",
            "note": "OLED I2C 4.7k 上拉到 3V3；MODE 按键 10k 上拉 + 100nF 消抖",
            "interface": "I2C1_SCL/SDA ← ⑤ PA6/PA7  |  MODE ← ⑤ PA11",
            "layout": {"box": [100, 280, 340, 180], "cols": 3, "rows": 2},
            "bom": [
                {"ref": "H1", "lcsc": "C492403", "role": "OLED I2C 接口 1x4",
                 "cell": [0, 0]},
                {"ref": "R10", "lcsc": "C2904521", "role": "I2C1_SCL 4.7k 上拉",
                 "cell": [1, 0]},
                {"ref": "R11", "lcsc": "C2904521", "role": "I2C1_SDA 4.7k 上拉",
                 "cell": [2, 0]},
                {"ref": "R12", "lcsc": "C5123581", "role": "MODE 10k 上拉",
                 "cell": [0, 1]},
                {"ref": "SW2", "lcsc": "C393942", "role": "MODE 按键",
                 "cell": [1, 1]},
                {"ref": "C14", "lcsc": "C56174830", "role": "MODE 消抖 100nF",
                 "cell": [2, 1]},
            ],
            "pin_nets": {
                "H1": {"1": "3V3", "2": "GND", "3": "I2C1_SCL", "4": "I2C1_SDA"},
                "R10": {"1": "3V3", "2": "I2C1_SCL"},
                "R11": {"1": "3V3", "2": "I2C1_SDA"},
                "R12": {"1": "3V3", "2": "MODE"},
                "SW2": {"1": "MODE", "2": "GND", "3": "GND", "4": "GND"},
                "C14": {"1": "MODE", "2": "GND"},
            },
            "ports": ["I2C1_SCL", "I2C1_SDA", "MODE"],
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
