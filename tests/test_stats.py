"""stats 子命令单测（单一数据源契约锁死）。"""
from __future__ import annotations

from wish2board import stats as stats_mod


def test_collect_counts_match_registry():
    """统计口径 = 注册表实时数（不硬编码）。v2 增补后网表侧 32 条。"""
    d = stats_mod.collect()
    rules = d["rules"]
    assert rules["netlist_engine"] == 32      # rules/engine.py @rule + v2.py 18 条
    assert rules["pcb_engine"] == 2           # rules/pcb.py @pcb_rule
    assert rules["executable_total"] == 34


def test_collect_tools_runtime():
    """工具数来自 build_tools 运行时注册（真实单一数据源）。"""
    d = stats_mod.collect()
    t = d["tools"]
    assert t["total"] == 39, "工具数契约：39 个（增删工具时改这里）"
    assert t["eda"] + t["arch"] + t["other"] == t["total"]


def test_collect_catalog_from_v1_stats_table():
    """设计目录数来自 rules/规则库v1.md 的 v1 统计合计行（62=42+13+7）。"""
    d = stats_mod.collect()
    cat = d["design_catalog"]
    assert cat["design_total"] == 62
    assert cat["A_automatic"] == 42
    assert cat["S_semi"] == 13
    assert cat["H_human"] == 7
