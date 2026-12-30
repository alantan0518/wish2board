"""PCB 侧规则校验器 —— J 类（PCB 设计规则与布局红线）。

为什么单独一个模块：
    A~I 类 14 条规则都读【原理图导出网表】(Netlist)，而 J 类 2 条读的是
    【PCB 数据快照】：设计规则、走线宽度、器件层位/包围盒/锁定、板框。
    两者数据源不同，混进 engine.RULES 会让 report 里的"已执行 N 条"变成
    虚报（网表扫描时 PCB 规则其实没数据、根本没跑）。因此这里用独立的
    PCB_RULES 表 + scan_pcb() 入口，只有调用方显式传入快照才执行 —— 
    不给数据就不算通过、也不算失败，如实不出现在报告里。

来源：2026《PCB Layout 工程师（初级）专业技术证书》模拟考试
      《DAPLink 调试器项目考试说明》，正文与评分表三处「否则按 0 分计算」。

坐标约定（避免歧义）：
    · 板框左下角为原点 (0,0)，板框范围 [0,w] × [0,h]（单位 mm）
    · 器件 (x_mm, y_mm) 是【中心点】，包围盒 w_mm × h_mm
    · 走线宽度单位 mil，层号 1=顶层 / 2=底层
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .engine import FixKind, Violation

# 考试默认阈值（与 rules/rules_v1.yaml 的 params 保持一致）。
# 允许快照自带 params 覆盖 —— 换工艺/换考试要求时不用改代码。
DEFAULT_PARAMS: dict[str, Any] = {
    "clearance_min_mil": 6.0,
    "signal_width_min_mil": 8.0,
    "power_width_preferred_mil": 20.0,
    "power_width_neck_min_mil": 8.0,
    "via_outer_min_mil": 24.0,
    "via_inner_min_mil": 12.0,
    "max_layers": 2,
    "power_rule_name": "PWR",
    "power_class_name": "PWR_Class",
    "allowed_layer": "top",
    "position_tolerance_mm": 0.1,
    "require_locked": True,
    "require_outline_locked": True,
}


# ================= 归一化 PCB 数据模型 =================

@dataclass
class DesignRules:
    """设计规则面板里与考试直接相关的字段。None = 未提供（会被判为不合规）。"""

    clearance_mil: float | None = None            # 导线到导线间距
    min_width_mil: float | None = None            # 导线最小线宽
    default_width_mil: float | None = None        # 导线默认线宽
    power_rule_name: str = ""                     # 电源导线规则名（考试要求 PWR）
    power_rule_width_mil: float | None = None     # 电源规则默认线宽
    power_rule_min_width_mil: float | None = None # 电源规则最小线宽
    power_class_name: str = ""                    # 电源网络类名（考试要求 PWR_Class）
    power_class_nets: list[str] = field(default_factory=list)
    via_outer_mil: float | None = None            # 过孔外直径最小
    via_inner_mil: float | None = None            # 过孔内直径最小


@dataclass
class Track:
    net: str
    width_mil: float
    layer: int = 1


@dataclass
class PlacedPart:
    refdes: str
    layer: str = "top"
    x_mm: float = 0.0
    y_mm: float = 0.0
    w_mm: float = 0.0
    h_mm: float = 0.0
    rotation_deg: float = 0.0
    locked: bool = False

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        """(x0, y0, x1, y1)，由中心点 + 外形尺寸推出。"""
        return (self.x_mm - self.w_mm / 2, self.y_mm - self.h_mm / 2,
                self.x_mm + self.w_mm / 2, self.y_mm + self.h_mm / 2)


@dataclass
class BoardOutline:
    w_mm: float
    h_mm: float
    fillet_mm: float = 0.0
    origin: str = ""          # 考试要求 "bottom-left"
    locked: bool = False


@dataclass
class PcbSnapshot:
    design_rules: DesignRules = field(default_factory=DesignRules)
    tracks: list[Track] = field(default_factory=list)
    parts: list[PlacedPart] = field(default_factory=list)
    outline: BoardOutline | None = None
    # 考试指定坐标件：refdes -> {"x": 66, "y": 20, "rotation": 90}
    required_positions: dict[str, dict[str, Any]] = field(default_factory=dict)
    # 全部电源网络名（由网表识别后传入，用于核对 PWR_Class 是否收纳完整）
    power_nets: list[str] = field(default_factory=list)
    # 期望板框参数（可选）：提供时才校验尺寸/圆角/原点
    expected_outline: dict[str, Any] | None = None
    params: dict[str, Any] = field(default_factory=dict)

    def param(self, key: str) -> Any:
        return self.params.get(key, DEFAULT_PARAMS[key])


def parse_pcb(data: dict[str, Any]) -> PcbSnapshot:
    """从归一化 JSON 解析 PCB 数据快照（风格对齐 netlist.parse_normalized）。

    {
      "design_rules": {"clearance_mil": 6, "min_width_mil": 8,
                       "default_width_mil": 8, "power_rule_name": "PWR",
                       "power_rule_width_mil": 20, "power_rule_min_width_mil": 8,
                       "power_class_name": "PWR_Class",
                       "power_class_nets": ["3V3", "5V", "VBUS"],
                       "via_outer_mil": 24, "via_inner_mil": 12},
      "tracks": [{"net": "3V3", "width_mil": 20, "layer": 1}],
      "parts": [{"refdes": "U7", "layer": "top", "x_mm": 35, "y_mm": 20,
                 "w_mm": 10, "h_mm": 10, "rotation_deg": 0, "locked": true}],
      "outline": {"w_mm": 70, "h_mm": 40, "fillet_mm": 3,
                  "origin": "bottom-left", "locked": true},
      "required_positions": {"H1": {"x": 66, "y": 20, "rotation": 90}},
      "power_nets": ["3V3", "5V", "VBUS"],
      "expected_outline": {"w_mm": 70, "h_mm": 40,
                           "fillet_mm": 3, "origin": "bottom-left"}
    }
    """
    def _num(v: Any) -> float | None:
        if v is None or v == "":
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    dr = data.get("design_rules") or {}
    rules = DesignRules(
        clearance_mil=_num(dr.get("clearance_mil")),
        min_width_mil=_num(dr.get("min_width_mil")),
        default_width_mil=_num(dr.get("default_width_mil")),
        power_rule_name=str(dr.get("power_rule_name") or ""),
        power_rule_width_mil=_num(dr.get("power_rule_width_mil")),
        power_rule_min_width_mil=_num(dr.get("power_rule_min_width_mil")),
        power_class_name=str(dr.get("power_class_name") or ""),
        power_class_nets=[str(n) for n in (dr.get("power_class_nets") or [])],
        via_outer_mil=_num(dr.get("via_outer_mil")),
        via_inner_mil=_num(dr.get("via_inner_mil")),
    )

    tracks = [
        Track(net=str(t.get("net") or ""),
              width_mil=float(t.get("width_mil") or 0),
              layer=int(t.get("layer") or 1))
        for t in (data.get("tracks") or [])
    ]

    parts = [
        PlacedPart(
            refdes=str(p.get("refdes") or ""),
            layer=str(p.get("layer") or "top"),
            x_mm=float(p.get("x_mm") or 0), y_mm=float(p.get("y_mm") or 0),
            w_mm=float(p.get("w_mm") or 0), h_mm=float(p.get("h_mm") or 0),
            rotation_deg=float(p.get("rotation_deg") or 0),
            locked=bool(p.get("locked", False)),
        )
        for p in (data.get("parts") or [])
    ]

    outline = None
    ob = data.get("outline")
    if isinstance(ob, dict) and ob:
        outline = BoardOutline(
            w_mm=float(ob.get("w_mm") or 0), h_mm=float(ob.get("h_mm") or 0),
            fillet_mm=float(ob.get("fillet_mm") or 0),
            origin=str(ob.get("origin") or ""),
            locked=bool(ob.get("locked", False)),
        )

    return PcbSnapshot(
        design_rules=rules, tracks=tracks, parts=parts, outline=outline,
        required_positions=data.get("required_positions") or {},
        power_nets=[str(n) for n in (data.get("power_nets") or [])],
        expected_outline=data.get("expected_outline"),
        params=data.get("params") or {},
    )


MIL_TO_MM = 0.0254
MM_TO_MIL = 1.0 / 0.0254


def normalize_pcb_raw(raw: dict[str, Any], power_nets: list[str] | None = None) -> dict[str, Any]:
    """把 collect_pcb_snapshot.js 的原始读数归一化成 parse_pcb() 可吃的字典。

    单位与坐标约定（必须与 PcbSnapshot 的判据一致）：
      · 设计规则 mm → mil（1 mil = 0.0254 mm）
      · 图元尺寸/坐标 mil → mm
      · 坐标整体平移到【板框左下角 (0,0)】：板框 R 模式 (X,Y) 是左上角/顶边，
        底边 = Y - H，故 x_mm=(x_mil-X)*0.0254、y_mm=(y_mil-(Y-H))*0.0254
      · 层号 1=top，其余=bottom

    读不到的字段一律留 None / 空，绝不臆造 —— PCB-001 会把 None 判为「未设置」，
    这是对真实工程状态的如实反映，不是采集失败。
    """
    dr = raw.get("design_rules") or {}

    def to_mil(v: Any) -> float | None:
        return None if v is None else float(v) * MM_TO_MIL

    net_classes = raw.get("net_classes") or []
    pwr_class = next(
        (c for c in net_classes if str(c.get("name", "")).upper() == "PWR_CLASS"), None
    )
    design_rules = {
        "clearance_mil": to_mil(dr.get("clearance_mm")),
        "min_width_mil": to_mil(dr.get("min_width_mm")),
        "default_width_mil": to_mil(dr.get("default_width_mm")),
        # 客户端 4.1.128 无「PWR 导线规则」这一层配置对象（Physics.Track 是全局线宽表），如实留空
        "power_rule_name": "",
        "power_rule_width_mil": None,
        "power_rule_min_width_mil": None,
        "power_class_name": str(pwr_class.get("name", "")) if pwr_class else "",
        "power_class_nets": ([str(n) for n in (pwr_class.get("nets") or [])]
                             if pwr_class else []),
        "via_outer_mil": to_mil(dr.get("via_outer_mm")),
        "via_inner_mil": to_mil(dr.get("via_inner_mm")),
    }

    tracks = [
        {"net": str(t.get("net") or ""),
         "width_mil": float(t.get("width_mil") or 0),
         "layer": int(t.get("layer") or 1)}
        for t in (raw.get("tracks") or [])
        if t.get("width_mil") is not None
    ]

    ob = raw.get("outline") or {}
    has_outline = bool(ob) and float(ob.get("w_mil") or 0) > 0
    ox = float(ob.get("x_mil") or 0.0)
    bottom = float(ob.get("y_mil") or 0.0) - float(ob.get("h_mil") or 0.0)
    outline = None
    if has_outline:
        outline = {
            "w_mm": float(ob["w_mil"]) * MIL_TO_MM,
            "h_mm": float(ob["h_mil"]) * MIL_TO_MM,
            "fillet_mm": float(ob.get("fillet_mil") or 0) * MIL_TO_MM,
            "origin": "bottom-left",
            "locked": bool(ob.get("locked", False)),
        }

    parts = []
    for p in (raw.get("parts") or []):
        x = float(p.get("x_mil") or 0.0)
        y = float(p.get("y_mil") or 0.0)
        parts.append({
            "refdes": str(p.get("refdes") or ""),
            "layer": "top" if int(p.get("layer") or 0) == 1 else "bottom",
            "x_mm": (x - ox) * MIL_TO_MM,
            "y_mm": (y - bottom) * MIL_TO_MM,
            "w_mm": float(p.get("w_mil") or 0) * MIL_TO_MM,
            "h_mm": float(p.get("h_mil") or 0) * MIL_TO_MM,
            "rotation_deg": float(p.get("rotation_deg") or 0),
            "locked": bool(p.get("locked", False)),
        })

    return {
        "design_rules": design_rules,
        "tracks": tracks,
        "parts": parts,
        "outline": outline,
        # 主链路不预设考试指定坐标 / 70×40 板框，避免拿考试规格误判自动布局的板子
        "required_positions": {},
        "power_nets": [str(n) for n in (power_nets or [])],
        "expected_outline": None,
        "params": {},
        # 审计元数据：parse_pcb 会忽略未知键，落盘后供人工复核「数据从哪来」
        "meta": {
            "rule_config_name": raw.get("rule_config_name") or "",
            "counts": raw.get("counts") or {},
            "warnings": raw.get("warnings") or [],
            "all_nets": raw.get("all_nets") or [],
            "pours": raw.get("pours") or [],
            "vias": raw.get("vias") or [],
            "net_classes": net_classes,
            "source": "lceda-pro invoke / collect_pcb_snapshot.js（真数据，非仿真）",
        },
    }


# ================= 注册表 =================

PcbRuleFn = Callable[[PcbSnapshot], list[Violation]]
PCB_RULES: dict[str, PcbRuleFn] = {}


def pcb_rule(rule_id: str):
    def deco(fn: PcbRuleFn) -> PcbRuleFn:
        PCB_RULES[rule_id] = fn
        return fn
    return deco


def _v(rule_id: str, problems: list[dict[str, Any]], message: str,
       fix: str) -> Violation:
    return Violation(
        rule_id=rule_id, severity="E",
        message_cn=message,
        location=[str(p.get("location", "")) for p in problems if p.get("location")][:20],
        evidence={"problems": problems},
        suggested_fix=fix,
        fix_kind=FixKind.TOOL,
    )


# ================= PCB-001 设计规则与载流线宽合规 =================

@pcb_rule("PCB-001")
def pcb_design_rules(pcb: PcbSnapshot) -> list[Violation]:
    """考试设计规则：6mil 间距 / 8mil 信号 / 20mil 电源 / 24-12mil 过孔 / PWR_Class。

    电源走线 8~20mil 属于考试明文的「局部可缩到 8mil」，不算违规，
    但会记进 evidence["necks"] 供人工确认；<8mil 才判 E 级。
    """
    dr = pcb.design_rules
    problems: list[dict[str, Any]] = []

    def check(value: float | None, minimum: float, label: str, unit: str = "mil") -> None:
        if value is None:
            problems.append({"location": label, "issue": f"{label} 未设置（设计规则里读不到）"})
        elif value < minimum:
            problems.append({"location": label, "issue": f"{label} 只有 {value:g}{unit}，要求 ≥{minimum:g}{unit}",
                             "actual": value, "required": minimum})

    check(dr.clearance_mil, float(pcb.param("clearance_min_mil")), "导线间距")
    check(dr.min_width_mil, float(pcb.param("signal_width_min_mil")), "最小线宽")
    check(dr.default_width_mil, float(pcb.param("signal_width_min_mil")), "默认线宽")

    want_rule = str(pcb.param("power_rule_name"))
    if not dr.power_rule_name or dr.power_rule_name != want_rule:
        problems.append({"location": "电源导线规则",
                         "issue": f"缺少名为 {want_rule} 的电源导线规则（实为 {dr.power_rule_name or '无'}）"})
    check(dr.power_rule_width_mil, float(pcb.param("power_width_preferred_mil")),
          f"{want_rule} 规则默认线宽")
    check(dr.power_rule_min_width_mil, float(pcb.param("signal_width_min_mil")),
          f"{want_rule} 规则最小线宽")

    want_class = str(pcb.param("power_class_name"))
    if not dr.power_class_name or dr.power_class_name != want_class:
        problems.append({"location": "电源网络类",
                         "issue": f"缺少名为 {want_class} 的网络类（实为 {dr.power_class_name or '无'}）"})
    in_class = {n.upper() for n in dr.power_class_nets}
    missing_nets = [n for n in pcb.power_nets if n.upper() not in in_class]
    if pcb.power_nets and missing_nets:
        problems.append({"location": want_class,
                         "issue": f"有 {len(missing_nets)} 个电源网络没加入 {want_class}：{', '.join(missing_nets[:8])}",
                         "missing": missing_nets})

    check(dr.via_outer_mil, float(pcb.param("via_outer_min_mil")), "过孔外直径")
    check(dr.via_inner_mil, float(pcb.param("via_inner_min_mil")), "过孔内直径")

    # 实际走线：电源网 <8mil 判 E；8~20mil 记录为允许缩颈；信号 <8mil 判 E
    necks: list[dict[str, Any]] = []
    pwr = {n.upper() for n in pcb.power_nets}
    min_w = float(pcb.param("signal_width_min_mil"))
    pref_w = float(pcb.param("power_width_preferred_mil"))
    max_layer = int(pcb.param("max_layers"))
    for t in pcb.tracks:
        if t.layer not in tuple(range(1, max_layer + 1)):
            problems.append({"location": t.net or "( unnamed )",
                             "issue": f"网络 {t.net} 的走线出现在第 {t.layer} 层，超出 {max_layer} 层板范围"})
        is_pwr = t.net.upper() in pwr
        if t.width_mil < min_w:
            problems.append({"location": t.net or "( unnamed )",
                             "issue": f"{'电源' if is_pwr else '信号'}网络 {t.net} 有一段走线只有 {t.width_mil:g}mil，低于 {min_w:g}mil 下限",
                             "actual": t.width_mil})
        elif is_pwr and t.width_mil < pref_w:
            necks.append({"net": t.net, "width_mil": t.width_mil, "layer": t.layer})

    if not problems:
        return []

    detail = "；".join(p["issue"] for p in problems[:5])
    more = f"（另有 {len(problems) - 5} 项）" if len(problems) > 5 else ""
    return [_v(
        "PCB-001", problems,
        f"设计规则和载流线宽不合规：{detail}{more}。1A 电流走 8mil 的线会发热、压降变大，"
        f"板子能亮但不稳，用久了甚至烧线；而这些 DRC 通常不会提醒你 —— 考试里却是明确扣分项。",
        f"把间距设为 ≥{pcb.param('clearance_min_mil')}mil、信号线宽 ≥{min_w:g}mil；"
        f"新建 {want_rule} 规则（默认 {pref_w:g}mil / 最小 {min_w:g}mil）与 {want_class} 网络类并加入全部电源网；"
        f"过孔外径 ≥{pcb.param('via_outer_min_mil')}mil、内径 ≥{pcb.param('via_inner_min_mil')}mil；"
        f"对细于 {pref_w:g}mil 的电源走线加粗后重跑 DRC",
    )]


# ================= ASM-001 器件布局 0 分红线 =================

def _overlap(a: tuple[float, float, float, float],
             b: tuple[float, float, float, float]) -> bool:
    """AABB 相交（边界刚好相接不算重叠，用严格不等号）。"""
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


@pcb_rule("ASM-001")
def asm_layout_gate(pcb: PcbSnapshot) -> list[Violation]:
    """考试 0 分红线：全顶层 / 零重叠 / 不出板框 / 指定件坐标与锁定。"""
    problems: list[dict[str, Any]] = []
    allowed = str(pcb.param("allowed_layer"))
    tol = float(pcb.param("position_tolerance_mm"))
    require_locked = bool(pcb.param("require_locked"))

    for p in pcb.parts:
        if p.layer.lower() != allowed:
            problems.append({"location": p.refdes,
                             "issue": f"{p.refdes} 放在了 {p.layer} 层，考试要求全部器件在顶层"})

    # 两两包围盒相交
    for i, a in enumerate(pcb.parts):
        for b in pcb.parts[i + 1:]:
            if _overlap(a.bbox, b.bbox):
                problems.append({"location": f"{a.refdes}/{b.refdes}",
                                 "issue": f"{a.refdes} 与 {b.refdes} 的外形轮廓重叠，实物会装不下"})

    outline = pcb.outline
    if outline is None:
        problems.append({"location": "板框", "issue": "PCB 没有板框，无法判断器件是否越界"})
    else:
        for p in pcb.parts:
            x0, y0, x1, y1 = p.bbox
            if x0 < -tol or y0 < -tol or x1 > outline.w_mm + tol or y1 > outline.h_mm + tol:
                problems.append({"location": p.refdes,
                                 "issue": f"{p.refdes} 的外形超出板框（{outline.w_mm:g}×{outline.h_mm:g}mm）",
                                 "bbox": list(p.bbox)})
        if bool(pcb.param("require_outline_locked")) and not outline.locked:
            problems.append({"location": "板框", "issue": "板框未锁定，后续操作可能误拖动导致尺寸偏移"})
        exp = pcb.expected_outline
        if isinstance(exp, dict) and exp:
            for key, label in (("w_mm", "宽度"), ("h_mm", "高度"),
                               ("fillet_mm", "圆角半径")):
                if key in exp and abs(float(outline.__dict__[key]) - float(exp[key])) > tol:
                    problems.append({"location": "板框",
                                     "issue": f"板框{label} {outline.__dict__[key]:g}mm 与要求 {float(exp[key]):g}mm 不符"})
            if "origin" in exp and outline.origin != exp["origin"]:
                problems.append({"location": "板框",
                                 "issue": f"坐标原点为 {outline.origin or '未设置'}，要求 {exp['origin']}"})

    # 指定坐标件（考试：4 个 M3 孔、H1、U7）
    by_ref = {p.refdes.upper(): p for p in pcb.parts}
    for ref, want in (pcb.required_positions or {}).items():
        part = by_ref.get(ref.upper())
        if part is None:
            problems.append({"location": ref, "issue": f"找不到指定坐标器件 {ref}"})
            continue
        if "x" in want and abs(part.x_mm - float(want["x"])) > tol:
            problems.append({"location": ref,
                             "issue": f"{ref} X={part.x_mm:g}mm，要求 {float(want['x']):g}mm"})
        if "y" in want and abs(part.y_mm - float(want["y"])) > tol:
            problems.append({"location": ref,
                             "issue": f"{ref} Y={part.y_mm:g}mm，要求 {float(want['y']):g}mm"})
        if "rotation" in want and abs(part.rotation_deg - float(want["rotation"])) > tol:
            problems.append({"location": ref,
                             "issue": f"{ref} 旋转 {part.rotation_deg:g}°，要求 {float(want['rotation']):g}°"})
        if require_locked and not part.locked:
            problems.append({"location": ref, "issue": f"{ref} 未锁定，后续布局可能被移动"})

    if not problems:
        return []

    detail = "；".join(p["issue"] for p in problems[:5])
    more = f"（另有 {len(problems) - 5} 项）" if len(problems) > 5 else ""
    return [_v(
        "ASM-001", problems,
        f"器件布局踩到 0 分红线：{detail}{more}。器件放到底层、互相压在一起或超出板框，"
        f"板子回来根本装不上外壳、也焊不到 —— 考试明文规定这种情况整题按 0 分计算。",
        "把器件移回顶层；按外形包围盒避让重排重叠器件；越出板框的拉回；"
        "指定坐标件按考试坐标落位并锁定；改完重建铺铜再重跑 DRC",
    )]


# ================= EXPORT-001 导出红线闸门 =================

def export_gate(drc: dict[str, Any] | None,
                pcb_snapshot: dict[str, Any] | None,
                last_scan: dict[str, Any] | None) -> dict[str, Any]:
    """导出制造文件（Gerber/BOM/贴片坐标）前的代码级红线检查。

    红线四条（不满足任何一条都拒绝导出，不靠 LLM 自觉）：
      ① DRC 真实通过 —— 以代码记录的 eda_run_drc 结果为准，从未跑过 = 不通过
      ② PCB 数据快照已采集 —— 没快照 PCB-001/ASM-001 从未执行，红线状态未知
      ③ 快照采集后跑过全量规则扫描（网表侧+PCB 侧）且 E 级 = 0
      ④ 扫描发生在快照之后 —— 改了设计不重扫 = 旧结论无效（新鲜性）

    返回 {"ok": bool, "failures": [中文原因], "state": {...}}；
    纯函数不抛异常，供三个导出工具共用。
    """
    failures: list[str] = []
    # ① DRC
    if not drc:
        failures.append("从未运行 eda_run_drc：DRC 状态未知，按未通过处理")
    elif not bool(drc.get("passed")):
        errors = drc.get("errors") or []
        n = len(errors) if isinstance(errors, list) else "?"
        failures.append(f"DRC 未通过（{n} 项错误未清零）—— 考试明文 0 分红线")
    # ② 快照
    if not pcb_snapshot:
        failures.append("未采集 PCB 数据快照：PCB-001 / ASM-001 从未执行，"
                        "线宽/间距/器件布局红线状态未知")
    # ③ 16 条扫描
    scan = last_scan or {}
    s = scan.get("summary") or {}
    if not scan or not s:
        failures.append("从未运行 run_rule_scan：规则引擎没有扫描结论")
    else:
        if not bool(s.get("pcb_rules_executed")):
            failures.append("最近一次规则扫描只执行了网表侧校验器"
                            "（PCB-001 / ASM-001 未执行）—— 先 eda_collect_pcb_snapshot"
                            " 再 run_rule_scan")
        if int(s.get("blocking", 0) or 0) > 0:
            failures.append(f"规则扫描存在 {s.get('blocking')} 项 E 级阻断未解决")
    # ④ 新鲜性：扫描时间戳必须晚于快照时间戳
    if pcb_snapshot and scan and s:
        snap_ts = float(pcb_snapshot.get("ts") or 0)
        scan_ts = float(scan.get("ts") or 0)
        if snap_ts and scan_ts and scan_ts < snap_ts:
            failures.append("快照采集之后未重新扫描：设计已变化，旧扫描结论无效"
                            "—— 重新 run_rule_scan")

    return {
        "ok": not failures,
        "failures": failures,
        "rule_id": "EXPORT-001",
        "state": {
            "drc_passed": bool(drc) and bool(drc.get("passed")),
            "pcb_snapshot_taken": bool(pcb_snapshot),
            "pcb_rules_executed": bool(s.get("pcb_rules_executed")),
            "blocking": int(s.get("blocking", 0) or 0),
            "scan_after_snapshot": not (pcb_snapshot and scan and s
                                        and float(pcb_snapshot.get("ts") or 0)
                                        and float(scan.get("ts") or 0)
                                        and float(scan.get("ts") or 0)
                                        < float(pcb_snapshot.get("ts") or 0)),
        },
    }


# ================= 对外接口 =================

def scan_pcb(pcb: PcbSnapshot, only: list[str] | None = None) -> list[Violation]:
    """跑 PCB 侧规则。调用方必须显式传入快照 —— 没数据就不会虚报"已执行"。

    与 engine.scan() 的异常兜底策略一致：单条规则出错不影响其余规则。
    """
    violations: list[Violation] = []
    for rule_id, fn in PCB_RULES.items():
        if only and rule_id not in only:
            continue
        try:
            violations.extend(fn(pcb))
        except Exception as exc:  # noqa: BLE001
            violations.append(Violation(
                rule_id=rule_id, severity="I",
                message_cn=f"规则 {rule_id} 执行出错，已跳过：{type(exc).__name__}: {exc}",
            ))
    return sorted(violations, key=lambda v: {"E": 0, "W": 1, "I": 2}.get(v.severity, 3))
