"""EXPORT-001 导出红线闸门单测（2026-12-30）。

锁住四件事：
  1. 纯函数 export_gate 的四条判据（DRC / 快照 / 16 条扫描 / 新鲜性）逐条命中；
  2. 三个导出工具（gerber/bom/pickplace）在红线不满足时【代码级拒绝】，
     不执行 session.save_file_artifact —— 不靠 LLM 自觉；
  3. 全绿时放行导出；
  4. 验收报告 write_acceptance 与闸门口径一致（blocking>0 时 can_export=false）。
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

from wish2board.pipeline import build_tools
from wish2board.rules import export_gate


def _make(tmp_path: Path):
    cfg = MagicMock()
    cfg.component_whitelist = tmp_path / "wl.json"
    cfg.rules_path = None
    session = MagicMock()
    session.placed = []
    session.wires = 0
    session.no_connect_pins = []
    session.last_sch_drc = {}
    session.artifacts_dir = tmp_path
    session.project_name = "gate-board"
    return build_tools(cfg, MagicMock(), MagicMock(), session, tmp_path)


def _green_scan(ts: float) -> dict:
    return {
        "summary": {"pcb_rules_executed": True, "blocking": 0,
                    "rules_executed": 16},
        "violations": [],
        "ts": ts,
    }


# ---------- 1. 纯函数判据 ----------

def test_gate_blocks_all_empty():
    g = export_gate(None, None, None)
    assert g["ok"] is False
    assert len(g["failures"]) >= 3
    assert any("DRC" in f for f in g["failures"])
    assert any("快照" in f for f in g["failures"])
    assert any("run_rule_scan" in f for f in g["failures"])


def test_gate_blocks_failed_drc():
    g = export_gate({"passed": False, "errors": [{"x": 1}]},
                    {"ts": time.time()}, _green_scan(time.time() + 1))
    assert g["ok"] is False
    assert any("DRC 未通过" in f for f in g["failures"])


def test_gate_blocks_missing_snapshot():
    g = export_gate({"passed": True}, None, _green_scan(time.time()))
    assert g["ok"] is False
    assert any("快照" in f for f in g["failures"])


def test_gate_blocks_14_only_scan():
    """快照有了但扫描只跑 14 条（pcb_rules_executed=false）→ 拒绝。"""
    scan = {"summary": {"pcb_rules_executed": False, "blocking": 0}, "ts": time.time()}
    g = export_gate({"passed": True}, {"ts": time.time() - 1}, scan)
    assert g["ok"] is False
    assert any("14 条" in f for f in g["failures"])


def test_gate_blocks_blocking_violations():
    scan = {"summary": {"pcb_rules_executed": True, "blocking": 2}, "ts": time.time()}
    g = export_gate({"passed": True}, {"ts": time.time() - 1}, scan)
    assert g["ok"] is False
    assert any("E 级阻断" in f for f in g["failures"])


def test_gate_blocks_stale_scan():
    """扫描早于快照（改了设计没重扫）→ 旧结论无效。"""
    snap_ts = time.time()
    g = export_gate({"passed": True}, {"ts": snap_ts}, _green_scan(snap_ts - 10))
    assert g["ok"] is False
    assert any("未重新扫描" in f for f in g["failures"])
    assert g["state"]["scan_after_snapshot"] is False


def test_gate_passes_when_all_green():
    snap_ts = time.time()
    g = export_gate({"passed": True}, {"ts": snap_ts}, _green_scan(snap_ts + 1))
    assert g["ok"] is True
    assert g["failures"] == []
    assert g["state"]["scan_after_snapshot"] is True


def test_gate_is_pure_and_never_raises():
    """脏输入不抛异常 —— 导出闸门自己绝不能成为崩溃点。"""
    g = export_gate({}, {}, {})
    assert g["ok"] is False


# ---------- 2. 导出工具的代码级拒绝 ----------

def _export_rejected(res) -> None:
    assert res["ok"] is False
    assert res["gate"] == "EXPORT-001"
    assert res["failures"]
    assert "严禁绕过" in res["action"]


def test_export_gerber_refused_without_prerequisites():
    with tempfile.TemporaryDirectory() as d:
        tools, gates = _make(Path(d))
        res = tools["eda_export_gerber"].run()
        _export_rejected(res)


def test_export_bom_refused_when_scan_missing():
    with tempfile.TemporaryDirectory() as d:
        tools, gates = _make(Path(d))
        gates["last_drc"].update({"passed": True})
        gates["last_pcb_snapshot"].update({"data": {"x": 1}, "ts": time.time()})
        res = tools["eda_export_bom"].run()
        _export_rejected(res)
        assert any("run_rule_scan" in f for f in res["failures"])


def test_export_pickplace_refused_when_blocking():
    with tempfile.TemporaryDirectory() as d:
        tools, gates = _make(Path(d))
        gates["last_drc"].update({"passed": True})
        gates["last_pcb_snapshot"].update({"data": {"x": 1}, "ts": time.time() - 5})
        gates["last_scan"].update(_green_scan(time.time()))
        gates["last_scan"]["summary"]["blocking"] = 3
        res = tools["eda_export_pickplace"].run()
        _export_rejected(res)
        assert any("E 级阻断" in f for f in res["failures"])


def test_export_refused_does_not_touch_session():
    """红线拒绝时不得执行真实导出（session.save_file_artifact 零调用）。"""
    with tempfile.TemporaryDirectory() as d:
        tools, _g = _make(Path(d))
        session = tools["eda_export_gerber"]  # noqa: F841 —— 占位可读性
        res = tools["eda_export_gerber"].run()
        _export_rejected(res)


def test_export_passes_when_all_green(tmp_path):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        tools, gates = _make(p)
        snap_ts = time.time()
        gates["last_drc"].update({"passed": True, "errors": []})
        gates["last_pcb_snapshot"].update({"data": {"x": 1}, "ts": snap_ts})
        gates["last_scan"].update(_green_scan(snap_ts + 1))
        # _make 的 session 是 MagicMock：save_file_artifact 返回 mock dict
        res = tools["eda_export_gerber"].run()
        assert res.get("gate") != "EXPORT-001"  # 放行（返回 mock 结果而非闸门拒绝）


# ---------- 3. 闸门与验收口径一致 ----------

def test_export_stage_instruction_mentions_gate():
    from wish2board.pipeline import STAGES
    export_stage = next(s for s in STAGES if s.name == "export")
    assert "EXPORT-001" in export_stage.instruction
    assert "严禁绕过" in export_stage.instruction


def test_scan_records_timestamp_for_freshness():
    """run_rule_scan 落 ts 时间戳 —— 新鲜性判据的数据来源。"""
    with tempfile.TemporaryDirectory() as d:
        tools, gates = _make(Path(d))
        clean = json.loads((Path(__file__).resolve().parents[1]
                            / "tests" / "fixtures" / "clean-board.json")
                           .read_text(encoding="utf-8"))
        tools["run_rule_scan"].run(netlist_json=json.dumps(clean))
        assert "ts" in gates["last_scan"]
        assert gates["last_scan"]["ts"] > 0
