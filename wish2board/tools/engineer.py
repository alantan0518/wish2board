"""工程化原理图引擎：把【设计意图】变成真实 EDA 工程图。

LLM 只传意图（选哪些模块、工程名、网名覆盖），本模块负责全部易错信息：
会话 / 工程 uuid / 器件坐标 / 引脚端点 / 栅格对齐 / 落盘等待 / DRC 自验。

对照 1.pdf 真实原理图的画法规范（用户 2026-12-09 验收标准）：
  1. 矩形功能分区框 + 框内标题文字
  2. 3V3 / VBUS 电源符号、GND 地符号就近贴在电源脚旁
  3. 网名短桩：每个引脚只画 40mil 短桩，模块间靠同名网络对接，零跨模块长线
  4. 对外接口用「网名 + 文字说明对端」表达（菱形多边形纯装饰、不承载电气，已移除）
  5. 每个引脚要么有命名网络、要么显式 No-Connect X（绝不「为连而连」）
  6. Source 写入后显式 waitForAllDocsConsistent + waitForPersistReady
  7. 同会话导出 PNG / SVG（避开跨会话导线丢失）
  8. 硬自验：区域回读 + 原理图 DRC + 网表 pinInfoMap 逐脚核对
  9. 功能闭环硬闸门：每个网名≥2端点 / 电源网有源器件 / ADC 有接收脚 / USB 直通
     —— DRC 0 致命只证明电气规则合规，不证明功能成立（用户 2026-12-09 验收标准）
"""
from __future__ import annotations

import base64
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ..cases import (CASE_USB_AMMETER, GROUND_NETS, POWER_NETS,
                     VERIFIED_PARTS)
from .session import BoardSession
from .write import EdaWriter

JS_DIR = Path(__file__).resolve().parent / "js"

# 版面：每个模块在 cases 里带 layout.box（A4 图框内分区矩形）+ cols×rows 单元网格，
# 每颗器件带 cell=(col,row,跨列,跨行)。2026-12-09 修复用户反馈「元器件都重叠了」：
# 旧版把所有器件按 95×36mil 固定网格排，MCU(170×250)、Type-C(70×130) 与 0603 同格，
# 必然叠在一起。改用「按符号真实尺寸分格」后，器件中心距由代码保证，并由 EDA 内建
# checkComponentOverlaps 逐对复核（见 _overlap_check）。
STUB_LEN = 20
STUB_STEP = 15
STUB_STEPS = 2          # 同侧多脚档位数（2026-12-09 收紧：40/70 会越过单元边界）
CELL_PAD = 6            # 分区框内边距
HEADER_H = 26           # 框顶标题带高度
GRID = 10

# 电源/地符号（NetFlag）。2026-12-09 用户要求「3V3、GND 这些网络名有它专属的符号」，
# 重新启用。旧版关闭它的理由（符号 20×20mil 在 10mil 引脚间距下必然触发
# GLOBALNETSHORTED）经隔离实测**不成立**：
#   · 图形压到别的网络的导线 / 端点 → DRC 不报任何错误（probe-flag8 全部 6 组）
#   · 只有两颗符号的**锚点完全重合**才报 fatalError:OVERLAPPIN
# 符号**承载网名**（2026-12-09 二次实测推翻 Phase 13 旧结论，见下），因此：
#   · 落了符号的电源/地脚 → 导线**不再写 net**（用户要求：图上不重复出现网名文字）
#   · 放不下符号的脚 → 导线仍带网名，电气等价
POWER_FLAGS = True

# 【2026-12-09 二次实测，推翻 Phase 13「符号不承载网名」的旧结论】
# 旧结论来自 run/probe-flag10-1209.py，但那次探测里连**带 net 的导线**也读出空网名，
# 说明探测本身失效（裸 JS 走 points 字段、未走生产路径），结论不可信。
# 用生产路径重测（run/probe-flag13-1209.py + probe-flag14-1209.py，DRC 致命 0 / 错误 0）：
#   · 导线不带 net、只放 Power 3V3 符号 → 网表该脚网名 **3V3**（Ground → **GND**）
#   · Protel2 分组网表：3V3 同时包含「导线派 C1」+「符号派 C2/C3」+「混合派 C4」
#     → 符号网与导线同名网**并成同一网络**，不会分裂成孤岛

# 符号几何（相对锚点，mil，y 向上为正）—— 2026-12-09 隔离实测（run/probe-flag12-1209.py，
# 8 颗符号两行四列放在图纸中部，逐颗量红色图形 + 蓝色网名文字的像素包围盒再换算）。
# 延伸方向由 rotation 决定，Power 与 Ground 方向相反：
#   Power : rot0=上  rot90=左  rot180=下  rot270=右
#   Ground: rot0=下  rot90=右  rot180=上  rot270=左
FLAG_DIR: dict[tuple[str, int], tuple[int, int]] = {
    ("Power", 0): (0, 1), ("Power", 90): (-1, 0),
    ("Power", 180): (0, -1), ("Power", 270): (1, 0),
    ("Ground", 0): (0, -1), ("Ground", 90): (1, 0),
    ("Ground", 180): (0, 1), ("Ground", 270): (-1, 0),
}
# 沿延伸方向 / 垂直方向相对锚点的占用范围（含网名文字，取实测值外扩到 10mil 栅格）。
# 注意 Power 的网名文字实测会**越过锚点**约 5mil（EDA 把文字写在短桩一侧，
# 见 docs/evidence/agent-symbols-1209/pw4.png），所以 along 起点是负值；
# 这不影响电气（符号不承载网名），只是占位计算要如实包含。
FLAG_ALONG: dict[str, tuple[float, float]] = {"Power": (-5.0, 16.0), "Ground": (-4.0, 22.0)}
FLAG_PERP: dict[str, tuple[float, float]] = {"Power": (-8.0, 8.0), "Ground": (-12.0, 12.0)}
# 引脚所在侧 → 该侧符号的 rotation（符号沿短桩方向继续往外画，不压器件本体与邻脚）
FLAG_ROT: dict[str, dict[str, int]] = {
    "left": {"Power": 90, "Ground": 270},
    "right": {"Power": 270, "Ground": 90},
    "top": {"Power": 0, "Ground": 180},
    "bottom": {"Power": 180, "Ground": 0},
}

# A4 图框：Width=1170 / Height=825（dmt_Schematic.getCurrentSchematicPageInfo 实测），
# 标题栏固定在右下 x≈600~1150、y≈100~270，因此内容区按 y∈[280,790] 规划。
SHEET_W, SHEET_H = 1170, 825

# 符号包围盒（半宽 × 半高，mil）—— 2026-12-09 用 lib_Symbol.getGeometry 的 fullBBox 实测：
#   C8734  MCU      (-85,-125)~(85,125)   → 170×250
#   C165948 Type-C  (-35,-65)~(35,65)     → 70×130
#   C56174830 0603  (-20,-8.5)~(20,8.5)   → 40×17
#   C492403 排针    (-20,-25)~(10,25)     → 30×50
# 用于「单元是否装得下符号」的静态校验（不依赖 EDA 会话，可离线回归）。
SYMBOL_BBOX: dict[str, tuple[float, float]] = {
    "C5123581": (20, 9), "C5123587": (20, 9), "C2912579": (20, 9),
    "C2904521": (20, 9), "C56174830": (20, 9), "C466771": (20, 9),
    "C1853149": (20, 9), "C883134": (20, 10), "C2985633": (20, 10),
    "C42448903": (20, 10), "C393942": (30, 10), "C456018": (40, 15),
    "C7436384": (30, 12), "C492403": (20, 25), "C485517": (35, 20),
    "C2904381": (40, 40), "C131913": (40, 20), "C165948": (35, 65),
    "C8734": (85, 125),
    # 555 呼吸灯案例（2026-12-10 练习实测量级）
    "C269696": (20, 9), "C5123583": (20, 9), "C2889166": (20, 10),
    "C46867109": (30, 12), "C55554442": (20, 9), "C49009989": (15, 12),
    "C2931710": (25, 15), "C17702041": (50, 45), "C3304074": (60, 50),
}


def _g(v: float) -> int:
    return int(round(v / GRID) * GRID)


def _merge_closure(modules: list[dict[str, Any]]) -> dict[str, Any]:
    """合并各模块自带的 closure 声明（2026-12-10，多案例支持）。

    各模块可带 closure = {required_nets?, power_sources?, adc_sinks?...}；
    合并语义：required_nets 取并集（缺一个都不算闭环），其余键直接合并
    （同键后者覆盖——同案例内不应冲突）。
    """
    merged: dict[str, Any] = {"min_endpoints": 2}
    for m in modules:
        c = m.get("closure") or {}
        if "required_nets" in c:
            s = set(merged.get("required_nets") or []) | set(c["required_nets"])
            merged["required_nets"] = sorted(s)
        for k, v in c.items():
            if k != "required_nets":
                merged[k] = v
    return merged


def flag_rect(kind: str, rot: int, ax: float, ay: float) -> tuple[float, float, float, float]:
    """符号（含网名文字）相对锚点的绝对包围盒 (x0, y0, x1, y1)，mil。"""
    dx, dy = FLAG_DIR[(kind, rot)]
    a0, a1 = FLAG_ALONG[kind]
    p0, p1 = FLAG_PERP[kind]
    if dx:                                   # 水平延伸：沿 x，垂直方向对称
        x0, x1 = (ax + a0, ax + a1) if dx > 0 else (ax - a1, ax - a0)
        y0, y1 = ay + p0, ay + p1
    else:                                    # 垂直延伸：沿 y，水平方向对称
        y0, y1 = (ay + a0, ay + a1) if dy > 0 else (ay - a1, ay - a0)
        x0, x1 = ax + p0, ax + p1
    return (x0, y0, x1, y1)


def _dir_x(side: str, d: float) -> float:
    return -d if side == "left" else d if side == "right" else 0.0


def _dir_y(side: str, d: float) -> float:
    return d if side == "top" else -d if side == "bottom" else 0.0


class SchematicEngineer:
    def __init__(self, cfg, eda, lib, session: BoardSession, out_dir: Path):
        self.cfg = cfg
        self.eda = eda
        self.lib = lib
        self.s = session
        self.out_dir = out_dir
        self.log: dict[str, Any] = {
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "standard": "1.pdf：分区框 / 电源地符号 / 网名短桩 / 对端文字 / NC X / 功能闭环硬闸门",
            "steps": {},
        }

    # ---------------- 主入口 ----------------
    def build(self, modules: list[dict[str, Any]], project_name: str,
              title: str = "USB 简易电流表",
              net_overrides: dict[str, str] | None = None) -> dict[str, Any]:
        """按模块意图落图并导出图片。返回结构化 verdict（含 ok / files / DRC / 网表审计）。"""
        self.log.update({"project": project_name, "title": title,
                         "modules": [m.get("title") for m in modules],
                         "net_overrides": net_overrides or {}})
        # 强制新建 headless 会话：复写 alive 会话可能已被回收（翻车 #19）
        opened = self.eda.raw(["open", "--headless", "true"])
        sid = (opened.get("value") or {})["sessionId"]
        self.s.session_id = sid
        self.s.writer = EdaWriter(self.eda, sid)
        self.lib.session_id = sid
        self.eda.barrier(2.0)                    # 冷启动：库列表约 2s 才 ready
        # open_project 偶发 90s REQUEST_TIMEOUT（客户端繁忙时）；重试 2 次，
        # 每次换一个干净工程名，避免复用超时留下的半成品工程。
        info: dict[str, Any] | None = None
        last_exc: Exception | None = None
        for attempt in range(4):
            nm = project_name if attempt == 0 else f"{project_name}-R{attempt}"
            try:
                cand = self.s.ensure_project(nm)
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if "TIMEOUT" not in str(exc).upper():
                    raise
                time.sleep(2)
                continue
            # ensure_project 是幂等的：同名工程已存在时 created=False。
            # 直接复用会在旧工程上重复叠 39 颗器件（重跑必然翻车），必须换名。
            if cand.get("created") is not True:
                last_exc = RuntimeError(f"工程 {nm} 已存在，换名重试")
                continue
            info, project_name = cand, nm
            break
        if info is None:
            raise RuntimeError(f"建工程失败：{last_exc}")
        assert info.get("created") is True, f"不是新建工程：{info}"
        w = self.s.ensure_session()
        self.log["project"] = project_name
        self.log["steps"]["project"] = {"session": sid, **info}

        # 1. 展开放置清单（代码算坐标，LLM 不碰几何）
        plan = self._layout(modules, net_overrides or {})
        placed = self._place(plan, w)
        tables = self._pin_tables(placed)
        self.log["bom"] = placed
        self.log["pin_tables"] = {
            r: [(p.get("pinNumber"), p.get("pinName"), p.get("side")) for p in ps]
            for r, ps in tables.items()
        }

        # 1b. 画线前：统一激活图页 + **冷却 30s**（12-10 17:10 定案：放置器件的
        # Source add 高频轰炸后，画布 create 有冷却期被拒现象——紧接必挂，
        # 数分钟后自愈。冷却 + ensure_page_ready 双前置）。
        time.sleep(30)
        self.eda.run_js(
            self.s.session_id, JS_DIR / "ensure_page_ready.js",
            {"pageUuid": self.s.page_uuid}, 180000)

        # 2. 短桩 + 规范图元
        stubs, ops, stats = self._draw_stubs(plan, placed, tables, w, modules)
        self.log["stubs"] = stubs
        ops += self._decorate_ops(modules, plan)
        ops += [{"kind": "setname", "tag": f"name/{r}",
                 "primitiveId": e["primitiveId"]} for r, e in placed.items()]
        # 保存 flag/label ops 供补写会话重放（v18b：create 补线会卷丢 NetFlag）
        flag_ops = [o for o in ops if o.get("kind") == "flag"]
        label_ops = [o for o in ops if o.get("kind") == "label"]
        dec = self._run_decorate(ops)
        self.log["steps"]["decorate"] = dec
        bad = dec.get("errors") or []

        # 3. 保存 + 硬自验
        w.save_schematic()
        verify = self.s.verify_schematic()
        drc = self.s.sch_drc()
        self.log["steps"]["verify_first"] = {"region": verify, "sch_drc": drc}

        nl = self.s.export_netlist()
        audit = self._netlist_audit(nl, stats["nc_pins"])
        self.log["netlist_audit"] = audit

        # 4. 保底：电源/地符号未并网的脚补带网名短桩（保证电气正确）
        if audit["pins_without_net"]:
            self._fallback(audit["pins_without_net"], plan, placed, tables, w)
            w.save_schematic()
            nl = self.s.export_netlist()
            audit = self._netlist_audit(nl, stats["nc_pins"])
            drc = self.s.sch_drc()
            self.log["netlist_audit"] = audit
            self.log["steps"]["fallback"] = {"drc": drc}

        # 5. 功能闭环硬闸门：不信 DRC，逐条校验网表端点
        #    closure 规则来源：modules 自带（如 CASE_LIION_555 各模块声明）优先；
        #    没带就用 USB 电流表基线（向下兼容既有调用）。
        closure_rules = (CASE_USB_AMMETER["closure"]
                         if not any(m.get("closure") for m in modules)
                         else _merge_closure(modules))
        closure = self._closure_audit(audit, closure_rules)
        self.log["closure_audit"] = closure

        # 5b. 布局硬闸门：EDA 内建 checkComponentOverlaps（符号包围盒相交对必须为 0）
        overlaps = self._overlap_check()
        self.log["overlaps"] = overlaps

        # 5c. 持久化补写（12-11 定案 + 三层 bug 修复后内联回归）：
        # create 的「神秘全挂」根因是 backfill_wires.js 的三层嵌套传参
        # （create([[seg]]) 不报错但静默不落线，伪装成客户端崩坏）。
        # 修复后 62/62 created、跨会话 53 组存活（线并组属正常）。
        # 保留独立 persist 命令作为复检/重跑通道。
        persist = self._persist_backfill(stubs, flag_ops, label_ops)
        self.log["steps"]["persist_backfill"] = persist

        # 6. 同会话导出图片
        files = self._export_images(project_name)
        self.log["steps"]["images"] = files

        hard = [e for e in (drc.get("errors") or [])
                if str(e.get("type")) in ("error", "fatal")]
        fatal = drc.get("fatal") or 0
        verdict = {
            "ok": bool(closure["ok"] and fatal == 0 and not hard and overlaps.get("ok")
                       and persist.get("persist_ok") is not False),
            "closure_ok": closure["ok"],
            "closure_violations": closure["violations"],
            "net_endpoints": closure["net_endpoints"],
            "overlap_ok": overlaps.get("ok"),
            "overlap_count": overlaps.get("count"),
            "overlap_checked": overlaps.get("checkedCount"),
            "overlap_pairs": overlaps.get("pairs"),
            "project": project_name,
            "projectUuid": self.s.project_uuid,
            "session": sid,
            "components": len(placed),
            "stubs": len(stubs),
            "decorate_ops": len(ops),
            "decorate_failed": len(bad),
            "nc_x": stats["nc_x"],
            "nc_pins": stats["nc_pins"],
            "nc_confirmed": audit.get("nc_confirmed", []),
            "power_flags": stats["power"],
            "ground_flags": stats["ground"],
            "symbols": stats["flags"],
            "symbols_skipped": stats["flag_skipped"],
            "rails": stats.get("rails", 0),
            "rail_drops": stats.get("rail_drops", 0),
            "persist": persist,
            "net_by_symbol": stats["net_by_symbol"],
            "flag_skipped": self.log.get("flag_skipped", []),
            "interface_nets": stats["ports"],
            "unresolved_pins": stats["unresolved"],
            "region": verify.get("region"),
            "sch_drc": {"passed": drc.get("passed"), "total": drc.get("total"),
                        "fatal": fatal, "errors": len(hard),
                        "warnings": sum(1 for e in (drc.get("errors") or [])
                                        if str(e.get("type")) == "warn")},
            "net_names": audit["net_names"],
            "pins_without_net": audit["pins_without_net"],
            "total_pins": audit["total_pins"],
            "files": files,
        }
        self.log["verdict"] = verdict
        self._dump()
        return verdict

    # ---------------- 布局 / 放置 ----------------
    def _layout(self, modules, overrides) -> list[dict[str, Any]]:
        """按模块 layout.box + 单元网格算器件中心坐标（LLM 不碰几何）。

        cell = (col, row, colspan, rowspan)：col/row 从 0 起，row=0 是框顶第一行。
        单元中心 = 框左上角 + 内边距 + 列宽×列号 + 跨列宽/2（行同理，y 向上）。
        同一 cell 网格内器件中心距 ≥ 单元尺寸，符号本体不会互相压住；
        真正的「零重叠」由 _overlap_check 用 EDA 内建检查复核。
        """
        plan: list[dict[str, Any]] = []
        for i, m in enumerate(modules):
            lay = m.get("layout") or {}
            x0, y0, w, h = lay.get("box") or (40, 540, 320, 220)
            cols = max(int(lay.get("cols") or 3), 1)
            rows = max(int(lay.get("rows") or 3), 1)
            cw = (w - 2 * CELL_PAD) / cols
            ch = (h - 2 * CELL_PAD - HEADER_H) / rows
            for j, b in enumerate(m["bom"]):
                cell = b.get("cell") or [j % cols, j // cols, 1, 1]
                c, r = int(cell[0]), int(cell[1])
                cs = int(cell[2]) if len(cell) > 2 else 1
                rs = int(cell[3]) if len(cell) > 3 else 1
                cx = x0 + CELL_PAD + c * cw + cs * cw / 2
                cy = y0 + h - HEADER_H - CELL_PAD - r * ch - rs * ch / 2
                # 单元必须装得下符号本体（否则又会叠）：装不下就记警告，不静默
                hw, hh = SYMBOL_BBOX.get(b["lcsc"], (0.0, 0.0))
                if hw * 2 > cs * cw or hh * 2 > rs * ch:
                    self.log.setdefault("layout_warnings", []).append(
                        f"{b['ref']} 符号 {hw * 2:.0f}×{hh * 2:.0f}mil 超出单元 "
                        f"{cs * cw:.0f}×{rs * ch:.0f}mil（{m['id']}）")
                # 短桩能拉多长由单元余量决定：不能越过单元边界，否则相邻器件的
                # 短桩会互相重叠 → GLOBALNETSHORTED（2026-12-09 实测 3 处短接）。
                room_x = max((cs * cw - 2 * hw) / 2 - 4, 6)
                room_y = max((rs * ch - 2 * hh) / 2 - 4, 6)
                plan.append({
                    "module_index": i, "ref": b["ref"], "lcsc": b["lcsc"],
                    "role": b.get("role", ""), "x": _g(cx), "y": _g(cy),
                    "box": (x0, y0, w, h), "cell": [c, r, cs, rs],
                    "stub_room": (room_x, room_y),
                    "pin_nets": {pk: overrides.get(nv, nv)
                                 for pk, nv in (m["pin_nets"].get(b["ref"]) or {}).items()},
                })
        return plan

    def _place(self, plan, w) -> dict[str, dict]:
        cache: dict[str, Any] = {}
        placed: dict[str, dict] = {}
        for item in plan:
            lcsc = item["lcsc"]
            if lcsc not in cache:
                part = VERIFIED_PARTS.get(lcsc, {})
                chosen = None
                for kw in part.get("keywords", [lcsc]):
                    for c in (self.lib.search(kw, limit=8).get("candidates") or []):
                        if str(c.get("lcsc_id")) == lcsc:
                            chosen = c
                            break
                    if chosen:
                        break
                if chosen is None:
                    # 换料兜底：取第一个真实候选（非 C99 伪编号）
                    for kw in part.get("keywords", [lcsc]):
                        for c in (self.lib.search(kw, limit=8).get("candidates") or []):
                            lid = str(c.get("lcsc_id") or "")
                            if lid and not lid.startswith("C99"):
                                chosen, lcsc = c, lid
                                break
                        if chosen:
                            break
                assert chosen, f"{item['ref']} 未实查到可用候选：{part.get('keywords')}"
                cache[item["lcsc"]] = (lcsc, self.lib.guard(lcsc))
            real_lcsc, comp = cache[item["lcsc"]]
            res = w.place_component(
                self.s.project_uuid, self.s.schematic_name, self.s.page_name,
                library_uuid=comp.library_uuid, name=comp.name,
                x=item["x"], y=item["y"], designator=item["ref"],
            )
            entry = {"primitiveId": res.get("primitiveId"), "designator": item["ref"],
                     "lcsc_id": real_lcsc, "name": comp.name,
                     "value": VERIFIED_PARTS.get(item["lcsc"], {}).get("value", ""),
                     "x": item["x"], "y": item["y"], "role": item["role"]}
            self.s.placed.append(entry)
            placed[item["ref"]] = entry
        return placed

    def _pin_tables(self, placed) -> dict[str, list[dict]]:
        return {r: self.s.pin_table(r)["pins"] for r in placed}

    # ---------------- 短桩 / 规范图元 ----------------
    @staticmethod
    def _resolve(table: list[dict], logical: str) -> dict | None:
        for p in table:
            if str(p.get("pinNumber")) == str(logical):
                return p
        for p in table:
            if str(p.get("pinName", "")).upper() == str(logical).upper():
                return p
        return None

    @staticmethod
    def _stub_end(px: float, py: float, side: str,
                  length: float = STUB_LEN) -> tuple[float, float]:
        # 只栅格化「引出方向」上的坐标，横向坐标必须保持引脚原值，
        # 否则短桩会变成斜线，触发 WIRE_GEOMETRY_INVALID（翻车 #21）。
        sd = str(side or "right").lower()
        if sd == "left":
            return _g(px - length), py
        if sd == "right":
            return _g(px + length), py
        if sd == "top":
            return px, _g(py + length)
        if sd == "bottom":
            return px, _g(py - length)
        return _g(px + length), py

    def _draw_stubs(self, plan, placed, tables, w, modules):
        # v6 定版（2026-12-10 下午，用户三张截图反馈修正）：
        #   · 电源/地符号**就近**贴在脚的短桩端点（12-09 验证过的画法），
        #     不再拉等高长竖线（v5 的 165mil 长下引穿模块=截图①「接地跑到
        #     下一个模块框里」+ 截图②③「线混乱」的直接根因）；
        #   · 短桩与符号的避让几何完全复用 v0（flag_rect 包围盒查占）；
        #   · **导线一律带 net（12-10 定案）**：电气由 Source 层权威承载
        #     （add_wire 双写：Source 带净名进网表 + 画布层持久化）。
        #     符号纯视觉、可放弃（放不下就跳过，net 已在导线上，电气零影响）；
        #   · 模块化观感由分区框 + 分组布局承载（1.pdf 的本义），
        #     电源/地「集中」体现在同模块符号成排就近，不拉长线。
        port_nets = sorted({n for m in modules for n in (m.get("ports") or [])})
        stubs: list[dict] = []
        ops: list[dict] = []
        used: set[tuple[str, str]] = set()
        unresolved: list[str] = []
        side_seq: dict[str, int] = {}
        anchors: set[tuple[int, int]] = set()
        flag_reqs: list[dict] = []
        stat = {"power": 0, "ground": 0, "flags": 0, "flag_skipped": 0,
                "ports": len(port_nets), "nc_x": 0, "net_by_symbol": 0,
                "rails": 0, "rail_drops": 0,
                "unresolved": unresolved, "nc_pins": []}

        # 同侧引脚分布 → 阶梯错位档位（v0 原样）
        pre: dict[str, list[dict]] = {}
        for item in plan:
            pre[item["ref"]] = [p for p in (self._resolve(tables[item["ref"]], k)
                                            for k in item["pin_nets"]) if p]

        # ---- 第 1 遍：短桩几何（电源/地脚入簇，信号脚照旧）----
        # v10 定案（15:38 截图重叠根因）：同器件同侧同网密集脚（Type-C 4×GND
        # 10mil 间距）各拉 L 形必然压叠（两档 ±20mil 挤对）。密集簇改**器件本地
        # 总线杆**（1.pdf 画法）：一根竖杆 + 水平短接线 + 杆端**单符号**——
        # 同网合并无害（吞网只在跨网端点重合时发生，v8 定案）。
        # 单脚簇保留 v9 L 形。杆 x 偏移取 30/50/70（避开信号短桩长度 20/40，
        # 防端点落在杆上）。
        L_HOR = 20
        L_VER = 20
        pg_raw: list[dict] = []
        geo: list[dict] = []
        for item in plan:
            ref = item["ref"]
            room = item.get("stub_room") or (STUB_LEN, STUB_LEN)
            for logical, net in item["pin_nets"].items():
                p = self._resolve(tables[ref], logical)
                if p is None:
                    unresolved.append(f"{ref}.{logical}")
                    continue
                used.add((ref, str(p.get("pinNumber"))))
                px, py = float(p["x"]), float(p["y"])
                sd = str(p.get("side") or "right").lower()
                kind = ("Power" if net in POWER_NETS else
                        "Ground" if net in GROUND_NETS else None)
                if kind:
                    # v10：电源/地脚先入簇（第 1b 步统一画总线杆/L 形）
                    stat["power" if kind == "Power" else "ground"] += 1
                    pg_raw.append({"ref": ref, "logical": logical, "net": net,
                                   "kind": kind, "side": sd, "pin": str(p.get("pinNumber")),
                                   "px": px, "py": py})
                    continue
                # 信号脚：照旧水平/垂直短桩 + 阶梯错位
                ys = sorted(float(q["y"]) for q in pre[ref]
                            if str(q.get("side") or "").lower() == sd)
                gap = min((b - a for a, b in zip(ys, ys[1:])), default=999.0)
                steps = 1 if gap >= 14 else STUB_STEPS
                key = f"{ref}/{sd}"
                k = side_seq.get(key, 0) % steps
                side_seq[key] = k + 1
                limit = room[0] if sd in ("left", "right") else room[1]
                length = limit if steps == 1 else min(
                    max(STUB_LEN, limit - STUB_STEP * k), limit)
                ex, ey = self._stub_end(px, py, str(p.get("side")), length=length)
                geo.append({"ref": ref, "logical": logical, "net": net, "kind": None,
                            "pin": str(p.get("pinNumber")), "side": sd,
                            "px": px, "py": py, "ex": ex, "ey": ey})

        # ---- 第 1b 步：簇化 + 总线杆/L 形几何（v10）----
        # 簇键 = (ref, side, net)；≥2 脚 → 总线杆；单脚 → L 形（v9）。
        # 杆：x = 器件脚 x 极值 + 偏移（left 侧再往左、right 侧再往右），
        #      竖杆从 y_min-20 到 y_max+20，杆端（上=电源/下=地）放单符号。
        # 各脚水平短接线到杆（长度 = |px - pole_x|），栅格对齐。
        # 杆偏移量按簇计数错开（30/50/70），避开信号短桩（≤40mil）。
        from collections import defaultdict as _dd
        clusters: dict[tuple, list[dict]] = _dd(list)
        pole_tap_group: dict[int, list[int]] = {}   # tap gi -> [杆 gi]
        for item in pg_raw:
            clusters[(item["ref"], item["side"], item["net"])].append(item)

        pole_offsets = [30, 50, 70, 90]
        used_pole_x: dict[tuple, list[int]] = _dd(list)
        for (ref, sd, net), feet in clusters.items():
            kind = feet[0]["kind"]
            entry = next(it for it in plan if it["ref"] == ref)
            if len(feet) >= 2:
                # 总线杆：偏移取该器件未占用的第一档
                taken_x = used_pole_x[(ref, sd)]
                off = pole_offsets[len(taken_x) % len(pole_offsets)]
                used_pole_x[(ref, sd)].append(off)
                xs = [f["px"] for f in feet]
                if sd == "left":
                    pole_x = _g(min(xs) - off)
                else:
                    pole_x = _g(max(xs) + off)
                ys = [f["py"] for f in feet]
                # 杆端（符号锚点）：电源向上 20、地向下 20
                if kind == "Power":
                    flag_y = _g(max(ys) + 20)
                else:
                    flag_y = _g(min(ys) - 20)
                # v10b：每脚独立折线（脚 → 杆 x → 杆端符号锚点）——多条折线
                # 通过**符号锚点**并网（12-09 语义推广：符号=汇合点；画布 T 型
                # 只在端点重合时并组，杆身多线分段不可靠——v10 教训）
                for f in feet:
                    gi = len(geo)
                    geo.append({"ref": ref, "logical": f["logical"], "net": net,
                                "kind": kind, "pin": f["pin"], "side": sd,
                                "px": f["px"], "py": f["py"],
                                "ex": pole_x, "ey": flag_y,
                                "knee": (pole_x, f["py"]),
                                "shared_flag": (pole_x, flag_y)})
                    flag_reqs.append({"gi": gi, "ref": ref,
                                      "logical": f"{ref}.P{f['pin']}/{net}",
                                      "net": net, "kind": kind, "side": sd,
                                      "ex": pole_x, "ey": flag_y,
                                      "shared_flag": (pole_x, flag_y)})
            else:
                # 单脚：v9 L 形
                f = feet[0]
                sgn = -1 if sd == "left" else 1
                vdir = 1 if kind == "Power" else -1
                ex = _g(f["px"] + sgn * L_HOR)
                ey = _g(f["py"] + vdir * L_VER)
                geo.append({"ref": ref, "logical": f["logical"], "net": net,
                            "kind": kind, "pin": f["pin"], "side": sd,
                            "px": f["px"], "py": f["py"], "ex": ex, "ey": ey,
                            "knee": (_g(f["px"] + sgn * L_HOR), f["py"])})
                flag_reqs.append({"gi": len(geo) - 1, "ref": ref,
                                  "logical": f["logical"], "net": net, "kind": kind,
                                  "side": sd, "ex": ex, "ey": ey})

        # ---- 第 2 遍：符号避让落位（12-09 验收画法回归 + 防吞网保险）----
        # 符号锚点 = 短桩端点（视觉相连——用户 12-09 验收、15:25 截图再确认：
        # 符号必须贴脚）。吞网防护（12-10 定案）：符号锚点不得与**其它脚**的
        # 导线端点重合（否则网表把那条线并进符号网，FLAGTONET 吞网实证）。
        taken: list[tuple[float, float, float, float]] = []
        for it in plan:
            hw, hh = SYMBOL_BBOX.get(it["lcsc"], (0.0, 0.0))
            if hw and hh:
                taken.append((it["x"] - hw, it["y"] - hh, it["x"] + hw, it["y"] + hh))
        # 防吞网：收集所有短桩端点（符号锚点不得命中**其它脚**的端点）
        wire_ends: set[tuple[int, int]] = set()
        for g in geo:
            wire_ends.add((round(g["px"]), round(g["py"])))
            wire_ends.add((round(g["ex"]), round(g["ey"])))
        landed: dict[int, bool] = {}
        for req in flag_reqs:
            # v9 L 形终点符号：Power 向上（rot0）、Ground 向下（rot0）
            rot = 0
            g = geo[req["gi"]]
            fx, fy = g["ex"], g["ey"]      # 符号贴在短桩端点（视觉相连）
            mine = {(round(g["ex"]), round(g["ey"])), (round(g["px"]), round(g["py"]))}
            hit = None
            if (round(fx), round(fy)) in anchors and req.get("shared_flag"):
                # v10b 同簇折线共享杆端符号：第一颗已落，标记本脚 landed 即可
                landed[req["gi"]] = True
                continue
            if req.get("shared_flag"):
                # v18j（12-11 定案）：杆簇符号**免避让直接落**。杆端在器件外侧
                # 空旷区，包围盒避让误判（撞模块框标注）导致 VBUS 杆端 flag 被
                # 跳过 → 并组后组网名匿名化（$1N29 实测：GND 杆有 flag 染成 GND，
                # VBUS 杆 flag 被跳过成 $1N）。网名可靠性：NetFlag > create 净名。
                r = flag_rect(req["kind"], rot, fx, fy)
                hit = (fx, fy, r)
            elif (round(fx), round(fy)) not in anchors:
                r = flag_rect(req["kind"], rot, fx, fy)
                if not (r[0] < 30 or r[1] < 30 or r[2] > SHEET_W - 30 or r[3] > SHEET_H - 30):
                    if not any(not (r[2] <= t[0] or t[2] <= r[0]
                                    or r[3] <= t[1] or t[3] <= r[1]) for t in taken):
                        # 防吞网：锚点不得命中其它脚的导线端点
                        if (round(fx), round(fy)) not in (wire_ends - mine):
                            hit = (fx, fy, r)
            if hit is None:
                stat["flag_skipped"] += 1
                self.log.setdefault("flag_skipped", []).append(
                    f"{req['ref']}.{req['logical']}/{req['net']} 符号避让失败"
                    f"（{req['side']} 侧），跳过（net 已在导线上，电气无影响）")
                continue
            fx, fy, r = hit
            anchors.add((round(fx), round(fy)))
            taken.append(r)
            landed[req["gi"]] = True
            ops.append({"kind": "flag", "tag": f"{req['ref']}.{req['logical']}/{req['net']}",
                        "flagType": req["kind"], "net": req["net"], "x": fx, "y": fy,
                        "rotation": rot})
            stat["flags"] += 1

        # ---- 第 3 遍：写导线（12-09 语义回归 + 双写持久化）----
        # 落了符号的脚：导线不带 net（符号承载网络——图面不重复出现网名文字，
        # 用户 12-09 验收标准；probe-flag13/14 实测符号网并入同一网络）。
        # 没落符号的脚：导线带 net（电气兜底）。
        # add_wire 内部双写：Source 层（netlist 权威）+ 画布层（持久化）。
        _pguuid = getattr(self.s, "page_uuid", None)
        # 12-11 终案：**Source 线一律带 net**（网表连接的权威承载——v11 的
        # 「无 net+Label 承载」在簇脚场景失效：同簇第 2+ 脚的线终点虽在符号
        # 锚点，但 Source 层网表不认「符号并网」，14 个簇脚成 $1N 实测）。
        # NetLabel/NetFlag 仍照画（视觉+双保险），Source net 是网表判定依据。
        for i, g in enumerate(geo):
            use_net = g["net"]
            if g.get("knee"):
                # L 形/杆簇折线（脚 → 杆 x → 杆端符号）
                line = [[g["px"], g["py"]], g["knee"], [g["ex"], g["ey"]]]
            else:
                line = [[g["px"], g["py"]], [g["ex"], g["ey"]]]
            w.add_wire(self.s.project_uuid, self.s.schematic_name, self.s.page_name,
                       line, net=use_net, page_uuid=_pguuid)
            stubs.append({"ref": g["ref"], "pin": g["pin"], "net": g["net"],
                          "net_on_wire": use_net, "net_by_symbol": bool(landed.get(i)),
                          "line": [[g["px"], g["py"]]]
                                  + ([list(g["knee"])] if g.get("knee") else [])
                                  + [[g["ex"], g["ey"]]]})

            # v11：信号网短桩加 NetLabel（网名承载——导线无 net 后的网表来源）
            if g["kind"] is None and g["net"] and g["net"] not in POWER_NETS \
                    and g["net"] not in GROUND_NETS:
                ops.append({"kind": "label", "tag": f"网名/{g['ref']}.{g['pin']}/{g['net']}",
                            "net": g["net"], "x": g["ex"], "y": g["ey"], "rotation": 0})
        # 未使用引脚一律打 X（用户标准）
        for ref, ps in tables.items():
            for p in ps:
                if (ref, str(p.get("pinNumber"))) in used:
                    continue
                ops.append({"kind": "nc", "tag": f"NC/{ref}.{p.get('pinNumber')}",
                            "primitiveId": placed[ref]["primitiveId"],
                            "pinId": p.get("pinId")})
                stat["nc_x"] += 1
                stat["nc_pins"].append(f"{ref}.{p.get('pinNumber')}")
        return stubs, ops, stat

    def _decorate_ops(self, modules, plan) -> list[dict]:
        ops: list[dict] = []
        for i, m in enumerate(modules):
            lay = m.get("layout") or {}
            x0, y0, w, h = lay.get("box") or (40, 540, 320, 220)
            ops.append({"kind": "rect", "tag": f"分区框/{m['id']}",
                        "x": x0, "y": y0, "width": w, "height": h})
            # 标题压在框顶标题带内；框内不再放说明文字 —— 器件 Value 默认就在
            # 符号下方，框底再塞一行说明会与之重叠（2026-12-09 放大复核发现）。
            ops.append({"kind": "text", "tag": f"标题/{m['id']}",
                        "x": x0 + 8, "y": y0 + h - HEADER_H + 8, "text": m["title"]})
            # 真实图 `PA1 ◇ ADC_CURRENT` 的「对端 / 本端」语义，用标题右侧文字如实表达，
            # 不画假菱形（菱形不进 Source 网表，纯装饰）。
            iface = (m.get("interface") or "")[:56]
            if iface:
                ops.append({"kind": "text", "tag": f"接口/{m['id']}",
                            "x": x0 + w / 2, "y": y0 + h - HEADER_H + 8, "text": iface})
        # 设计说明集中放在图纸左下空白区（标题栏在右下，此处无器件、无框）
        for i, m in enumerate(modules):
            note = (m.get("note") or "")[:72]
            if note:
                ops.append({"kind": "text", "tag": f"说明/{m['id']}",
                            "x": 60, "y": 246 - i * 15, "text": f"{i + 1}) {note}"})
        ops.append({"kind": "text", "tag": "图纸标题",
                    "x": 40, "y": 800, "text": self.log.get("title", "USB 简易电流表")})
        return ops

    # ---------------- 执行 / 自验 / 导出 ----------------
    def _run_decorate(self, ops: list[dict]) -> dict:
        res = self.eda.run_js(
            self.s.session_id, JS_DIR / "eng-sch-decorate.js",
            {"projectUuid": self.s.project_uuid,
             "schematicName": self.s.schematic_name, "pageName": self.s.page_name,
             "ops": ops}, 180000)
        v = res.get("value") if isinstance(res, dict) else res
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except json.JSONDecodeError:
                pass
        if not isinstance(v, dict):
            raise RuntimeError(f"装饰图元返回异常：{str(res)[:500]}")
        return v

    @staticmethod
    def _netlist_audit(nl: dict, nc_pins: list[str] | None = None) -> dict:
        nj = json.loads(nl["text"])
        pin_nets: dict[str, dict[str, str]] = {}
        for comp in (nj.get("components") or {}).values():
            props = comp.get("props") or {}
            ref = str(props.get("Designator") or props.get("designator") or "?")
            pin_nets[ref] = {str(pn): str((pi or {}).get("net") or "")
                             for pn, pi in (comp.get("pinInfoMap") or {}).items()}
        nc = set(nc_pins or [])
        # 打了 X（No-Connect）的脚本来就不该有网络，属于合规，不算缺陷。
        all_empty = [f"{r}.{p}" for r, m in pin_nets.items() for p, n in m.items()
                     if not n.strip()]
        empty = [t for t in all_empty if t not in nc]
        nc_confirmed = [t for t in all_empty if t in nc]
        names = sorted({n for m in pin_nets.values() for n in m.values() if n.strip()})
        return {"components": len(pin_nets), "total_pins": sum(len(m) for m in pin_nets.values()),
                "pins_without_net": empty, "nc_confirmed": nc_confirmed,
                "net_names": names, "by_component": pin_nets}

    @staticmethod
    def _closure_audit(audit: dict, rules: dict) -> dict:
        """功能闭环硬闸门：从最终网表反推每个网名的真实端点，逐条校验。

        DRC 只检查电气规则（短路/悬空/属性），一张没有 MCU、没有电源芯片、
        只有网名标签的图照样能「致命 0」。这里校验的是**功能是否成立**：
          1. 每个网名至少 N 个端点（默认 2），杜绝「单点网名」凑图
          2. 电源网必须由指定源脚产生（如 3V3 ← LDO U1.5）
          3. ADC 网名必须落到 MCU 的接收脚（如 ADC_CURRENT → U4.11）
          4. USB D+/D-/IN- 必须同时出现在输入连接器与输出连接器上
        """
        by_ref: dict[str, dict[str, str]] = audit.get("by_component") or {}
        net_eps: dict[str, list[str]] = {}
        for ref, pins in by_ref.items():
            for pin_no, net in pins.items():
                name = str(net).strip()
                if name:
                    net_eps.setdefault(name, []).append(f"{ref}.{pin_no}")

        min_ep = int(rules.get("min_endpoints", 2))
        checks: list[dict] = []
        violations: list[str] = []
        for net, eps in sorted(net_eps.items()):
            ok = len(eps) >= min_ep
            checks.append({"kind": "endpoints", "net": net,
                           "endpoints": len(eps), "ok": ok, "pins": eps[:8]})
            if not ok:
                violations.append(
                    f"网名 {net} 只有 {len(eps)} 个端点（需 ≥{min_ep}）：{eps}")

        for net, pin in (rules.get("power_sources") or {}).items():
            eps = net_eps.get(net, [])
            ok = pin in eps
            checks.append({"kind": "power_source", "net": net,
                           "source_pin": pin, "ok": ok})
            if not ok:
                violations.append(f"电源网 {net} 缺少有源源脚 {pin}（实际端点 {eps[:8]}）")

        for net, pin in (rules.get("adc_sinks") or {}).items():
            eps = net_eps.get(net, [])
            ok = pin in eps
            checks.append({"kind": "adc_sink", "net": net,
                           "sink_pin": pin, "ok": ok})
            if not ok:
                violations.append(f"ADC 网 {net} 没有 MCU 接收脚 {pin}（实际端点 {eps[:8]}）")

        for net, refs in (rules.get("usb_through") or {}).items():
            eps = net_eps.get(net, [])
            hit = [r for r in refs if any(e.startswith(r + ".") for e in eps)]
            ok = len(hit) == len(refs)
            checks.append({"kind": "usb_through", "net": net,
                           "required_refs": refs, "connected_refs": hit, "ok": ok})
            if not ok:
                violations.append(
                    f"USB 直通网 {net} 未同时连接 {refs}（实际 {hit}，端点 {eps[:8]}）")

        return {"ok": not violations, "min_endpoints": min_ep,
                "net_count": len(net_eps), "checks": checks,
                "violations": violations,
                "net_endpoints": {n: len(e) for n, e in sorted(net_eps.items())}}

    def _fallback(self, empty, plan, placed, tables, w) -> None:
        by_ref = {it["ref"]: it for it in plan}
        for tag in empty:
            ref, pin_no = tag.split(".", 1)
            net = (by_ref.get(ref, {}).get("pin_nets") or {}).get(pin_no)
            p = self._resolve(tables[ref], pin_no)
            if not net or p is None:
                continue
            px, py = float(p["x"]), float(p["y"])
            ex, ey = self._stub_end(px, py, str(p.get("side")))
            w.add_wire(self.s.project_uuid, self.s.schematic_name, self.s.page_name,
                       [[px, py], [ex, ey]], net=net)

    def _overlap_check(self) -> dict[str, Any]:
        """EDA 内建元件重叠检查 —— 布局是否合格的权威判据（不靠肉眼）。

        2026-12-09 用户反馈「元器件都重叠了」：旧版按固定 95×36mil 网格摆 39 颗器件，
        MCU/Type-C 这种大符号被当成 0603 处理。这里把「零重叠」变成可验证的硬闸门：
        checkComponentOverlaps 返回符号包围盒相交对，必须为 0。
        """
        try:
            self.eda.barrier(0.8)
            w = self.s.ensure_session()
            # checkComponentOverlaps 要求原理图页处于激活状态（否则 DOCUMENT_NOT_ACTIVE）
            w.open_project(self.s.project_uuid, document_uuid=self.s.page_uuid)
            res = w.check_component_overlaps() or {}
        except Exception as exc:  # noqa: BLE001 —— 检查失败要如实记录，不能假装合格
            return {"ok": False, "count": None, "pairs": [], "error": str(exc)[:300]}
        pairs = [{
            "a": (o.get("componentA") or {}).get("designator"),
            "b": (o.get("componentB") or {}).get("designator"),
            "relation": o.get("relation"),
            "overlap": [o.get("overlapWidth"), o.get("overlapHeight")],
        } for o in (res.get("overlaps") or [])]
        return {"ok": not pairs, "count": len(pairs),
                "checkedCount": res.get("checkedCount"),
                "pageUuid": res.get("pageUuid"), "pairs": pairs}

    def _persist_backfill(self, stubs: list[dict],
                          flag_ops: list[dict] | None = None,
                          label_ops: list[dict] | None = None) -> dict[str, Any]:
        """导线持久化补写（12-11 分会话定案）+ 跨会话验证。

        三会话结构（会话边界隔离是稳定性的关键——同会话内「删线后 create」
        全挂、build 会话内 create 假成功，均为实测定案）：
          ① 删线会话：删除 build 期 Source 写入的导线（Source 线与 create 互斥）
          ② 补写会话：批量 create（节流+重试）+ save——唯一真持久化通道
          ③ 验证会话：回读 wireCount（防同会话假读）
        失败不阻断（网表层语义已由 NetLabel/NetFlag + 审计完成），如实记录。
        """
        try:
            lines = [s2["line"] for s2 in stubs]

            def _new_session() -> None:
                self.s.session_id = None
                self.s.writer = None
                time.sleep(3)
                self.s.ensure_session()
                self.s.ensure_session().reopen_project(self.s.project_uuid)

            # 关 build 会话
            if self.s.session_id:
                try:
                    self.eda.raw(["session", "close", "--session", self.s.session_id])
                except Exception:  # noqa: BLE001
                    pass
            # ① 删线会话（v18c 恢复）：Source 线与补写线**精确同坐标重合**会触发
            #    EDA 合并语义把 NetFlag 卷丢（v18 实测 symbols 22→0）。删掉
            #    Source 线再补写——「删后 create 全挂」是三层嵌套 bug 时期的
            #    误诊（bug 修复后未重试），删线的网名损失由 ②b 符号/标签重放兜住。
            _new_session()
            dl = self.eda.run_js(
                self.s.session_id, JS_DIR / "delete_wires.js",
                {"projectUuid": self.s.project_uuid,
                 "schematicName": self.s.schematic_name,
                 "pageName": self.s.page_name,
                 "pageUuid": self.s.page_uuid}, 300000)
            dlv = dl.get("value") or {}
            # ② 补写会话
            if self.s.session_id:
                try:
                    self.eda.raw(["session", "close", "--session", self.s.session_id])
                except Exception:  # noqa: BLE001
                    pass
            _new_session()
            res = self.eda.run_js(
                self.s.session_id, JS_DIR / "backfill_wires.js",
                {"projectUuid": self.s.project_uuid,
                 "schematicName": self.s.schematic_name,
                 "pageName": self.s.page_name,
                 "pageUuid": self.s.page_uuid,
                 "lines": lines}, 600000)
            v = res.get("value") or {}
            created = int(v.get("created") or 0)
            failed = int(v.get("failed") or 0)
            # ②b 符号重放（v18b：create 补线卷丢 NetFlag——重放 Source 符号+save，
            # v15-17 实证跨会话 netFlagCount=23 稳定）
            flags_ok = labels_ok = 0
            if flag_ops or label_ops:
                rp = self.eda.run_js(
                    self.s.session_id, JS_DIR / "replay_flags.js",
                    {"projectId": self.s.project_uuid,
                     "schematicName": self.s.schematic_name,
                     "pageName": self.s.page_name,
                     "pageUuid": self.s.page_uuid,
                     "flags": [{"flagType": o["flagType"], "net": o["net"],
                                "x": o["x"], "y": o["y"],
                                "rotation": o.get("rotation", 0)} for o in flag_ops or []],
                     "labels": [{"net": o["net"], "x": o["x"], "y": o["y"],
                                 "rotation": o.get("rotation", 0)} for o in label_ops or []]},
                    300000)
                rpv = rp.get("value") or {}
                flags_ok = int(rpv.get("flagsOk") or 0)
                labels_ok = int(rpv.get("labelsOk") or 0)
            # ③ 验证会话
            if self.s.session_id:
                try:
                    self.eda.raw(["session", "close", "--session", self.s.session_id])
                except Exception:  # noqa: BLE001
                    pass
            _new_session()
            chk = self.s.verify_persistence()
            wire_count = int(chk.get("wireCount") or 0)
            # wireCount 是**图元组数**（同簇线并组，62 根 → ~53 组属正常），
            # 判定标准：零失败 + 跨会话有线（>0）
            return {
                "persist_ok": failed == 0 and wire_count > 0,
                "created": created, "failed": failed,
                "nets_fixed": v.get("netsFixed"),
                "net_fix_err": v.get("netFixErr"),
                "flags_replayed": flags_ok, "labels_replayed": labels_ok,
                "deleted_before": dlv.get("deletedBefore", "跳过（+1mil 偏移方案）"),
                "cross_session_wireCount": wire_count,
                "expected": len(lines),
                "save": v.get("save"),
            }
        except Exception as exc:  # noqa: BLE001
            return {"persist_ok": False, "error": str(exc)[:400]}

    def _export_images(self, project_name: str) -> list[str]:
        dest = self.out_dir / "schematic"
        dest.mkdir(parents=True, exist_ok=True)
        res = self.eda.run_js(
            self.s.session_id, JS_DIR / "export-sch-image.js",
            {"fileName": project_name, "fileTypes": ["PNG", "SVG"],
             "object": "Current Schematic Page", "theme": "Black on White",
             "maxBytes": 1800000}, 180000)
        v = res.get("value") if isinstance(res, dict) else res
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except json.JSONDecodeError:
                pass
        if not isinstance(v, dict):
            raise RuntimeError(f"导出返回异常：{str(res)[:400]}")
        made: list[str] = []
        for ft in ("PNG", "SVG"):
            meta = v.get(ft) or {}
            b64 = meta.get("b64")
            if not b64:
                continue
            ext = ".png" if ft == "PNG" else ".svg"
            name = meta.get("name") or f"{project_name}{ext}"
            if not name.lower().endswith(ext):
                name = Path(name).stem + ext
            path = dest / name
            path.write_bytes(base64.b64decode(b64))
            made.append(str(path))
        if not made:
            raise RuntimeError(f"未导出任何图片：{json.dumps(v, ensure_ascii=False)[:400]}")
        return made

    def _dump(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        (self.out_dir / "engineer-result.json").write_text(
            json.dumps(self.log, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        try:
            (self.out_dir / "session-state.json").write_text(
                json.dumps(self.s.snapshot(), ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
