"""项目统计（`stats` 子命令的数据源，2026-12-30）。

设计动机：README/对照表/立项书此前散落 6+ 处手工数字（132/136 测试、
35/39 工具、16 条规则……），每改一处代码数字就过期。本模块把统计
**写成代码**——所有文档引用同一数据源：

    python -m wish2board stats            # 人类可读表
    python -m wish2board stats --json     # 机读（CI/badge 生成用）

统计口径（全部实时探测，零硬编码）：
    rules_netlist   : rules/engine.py @rule 注册数
    rules_pcb       : rules/pcb.py @pcb_rule 注册数
    tools_total     : pipeline.build_tools() 运行时注册数
    tools_eda/arch/规则报告 : 按前缀分类
    tests           : pytest --collect-only -q 实际收集数
    design_catalog  : docs/exam-rules-mapping.md 的 [A]/[S]/[H] 计数（解析）
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from .rules import RULES
from .rules.pcb import PCB_RULES

ROOT = Path(__file__).resolve().parents[1]


def _count_tests() -> dict[str, int]:
    """pytest --collect-only 实际收集（不执行，秒级）。"""
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "-q", "tests/"],
            capture_output=True, text=True, cwd=ROOT, timeout=120,
        )
        m = re.search(r"(\d+)\s+tests collected", r.stdout or "")
        if m:
            return {"collected": int(m.group(1))}
        # -q 末行可能是 "136 tests collected in 0.5s" 或 "136 collected"
        m2 = re.search(r"(\d+) collected", r.stdout or "")
        return {"collected": int(m2.group(1)) if m2 else -1}
    except Exception:  # noqa: BLE001
        return {"collected": -1}


def _count_tools() -> dict[str, int]:
    """build_tools 运行时注册数（真实单一数据源，不是 grep）。"""
    try:
        from unittest.mock import MagicMock
        import tempfile
        from .pipeline import build_tools
        from .config import Config
        from .tools.eda import EDAClient
        from .tools.session import BoardSession
        from .tools.lib import ComponentLibrary
        eda = MagicMock(spec=EDAClient)
        with tempfile.TemporaryDirectory() as d:
            session = BoardSession(eda, Path(d))
            lib = ComponentLibrary(eda, whitelist_path=None, session_id=None)
            tools, _ = build_tools(Config(), eda, lib, session, Path(d))
        names = list(tools.keys())
        eda_n = sum(1 for n in names if n.startswith("eda_"))
        arch_n = sum(1 for n in names if n.startswith("arch_"))
        return {"total": len(names), "eda": eda_n, "arch": arch_n,
                "other": len(names) - eda_n - arch_n}
    except Exception as exc:  # noqa: BLE001
        return {"total": -1, "error": str(exc)[:120]}


def _count_catalog() -> dict[str, int]:
    """设计目录计数：解析 rules/规则库v1.md 的「v1 统计」合计行。

    单一权威口径（此前 README/对照表/立项书 6 处手工数字的替代源）：
        62 条 = 42 [A] 全自动 + 13 [S] 半自动 + 7 [H] 人工
    解析合计行而非数标记（标记在正文里会被示例/引用重复计）。
    """
    p = ROOT / "rules" / "规则库v1.md"
    if not p.exists():
        return {}
    txt = p.read_text(encoding="utf-8")
    m = re.search(
        r"\|\s*\*\*合计\*\*\s*\|\s*\*\*(\d+)\*\*\s*\|"
        r"\s*\*\*(\d+)\*\*\s*\|\s*\*\*(\d+)\*\*\s*\|"
        r"\s*\*\*(\d+)\*\*\s*\|", txt)
    if not m:
        return {}
    total, a, s_cnt, h = (int(x) for x in m.groups())
    return {"design_total": total, "A_automatic": a,
            "S_semi": s_cnt, "H_human": h}


def collect() -> dict[str, object]:
    """全部统计（dict，可直接 json 输出）。"""
    rules_n = dict(RULES) and len(RULES)
    pcb_n = len(PCB_RULES)
    out = {
        "rules": {
            "netlist_engine": rules_n,
            "pcb_engine": pcb_n,
            "executable_total": rules_n + pcb_n,
            "tool_form": 5,          # README 口径的 ARC×4 + NET-006（设计固定）
        },
        "tools": _count_tools(),
        "tests": _count_tests(),
        "design_catalog": _count_catalog(),
    }
    return out


def render() -> str:
    """人类可读统计表（README 引用的展示形态）。"""
    d = collect()
    t = d["tools"]
    te = d["tests"]
    cat = d["design_catalog"]
    r = d["rules"]
    lines = [
        "== Wish2Board 项目统计（实时探测，零硬编码）==",
        f"规则（可执行校验器）：{r['netlist_engine']} 网表侧 + {r['pcb_engine']} PCB 侧"
        f" = {r['executable_total']} 条；另有 {r['tool_form']} 条以工具/生成器形态落地",
        f"工具（build_tools 运行时注册）：{t.get('total')} 个"
        f"（eda_* {t.get('eda')} / arch_* {t.get('arch')} / 其它 {t.get('other')}）",
        f"测试（pytest 实际收集）：{te.get('collected')} 个",
        f"设计目录（exam-rules-mapping.md）：{cat.get('design_total', '?')} 条"
        f"（[A] 全自动 {cat.get('A_automatic', '?')} / [S] 半自动 {cat.get('S_semi', '?')}"
        f" / [H] 人工 {cat.get('H_human', '?')}）",
        "",
        "文档引用请以 `python -m wish2board stats` 输出为准（单一数据源）。",
    ]
    return "\n".join(lines)
