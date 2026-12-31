"""主链路 PCB 铺铜 / 快照采集 / 16 条规则扫描单测（2026-12-10）。

锁住三件事：
  1. eda_pour / eda_collect_pcb_snapshot 已注册进工具表与阶段链；
  2. normalize_pcb_raw 的单位换算与板框原点平移（用实机探测到的真实字段结构）；
  3. run_rule_scan 的诚实性：没有真实 PCB 快照时只跑 32 条并如实标注，
     有快照才跑满 16 条（PCB-001 / ASM-001 真的命中，不是摆设）。
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

from wish2board.pipeline import STAGES, build_tools
from wish2board.rules import (
    PCB_RULES,
    RULES,
    normalize_pcb_raw,
    parse_pcb,
    registered_total,
    scan_pcb,
)
from wish2board.tools.write import JS_DIR

ROOT = Path(__file__).resolve().parents[1]
CLEAN_NETLIST = json.loads(
    (ROOT / "tests" / "fixtures" / "clean-board.json").read_text(encoding="utf-8")
)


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
    session.project_name = "test-board"   # 报告文件名会用到，不能留 MagicMock
    return build_tools(cfg, MagicMock(), MagicMock(), session, tmp_path)


def _raw_snapshot() -> dict:
    """模拟 collect_pcb_snapshot.js 的真实原始读数（字段/单位与 12-10 实机探测一致）。

    故意做成不合规：默认 JLCPCB 两层板规则、无 PWR 规则、无网络类、
    一颗器件在底层、板框未锁定 —— 用来证明规则真的在跑、不是空转。
    """
    return {
        "rule_config_name": "JLCPCB Capability(Two Layers Board)",
        "design_rules": {
            "clearance_mm": 0.10199878, "min_width_mm": 0.127,
            "default_width_mm": 0.254, "via_outer_mm": 0.49999899999999997,
            "via_inner_mm": 0.29999939999999997, "unit": "mm",
        },
        "net_classes": [],
        "all_nets": ["3V3", "GND", "VBUS"],
        "tracks": [
            {"net": "3V3", "width_mil": 10, "layer": 1},
            {"net": "VBUS", "width_mil": 10, "layer": 1},
            {"net": "GND", "width_mil": 6, "layer": 1},
        ],
        "parts": [
            {"refdes": "U1", "layer": 1, "x_mil": 100, "y_mil": -700,
             "w_mil": 200, "h_mil": 200, "rotation_deg": 0, "locked": False},
            {"refdes": "R1", "layer": 2, "x_mil": 500, "y_mil": -700,
             "w_mil": 40, "h_mil": 20, "rotation_deg": 90, "locked": False},
        ],
        "outline": {"x_mil": -38, "y_mil": -620, "w_mil": 1545, "h_mil": 895,
                    "fillet_mil": 0, "locked": False},
        "pours": [{"net": "GND", "layer": 1}, {"net": "GND", "layer": 2}],
        "vias": [{"net": "GND", "diameter_mil": 24, "hole_mil": 12}],
        "counts": {"nets": 3, "tracks": 3, "parts": 2, "vias": 1,
                   "pours": 2, "net_classes": 0, "has_outline": True},
        "warnings": [],
    }


# ---------- 1. 工具注册与阶段链 ----------

def test_pour_and_snapshot_tools_registered():
    with tempfile.TemporaryDirectory() as d:
        tools, gates = _make(Path(d))
        assert "eda_pour" in tools
        assert "eda_collect_pcb_snapshot" in tools
        assert "eda_verify_persist" in tools
        assert len(tools) == 40   # +eda_clear_page/set_design_rules/move_pcb_components/disconnect_pin/clear_pcb_routes
        assert "last_pour" in gates and "last_pcb_snapshot" in gates
        assert "last_persist" in gates and "last_netlist_compare" in gates
        assert registered_total() == len(RULES) + len(PCB_RULES) == 34


def test_sch_stage_exposes_verify_persist():
    stages = {s.name: s for s in STAGES}
    assert "eda_verify_persist" in stages["schematic"].allowed_tools
    assert "eda_verify_persist" not in stages["pcb"].allowed_tools


def test_finalize_schematic_runs_persist_gate():
    """eda_finalize_schematic 必须内置跨会话持久化验证并写 last_persist。"""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        cfg = MagicMock()
        cfg.component_whitelist = p / "wl.json"
        cfg.rules_path = None
        session = MagicMock()
        session.project_uuid = "proj-1"
        session.require_project.return_value = "proj-1"
        session.ensure_session.return_value = MagicMock()
        session.mark_unused_pins.return_value = {"marked": 8, "total_unused": 8}
        session.verify_schematic.return_value = {
            "wireCount": 62, "region": {"stats": {"Wire": 62}}, "drc": {"passed": True},
        }
        session.verify_persistence.return_value = {
            "ok": True, "wireCount": 62, "netCount": 15, "componentCount": 21,
        }
        tools, gates = build_tools(cfg, MagicMock(), MagicMock(), session, p, on_ask=None)
        res = tools["eda_finalize_schematic"].run()
        assert res["ok"] is True
        assert res["persisted"]["ok"] is True
        assert res["persisted"]["wireCount"] == 62
        assert gates["last_persist"]["ok"] is True
        session.verify_persistence.assert_called_once()

        # 失败路径：渲染层假成功必须在 finalize 里现形
        session.verify_persistence.side_effect = RuntimeError("导线未持久化：代码记录 62 根，重开后读到 0")
        res2 = tools["eda_finalize_schematic"].run()
        assert res2["persisted"]["ok"] is False
        assert "未持久化" in res2["persisted"]["error"]
        assert gates["last_persist"]["ok"] is False


def test_add_wire_js_source_only_with_backfill_split():
    """add_wire = Source 单写（build 内网表权威；12-11 定案：build 会话 create
    假成功——同会话 62 根/跨会话 0 根）。持久化由新会话 backfill_wires.js 承担。"""
    js = (JS_DIR / "add_wire.js").read_text(encoding="utf-8")
    assert "sch_SourcePrimitiveWire.add" in js, "Source 层必须存在"
    assert "sch_PrimitiveWire.create" not in js, "build 内不再 create（假成功）"
    # backfill 脚本必须存在且走 create（新会话专用持久化通道）
    bf = (JS_DIR / "backfill_wires.js").read_text(encoding="utf-8")
    assert "sch_PrimitiveWire.create" in bf
    assert "waitForDocumentReady" in bf, "新会话激活图页是持久化前提"

def test_verify_persist_js_is_readonly():
    js = (JS_DIR / "verify_persist.js").read_text(encoding="utf-8")
    for key in ("getElementsInRegion", "getNetlist('Protel2')"):
        assert key in js
    assert "只读" in js and "不修改" in js
    # 不允许出现写入类调用
    for bad in ("sch_PrimitiveWire.create", "sch_SourcePrimitiveWire.add",
                "sch_Document.save"):
        assert bad not in js, f"持久化验证脚本不得写入（出现 {bad}）"


def test_pcb_stage_order_and_converge_rescan():
    stages = {s.name: s for s in STAGES}
    pcb = stages["pcb"].allowed_tools
    order = [t for t in pcb if t in (
        "eda_import_changes", "eda_set_board_outline", "eda_autoroute",
        "eda_pour", "eda_run_drc", "eda_collect_pcb_snapshot")]
    assert order == [
        "eda_import_changes", "eda_set_board_outline", "eda_autoroute",
        "eda_pour", "eda_run_drc", "eda_collect_pcb_snapshot",
    ], "铺铜必须在布线之后、DRC 之前；快照采集必须在 DRC 之后"
    assert "run_rule_scan" in stages["converge"].allowed_tools
    assert "eda_collect_pcb_snapshot" in stages["converge"].allowed_tools


def test_js_scripts_exist_and_call_real_apis():
    pour = (JS_DIR / "pour.js").read_text(encoding="utf-8")
    snap = (JS_DIR / "collect_pcb_snapshot.js").read_text(encoding="utf-8")
    assert "pcb_PrimitivePour.create" in pour
    assert "rebuildAllCopperRegions" in pour
    assert "getAll()" in pour and "badBorders" in pour, "铺铜必须回读自验"
    for key in ("getCurrentRuleConfiguration", "getAllNetClasses",
                "PCB_PrimitiveLine", "PCB_PrimitiveComponent",
                "getPrimitivesBBox", "PCB_PrimitivePolyline"):
        assert key in snap, f"快照采集必须真读 {key}"
    assert "只读" in snap and "绝不臆造" in snap


# ---------- 2. 归一化（单位与坐标） ----------

def test_normalize_pcb_raw_units_and_origin():
    norm = normalize_pcb_raw(_raw_snapshot(), power_nets=["3V3", "VBUS"])
    dr = norm["design_rules"]
    assert dr["clearance_mil"] == pytest_approx(0.10199878 / 0.0254)
    assert dr["min_width_mil"] == pytest_approx(5.0)
    assert dr["default_width_mil"] == pytest_approx(10.0)
    assert dr["via_outer_mil"] == pytest_approx(0.499999 / 0.0254)
    assert dr["via_inner_mil"] == pytest_approx(0.2999994 / 0.0254)
    # 客户端无 PWR 导线规则 / 无网络类 → 如实留空，绝不臆造
    assert dr["power_rule_name"] == ""
    assert dr["power_rule_width_mil"] is None
    assert dr["power_class_name"] == ""
    assert dr["power_class_nets"] == []
    assert norm["power_nets"] == ["3V3", "VBUS"]
    assert norm["required_positions"] == {} and norm["expected_outline"] is None

    ob = norm["outline"]
    assert ob["w_mm"] == pytest_approx(1545 * 0.0254)
    assert ob["h_mm"] == pytest_approx(895 * 0.0254)
    assert ob["origin"] == "bottom-left" and ob["locked"] is False

    u1, r1 = norm["parts"]
    assert u1["layer"] == "top" and r1["layer"] == "bottom"
    # 板框左下角 = (X, Y-H) = (-38, -1515)，坐标平移由代码算
    assert u1["x_mm"] == pytest_approx((100 - (-38)) * 0.0254)
    assert u1["y_mm"] == pytest_approx((-700 - (-1515)) * 0.0254)
    assert u1["w_mm"] == pytest_approx(200 * 0.0254)
    assert norm["meta"]["source"].startswith("lceda-pro invoke")
    assert norm["meta"]["counts"]["pours"] == 2


def test_normalize_missing_raw_does_not_fabricate():
    norm = normalize_pcb_raw({}, power_nets=[])
    snap = parse_pcb(norm)
    assert snap.outline is None
    assert snap.parts == [] and snap.tracks == []
    assert snap.design_rules.clearance_mil is None
    hits = [v.rule_id for v in scan_pcb(snap)]
    assert "PCB-001" in hits and "ASM-001" in hits, "读不到数据要判不合规，不能放水"


def test_normalized_snapshot_really_triggers_pcb_rules():
    snap = parse_pcb(normalize_pcb_raw(_raw_snapshot(), power_nets=["3V3", "VBUS"]))
    hits = [v.rule_id for v in scan_pcb(snap)]
    assert "PCB-001" in hits and "ASM-001" in hits
    assert all(v.severity == "E" for v in scan_pcb(snap))


# ---------- 3. run_rule_scan 的诚实性 ----------

def test_run_rule_scan_without_snapshot_only_14():
    with tempfile.TemporaryDirectory() as d:
        tools, _ = _make(Path(d))
        res = tools["run_rule_scan"].run(netlist_json=json.dumps(CLEAN_NETLIST))
        assert res["ok"] is True
        assert res["rules_executed"] == len(RULES) == 32
        assert res["pcb_rules_executed"] is False
        assert res["pcb_snapshot_path"] is None
        assert res["summary"]["registered_rules_total"] == 34
        assert res["summary"]["pcb_rule_ids"] == []
        assert "PCB-001" not in res["summary"]["rule_ids"]
        assert "ASM-001" not in res["summary"]["rule_ids"]
        assert "未执行" in res["note"]


def test_run_rule_scan_with_real_snapshot_runs_16():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        tools, gates = _make(p)
        norm = normalize_pcb_raw(_raw_snapshot(), power_nets=["3V3", "VBUS"])
        path = p / "pcb-snapshot.json"
        path.write_text(json.dumps(norm, ensure_ascii=False, indent=2), encoding="utf-8")
        # 只有采集工具实读后才会写这个共享状态；这里注入的是同一份真实读数结构
        gates["last_pcb_snapshot"].update({"data": norm, "raw": _raw_snapshot(),
                                           "path": str(path)})
        res = tools["run_rule_scan"].run(netlist_json=json.dumps(CLEAN_NETLIST))
        assert res["ok"] is True
        assert res["rules_executed"] == registered_total() == 34
        assert res["pcb_rules_executed"] is True
        assert res["pcb_snapshot_path"] == str(path)
        assert res["summary"]["pcb_rule_ids"] == ["PCB-001", "ASM-001"]
        assert "PCB-001" in res["summary"]["rule_ids"]
        assert "ASM-001" in res["summary"]["rule_ids"]
        assert "34 条" in res["note"]


def test_write_review_report_executed_rules_tracks_snapshot():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        tools, gates = _make(p)
        r14 = tools["write_review_report"].run(netlist_json=json.dumps(CLEAN_NETLIST))
        assert r14["ok"] is True and r14["rules_executed"] == 32
        assert r14["pcb_rules_executed"] is False
        text14 = Path(r14["path"]).read_text(encoding="utf-8")
        assert "已执行 32 条" in text14

        norm = normalize_pcb_raw(_raw_snapshot(), power_nets=["3V3"])
        gates["last_pcb_snapshot"].update({"data": norm, "raw": {}, "path": str(p / "s.json")})
        r16 = tools["write_review_report"].run(netlist_json=json.dumps(CLEAN_NETLIST))
        assert r16["rules_executed"] == 34 and r16["pcb_rules_executed"] is True
        text16 = Path(r16["path"]).read_text(encoding="utf-8")
        assert "已执行 34 条" in text16


# ---------- 4. NET-005 网表一致性硬闸门（eda_import_changes） ----------

def _w_for_import(gates, cmp_result):
    """构造 eda_import_changes 会遇到的 writer mock：导入 + 网表比对。"""
    w = MagicMock()
    w.pcb_sync_route.return_value = {"imported": True, "layout": "done"}
    w.compare_netlist.return_value = cmp_result
    return w


def _session_for_import():
    s = MagicMock()
    s.project_uuid = "proj-1"
    s.schematic_uuid = "sch-1"
    s.pcb_uuid = "pcb-1"
    s.placed = []
    s.wires = 0
    s.no_connect_pins = []
    s.last_sch_drc = {}
    s.require_project.return_value = "proj-1"
    s.ensure_session.return_value = MagicMock()
    return s


def test_import_changes_gate_blocks_on_net_diff():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        cfg = MagicMock()
        cfg.component_whitelist = p / "wl.json"
        cfg.rules_path = None
        session = _session_for_import()
        w = _w_for_import(None, {
            "ok": True, "method": "sys_Tool.netlistComparison",
            "netDiff": [{"object": "VBUS", "sch": ["VBUS"], "pcb": []}],
            "componentDiff": [],
            "warnings": [],
        })
        session.ensure_session.return_value = w
        tools, gates = build_tools(cfg, MagicMock(), MagicMock(), session, p, on_ask=None)
        res = tools["eda_import_changes"].run()
        assert res["ok"] is False
        assert res["netlist_consistent"] is False
        assert res["gate"] == "NET-005"
        assert res["net_diff"] == [{"object": "VBUS", "sch": ["VBUS"], "pcb": []}]
        assert "禁止" in res["detail"] and "网表不一致" in res["detail"]
        # 差异未清零，不得记入共享状态（视为「未通过」）
        assert gates["last_netlist_compare"] == {}


def test_import_changes_gate_passes_when_consistent():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        cfg = MagicMock()
        cfg.component_whitelist = p / "wl.json"
        cfg.rules_path = None
        session = _session_for_import()
        session.ensure_session.return_value = _w_for_import(None, {
            "ok": True, "method": "sys_Tool.netlistComparison",
            "netDiff": [], "componentDiff": [], "warnings": [],
        })
        tools, gates = build_tools(cfg, MagicMock(), MagicMock(), session, p, on_ask=None)
        res = tools["eda_import_changes"].run()
        assert res["ok"] is True
        assert res["netlist_consistent"] is True
        assert res["netlist_method"] == "sys_Tool.netlistComparison"
        assert gates["last_netlist_compare"]["net_diff"] == []


def test_netlist_compare_js_calls_real_api_and_falls_back():
    js = (JS_DIR / "netlist_compare.js").read_text(encoding="utf-8")
    # 主路径 = 本地 Protel2 双侧解析（sys_Tool 在 4.1.128 无法跨 sch/PCB 比对）
    assert "sch_Netlist.getNetlist('Protel2')" in js
    assert "pcb_Net.getNetlist('Protel2')" in js
    assert "parseProtel2" in js, "必须有本地解析器"
    assert "pinDiff" in js, "要比对每网引脚端点，不止网名"
    assert "sysToolReference" in js, "sys_Tool 仅作参考信号"
    assert "netDiff" in js and "componentDiff" in js


def test_import_changes_gate_blocks_on_pin_diff():
    """引脚级差异（网名相同但端点不同）也必须拦截——这是 uuid 比对抓不到的。"""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        cfg = MagicMock()
        cfg.component_whitelist = p / "wl.json"
        cfg.rules_path = None
        session = _session_for_import()
        session.page_uuid = "page-1"
        session.ensure_session.return_value = _w_for_import(None, {
            "ok": True, "method": "local-protel2",
            "netDiff": [], "componentDiff": [],
            "pinDiff": [{"object": "GND", "sch": ["U1-3"], "pcb": ["U1-3", "U1-9"]}],
            "warnings": [],
        })
        tools, gates = build_tools(cfg, MagicMock(), MagicMock(), session, p, on_ask=None)
        res = tools["eda_import_changes"].run()
        assert res["ok"] is False
        assert res["gate"] == "NET-005"
        assert res["pin_diff"] == [{"object": "GND", "sch": ["U1-3"], "pcb": ["U1-3", "U1-9"]}]
        assert gates["last_netlist_compare"] == {}


# 本地轻量近似断言（避免为两个数值引入 numpy 依赖）
def pytest_approx(expected: float, rel: float = 1e-4):
    class _Approx:
        def __eq__(self, other):
            return abs(float(other) - expected) <= max(rel * abs(expected), 1e-6)
    return _Approx()
