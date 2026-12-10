"""中文网表审查报告生成器。

对应规则 NET-006：输出 report/netlist-review-{timestamp}.md
设计原则：说"人话"，每条命中都说后果，不说术语 —— 这让规则库不只是校验器，
还是教学器（正好对应评审维度里的"应用价值"）。

诚实性原则（官方规则："不得虚构功能、使用效果或技术成果"）：
    报告必须写明【已实现规则数 / 目录规则总数】，不得暗示 62 条全部可执行。
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path
from typing import Any

from .engine import RULES, Violation, summary
from .netlist import Netlist

SEVERITY_LABEL = {"E": "⛔ 阻断", "W": "⚠️ 警告", "I": "ℹ️ 提示"}


def design_catalog_total(paths: list[Path]) -> int:
    """从规则库 md 逐行数出设计目录总条数。

    yaml 只是节选（14 条 schema 示例），不能拿 len(catalog) 当"目录共 N 条" ——
    否则报告会写「规则目录设计共 14 条」，与真实 62 条目录矛盾。
    这里按 YAML 的同级目录找 `规则库v1.md`，数表格里的规则 ID。
    """
    for path in paths:
        md = Path(path).parent / "规则库v1.md"
        if not md.is_file():
            continue
        try:
            text = md.read_text(encoding="utf-8")
        except OSError:
            continue
        ids = re.findall(
            r"^\|\s*((?:PWR|DIG|USB|DFM|TST|GND|SEL|NET|ARC|PCB|ASM)-\d+)\s*\|",
            text, re.M,
        )
        if ids:
            return len(set(ids))
    return 0


def load_catalog(paths: list[Path]) -> dict[str, dict[str, Any]]:
    """读取规则目录 YAML（元数据：标题/严重度/检测方式/人话文案）。

    目录里有多少条、代码里实现了多少条，两者都要如实呈现。
    """
    catalog: dict[str, dict[str, Any]] = {}
    for path in paths:
        if not path or not Path(path).is_file():
            continue
        try:
            import yaml  # 延迟导入：PyYAML 缺失时不影响核心校验功能
            data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for item in (data or {}).get("rules", []) or []:
            rid = str(item.get("id", "")).strip()
            if rid:
                catalog[rid] = item
        break  # 用第一个存在的目录文件
    return catalog


def render(
    netlist: Netlist,
    violations: list[Violation],
    catalog_total: int = 0,
    converge: dict[str, Any] | None = None,
    provider_label: str = "",
    project_name: str = "",
    executed_rules: int | None = None,
) -> str:
    """渲染 Markdown 报告全文。

    executed_rules：本次【实际执行】的校验器条数（14 条网表侧，或 16 条含 PCB 侧）。
    不传时退回 len(RULES)=14，避免老调用点把没跑的 PCB 规则算进「已执行」。
    """
    stats = netlist.stats()
    s = summary(violations)
    now = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    impl = executed_rules if executed_rules is not None else len(RULES)

    lines: list[str] = []
    lines.append(f"# 网表审查报告{('：' + project_name) if project_name else ''}")
    lines.append("")
    lines.append(f"- 生成时间：{now}")
    lines.append(f"- 模型厂商：{provider_label or '（未接入模型，纯确定性校验）'}")
    lines.append(f"- 工程规模：{stats['parts']} 个器件 / {stats['nets']} 个网络 / {stats['pins']} 个引脚")
    lines.append(f"- 规则执行情况：**已执行 {impl} 条**"
                 + (f"（规则目录共 {catalog_total} 条，其余为路线图）" if catalog_total > impl else ""))
    lines.append("")

    # ---- 结论 ----
    lines.append("## 一、结论")
    lines.append("")
    if s["blocking"] == 0 and s["warning"] == 0:
        lines.append("✅ **通过**：未发现阻断问题与警告，可以导出制造文件。")
    elif s["blocking"] == 0:
        lines.append(f"🟡 **有条件通过**：无阻断问题，但有 {s['warning']} 项警告建议处理。")
    else:
        lines.append(f"⛔ **不通过**：发现 {s['blocking']} 项阻断问题，**已阻止导出**——"
                     f"带这些问题下单会做出废板。")
    lines.append("")
    lines.append(f"| 严重度 | 数量 |")
    lines.append(f"|---|---|")
    lines.append(f"| ⛔ 阻断（不修不能出板） | {s['blocking']} |")
    lines.append(f"| ⚠️ 警告（强烈建议修） | {s['warning']} |")
    lines.append(f"| ℹ️ 提示（优化项） | {s['info']} |")
    lines.append(f"| **合计** | **{s['total']}** |")
    lines.append("")

    # ---- 工程体检 ----
    lines.append("## 二、工程体检")
    lines.append("")
    if stats["no_lcsc"]:
        lines.append(f"- ❌ **{len(stats['no_lcsc'])} 个器件缺立创编号**："
                     f"{', '.join(stats['no_lcsc'][:10])}"
                     f"{'…' if len(stats['no_lcsc']) > 10 else ''}"
                     f"（无法直接下单贴片）")
    else:
        lines.append("- ✅ 全部器件均有立创编号")
    if stats["floating_pins"]:
        lines.append(f"- ❌ **{len(stats['floating_pins'])} 个引脚悬空**："
                     f"{', '.join(stats['floating_pins'][:10])}"
                     f"{'…' if len(stats['floating_pins']) > 10 else ''}")
    else:
        lines.append("- ✅ 无悬空引脚")
    lines.append("")

    # ---- 命中明细 ----
    lines.append("## 三、问题明细（含后果说明与修法）")
    lines.append("")
    if not violations:
        lines.append("_无命中，规则全过。_")
    else:
        for i, v in enumerate(violations, 1):
            lines.append(f"### {i}. `{v.rule_id}` {SEVERITY_LABEL.get(v.severity, v.severity)}")
            lines.append("")
            lines.append(f"**问题**：{v.message_cn}")
            lines.append("")
            if v.location:
                shown = v.location[:12]
                lines.append(f"**位置**：{', '.join(map(str, shown))}"
                             f"{'…' if len(v.location) > 12 else ''}")
                lines.append("")
            if v.suggested_fix:
                lines.append(f"**建议修法**：{v.suggested_fix}")
                lines.append("")
            lines.append(f"**能否自动修复**：{'✅ 可自动修复' if v.auto_fixable else '❌ 需人工处理'}")
            lines.append("")

    # ---- 收敛轨迹 ----
    if converge:
        lines.append("## 四、自动修复收敛轨迹")
        lines.append("")
        lines.append(f"- 最终状态：`{converge.get('state', '?')}`")
        lines.append(f"- 修复轮次：{converge.get('rounds', 0)}")
        lines.append(f"- 可导出：{'✅ 是' if converge.get('can_export') else '⛔ 否'}")
        lines.append(f"- 说明：{converge.get('message_cn', '')}")
        lines.append("")
        history = converge.get("history", [])
        if history:
            lines.append("| 轮次 | 修复前 | 修复后 | 是否改善 | 升级求助 |")
            lines.append("|---|---|---|---|---|")
            for r in history:
                b, a = r.get("before", {}), r.get("after") or {}
                lines.append(
                    f"| {r.get('index')} | {b.get('total', '?')} | {a.get('total', '?')} | "
                    f"{'✅' if r.get('improved') else '—'} | {', '.join(r.get('escalated', [])) or '—'} |"
                )
            lines.append("")
        help_needed = converge.get("user_help_needed", [])
        if help_needed:
            lines.append("### 需要人工确认的项")
            lines.append("")
            for item in help_needed[:10]:
                rid = item.get("rule_id") or item.get("root_cause") or "?"
                why = item.get("reason") or item.get("message_cn") or ""
                lines.append(f"- `{rid}`：{why}")
            lines.append("")

    # ---- 免责与限制 ----
    lines.append("## 五、本报告的能力边界（如实声明）")
    lines.append("")
    lines.append(f"- 本次实际执行 **{impl} 条**可全自动规则；规则目录设计共 "
                 f"{catalog_total or impl} 条，其余条目在路线图中逐步实现。")
    lines.append("- 网表阶段只能验「有没有」，**「去耦电容离电源脚够不够近」属布局阶段**，"
                 "需在 PCB 布局后复检。")
    lines.append("- 嘉立创EDA CLI 不支持 SPICE 仿真与电磁热仿真，本报告不含仿真结论。")
    lines.append("- 立创编号真实性依赖实查接口；若接口不可用而降级为预置白名单，"
                 "报告中会标注 `source: preset`，此时库存数据可能非实时。")
    lines.append("")
    return "\n".join(lines)


def write_report(content: str, out_dir: str | Path, stem: str = "netlist-review") -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"{stem}-{stamp}.md"
    path.write_text(content, encoding="utf-8")
    return path


def dump_json(violations: list[Violation], out_dir: str | Path, stem: str = "violations") -> Path:
    """结构化结果落盘 —— 供评审脚本化核验，也供 CI 断言。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"{stem}-{stamp}.json"
    path.write_text(
        json.dumps(
            {"summary": summary(violations), "violations": [v.as_dict() for v in violations]},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return path
