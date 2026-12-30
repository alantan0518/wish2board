"""eda.* 回写动作层 —— 把 Phase 1 的 20 个占位工具接通真实 CLI（Phase 2）。

设计铁律（全部来自 2026-12-08 实测，见 docs/cli-capability-probe.md）：
    1. ok:true ≠ 业务成功：每个 JS 片段内部自验并 throw；Python 侧再回读一次。
    2. 写后必须 barrier()（Source API 异步落盘，1.2s）+ 画布一致性等待。
    3. 工程枚举只走 getWorkspaceTree（getAllProjectsUuid 恒空）。
    4. 删除/清理类操作归 manual（CLI 删不掉工程，deleteProject 不可信）。
    5. 器件放置的 libraryUuid/name 必须来自 lib.* 实查白名单（防幻觉闭环）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..config import SOURCE_API_BARRIER_SECONDS
from .eda import EDAError

JS_DIR = Path(__file__).parent / "js"


class WriteError(EDAError):
    """回写动作失败（业务级，非 CLI 级）。"""


def _js(name: str) -> Path:
    p = JS_DIR / f"{name}.js"
    if not p.is_file():
        raise WriteError(f"JS 片段缺失: {p}")
    return p


class EdaWriter:
    """回写动作集合。每个方法 = 一次真实 CLI 写/读 + 屏障 + 回读验证。"""

    def __init__(self, client, session_id: str):
        self.client = client
        self.session_id = session_id

    # ---------- 内部执行 ----------
    def _run(self, name: str, args: dict[str, Any] | None = None,
             timeout_ms: int = 60000, barrier: bool = False) -> Any:
        result = self.client.run_js(self.session_id, _js(name), args, timeout_ms)
        value = result.get("value")
        if barrier:
            self.client.barrier(SOURCE_API_BARRIER_SECONDS)
        return value

    # ---------- 工程 ----------
    def ensure_project(self, friendly_name: str, project_name: str | None = None,
                       description: str = "") -> dict[str, Any]:
        """建工程或复用同名工程（幂等）。"""
        return self._run("ensure_project", {
            "friendlyName": friendly_name,
            "projectName": project_name or _safe_name(friendly_name),
            "description": description,
        }, barrier=True)

    def list_projects(self) -> list[dict[str, Any]]:
        return self._run("list_projects")["projects"]

    def open_project(self, project_uuid: str, document_uuid: str | None = None) -> dict[str, Any]:
        """打开工程并（可选）激活文档。

        官方 remarks 原文：仅打开工程不会激活任何文档；网表/DRC/图元遍历等
        画布 API 前必须先 openDocument + waitForDocumentReady。
        """
        return self._run("open_project", {
            "projectUuid": project_uuid,
            "documentUuid": document_uuid,
        }, timeout_ms=90000, barrier=True)

    # ---------- 原理图 ----------
    def ensure_schematic(self, project_uuid: str, schematic_name: str,
                         page_name: str = "Page1") -> dict[str, Any]:
        return self._run("ensure_schematic", {
            "projectUuid": project_uuid,
            "schematicName": schematic_name,
            "pageName": page_name,
        }, barrier=True)

    # ---------- 器件 ----------
    def search_device(self, key: str, page_size: int = 10, page: int = 1) -> list[dict[str, Any]]:
        """立创商城实查（白名单数据源）。伪编号过滤在 lib.py 做。"""
        return self._run("search_device", {"key": key, "pageSize": page_size, "page": page})["items"]

    def get_symbol_geometry(self, symbol_uuid: str, library_uuid: str,
                            sub_part_name: str | None = None) -> dict[str, Any]:
        return self._run("get_symbol_geometry", {
            "symbolUuid": symbol_uuid,
            "libraryUuid": library_uuid,
            "subPartName": sub_part_name,
        })["geometry"]

    def place_component(self, project_id: str, schematic_name: str, page_name: str,
                        library_uuid: str, name: str, x: float, y: float,
                        designator: str | None = None, rotation: float | None = None) -> dict[str, Any]:
        """放器件。library_uuid/name 必须来自实查白名单（调用方保证）。"""
        return self._run("place_component", {
            "projectId": project_id,
            "schematicName": schematic_name,
            "pageName": page_name,
            "libraryUuid": library_uuid,
            "name": name,
            "x": x, "y": y,
            "designator": designator,
            "rotation": rotation,
        }, barrier=True)

    def get_pin_geometry(self, project_id: str, schematic_name: str, page_name: str,
                         primitive_id: str) -> list[dict[str, Any]]:
        return self._run("get_pin_geometry", {
            "projectId": project_id,
            "schematicName": schematic_name,
            "pageName": page_name,
            "primitiveId": primitive_id,
        })["pins"]

    # ---------- 连线 ----------
    def add_wire(self, project_id: str, schematic_name: str, page_name: str,
                 line: list, net: str | None = None,
                 page_uuid: str | None = None) -> dict[str, Any]:
        """连线（画布级 sch_PrimitiveWire.create，2026-12-10 持久化定案后切换）。

        原 sch_SourcePrimitiveWire.add 在 headless 会话写入不持久化
        （同会话读在、重开即丢，save/persist/consistent 全假成功）。
        画布级 create 需图页激活：page_uuid 必传（或调用方已激活原理图页）。
        坐标 mil 1:1；line 为 [[x1,y1],[x2,y2],...] 折线点列。
        """
        args: dict[str, Any] = {
            "projectId": project_id,
            "schematicName": schematic_name,
            "pageName": page_name,
            "line": line,
        }
        if net:
            args["net"] = net
        if page_uuid:
            args["pageUuid"] = page_uuid
        # 双写含退避重试（10/20/40s）+ Source：预算 300s（12-10 17:15）
        return self._run("add_wire", args, timeout_ms=300000, barrier=True)

    # ---------- 原理图规范（用户 2026-12-09 验收标准）----------
    def check_component_overlaps(self) -> dict[str, Any]:
        """内建元件重叠检查（符号包围盒相交）。要求原理图页处于激活状态。

        2026-12-09 用户反馈「元器件都重叠了」后接入：布局是否合格不再靠肉眼，
        由 EDA 自己的 checkComponentOverlaps 给权威结论（checkedCount + overlaps）。
        """
        return self._run("check_overlaps", {}, timeout_ms=90000)

    def set_no_connect(self, project_id: str, schematic_name: str, page_name: str,
                       primitive_id: str, pin_ids: list[str]) -> dict[str, Any]:
        """给未使用引脚打 X（No-Connect）。BETA，v4.1.116+。"""
        return self._run("set_no_connect", {
            "projectId": project_id,
            "schematicName": schematic_name,
            "pageName": page_name,
            "primitiveId": primitive_id,
            "pinIds": pin_ids,
        }, barrier=True)

    def sch_drc(self) -> dict[str, Any]:
        """原理图 DRC（sch_Drc.check），返回结构化警告列表。"""
        return self._run("sch_drc", {}, barrier=True)

    def verify_schematic(self, schematic_name: str, page_name: str) -> dict[str, Any]:
        """写后独立通道回读：导线数 / 区域图元统计 / 原理图 DRC。"""
        return self._run("verify_schematic", {
            "schematicName": schematic_name,
            "pageName": page_name,
        }, barrier=True)

    # ---------- 校验与导出 ----------
    def wait_canvas_consistent(self, timeout_ms: int = 30000) -> dict[str, Any]:
        """画布一致性等待（网表/DRC 依赖画布计算，v4.1.118+）。

        超时即抛错：画布没收敛就读网表会拿到旧数据 → 误判 → 死循环。
        """
        return self._run("wait_consistent", {"timeoutMs": timeout_ms},
                         timeout_ms=timeout_ms + 10000)

    def ensure_pcb(self, project_uuid: str, pcb_name: str = "PCB1") -> dict[str, Any]:
        """确保工程内有 PCB（幂等复用 data 树，防游离 PCB 陷阱）。"""
        return self._run("ensure_pcb", {"projectUuid": project_uuid, "pcbName": pcb_name},
                         barrier=True)

    def save_schematic(self) -> dict[str, Any]:
        """保存原理图（autoRouting 前置：网表键稳定）。"""
        return self._run("save_schematic", None, barrier=True)

    def get_netlist(self, netlist_type: str = "JLCEDA") -> str:
        """画布级网表读取（规则引擎输入源）。JLCEDA=JSON / Protel2=分组文本。"""
        self.wait_canvas_consistent()
        return self._run("get_netlist", {"type": netlist_type})["text"]

    def pcb_sync_route(self, schematic_uuid: str | None = None) -> dict[str, Any]:
        """原理图→PCB 导入变更 + 自动布局（不含布线）。

        翻车 #10：布线拆到 auto_route()——布线前必须先有板框，
        且必须走异步 job 版（同步 autoRouting 无板框时静默 0/N 全败）。
        """
        args = {"schematicUuid": schematic_uuid} if schematic_uuid else None
        return self._run("auto_layout_route", args, timeout_ms=300000, barrier=True)

    def clear_pcb_routes(self) -> dict[str, Any]:
        """清 PCB 走线/过孔/覆铜（保留器件与板框）——v24 同步路径前置。

        改原理图 → 清走线 → import_changes 重布局 → autoroute 重布。
        """
        return self._run("clear_pcb_routes", None, timeout_ms=120000, barrier=True)

    def set_board_outline(self, margin: float = 50) -> dict[str, Any]:
        """画板框（layer 11，Polyline + createPolygon 源数组，单位 mil）。

        翻车 #10 闭环产物：createProject 的 PCB 没有板框 → 布线引擎拒绝。
        必须在 autoLayout 之后调用（布局会挪元件，先画框会把元件甩到框外）。
        """
        return self._run("set_board_outline", {"margin": margin},
                         timeout_ms=120000, barrier=True)

    def auto_route(self, timeout_ms: int = 120000) -> dict[str, Any]:
        """异步自动布线（startAutoRouting + 轮询），routabitity<1 会 throw。"""
        return self._run("auto_route", {"timeoutMs": timeout_ms},
                         timeout_ms=timeout_ms + 30000, barrier=True)

    def run_drc(self) -> dict[str, Any]:
        self.wait_canvas_consistent()
        return self._run("run_drc", None, timeout_ms=120000)

    def pour(self, net: str = "GND", layers: list[int] | None = None,
             inset: float = 8, rect: dict[str, Any] | None = None) -> dict[str, Any]:
        """顶层/底层铺铜 + 重建覆铜区域（2026-12-10 封装进主链路）。

        JS 内部从 layer 11 板框实读矩形并回读覆铜边框自验；失败会 throw，
        由 Python 侧转成 ok=false，不谎报铺铜成功。
        """
        args: dict[str, Any] = {"net": net, "layers": layers or [1, 2], "inset": inset}
        if rect:
            args["rect"] = rect
        return self._run("pour", args, timeout_ms=180000, barrier=True)

    def set_design_rules(self, pcb_uuid: str, min_track_mil: float = 8,
                         min_clearance_mil: float = 6, via_outer_mil: float = 24,
                         via_inner_mil: float = 12,
                         power_nets: list[str] | None = None) -> dict[str, Any]:
        """覆写 PCB 设计规则（PCB-001 修复路径，2026-12-15 v23）。

        线宽/间距/过孔（mm 换算内部完成）+ PWR 网络类。
        overwriteCurrentRuleConfiguration 传 config（doc 签名实测）。
        """
        return self._run("set_design_rules", {
            "pcbUuid": pcb_uuid,
            "minTrackMil": min_track_mil,
            "minClearanceMil": min_clearance_mil,
            "viaOuterMil": via_outer_mil,
            "viaInnerMil": via_inner_mil,
            "powerNets": power_nets or ["VBUS", "VBAT"],
        }, timeout_ms=300000, barrier=True)

    def move_pcb_components(self, pcb_uuid: str, moves: list[dict] | None = None,
                            auto_spread: bool = True) -> dict[str, Any]:
        """PCB 器件移动/自动散开重叠（ASM-001 修复路径）。

        moves=[{designator, x, y, dx, dy}] 指定移动；auto_spread=True 时
        自动推开重叠对（板框内约束）。
        """
        return self._run("move_pcb_components", {
            "pcbUuid": pcb_uuid,
            "moves": moves or [],
            "autoSpread": auto_spread,
        }, timeout_ms=300000, barrier=True)

    def collect_pcb_snapshot(self) -> dict[str, Any]:
        """实读 PCB 设计规则 / 走线 / 器件 / 过孔 / 覆铜 / 板框，返回归一化前原始读数。

        只读，不改工程；读不到的字段在 JS 里记 warnings 并留 null，
        由 rules.pcb.normalize_pcb_raw() 换算成 PcbSnapshot 可解析的字典。
        """
        self.wait_canvas_consistent()
        return self._run("collect_pcb_snapshot", None, timeout_ms=180000)

    def compare_netlist(self, schematic_uuid: str, pcb_uuid: str,
                         page_uuid: str | None = None) -> dict[str, Any]:
        """原理图↔PCB 网表一致性比对（NET-005 硬闸门数据源，2026-12-10）。

        只读。主路径 = 本地解析两侧 Protel2 网表（网名/引脚端点/器件全比对）——
        sys_Tool.netlistComparison 在 4.1.128 上无法跨 sch/PCB uuid 比对（假差异），
        其返回仅作参考。netDiff / componentDiff / pinDiff 任一非空即「不一致」，
        由 pipeline 硬闸门拦截。page_uuid 用于激活原理图页（读 sch 网表前置）。
        """
        args: dict[str, Any] = {
            "schematicUuid": schematic_uuid,
            "pcbUuid": pcb_uuid,
        }
        if page_uuid:
            args["pageUuid"] = page_uuid
        return self._run("netlist_compare", args, timeout_ms=180000)

    def reopen_project(self, project_uuid: str) -> dict[str, Any]:
        """轻量重挂载工程（不激活文档；冷会话下比 open_project 快且不超时）。"""
        return self._run("reopen_project", {"projectUuid": project_uuid},
                         timeout_ms=120000)

    def verify_persist(self, project_uuid: str, schematic_name: str,
                       page_name: str, page_uuid: str | None) -> dict[str, Any]:
        """跨会话持久化验证（重开会话后调用，2026-12-10 铁律沉淀）。

        只读。激活原理图页 → 区域统计 Wire/NetFlag/Component →
        Protel2 网表网络数。判定「真持久化」唯一标准 = 本读数。
        """
        args: dict[str, Any] = {
            "projectUuid": project_uuid,
            "schematicName": schematic_name,
            "pageName": page_name,
        }
        if page_uuid:
            args["pageUuid"] = page_uuid
        return self._run("verify_persist", args, timeout_ms=180000)

    def export_manufacture(self, kind: str) -> dict[str, Any]:
        return self._run("export_manufacture", {"kind": kind}, timeout_ms=180000)


def _safe_name(friendly: str) -> str:
    """工程名仅允许 a-zA-Z0-9-（官方约束）。"""
    out = []
    for ch in friendly:
        if ch.isascii() and (ch.isalnum() or ch == "-"):
            out.append(ch)
        else:
            out.append("-")
    name = "".join(out).strip("-") or "wish2board"
    return name[:40]
