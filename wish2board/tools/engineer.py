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

# A4 可用区：x∈[70,1070]，y∈[300,780]（y 越大越靠上；标题栏在 y<=205）
# 3 列 × 2 行 = 6 个分区框，每框 320×220mil；框内器件 3 列 × 5 行（最多 15 颗）
BOX_X0 = [70, 410, 750]
BOX_Y0 = [560, 320]          # 索引 0 = 上排
BOX_W, BOX_H = 320, 220
STUB_LEN = 40
GRID = 10


def _g(v: float) -> int:
    return int(round(v / GRID) * GRID)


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
        for attempt in range(3):
            nm = project_name if attempt == 0 else f"{project_name}-R{attempt}"
            try:
                info = self.s.ensure_project(nm)
                project_name = nm
                break
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if "TIMEOUT" not in str(exc).upper():
                    raise
                time.sleep(2)
        if info is None:
            raise RuntimeError(f"建工程连续超时：{last_exc}")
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

        # 2. 短桩 + 规范图元
        stubs, ops, stats = self._draw_stubs(plan, placed, tables, w, modules)
        self.log["stubs"] = stubs
        ops += self._decorate_ops(modules, plan)
        ops += [{"kind": "setname", "tag": f"name/{r}",
                 "primitiveId": e["primitiveId"]} for r, e in placed.items()]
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
        closure = self._closure_audit(audit, CASE_USB_AMMETER["closure"])
        self.log["closure_audit"] = closure

        # 6. 同会话导出图片
        files = self._export_images(project_name)
        self.log["steps"]["images"] = files

        hard = [e for e in (drc.get("errors") or [])
                if str(e.get("type")) in ("error", "fatal")]
        fatal = drc.get("fatal") or 0
        verdict = {
            "ok": bool(closure["ok"] and fatal == 0 and not hard),
            "closure_ok": closure["ok"],
            "closure_violations": closure["violations"],
            "net_endpoints": closure["net_endpoints"],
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
        plan: list[dict[str, Any]] = []
        for i, m in enumerate(modules[:6]):
            row, col = divmod(i, 3)
            x0, y0 = BOX_X0[col], BOX_Y0[row]
            for j, b in enumerate(m["bom"]):
                # 框内 3 列 × 5 行（最多 15 颗）：列距 95mil、行距 36mil，
                # 器件从 y0+41 起，给框底的两行说明文字留出空间。
                x = x0 + 50 + (j % 3) * 95
                y = y0 + 185 - (j // 3) * 36
                plan.append({
                    "module_index": i, "ref": b["ref"], "lcsc": b["lcsc"],
                    "role": b.get("role", ""), "x": x, "y": y,
                    "box": (x0, y0),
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
        # 对外网名只用于统计与「对端文字说明」，不再画菱形装饰多边形。
        # 菱形是 sch_SourcePrimitivePolygon，纯图形、不进网表、不承载电气，
        # 用户 2026-12-09 指出「好像没什么用」——确实没有，已移除。
        port_nets = sorted({n for m in modules for n in (m.get("ports") or [])})
        stubs: list[dict] = []
        ops: list[dict] = []
        used: set[tuple[str, str]] = set()
        unresolved: list[str] = []
        side_seq: dict[str, int] = {}
        stat = {"power": 0, "ground": 0, "ports": len(port_nets), "nc_x": 0,
                "unresolved": unresolved, "nc_pins": []}

        for item in plan:
            ref = item["ref"]
            for logical, net in item["pin_nets"].items():
                p = self._resolve(tables[ref], logical)
                if p is None:
                    unresolved.append(f"{ref}.{logical}")
                    continue
                used.add((ref, str(p.get("pinNumber"))))
                px, py = float(p["x"]), float(p["y"])
                # 同一器件同侧多个引脚（如 U2 的 REF/GND/V+ 都在 left）：
                # 短桩按 30mil 梯度外推，自动网名标签才不会叠成一团。
                sd = str(p.get("side") or "right").lower()
                # MCU 同侧 20 脚若无限外推，短桩会被拉到 600mil+，
                # 网名/电源符号甩出图框（OBJECTOUTSIDESHEET）。4 档循环 +
                # 25mil 档距，让相邻引脚网名错开 x，最大外推仅 115mil。
                key = f"{ref}/{sd}"
                k = side_seq.get(key, 0) % 4
                side_seq[key] = k + 1
                ex, ey = self._stub_end(px, py, str(p.get("side")),
                                        length=STUB_LEN + 25 * k)
                # 电源/地脚也带显式网名：只放 NetFlag 时偶发不并网，
                # 会生成 $1Nxx 匿名网名（闭环标准下属于真实电气缺陷）。
                use_net = net
                w.add_wire(self.s.project_uuid, self.s.schematic_name, self.s.page_name,
                           [[px, py], [ex, ey]], net=use_net)
                stubs.append({"ref": ref, "pin": str(p.get("pinNumber")), "net": net,
                              "line": [[px, py], [ex, ey]]})
                if net in POWER_NETS:
                    ops.append({"kind": "flag", "tag": f"{ref}.{logical}/{net}",
                                "flagType": "Power", "net": net, "x": ex, "y": ey,
                                "rotation": 0})
                    stat["power"] += 1
                elif net in GROUND_NETS:
                    ops.append({"kind": "flag", "tag": f"{ref}.{logical}/GND",
                                "flagType": "Ground", "net": "GND", "x": ex, "y": ey,
                                "rotation": 0})
                    stat["ground"] += 1

        # 未使用引脚一律打 X（用户标准：不用的脚要 X 覆盖）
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
        for i, m in enumerate(modules[:6]):
            row, col = divmod(i, 3)
            x0, y0 = BOX_X0[col], BOX_Y0[row]
            ops.append({"kind": "rect", "tag": f"分区框/{m['id']}",
                        "x": x0, "y": y0, "width": BOX_W, "height": BOX_H})
            ops.append({"kind": "text", "tag": f"标题/{m['id']}",
                        "x": x0 + 16, "y": y0 + 195, "text": m["title"]})
            ops.append({"kind": "text", "tag": f"说明/{m['id']}",
                        "x": x0 + 16, "y": y0 + 24, "text": m.get("note", "")[:78]})
            # 真实图 `PA1 ◇ ADC_CURRENT` 的「对端 / 本端」语义，用文字如实表达，
            # 不画假菱形（菱形不进 Source 网表，纯装饰）。
            ops.append({"kind": "text", "tag": f"接口/{m['id']}",
                        "x": x0 + 16, "y": y0 + 10, "text": m.get("interface", "")[:78]})
        ops.append({"kind": "text", "tag": "图纸标题",
                    "x": 70, "y": 795, "text": self.log.get("title", "USB 简易电流表")})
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
