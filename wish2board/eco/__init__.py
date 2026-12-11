"""ECO 增量改版最小闭环（2026-12-11，选题 #1 第 3 段能力）。

官方赛题 #1 原文第三段能力：
    追加/变更需求后，在原工程上精准增量改版，完整保留已锁定的设计约束，
    并闭环复验。

本模块把这段话落成**确定性代码**（与规则引擎同理念：不烧 token、可离线复现）：

    网表 A（改版前） + 网表 B（改版后） + 锁定清单（locked）
        │
        ├─ ① diff          —— 器件级/网络级/引脚级三层差异
        ├─ ② 锁定审计      —— 锁定区内任何 diff → violation（变更越界）
        ├─ ③ 报告落盘      —— report/eco-diff-*.md（中文，含影响面）
        └─ ④ ECO 日志追加  —— report/eco-log.md（变更/影响/复验结论）

复验入口复用现有闸门：sch DRC + NET-005 网表一致 + 闭环审计（由调用方
在改版工程上重跑 `check` / `finalize`，本模块负责判定与归档）。

设计边界（如实声明，v1 最小闭环）：
    - 变更类型先支持「电压域变更」的判定（改 net 名/改关联器件 value），
      执行仍由上层（LLM 工具或人工）完成——本模块是**审计与守门**，不是执行器；
    - 锁定清单 = 位号集合 + 网络名集合（最小可用粒度）。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..rules.netlist import Netlist, load_netlist, parse_jlceda, parse_normalized

__all__ = ["EcoDiff", "diff_netlists", "audit_locks", "render_report",
           "append_eco_log", "run_eco_audit", "load_any"]


def load_any(path: str | Path) -> Netlist:
    """加载网表（自动识别归一化 / 嘉立创 JLCEDA 格式）。

    JLCEDA = `sch_Netlist.getNetlist('JLCEDA')` 的真实输出（含 components
    + pinInfoMap）；归一化 = 本项目中间表示。eco 面向真实工程，两种都要吃。
    """
    import json as _json
    data = _json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and "components" in data and "parts" not in data:
        return parse_jlceda(data)
    return parse_normalized(data)


@dataclass
class EcoDiff:
    """两份网表的三层差异（改版前 A → 改版后 B）。"""
    parts_added: list[str] = field(default_factory=list)        # 新增器件
    parts_removed: list[str] = field(default_factory=list)      # 删除器件
    parts_changed: dict[str, dict[str, Any]] = field(default_factory=dict)
    # {refdes: {"value": (old, new), "footprint": (old, new), "lcsc": (old, new)}}
    nets_added: list[str] = field(default_factory=list)         # 新增网络
    nets_removed: list[str] = field(default_factory=list)       # 删除网络
    pin_rewired: dict[str, list[str]] = field(default_factory=dict)
    # {refdes: ["pin: oldNet -> newNet", ...]}
    locked_violations: list[str] = field(default_factory=list)  # 锁定区 diff（违规）

    @property
    def is_empty(self) -> bool:
        return not (self.parts_added or self.parts_removed or self.parts_changed
                    or self.nets_added or self.nets_removed or self.pin_rewired)

    @property
    def is_in_scope(self) -> bool:
        """锁定约束是否完整保留：锁定区零 diff 才算「精准增量」。"""
        return not self.locked_violations


def diff_netlists(before: Netlist, after: Netlist,
                  locked_refs: set[str] | None = None,
                  locked_nets: set[str] | None = None) -> EcoDiff:
    """三层 diff + 锁定审计。

    locked_refs/locked_nets 大小写不敏感；锁定区内的任何变更记 violation
    （越界变更 = 破坏已锁定的设计约束）。
    """
    locked_refs = {r.upper() for r in (locked_refs or set())}
    locked_nets = {n.upper() for n in (locked_nets or set())}
    d = EcoDiff()

    b_parts = {p.refdes.upper(): p for p in before.parts}
    a_parts = {p.refdes.upper(): p for p in after.parts}
    for ref in sorted(set(a_parts) - set(b_parts)):
        d.parts_added.append(ref)
        if ref.upper() in locked_refs:
            # 锁定区不该出现「新增」——新增本身即越界（除非是锁定清单给的例外，v1 无此概念）
            d.locked_violations.append(f"锁定器件 {ref} 被新增（锁定区不应变更）")
    for ref in sorted(set(b_parts) - set(a_parts)):
        d.parts_removed.append(ref)
        if ref.upper() in locked_refs:
            d.locked_violations.append(f"锁定器件 {ref} 被删除/移除")
    for ref in sorted(set(b_parts) & set(a_parts)):
        b, a = b_parts[ref], a_parts[ref]
        changes: dict[str, Any] = {}
        for attr in ("value", "footprint", "lcsc"):
            bv, av = getattr(b, attr, ""), getattr(a, attr, "")
            if bv != av:
                changes[attr] = (bv, av)
        # 引脚级：net 改接
        rewired: list[str] = []
        for pin_no, b_pin in b.pins.items():
            a_pin = a.pins.get(pin_no)
            if a_pin is None:
                rewired.append(f"{pin_no}: {b_pin.net} -> <脚不存在>")
                continue
            if (b_pin.net or "").upper() != (a_pin.net or "").upper():
                rewired.append(f"{pin_no}: {b_pin.net} -> {a_pin.net}")
        for pin_no in set(a.pins) - set(b.pins):
            rewired.append(f"{pin_no}: <新增脚> -> {a.pins[pin_no].net}")
        if changes:
            d.parts_changed[ref] = changes
        if rewired:
            d.pin_rewired[ref] = sorted(rewired)
        if (changes or rewired) and ref.upper() in locked_refs:
            d.locked_violations.append(
                f"锁定器件 {ref} 被变更：{changes or ''} {rewired or ''}".strip())

    b_nets = {n.upper(): n for n in before.nets}
    a_nets = {n.upper(): n for n in after.nets}
    for net in sorted(set(a_nets) - set(b_nets)):
        d.nets_added.append(a_nets[net])
    for net in sorted(set(b_nets) - set(a_nets)):
        d.nets_removed.append(b_nets[net])
        if net in locked_nets:
            d.locked_violations.append(f"锁定网络 {b_nets[net]} 被删除/改名")
    return d


def audit_locks(diff: EcoDiff, locked_refs: set[str],
                locked_nets: set[str]) -> EcoDiff:
    """补充审计（diff 已内置锁定检查，此函数供锁定清单后置注入场景）。"""
    locked_refs = {r.upper() for r in locked_refs}
    locked_nets = {n.upper() for n in locked_nets}
    for ref in diff.parts_removed + diff.parts_added:
        if ref.upper() in locked_refs:
            msg = f"锁定器件 {ref} 出现增删"
            if msg not in diff.locked_violations:
                diff.locked_violations.append(msg)
    for net in diff.nets_removed:
        if net.upper() in locked_nets:
            msg = f"锁定网络 {net} 被删除/改名"
            if msg not in diff.locked_violations:
                diff.locked_violations.append(msg)
    return diff


def render_report(diff: EcoDiff, before_name: str, after_name: str,
                  locked_refs: set[str], locked_nets: set[str],
                  recheck: dict[str, Any] | None = None) -> str:
    """中文 ECO diff 报告（Markdown）。"""
    lines: list[str] = []
    lines.append("# ECO 增量改版审计报告\n")
    lines.append(f"- 改版前：`{before_name}`")
    lines.append(f"- 改版后：`{after_name}`")
    lines.append(f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}\n")

    lines.append("## 一、锁定约束审计（核心：是否越界）\n")
    if not locked_refs and not locked_nets:
        lines.append("> 未提供锁定清单——本次审计按「全图变更」口径记录（不构成锁定证明）。\n")
    else:
        lines.append(f"- 锁定器件：{len(locked_refs)} 个；锁定网络：{len(locked_nets)} 个")
        if diff.locked_violations:
            lines.append(f"- **⛔ 违规 {len(diff.locked_violations)} 处**（锁定区被变更）：\n")
            for v in diff.locked_violations:
                lines.append(f"  - {v}")
        else:
            lines.append("- ✅ 锁定区零 diff——**已锁定的设计约束完整保留**\n")

    lines.append("\n## 二、变更影响面\n")
    if diff.is_empty:
        lines.append("两份网表无差异。")
    else:
        lines.append(f"| 层 | 数量 | 明细 |")
        lines.append(f"|---|---|---|")
        lines.append(f"| 新增器件 | {len(diff.parts_added)} | {', '.join(diff.parts_added) or '—'} |")
        lines.append(f"| 删除器件 | {len(diff.parts_removed)} | {', '.join(diff.parts_removed) or '—'} |")
        lines.append(f"| 属性变更 | {len(diff.parts_changed)} | "
                     + "; ".join(f"{r}: {', '.join(k for k in c)}" for r, c in diff.parts_changed.items()) + " |")
        lines.append(f"| 新增网络 | {len(diff.nets_added)} | {', '.join(diff.nets_added) or '—'} |")
        lines.append(f"| 删除网络 | {len(diff.nets_removed)} | {', '.join(diff.nets_removed) or '—'} |")
        lines.append(f"| 引脚改接 | {len(diff.pin_rewired)} | "
                     + "; ".join(f"{r}×{len(v)}" for r, v in diff.pin_rewired.items()) + " |")

    if recheck is not None:
        lines.append("\n## 三、闭环复验\n")
        for k, v in recheck.items():
            ok = v if isinstance(v, bool) else v
            lines.append(f"- {k}: {'✅' if ok else '⛔'}")
    verdict = diff.is_in_scope and (recheck is None or all(
        v is True for v in recheck.values() if isinstance(v, bool)))
    lines.append(f"\n## 结论：{'✅ 精准增量通过' if verdict else '⛔ 存在越界变更或复验未过'}\n")
    return "\n".join(lines) + "\n"


def append_eco_log(log_path: Path, entry: dict[str, Any]) -> None:
    """ECO 日志追加（append-only，变更历史链）。"""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    if log_path.exists():
        try:
            entries = json.loads(log_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            entries = []
    entries.append({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **entry})
    log_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2),
                        encoding="utf-8")


def run_eco_audit(before_path: str | Path, after_path: str | Path,
                  out_dir: str | Path,
                  locked_refs: set[str] | None = None,
                  locked_nets: set[str] | None = None,
                  recheck: dict[str, Any] | None = None,
                  change_desc: str = "") -> dict[str, Any]:
    """一键 ECO 审计：diff + 锁定审计 + 报告 + 日志。返回结构化结果。"""
    before = load_any(before_path)
    after = load_any(after_path)
    locked_refs = locked_refs or set()
    locked_nets = locked_nets or set()
    d = diff_netlists(before, after, locked_refs, locked_nets)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    report_path = out / f"eco-diff-{stamp}.md"
    report = render_report(d, str(before_path), str(after_path),
                           locked_refs, locked_nets, recheck)
    report_path.write_text(report, encoding="utf-8")
    verdict = d.is_in_scope and (recheck is None or all(
        v is True for v in recheck.values() if isinstance(v, bool)))
    append_eco_log(out / "eco-log.md", {
        "change": change_desc or "(未描述)",
        "in_scope": d.is_in_scope,
        "recheck_passed": (recheck is None) or all(
            v is True for v in recheck.values() if isinstance(v, bool)),
        "parts_added": d.parts_added, "parts_removed": d.parts_removed,
        "nets_added": d.nets_added, "nets_removed": d.nets_removed,
        "locked_violations": d.locked_violations,
        "report": str(report_path),
    })
    return {
        "ok": verdict,
        "in_scope": d.is_in_scope,
        "locked_violations": d.locked_violations,
        "parts_added": d.parts_added, "parts_removed": d.parts_removed,
        "parts_changed": {k: v for k, v in d.parts_changed.items()},
        "nets_added": d.nets_added, "nets_removed": d.nets_removed,
        "pin_rewired": d.pin_rewired,
        "report": str(report_path),
    }
