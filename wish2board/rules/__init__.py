"""规则引擎：确定性校验（不走 LLM）+ 归一化网表模型 + PCB 数据快照。

网表侧 14 条（RULES / scan）读原理图导出网表；
PCB 侧 2 条（PCB_RULES / scan_pcb）读设计规则、走线、器件包围盒、板框，
数据源不同，因此分开注册、分开执行，避免虚报"已执行 N 条"。
"""

from __future__ import annotations

from .engine import (
    RULES,
    Violation,
    registered_total,
    rule,
    scan,
    scan_all,
    summary,
)
from . import v2 as _v2  # noqa: F401 —— v2 的 18 条规则 import 即注册进 RULES
from .netlist import (
    Netlist,
    Part,
    Pin,
    export_normalized,
    load_netlist,
    parse_jlceda,
    parse_netlist,
    parse_normalized,
)
from .pcb import (
    PCB_RULES,
    BoardOutline,
    DesignRules,
    PcbSnapshot,
    PlacedPart,
    Track,
    export_gate,
    normalize_pcb_raw,
    parse_pcb,
    scan_pcb,
)

__all__ = [
    "RULES",
    "Violation",
    "rule",
    "scan",
    "scan_all",
    "registered_total",
    "summary",
    "Netlist",
    "Part",
    "Pin",
    "export_normalized",
    "load_netlist",
    "parse_jlceda",
    "parse_netlist",
    "parse_normalized",
    "PCB_RULES",
    "PcbSnapshot",
    "DesignRules",
    "Track",
    "PlacedPart",
    "BoardOutline",
    "export_gate",
    "normalize_pcb_raw",
    "parse_pcb",
    "scan_pcb",
]
