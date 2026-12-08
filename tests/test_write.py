"""Phase 2 回写层测试。

- 单元测试：纯逻辑（工程名清洗等），无外部依赖
- 实机集成测试：需本机嘉立创EDA客户端运行且已登录，默认跳过；
  显式启用：W2B_LIVE=1 pytest tests/test_write.py
  （赛事要求"可运行测试案例"，实机测试是评审复现路径之一）
"""

from __future__ import annotations

import os
import time

import pytest

from wish2board.config import Config
from wish2board.tools.eda import EDAClient
from wish2board.tools.write import EdaWriter, WriteError, _safe_name

LIVE = os.environ.get("W2B_LIVE") == "1"
needs_live = pytest.mark.skipif(not LIVE, reason="需 W2B_LIVE=1 且本机客户端运行+登录")


# ---------- 单元测试 ----------
def test_safe_name_strips_chinese():
    assert _safe_name("呼吸灯板") == "wish2board"


def test_safe_name_keeps_ascii():
    assert _safe_name("LED-Breather v1") == "LED-Breather-v1"


def test_safe_name_truncates():
    assert len(_safe_name("a" * 100)) <= 40


def test_js_fragments_exist():
    from pathlib import Path
    from wish2board.tools import write as w
    names = ["ensure_project", "ensure_schematic", "place_component", "add_wire",
             "search_device", "get_pin_geometry", "get_symbol_geometry",
             "export_netlist", "run_drc", "export_manufacture", "list_projects",
             "wait_consistent"]
    for n in names:
        assert (w.JS_DIR / f"{n}.js").is_file(), f"JS 片段缺失: {n}"


def test_invoke_legacy_raises():
    """Phase 1 的 --func/--params 机制已实测不存在，调用必须抛错防误用。"""
    client = EDAClient(Config())
    with pytest.raises(Exception):
        client.invoke("some.func", {})


# ---------- 实机集成测试 ----------
@needs_live
def test_live_write_chain(tmp_path):
    """实机链路：建工程→建原理图→实查→放器件→读引脚几何→连线→网表导出。"""
    client = EDAClient(Config())
    detect = client.detect()
    assert detect.found, "CLI 未探测到"

    # 会话：优先复用已有 headless 会话，没有则新开
    sessions = client.session_list().get("value") or []
    headless = [s for s in sessions if s.get("headless")]
    if headless:
        session_id = headless[0]["sessionId"]
    else:
        opened = client.raw(["open", "--headless", "true"])
        session_id = opened["value"]["sessionId"]

    writer = EdaWriter(client, session_id)

    # 1 建工程（幂等）
    proj = writer.ensure_project("W2B测试_回写链路", description="Phase2 live test")
    assert proj["projectUuid"]

    # 2 打开工程（createSchematic 依赖当前工程上下文）
    writer.open_project(proj["projectUuid"])

    # 3 建原理图（幂等：工程已自动初始化 Schematic1/P1，名称以返回为准）
    sch = writer.ensure_schematic(proj["projectUuid"], "W2B测试原理图")
    assert sch["schematicUuid"] and sch["pageUuid"]
    sch_name, page_name = sch["schematicName"], sch["pageName"]

    # 3b 激活文档（画布 API 前置；openDocument 只认 page 级 uuid）
    writer.open_project(proj["projectUuid"], document_uuid=sch["pageUuid"])

    # 3 实查白名单
    items = writer.search_device("NE555", page_size=5)
    assert items, "实查应返回候选"
    dev = items[0]
    assert dev["supplierId"], "必须有立创编号"

    # 4 放器件（坐标留白：先读几何）
    geo = writer.get_symbol_geometry(dev["symbolUuid"], dev["symbolLibraryUuid"])
    assert geo

    # 位号不指定：交给引擎自动分配（测试可重复运行，避免 DUPLICATE_DESIGNATOR）
    placed = writer.place_component(
        proj["projectUuid"], sch_name, page_name,
        dev["libraryUuid"], dev["name"], 100 + (int(time.time()) % 500), 100,
    )
    assert placed["primitiveId"]
    assert placed.get("designator"), "引擎应自动分配位号"

    # 5 读引脚几何（连线端点依据）
    pins = writer.get_pin_geometry(proj["projectUuid"], sch_name, page_name,
                                   placed["primitiveId"])
    assert isinstance(pins, list) and pins, "引脚几何不应为空"

    # 6 连线：L 形折线（实测业务规则 WIRE_GEOMETRY_INVALID：只允许水平/垂直段）
    p0 = pins[0]
    p1 = pins[1] if len(pins) > 1 else pins[0]
    if p0["y"] == p1["y"]:
        line = [[p0["x"], p0["y"]], [p1["x"] + 20, p1["y"]]]  # 同 y：直水平线
    else:
        line = [[p0["x"], p0["y"]], [p1["x"] + 20, p0["y"]], [p1["x"] + 20, p1["y"]]]
    wire = writer.add_wire(proj["projectUuid"], sch_name, page_name, line, net="W2B_NET1")
    assert wire

    # 7 网表导出（原理图阶段无 PCB，允许抛错但必须是业务级错误而非崩溃）
    try:
        nl = writer.export_netlist()
        assert nl.get("name")
    except Exception as exc:  # noqa: BLE001
        assert "undefined" in str(exc) or "PCB" in str(exc), f"意外错误: {exc}"
