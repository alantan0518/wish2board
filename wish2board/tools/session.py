"""BoardSession —— 一次"许愿→出板"的工程上下文。

EdaWriter 是无状态的动作集合；BoardSession 持有状态：
    会话 id、工程 uuid、原理图/图页名、PCB uuid、产物目录。
所有 eda_* 工具经它读写，保证工具间不靠 LLM 记忆传递上下文
（LLM 只传"意图参数"，坐标/uuid 等易错信息由代码保管）。

产物落盘（2026-12-08 实测）：CLI 返回的 File 对象在编辑器沙箱里，
沙箱无 require('fs')，文件必须经 stdout 回传 base64 再本地写盘。
"""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any

from .eda import EDAClient, EDAError
from .lib import ComponentLibrary
from .write import EdaWriter, _js


class BoardSession:
    """一次出板任务的工程上下文 + 产物管理。"""

    def __init__(self, eda: EDAClient, out_dir: Path):
        self.eda = eda
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir = self.out_dir / "artifacts"
        self.artifacts_dir.mkdir(exist_ok=True)
        self.session_id: str | None = None
        self.writer: EdaWriter | None = None
        # 工程上下文（代码保管，不靠 LLM 记忆）
        self.project_uuid: str | None = None
        self.project_name: str | None = None
        self.schematic_uuid: str | None = None
        self.schematic_name: str | None = None
        self.page_name: str | None = None
        self.page_uuid: str | None = None
        self.pcb_uuid: str | None = None
        self.board_name: str | None = None
        self.placed: list[dict[str, Any]] = []     # 已放置器件（primitiveId/designator/lcsc）
        self._opened_projects: set[str] = set()    # 本会话已建/已开工程（防重名叠加）
        # v19c：引脚 → 已入网记账（同引脚同 net 去重，防堆桩）
        self.pin_nets: dict[tuple[str, str], str] = {}
        # v25：dense 预判的诊断信息（_geom_of 失败时记最近一次原因）
        self.dense_diag: str = ""
        self.dense_last: dict[str, Any] | None = None
        self.wires: int = 0
        # v18 架构（12-11）：导线明细记录（折线+net）——补写持久化的数据源。
        # Agent 链路（connect_pins）与引擎链路（_draw_stubs）共用补写通道。
        self.wire_records: list[dict] = []   # [{line, net}]
        # 原理图规范（用户 2026-12-09 验收标准）：每个引脚要么有网络、要么打 X
        self.used_pins: set[tuple[str, str]] = set()   # (位号, pinNumber) 已连线
        self.no_connect_pins: list[dict[str, Any]] = []
        self.last_sch_drc: dict[str, Any] = {}

    # ---------- 会话 ----------
    def ensure_session(self) -> EdaWriter:
        if self.writer is not None:
            return self.writer
        sessions = self.eda.session_list().get("value") or []
        headless = [s for s in sessions if s.get("headless") and s.get("status") == "alive"]
        if headless:
            self.session_id = headless[0]["sessionId"]
        else:
            opened = self.eda.raw(["open", "--headless", "true"])
            self.session_id = (opened.get("value") or {})["sessionId"]
            self.eda.barrier(2.0)   # 新会话冷启动：库列表约 2s 才 ready（官方 remarks）
        self.writer = EdaWriter(self.eda, self.session_id)
        return self.writer

    def reset_session(self) -> str:
        """关掉当前 CLI 会话并重建（跨会话持久化验证的前置，2026-12-10）。

        铁律来源：当天实测定案——渲染层（同会话回读）≠ 工程持久化数据（重开回读）。
        Source 导线写入只进渲染层时，save/persist/consistent 三个信号全部假成功。
        只有「丢弃会话 → 重开 → 重挂载工程 → 回读」才能证明真持久化。
        注意：只关 origin:cli 的自建会话，绝不碰 origin:user 用户窗口。
        重挂载用 reopen_project.js（轻量：openProject+轮询，不做文档激活——
        open_project.js 的 waitForDocumentReady 3×30s 在冷会话下会撞 90s 超时）。
        """
        if self.session_id:
            try:
                self.eda.raw(["session", "close", "--session", self.session_id,
                              "--destroy", "true"])
            except Exception:  # noqa: BLE001
                pass    # 会话可能已被客户端回收，关闭失败不阻断重建
        self.session_id = None
        self.writer = None
        time.sleep(3)     # 客户端回收会话需要一点时间（实测连续快速开关会让 openProject 挂起）
        w = self.ensure_session()
        w.reopen_project(self.project_uuid or "")
        return self.session_id or ""

    # ---------- 工程 ----------
    def ensure_project(self, friendly_name: str, *, unique: bool = True) -> dict[str, Any]:
        """建工程（默认强制新建）或复用同名工程。

        12-11 定案（连续两轮 Agent 污染教训）：**默认工程名加时间戳后缀
        强制新建**——同名幂等复用会把新旧器件叠进同一工程（1211b 复用 1211
        的、直播轮 new_project 超时重试又叠一套，58 器件污染）。
        `unique=False` 保留旧的复用语义（engineer 链路等需要复用时显式声明）。
        """
        if unique and friendly_name not in self._opened_projects:
            import time as _time
            stamp = _time.strftime("%m%d-%H%M")
            friendly_name = f"{friendly_name} {stamp}"
        self._opened_projects.add(friendly_name)
        w = self.ensure_session()
        result = w.ensure_project(friendly_name)
        self.project_uuid = result["projectUuid"]
        self.project_name = result.get("friendlyName") or friendly_name
        # 打开工程 + 激活原理图页（画布 API 前置链）
        w.open_project(self.project_uuid)
        sch = w.ensure_schematic(self.project_uuid, "Schematic1")
        self.schematic_uuid = sch["schematicUuid"]
        self.schematic_name = sch["schematicName"]
        self.page_name = sch["pageName"]
        self.page_uuid = sch.get("pageUuid")
        w.open_project(self.project_uuid, document_uuid=sch["pageUuid"])
        pcb = w.ensure_pcb(self.project_uuid)
        self.pcb_uuid = pcb["pcbUuid"]
        self.board_name = pcb["boardName"]
        return {
            "ok": True,
            "projectUuid": self.project_uuid,
            "created": result["created"],
            "schematic": self.schematic_name,
            "page": self.page_name,
            "pcb": pcb["pcbName"],
            "board": self.board_name,
        }

    def require_project(self) -> str:
        if not self.project_uuid:
            raise EDAError("工程未创建：先调用 eda_new_project")
        return self.project_uuid

    def _self_heal_project(self) -> bool:
        """会话掉工程自愈（12-15）：PROJECT_NOT_FOUND 时重挂载原工程。

        症状：连线/放置中途报 PROJECT_NOT_FOUND（headless 会话工程上下文
        丢失）。自愈：换会话 reopen 原 project_uuid。成功返回 True；
        调用方（wire/place 等）自愈失败才抛错。
        """
        try:
            if self.session_id:
                try:
                    self.eda.raw(["session", "close", "--session", self.session_id])
                except Exception:  # noqa: BLE001
                    pass
                self.session_id = None
                self.writer = None
                import time as _t
                _t.sleep(2)
            w = self.ensure_session()
            w.reopen_project(self.project_uuid)
            # 恢复图页上下文
            sch = w.ensure_schematic(self.project_uuid, self.schematic_name or "Schematic1")
            self.schematic_uuid = sch["schematicUuid"]
            self.schematic_name = sch["schematicName"]
            self.page_name = sch["pageName"]
            self.page_uuid = sch.get("pageUuid")
            return True
        except Exception:  # noqa: BLE001
            return False

    # ---------- 器件放置（白名单硬拦截 + 网格布局，坐标由代码算）----------
    def place_component(self, lib: ComponentLibrary, lcsc_id: str,
                        designator: str | None = None,
                        rotation: float | None = None) -> dict[str, Any]:
        """按实查到的立创编号放置器件。

        防幻觉三道闸的第 3 道：lib.guard() 白名单硬拦截，
        未经 search 实查的编号在这里直接 PermissionError。
        坐标用网格布局（列距 180 / 行距 160），LLM 不传坐标——
        易错信息一律代码保管。designator 不指定时由引擎自动分配
        （翻车记录：手传重复位号会 DUPLICATE_DESIGNATOR）。
        """
        w = self.ensure_session()
        self.require_project()
        comp = lib.guard(lcsc_id)          # 不在白名单 → PermissionError，LLM 被迫重选
        # 12-11 防重（直播轮污染根因）：同 lcsc+designator 已放置 → 拒绝。
        # new_project 超时后 LLM 重试会把整套器件再放一遍（58 器件实测），
        # 这个闸门让重复放置直接报错而不是叠加。
        if designator:
            for e in self.placed:
                if (e.get("lcsc_id") == lcsc_id
                        and str(e.get("designator", "")).upper() == str(designator).upper()):
                    raise EDAError(
                        f"重复放置：{designator}（{lcsc_id}）已在工程里"
                        f"（primitiveId={e.get('primitiveId')}）。"
                        f"不要重试放置——若因 new_project 超时重试流程，"
                        f"直接继续下一步（工程已建好，器件已就位）。")
        n = len(self.placed)
        # 翻车 #14：一行 10 颗会把 x 推到 1820，超出 A4 图框右边界
        # （DRC 报「网络图元超出图纸外」）。改为每行 5 颗，x 最大 920。
        # v22c（12-15 OVERLAPPIN 根因）：x 间距 160 < 宽体器件本体（Type-C 16P
        # 本体 250mil+）——相邻器件引脚重叠触发 fatal OVERLAPPIN。
        # 每行 4 颗、列距 260（容纳宽体器件+引脚外伸）、行距 160。
        # 28 器件 → 7 行 y_max = 150+6*160+300 = 1410 仍在 A4（可用 ~1080?）——
        # 实测 A4 图框高 11693mil 的一半即框内 5800mil+，1410 远在框内（此前
        # 超框是 11000mil 假设错误——实际图框容得下，v22 的 6 行超框是「网络图元」
        # 超出而非器件；真正约束是 DRC 的图纸边界）。
        row, col = divmod(n, 4)
        x = 200 + col * 260
        y = 150 + row * 160
        result = w.place_component(
            self.project_uuid, self.schematic_name, self.page_name,
            library_uuid=comp.library_uuid, name=comp.name,
            x=x, y=y, designator=designator, rotation=rotation,
        )
        entry = {
            "primitiveId": result.get("primitiveId"),
            "designator": result.get("designator"),
            "lcsc_id": lcsc_id,
            "name": comp.name,
            "x": x, "y": y,
        }
        self.placed.append(entry)
        return {"ok": True, **entry}

    def pin_table(self, designator: str) -> dict[str, Any]:
        """读某位号器件的引脚绝对坐标表（连线端点依据）。"""
        w = self.ensure_session()
        entry = self._find_placed(designator)
        try:
            pins = w.get_pin_geometry(self.project_uuid, self.schematic_name,
                                      self.page_name, entry["primitiveId"])
        except EDAError as exc:
            # 12-15 自愈：会话掉工程时重挂载重试一次
            if "PROJECT_NOT_FOUND" in str(exc) and self._self_heal_project():
                w = self.ensure_session()
                pins = w.get_pin_geometry(self.project_uuid, self.schematic_name,
                                          self.page_name, entry["primitiveId"])
            else:
                raise
        return {"ok": True, "designator": entry["designator"], "pins": pins}

    def connect_pins(self, a: str, a_pin: str, b: str, b_pin: str,
                     net: str) -> dict[str, Any]:
        """按 位号+引脚名 连线（**短桩模式**，2026-12-11 v19 重写）。

        机制来源：12-10 Skill 练习工程（网表 15 网全对）与引擎 v18j 定案——
        旧 pin-to-pin 长折线在并组时净名丢失（六轮 Agent 的 NET-002 塌缩根因）。
        新模式：每个引脚画一根 20mil 向外短桩——电源/地脚末端放 NetFlag
        （符号并网染色，网名最可靠）、信号脚短桩带 net；同网引脚不物理
        相连，靠 net 名并网（真实工程师画法）。
        LLM 接口不变（谁连谁+net 名），底层画法对 LLM 透明。
        """
        from .write import JS_DIR
        w = self.ensure_session()
        self.require_project()
        try:
            p1 = self._pin_point(a, a_pin)
        except EDAError as exc:
            if "PROJECT_NOT_FOUND" in str(exc) and self._self_heal_project():
                w = self.ensure_session()          # 自愈成功重试一次
                p1 = self._pin_point(a, a_pin)
            else:
                raise
        p2 = self._pin_point(b, b_pin)
        # v24（12-30 555 第 7 跑 NET-002 塌缩根因）：v22b 密集检测只看「本批 stubs」
        # （每次 connect_pins 只传 2 个引脚）——U2(TP4056 ESOP-8) 引脚间距 ≈20mil，
        # 但相邻脚分散在不同调用的对端里，检测永不触发 → 20mil 桩越过相邻脚
        # 把 VCC/BAT/CE/EP 串进 GND。修法：用器件【全部引脚几何】预判密集，
        # 结果随 stub 传给 JS（dense=True 覆盖其本地判断）。
        def _same_pin(g: dict[str, Any], pin: dict[str, Any]) -> bool:
            # 不能靠对象身份（g is pin）—— _geom_of 与 _pin_point 是两次
            # get_pin_geometry 调用，返回的是不同 dict 对象。按 pinNumber 比。
            return str(g.get("pinNumber", "")) == str(pin.get("pinNumber", "")) \
                and str(g.get("pinName", "")) == str(pin.get("pinName", ""))

        def _pin_neighbors_near(geom: list[dict[str, Any]], pin: dict[str, Any]) -> bool:
            px, py = float(pin.get("x", 0)), float(pin.get("y", 0))
            for g in geom:
                if _same_pin(g, pin):
                    continue
                if (abs(float(g.get("x", 0)) - px) <= 25
                        and abs(float(g.get("y", 0)) - py) <= 25):
                    return True
            # v25（12-31 555 第 11 跑）：邻居判定须再看【短桩端点是否撞到别脚】——
            # U2(TP4056) 的 EP 脚在 (460,185)、side='top'，20mil 桩端点落在
            # (460,165)，正好与 VCC(415,165)/CE(505,165) 同一水平线（dx=45>25
            # 所以旧判据判 dense=False → 走 20mil 桩+NetFlag → 符号本体撞到
            # VCC/CE 短桩 → GND 网混入 VCC/CE/BAT/EP 塌缩）。
            # 修法：按 side 推短桩端点，端点 ±30mil 内有其它引脚 → 也判 dense。
            side = str(pin.get("side") or "right").lower()
            dx, dy = {"left": (-20, 0), "right": (20, 0),
                      "top": (0, -20), "bottom": (0, 20)}.get(side, (20, 0))
            ex, ey = px + dx, py + dy
            for g in geom:
                if _same_pin(g, pin):
                    continue
                if (abs(float(g.get("x", 0)) - ex) <= 30
                        and abs(float(g.get("y", 0)) - ey) <= 30):
                    return True
            return False

        def _geom_of(ref: str) -> list[dict[str, Any]]:
            try:
                entry = self._find_placed(ref)
                return self.ensure_session().get_pin_geometry(
                    self.project_uuid, self.schematic_name, self.page_name,
                    entry["primitiveId"]) or []
            except Exception as exc:  # noqa: BLE001 —— 几何取不到就不预判，交给 JS 判断
                # v25：不再完全静默 —— 记下最后一次失败原因（排查用，可读 self.dense_diag）
                self.dense_diag = f"{ref}: {type(exc).__name__}: {str(exc)[:160]}"
                return []

        g_a = _geom_of(a)
        g_b = _geom_of(b)
        _dense_a = _pin_neighbors_near(g_a, p1)
        _dense_b = _pin_neighbors_near(g_b, p2)
        # v25 诊断：记录最近一次 dense 判定（a/b 两侧 + 几何条数），随 session-state 落盘
        self.dense_last = {
            "a": {"ref": a, "pin": a_pin, "dense": _dense_a, "geom": len(g_a)},
            "b": {"ref": b, "pin": b_pin, "dense": _dense_b, "geom": len(g_b)},
        }
        # 电源/地判定用包含匹配（VBUS_5V / GND_2 等衍生网名——LLM 起名自由）
        _n = net.upper()
        _is_power = any(t in _n for t in ("VBUS", "VBAT", "3V3", "VCC", "VDD",
                                          "+5V", "5V", "VIN", "V+"))
        _is_gnd = "GND" in _n or "DGND" in _n or _n == "AGND"
        kind = "Power" if _is_power else ("Ground" if _is_gnd else None)
        stubs = [
            {"x": p1["x"], "y": p1["y"], "side": p1.get("side") or "right",
             "net": net, "kind": kind, "dense": _dense_a},
            {"x": p2["x"], "y": p2["y"], "side": p2.get("side") or "right",
             "net": net, "kind": kind, "dense": _dense_b},
        ]
        # v19c（16:39 用户截图反馈）：同引脚重复堆桩——LLM 把同一 GND 脚
        # 与每个对端各连一次（8 根桩+8 颗符号实测）。闸门：引脚已在目标网
        # 就不重画（引脚+net 记账在 self.pin_nets）；换网才走「删旧桩+重画」。
        a_ref, b_ref = str(a).upper(), str(b).upper()
        a_key = (a_ref, str(p1.get("pinNumber", "")))
        b_key = (b_ref, str(p2.get("pinNumber", "")))
        a_done = self.pin_nets.get(a_key) == net
        b_done = self.pin_nets.get(b_key) == net
        # v22（12-15 用户亲测 NET-002 根因）：同一引脚被连进【另一个不同的网】
        # ——短桩物理接触导致两网短接（GND,VBAT,VBUS 全局短接 18 条 DRC 实测）。
        # 硬拦截：报错并指引 LLM 用原网名（不静默短接）。
        a_other = self.pin_nets.get(a_key)
        b_other = self.pin_nets.get(b_key)
        clash = []
        if a_other and a_other != net:
            clash.append(f"{a}.{a_pin} 已在网络 {a_other}（本次传入 {net}）")
        if b_other and b_other != net:
            clash.append(f"{b}.{b_pin} 已在网络 {b_other}（本次传入 {net}）")
        if clash:
            raise EDAError(
                "网络冲突（该引脚已属于另一网络，强行连接会造成电源短接）："
                + "；".join(clash)
                + "。处理：①同网连线请用已连网名（该脚已在 GND 就传 net='GND'）；"
                  "②确实要【改接别的网】（如连错脚修正）：调用 eda_disconnect_pin"
                  " 先退网，再 eda_wire 连新网。")
        if a_done and b_done:
            return {"ok": True, "net": net, "mode": "stub",
                    "skipped_pins": 2, "note": "两引脚已在该网（去重）"}
        # 重连删旧桩：只对「要改网」的引脚（v19b 语义保留）
        if not a_done:
            self._delete_pin_stubs(a, p1)
        if not b_done:
            self._delete_pin_stubs(b, p2)
        res = self.eda.run_js(
            self.session_id, JS_DIR / "add_stub.js",
            {"projectId": self.project_uuid,
             "schematicName": self.schematic_name,
             "pageName": self.page_name,
             "stubs": stubs}, 120000)
        v = res.get("value") or {}
        if v.get("errors"):
            raise EDAError(f"短桩写入失败：{v['errors'][:2]}")
        # 短桩记录（补写持久化数据源；line 用短桩几何）——只记实际画的
        for p, done, _dense in ((p1, a_done, _dense_a), (p2, b_done, _dense_b)):
            if done:
                continue          # v19c：已入网引脚不重画也不重复记账
            side = p.get("side") or "right" 
            # v25：记录的长度必须与 add_stub.js 实际画的一致（dense=10 / 非dense=20）——
            # 否则 finalize 的 backfill_wires 会用 20mil 的 line 覆盖画好的 10mil 短桩
            span = 10 if _dense else 20
            if side == "left":
                line = [[p["x"], p["y"]], [p["x"] - span, p["y"]]]
            elif side == "top":
                line = [[p["x"], p["y"]], [p["x"], p["y"] - span]]
            elif side == "bottom":
                line = [[p["x"], p["y"]], [p["x"], p["y"] + span]]
            else:
                line = [[p["x"], p["y"]], [p["x"] + span, p["y"]]]
            self.wire_records.append({"line": line, "net": net,
                                      "kind": kind, "side": side})
            self.wires += 1
        # 记录已连线引脚，供 mark_unused_pins 判定哪些脚要打 X
        self.used_pins.add(a_key)
        self.used_pins.add(b_key)
        # v19c 记账：引脚 → 当前网（同网去重依据）
        self.pin_nets[a_key] = net
        self.pin_nets[b_key] = net
        return {"ok": True, "net": net, "mode": "stub",
                "skipped_pins": int(a_done) + int(b_done),
                "flags": v.get("flags"), "stubs": v.get("stubs")}

    def disconnect_pin(self, ref: str, pin: str) -> dict[str, Any]:
        """引脚退网（删该引脚的短桩+NetFlag，v23 收官轮补）。

        场景：LLM 连错脚后发现（如 Q1 集电极误连 GND）——旧网名拦截让它
        无法改网。退网后该引脚回到未连状态，可重新 eda_wire。
        """
        w = self.ensure_session()
        self.require_project()
        p = self._pin_point(ref, pin)
        self._delete_pin_stubs(ref, p)
        # 记账清理
        key = (str(ref).upper(), str(p.get("pinNumber", "")))
        self.pin_nets.pop(key, None)
        self.used_pins.discard(key)
        # wire_records 清理（该引脚坐标的桩）
        x, y = p["x"], p["y"]
        self.wire_records = [r for r in self.wire_records
                             if not (abs(r["line"][0][0] - x) < 25
                                     and abs(r["line"][0][1] - y) < 25)]
        self.wires = len(self.wire_records)
        return {"ok": True, "ref": ref, "pin": str(p.get("pinNumber")),
                "note": "已退网（短桩与符号已删），可重新 eda_wire 连接"}

    def clear_page(self) -> dict[str, Any]:
        """清空当前工程原理图页（Agent 自救工具，12-11）。

        工程被污染（超时重试叠加器件/新旧工程混叠）时，清空后重画比硬修
        污染数据可靠。清空后 self.placed / used_pins / wire_records 同步归零。
        """
        from .write import JS_DIR
        self.require_project()
        w = self.ensure_session()
        res = self.eda.run_js(
            w.session_id if hasattr(w, "session_id") else self.session_id,
            JS_DIR / "clear_page.js",
            {"projectId": self.project_uuid,
             "schematicName": self.schematic_name,
             "pageName": self.page_name,
             "pageUuid": self.page_uuid}, 300000)
        v = res.get("value") or {}
        # 代码侧状态同步归零
        self.placed = []
        self.used_pins = set()
        self.wire_records = []
        self.wires = 0
        self.no_connect_pins = []
        self.pin_nets = {}
        return v

    def backfill_wires(self) -> dict[str, Any]:
        """导线持久化补写（12-11 v18 架构，Agent 链路版）。

        背景：write.add_wire 走 Source 层（同会话网表正确但线不持久化）；
        真持久化 = 新会话画布 create 批量补写（引擎链路同款，v18j 全绿实证）。
        流程：关当前会话 → 新会话 → backfill_wires.js（拆段 create 带净名 +
        NetFlag 重放由调用方决定）→ 验证会话回读。
        返回 {ok, created, failed, wireCount}。
        """
        import time as _time
        from .write import JS_DIR
        if not self.wire_records:
            return {"ok": True, "created": 0, "failed": 0, "wireCount": 0,
                    "note": "无导线记录（未连线）"}
        lines = [{"line": r["line"], "__net": r.get("net")} for r in self.wire_records]
        # 关当前会话（保留工程）
        if self.session_id:
            try:
                self.eda.raw(["session", "close", "--session", self.session_id])
            except Exception:  # noqa: BLE001
                pass
            self.session_id = None
            self.writer = None
        _time.sleep(3)
        # ① 删线会话：删除全部已有导线（Source 线存在会让 create 精确坐标互斥；
        #    且 Agent 幂等复用工程时旧线会造成网名混乱。删后换会话再补写）
        w = self.ensure_session()
        w.reopen_project(self.project_uuid)
        dl = self.eda.run_js(
            self.session_id, JS_DIR / "delete_wires.js",
            {"projectUuid": self.project_uuid,
             "schematicName": self.schematic_name,
             "pageName": self.page_name,
             "pageUuid": self.page_uuid}, 300000)
        dlv = dl.get("value") or {}
        # ② 补写会话（再换会话——删线后的会话 create 不稳，v18c 教训）
        if self.session_id:
            try:
                self.eda.raw(["session", "close", "--session", self.session_id])
            except Exception:  # noqa: BLE001
                pass
            self.session_id = None
            self.writer = None
        _time.sleep(3)
        w = self.ensure_session()
        w.reopen_project(self.project_uuid)
        res = self.eda.run_js(
            self.session_id, JS_DIR / "backfill_wires.js",
            {"projectUuid": self.project_uuid,
             "schematicName": self.schematic_name,
             "pageName": self.page_name,
             "pageUuid": self.page_uuid,
             "lines": lines}, 600000)
        v = res.get("value") or {}
        created = int(v.get("created") or 0)
        failed = int(v.get("failed") or 0)
        # 验证会话（再换会话回读——防同会话假读）
        if self.session_id:
            try:
                self.eda.raw(["session", "close", "--session", self.session_id])
            except Exception:  # noqa: BLE001
                pass
            self.session_id = None
            self.writer = None
        _time.sleep(3)
        self.ensure_session().reopen_project(self.project_uuid)
        chk = self.verify_persistence()
        wire_count = int(chk.get("wireCount") or 0)
        return {"ok": failed == 0 and wire_count > 0,
                "created": created, "failed": failed,
                "deleted_before": dlv.get("deletedBefore"),
                "deleted_after": dlv.get("deletedAfter"),
                "wireCount": wire_count, "expected": len(lines),
                **({"error": str(v.get("netFixErr"))[:200]} if v.get("netFixErr") else {})}

    def _find_placed(self, designator: str) -> dict[str, Any]:
        for entry in self.placed:
            if str(entry.get("designator", "")).upper() == str(designator).upper():
                return entry
        raise EDAError(
            f"位号 {designator} 未找到。已放置: "
            f"{[e.get('designator') for e in self.placed]}")

    def _delete_pin_stubs(self, designator: str, pin_point: dict) -> None:
        """删除某引脚的旧短桩（重连前清理——eda_wire 追加不覆盖）。

        按引脚坐标±25mil 的窗口区域查 Wire，删除该窗口内的单段短线。
        NetFlag 符号同窗口一并删（旧网的符号不该留）。
        """
        import time as _time
        from .write import JS_DIR
        try:
            x, y = pin_point["x"], pin_point["y"]
            self.eda.run_js(
                self.session_id, JS_DIR / "delete_pin_stubs.js",
                {"projectId": self.project_uuid,
                 "schematicName": self.schematic_name,
                 "pageName": self.page_name,
                 "pageUuid": self.page_uuid,
                 "x": x, "y": y}, 60000)
        except Exception:  # noqa: BLE001 —— 删旧桩失败不阻断重连（新桩仍写）
            pass

    def _pin_point(self, designator: str, pin: str) -> dict[str, Any]:
        w = self.ensure_session()
        entry = self._find_placed(designator)
        pins = w.get_pin_geometry(self.project_uuid, self.schematic_name,
                                  self.page_name, entry["primitiveId"])
        key = str(pin).upper()
        # 实测 2026-12-08：sch_SourcePin.getGeometry 返回字段为
        # pinNumber / pinName（不是 number / name），x/y 为引脚端点绝对坐标
        for p in pins:
            if (str(p.get("pinName", "")).upper() == key
                    or str(p.get("pinNumber", "")) == str(pin)):
                return p
        avail = [(p.get("pinNumber"), p.get("pinName")) for p in pins]
        raise EDAError(f"{designator} 没有引脚 '{pin}'。可用引脚(pinNumber,pinName): {avail}")

    # ---------- 产物落盘（File 经 base64 回传）----------
    def save_file_artifact(self, kind: str) -> dict[str, Any]:
        """导出制造文件（gerber/bom/pickplace）并 base64 回传落盘。"""
        w = self.ensure_session()
        self.require_project()
        # 制造导出要求 PCB 文档激活（实测：原理图激活时 getGerberFile 返回 null）
        w.open_project(self.project_uuid, document_uuid=self.pcb_uuid)
        resp = self.eda.run_js(self.session_id, _js("export_manufacture"),
                               {"kind": kind, "withContent": True}, timeout_ms=180000)
        value = resp.get("value") or {}
        b64 = value.get("b64")
        if not b64:
            raise EDAError(f"{kind} 导出内容回传为空: {json.dumps(value, ensure_ascii=False)[:300]}")
        data = base64.b64decode(b64)
        dest = self.artifacts_dir / str(value.get("name") or f"{kind}.bin")
        dest.write_bytes(data)
        if value.get("size") and len(data) != int(value["size"]):
            raise EDAError(f"{kind} 落盘字节数不符：{len(data)} != {value['size']}")
        return {"ok": True, "kind": kind, "path": str(dest), "bytes": len(data), "name": dest.name}

    # ---------- 原理图规范：未用引脚 X + 原理图 DRC + 写后回读 ----------
    def mark_unused_pins(self) -> dict[str, Any]:
        """给所有「未被任何连线使用」的引脚打 No-Connect（X）。

        用户 2026-12-09 验收标准：每个引脚要么有对应网络，要么用 X 覆盖。
        实机验证：全引脚 No-Connect 时 sch_Drc.check 返回 0 警告（干净基线）。
        pinId 来自 sch_SourcePin.getGeometry，必须同时传 primitiveId。
        """
        w = self.ensure_session()
        self.require_project()
        total = 0
        marked: list[dict[str, Any]] = []
        for entry in self.placed:
            ref = str(entry.get("designator", "")).upper()
            pins = w.get_pin_geometry(self.project_uuid, self.schematic_name,
                                      self.page_name, entry["primitiveId"])
            unused = [p for p in pins
                      if (ref, str(p.get("pinNumber", ""))) not in self.used_pins]
            total += len(unused)
            if not unused:
                continue
            res = w.set_no_connect(
                self.project_uuid, self.schematic_name, self.page_name,
                entry["primitiveId"], [p["pinId"] for p in unused])
            for p in unused:
                marked.append({"ref": ref, "pin": p.get("pinNumber"),
                               "name": p.get("pinName")})
            if res.get("failed"):
                raise EDAError(f"{ref} 有 {len(res['failed'])} 个引脚 X 标记失败: "
                               f"{res['failed'][:3]}")
        self.no_connect_pins = marked
        return {"ok": True, "total_unused": total, "marked": len(marked),
                "detail": marked[:40]}

    def sch_drc(self) -> dict[str, Any]:
        """原理图 DRC（sch_Drc.check），区别于 eda_run_drc 的 PCB DRC。"""
        w = self.ensure_session()
        self.require_project()
        res = w.sch_drc()
        self.last_sch_drc = res
        return res

    def verify_schematic(self) -> dict[str, Any]:
        """写后独立通道回读：导线数 + 图元统计 + 原理图 DRC。

        防「ok:true ≠ 业务成功」：代码记录了连线但画布读到 0 条导线时直接抛错
        （上轮 24 次 add 全 ok、GUI 会话却读到 0 条，正是缺了这道闸）。
        """
        w = self.ensure_session()
        self.require_project()
        self.eda.barrier(1.2)     # Source 写入异步生效，官方文档约 1s
        res = w.verify_schematic(self.schematic_name, self.page_name)
        # getAll() 只在「原理图页处于激活状态」时可靠（PCB 文档激活时返回空数组），
        # 实测 getElementsInRegion 带 schematicName/pageName 跨文档稳定。
        # 因此以区域统计的 Wire 数为主判据，避免把「文档没激活」误判成「导线没写进去」。
        stats = (res.get("region") or {}).get("stats") or {}
        observed = stats.get("Wire")
        if observed is None:
            observed = res.get("wireCount")
        if observed is not None and observed == 0 and self.wires > 0:
            raise EDAError(
                f"原理图写后回读失败：代码记录了 {self.wires} 次连线，"
                f"但画布读到 0 条导线（getAll={res.get('wireCount')} / "
                f"region.Wire={stats.get('Wire')}）。禁止把 ok:true 当成连线成功。")
        drc = res.get("drc") or {}
        if drc:
            self.last_sch_drc = drc
        return res

    # ---------- 网表 ----------
    def export_netlist(self) -> dict[str, Any]:
        """画布级网表读取（JLCEDA JSON）+ 落盘，供规则引擎校验。"""
        w = self.ensure_session()
        self.require_project()
        text = w.get_netlist("JLCEDA")
        if not text or not text.strip():
            raise EDAError("网表导出为空：原理图可能未保存或画布未就绪")
        path = self.out_dir / "netlist.json"
        path.write_text(text, encoding="utf-8")
        return {"ok": True, "path": str(path), "text": text}

    def verify_persistence(self) -> dict[str, Any]:
        """跨会话持久化验证（2026-12-10 铁律沉淀）。

        流程：reset_session（丢弃渲染层缓存）→ 重挂载工程 → 读
        导线数 / NetFlag 数 / 器件数 / 网表网络数，与代码记录比对：
          - wires（connect_pins 计数）> 0 时，重开后 Wire 数也必须 > 0；
          - placed 器件数必须仍在。
        判定「真持久化」的唯一标准 = 重开后的图元计数（Wire / Component，
        getElementsInRegion 走 Source 路径，不依赖画布 ready，实测稳定）；
        netCount 只是参考信号（headless 重挂载下画布可能未 ready，读 0 不代表丢失）。
        不采信写入会话内的任何回读（save/persist/consistent 均可能假成功——
        实测 Source 导线即如此）。
        """
        self.require_project()
        expect_wires = self.wires
        expect_comps = len(self.placed)
        self.reset_session()
        w = self.ensure_session()
        v = w.verify_persist(self.project_uuid, self.schematic_name,
                             self.page_name, self.page_uuid)
        wire_count = v.get("wireCount")
        net_count = v.get("netCount")
        comp_count = v.get("componentCount")
        ok = True
        problems: list[str] = []
        if expect_wires > 0 and (wire_count is None or wire_count == 0):
            ok = False
            problems.append(
                f"导线未持久化：代码记录 {expect_wires} 根，重开会话后读到 "
                f"{wire_count}（渲染层写入假成功，save/persist 信号不可信）")
        if expect_comps > 0 and (comp_count is None or comp_count < expect_comps):
            ok = False
            problems.append(
                f"器件未持久化：放置 {expect_comps} 颗，重开后读到 {comp_count}")
        if not ok:
            raise EDAError("；".join(problems))
        return {"ok": True, "sessionId": self.session_id,
                "wireCount": wire_count, "netCount": net_count,
                "componentCount": comp_count,
                "expected": {"wires": expect_wires, "components": expect_comps},
                "note": "跨会话（重开会话后）回读验证通过：写入已真实进入工程数据"}

    # ---------- 快照 ----------
    def snapshot(self) -> dict[str, Any]:
        return {
            "session": self.session_id,
            "project": {"uuid": self.project_uuid, "name": self.project_name},
            "schematic": {"uuid": self.schematic_uuid, "name": self.schematic_name,
                          "page": self.page_name},
            "pcb": {"uuid": self.pcb_uuid, "board": self.board_name},
            "placed_components": self.placed,
            "wires_drawn": self.wires,
            "wire_records": self.wire_records,
            "used_pins": sorted([list(x) for x in self.used_pins]),
            "no_connect_pins": self.no_connect_pins,
            "last_sch_drc": self.last_sch_drc,
            # v25：dense 预判诊断（_geom_of 失败原因 / 最近一次 dense 值）
            "dense_diag": self.dense_diag,
            "dense_last": getattr(self, "dense_last", None),
        }

    def dump_state(self) -> Path:
        path = self.out_dir / "session-state.json"
        path.write_text(json.dumps(self.snapshot(), ensure_ascii=False, indent=2),
                        encoding="utf-8")
        return path

