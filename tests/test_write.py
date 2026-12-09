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


def test_is_real_lcsc_accepts_shop_ids():
    """真编号：C + 6~9 位数字（2026-12-08 实机采样）。"""
    from wish2board.tools.lib import is_real_lcsc
    for good in ("C504549", "C2859604", "C55186584", "C48970423", "C131266"):
        assert is_real_lcsc(good), good


def test_is_real_lcsc_rejects_community_ids():
    """社区伪编号：C99 开头 11 位 —— 立创商城查无此料，必须挡在白名单外（翻车 #8）。"""
    from wish2board.tools.lib import is_real_lcsc
    for bad in ("C9900024222", "C9900089298", "C9900005891", "", None,
                "504549", "X504549", "C99", "C991"):
        assert not is_real_lcsc(bad), bad


def test_parse_live_items_filters_fake_ids():
    """_parse_live_items 必须丢弃伪编号条目（实查接口模糊搜索会把社区库排前面）。"""
    from wish2board.tools.lib import _parse_live_items
    items = [
        {"supplierId": "C9900024222", "name": "KRMV0805G350NXT?", "libraryUuid": "u1"},
        {"supplierId": "C504549", "name": "NE555", "libraryUuid": "u2"},
        {"supplierId": "", "name": "无编号", "libraryUuid": "u3"},
    ]
    comps = _parse_live_items(items)
    assert [c.lcsc_id for c in comps] == ["C504549"]


def test_js_fragments_exist():
    from pathlib import Path
    from wish2board.tools import write as w
    names = ["ensure_project", "open_project", "ensure_schematic", "ensure_pcb",
             "place_component", "add_wire", "search_device", "get_pin_geometry",
             "get_symbol_geometry", "get_netlist", "save_schematic",
             "auto_layout_route", "run_drc", "export_manufacture", "list_projects",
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

    # 7 保存原理图（网表键稳定前置）+ 画布级网表读取
    writer.save_schematic()
    netlist = writer.get_netlist("JLCEDA")
    assert netlist, "网表不应为空"
    import json as _json
    nl = _json.loads(netlist)
    assert "components" in nl or "nets" in nl, "JLCEDA 网表应含 components 或 nets"

    # 8 PCB：幂等复用 PCB1 → 导入变更+自动布局+自动布线
    pcb = writer.ensure_pcb(proj["projectUuid"])
    assert pcb["pcbUuid"] and pcb["boardName"], "PCB 必须归属 Board（防游离）"
    route = writer.pcb_sync_route(sch["schematicUuid"])
    assert route["imported"] is True

    # 9 DRC（严格模式）
    drc = writer.run_drc()
    assert isinstance(drc["passed"], bool)

    # 10 制造文件三件套（Gerber/BOM/坐标）
    for kind in ("gerber", "bom", "pickplace"):
        mf = writer.export_manufacture(kind)
        assert mf.get("name"), f"{kind} 导出应返回文件名"


def test_device_not_found_marks_unplaceable_and_filters_candidates():
    """翻车 #11 回归：DEVICE_NOT_FOUND 必须代码级剔除编号并给可操作换料指引。

    实机背景（2026-12-09）：lib_Device.search 是立创商城实查，MF1/8W 系列直插电阻
    在 EDA 来源库没有对应原理图器件 → 实查通过 ≠ 能放置。原实现让 LLM 盲目重试
    同系列 8 次后整条链路崩掉。修复后：编号从白名单与后续候选中自动剔除。
    """
    import tempfile
    from pathlib import Path
    from unittest.mock import MagicMock

    from wish2board.pipeline import build_tools
    from wish2board.tools.eda import EDAError

    cfg = MagicMock()
    cfg.component_whitelist = Path(tempfile.gettempdir()) / "wl.json"
    cfg.rules_path = None
    lib = MagicMock()
    lib.whitelist = {"C714010": object(), "C269748": object()}
    lib.search.return_value = {
        "ok": True, "source": "live", "keyword": "5.1k 电阻", "count": 2,
        "candidates": [
            {"lcsc_id": "C714010", "name": "MF1/8W-5.1KΩ±1%T52"},
            {"lcsc_id": "C269748", "name": "RMC06035.1K5%N"},
        ],
        "notice": "只能从上述 candidates 中选择 lcsc_id",
    }
    session = MagicMock()
    session.place_component.side_effect = EDAError(
        "CLI 返回 ok=false | 业务错误: EXECUTION_ERROR: place 失败: "
        "DEVICE_NOT_FOUND 来源库中不存在器件: MF1/8W-5.1KΩ±1%T52"
    )
    out = Path(tempfile.gettempdir()) / "w2b-unplaceable"
    out.mkdir(exist_ok=True)
    tools, _ = build_tools(cfg, MagicMock(), lib, session, out)

    r = tools["eda_place_component"].run(lcsc_id="C714010", designator="R1")
    assert r["ok"] is False
    assert "DEVICE_NOT_FOUND" in r["error"]
    assert "换" in r["action"], "必须给 LLM 可操作的换料指引"
    assert "C714010" not in lib.whitelist, "不可放置编号必须退出白名单"

    r2 = tools["search_components"].run(keyword="5.1k 电阻")
    ids = [c["lcsc_id"] for c in r2["candidates"]]
    assert "C714010" not in ids and "C269748" in ids
    assert r2["excluded_unplaceable"] == ["C714010"]
    assert "剔除" in r2["notice"]
