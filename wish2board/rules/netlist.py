"""网表数据模型与解析。

⚠️ Phase 0 必须实测确认：嘉立创EDA CLI 导出的网表/BOM 真实格式。
   官方提供 `lceda-pro doc format` 查询设计文件格式参考（.eprj3），
   本模块的解析器需在拿到真实样本后校准。

设计原则：所有规则只依赖本模块定义的【归一化中间表示 Netlist】，
不直接依赖厂商导出格式 → 换导出格式只需改 parser，规则引擎零改动。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Pin:
    number: str
    net: str | None = None          # 悬空引脚 net = None（对应规则 NET-001）
    electrical: str = "unspecified" # power / ground / input / output / bidirectional / passive


@dataclass
class Part:
    refdes: str                     # 位号，如 U1 / R5 / C12
    value: str = ""
    footprint: str = ""
    lcsc: str = ""                  # 立创编号（BOM 合规硬指标）
    category: str = ""              # resistor / capacitor / ic / connector / led / diode / inductor
    pins: dict[str, Pin] = field(default_factory=dict)
    params: dict[str, Any] = field(default_factory=dict)   # resistance / capacitance / voltage …

    @property
    def prefix(self) -> str:
        return "".join(ch for ch in self.refdes[:2] if ch.isalpha()).upper()

    def power_pins(self) -> list[Pin]:
        return [p for p in self.pins.values() if p.electrical == "power"]

    def ground_pins(self) -> list[Pin]:
        return [p for p in self.pins.values() if p.electrical == "ground"]


@dataclass
class Netlist:
    parts: list[Part] = field(default_factory=list)
    nets: dict[str, list[tuple[str, str]]] = field(default_factory=dict)   # net -> [(refdes, pin)]
    meta: dict[str, Any] = field(default_factory=dict)

    # ---------- 查询辅助（规则引擎靠这些做判断）----------
    def part(self, refdes: str) -> Part | None:
        for p in self.parts:
            if p.refdes.upper() == refdes.upper():
                return p
        return None

    def parts_by_category(self, category: str) -> list[Part]:
        return [p for p in self.parts if p.category == category]

    def parts_by_prefix(self, *prefixes: str) -> list[Part]:
        up = {x.upper() for x in prefixes}
        return [p for p in self.parts if p.prefix in up]

    def net_of(self, refdes: str, pin: str) -> str | None:
        part = self.part(refdes)
        if not part:
            return None
        p = part.pins.get(pin)
        return p.net if p else None

    def pins_on_net(self, net: str) -> list[tuple[str, str]]:
        return self.nets.get(net, [])

    def is_power_net(self, net: str) -> bool:
        return net.upper() in POWER_NET_HINTS or net.upper().startswith(("VCC", "VDD", "VBAT", "VBUS"))

    def is_ground_net(self, net: str) -> bool:
        return net.upper() in GROUND_NET_HINTS

    def all_nets(self) -> list[str]:
        return list(self.nets)

    def stats(self) -> dict[str, Any]:
        return {
            "parts": len(self.parts),
            "nets": len(self.nets),
            "pins": sum(len(p.pins) for p in self.parts),
            "no_lcsc": [p.refdes for p in self.parts if not p.lcsc],
            "floating_pins": [
                f"{p.refdes}.{num}" for p in self.parts for num, pin in p.pins.items() if not pin.net
            ],
        }


POWER_NET_HINTS = {"5V", "3V3", "3.3V", "1V8", "12V", "VBUS", "VCC", "VDD", "VBAT", "VCC3V3", "VCC5V"}
GROUND_NET_HINTS = {"GND", "AGND", "DGND", "PGND", "EARTH", "VSS"}


# ---------- 解析器 ----------

def load_netlist(path: str | Path) -> Netlist:
    """从归一化 JSON 网表加载（本项目自定义的中间表示）。"""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    return parse_normalized(data)


def parse_normalized(data: dict[str, Any]) -> Netlist:
    """解析归一化 JSON：

    {
      "meta": {...},
      "parts": [
        {"refdes":"U1","value":"CH32V203","footprint":"LQFP48","lcsc":"C2901907",
         "category":"ic","params":{},
         "pins":{"1":{"net":"3V3","electrical":"power"}, ...}}
      ],
      "nets": {"3V3":[["U1","1"],["C1","1"]], ...}
    }
    """
    parts: list[Part] = []
    for item in data.get("parts", []):
        pins = {}
        for num, spec in (item.get("pins") or {}).items():
            if isinstance(spec, dict):
                pins[num] = Pin(
                    number=num,
                    net=spec.get("net"),
                    electrical=spec.get("electrical", "unspecified"),
                )
            else:
                pins[num] = Pin(number=num, net=spec)
        parts.append(
            Part(
                refdes=str(item.get("refdes", "")),
                value=str(item.get("value", "")),
                footprint=str(item.get("footprint", "")),
                lcsc=str(item.get("lcsc", "")),
                category=str(item.get("category", "")).lower(),
                pins=pins,
                params=item.get("params", {}) or {},
            )
        )

    nets: dict[str, list[tuple[str, str]]] = {}
    for net, pins in (data.get("nets") or {}).items():
        nets[net] = [(str(a), str(b)) for a, b in pins]

    # nets 缺失时，从 parts 反推（保证规则引擎总能拿到连通关系）
    if not nets:
        for part in parts:
            for num, pin in part.pins.items():
                if pin.net:
                    nets.setdefault(pin.net, []).append((part.refdes, num))

    return Netlist(parts=parts, nets=nets, meta=data.get("meta", {}) or {})


def export_normalized(netlist: Netlist, path: str | Path) -> None:
    """把归一化网表写盘（作为评审可核验的中间产物）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "meta": netlist.meta,
        "parts": [
            {
                "refdes": p.refdes,
                "value": p.value,
                "footprint": p.footprint,
                "lcsc": p.lcsc,
                "category": p.category,
                "params": p.params,
                "pins": {n: {"net": pin.net, "electrical": pin.electrical} for n, pin in p.pins.items()},
            }
            for p in netlist.parts
        ],
        "nets": netlist.nets,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
