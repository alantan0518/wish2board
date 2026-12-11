"""lib.* —— 器件实查与白名单（幻觉防护核心）。

为什么这是独立 Agent 相比宿主 Skill 的最大优势：
    Skill 只能在提示词里"求" LLM 别编器件型号；
    独立 Agent 能在【工具层硬拦截】——LLM 无法凭空写型号，
    只能从实查结果里 pick 一个 id，放置时再校验 id 必须在白名单内。

三道闸：
    闸 1  search()   实查立创商城，返回真实 立创编号/型号/封装/库存/价格
    闸 2  whitelist  只有本会话实查过的器件进入白名单
    闸 3  guard()    放置器件前校验 id 必须在白名单，否则直接拒绝

降级方案：立创商城若无可用公开接口，改用预置白名单文件（README 须诚实注明限制）。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..tools.eda import EDAClient, EDAError


@dataclass
class Component:
    """一颗实查到的器件。"""

    lcsc_id: str            # 立创编号，如 C25804
    name: str               # 型号
    package: str            # 封装，如 0603
    category: str = ""      # 电阻/电容/IC/连接器…
    stock: int | None = None   # None=接口未返回库存（诚实：未知≠缺货）
    price: float | None = None
    params: dict[str, Any] = field(default_factory=dict)   # 阻值/容值/耐压等
    # ---- 放置器件所需的真实库坐标（2026-12-08 实测：add 需要 libraryUuid+name）----
    device_uuid: str = ""        # lib_Device.search 返回的器件 uuid
    library_uuid: str = ""       # 器件所在库 uuid（放置必传）
    symbol_uuid: str = ""        # 符号 uuid（放置前读几何用）
    symbol_library_uuid: str = ""
    footprint_uuid: str = ""
    description: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "lcsc_id": self.lcsc_id,
            "name": self.name,
            "package": self.package,
            "category": self.category,
            "stock": self.stock,
            "price": self.price,
            "params": self.params,
            "library_uuid": self.library_uuid,
            "symbol_uuid": self.symbol_uuid,
            "symbol_library_uuid": self.symbol_library_uuid,
            "description": self.description,
        }


class ComponentLibrary:
    """器件库：实查 + 白名单 + 库存校验。"""

    def __init__(self, eda: EDAClient, whitelist_path: Path | None = None,
                 session_id: str | None = None):
        self.eda = eda
        self.session_id = session_id      # 实查走 invoke 需要会话（None 时惰性解析）
        self.whitelist: dict[str, Component] = {}
        self._queries: list[dict[str, Any]] = []
        if whitelist_path and whitelist_path.is_file():
            self._load_preset(whitelist_path)

    # ---------- 闸 2：白名单 ----------
    def _admit(self, comp: Component) -> None:
        self.whitelist[comp.lcsc_id] = comp

    def _load_preset(self, path: Path) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for item in data.get("components", []):
            comp = Component(
                lcsc_id=str(item.get("lcsc_id", "")),
                name=item.get("name", ""),
                package=item.get("package", ""),
                category=item.get("category", ""),
                stock=int(item.get("stock", 0) or 0),
                price=float(item.get("price", 0) or 0),
                params=item.get("params", {}) or {},
            )
            if comp.lcsc_id:
                self._admit(comp)

    # ---------- 闸 1：实查 ----------
    def resolve_session(self) -> str:
        """惰性解析会话 id：优先已指定，其次复用已有会话，最后新开 headless 会话。"""
        if self.session_id:
            return self.session_id
        try:
            sessions = self.eda.session_list().get("value") or []
        except EDAError:
            sessions = []
        alive = [s for s in sessions if s.get("status") == "alive"]
        if alive:
            self.session_id = alive[0]["sessionId"]
            return self.session_id
        opened = self.eda.raw(["open", "--headless", "true"])
        self.session_id = (opened.get("value") or {})["sessionId"]
        return self.session_id

    def search(self, keyword: str, filters: dict[str, Any] | None = None, limit: int = 10) -> dict[str, Any]:
        """实查器件。返回的每个候选都自动进白名单，LLM 只能从这里 pick。

        官方教程明确："Agent 需要查询立创编号"，且验收要求"每颗料都要有立创编号，
        选嘉立创贴片库有货的"。因此本方法是 BOM 合规的唯一入口。
        """
        filters = filters or {}
        started = time.time()
        results: list[Component] = []
        source = "live"
        error = ""

        # 12-11 修复：DOCUMENT_NOT_READY（库列表冷启动未就绪）自动重试——
        # 客户端刚开/长跑后库数据未就绪，search 全挂会让 Agent 直接放弃选型
        # （第五轮 10 关键词全 ✗ 实测）。等待 2s × 3 次后仍失败才降级 preset。
        for attempt in range(3):
            try:
                results = self._search_live(keyword, filters, limit)
                error = ""
                break
            except Exception as exc:  # noqa: BLE001
                if "DOCUMENT_NOT_READY" in str(exc) or "库列表尚未初始化" in str(exc):
                    time.sleep(2)
                    continue
                error = f"{type(exc).__name__}: {exc}"
                source = "preset"
                results = self._search_preset(keyword, filters, limit)
                break
        else:
            # 重试 3 次仍 NOT_READY：降级 preset（如实记录）
            error = "DOCUMENT_NOT_READY ×3（库冷启动未就绪）"
            source = "preset"
            results = self._search_preset(keyword, filters, limit)

        for comp in results:
            self._admit(comp)

        self._queries.append(
            {
                "keyword": keyword,
                "filters": filters,
                "source": source,
                "hits": len(results),
                "error": error,
                "ms": round((time.time() - started) * 1000),
            }
        )
        return {
            "ok": bool(results),
            "source": source,
            "keyword": keyword,
            "count": len(results),
            "candidates": [c.as_dict() for c in results],
            "notice": (
                "只能从上述 candidates 中选择 lcsc_id 传给 place_component；"
                "禁止自行编造型号或立创编号。" if results else "未查到匹配器件，请调整关键词或参数。"
            ),
            "error": error,
        }

    def _search_live(self, keyword: str, filters: dict[str, Any], limit: int) -> list[Component]:
        """经嘉立创EDA客户端实查立创商城（2026-12-08 实测打通）。

        走 tools/write.py 的 search_device（内部 invoke lib_Device.search），
        返回真实 立创编号/libraryUuid/symbol/footprint —— 这正是防幻觉白名单的数据源。
        """
        from .write import EdaWriter
        session_id = self.resolve_session()
        writer = EdaWriter(self.eda, session_id)
        items = writer.search_device(keyword, page_size=max(limit, 5), page=1)
        results = _parse_live_items(items)
        # 本地过滤（实查接口不支持细粒度过滤，返回后按 filters 收窄）
        if filters:
            results = [c for c in results if _match_filters(c, filters)]
        return results[:limit]

    def _search_preset(self, keyword: str, filters: dict[str, Any], limit: int) -> list[Component]:
        """降级：在预置白名单里做本地匹配。"""
        kw = keyword.lower()
        hits: list[Component] = []
        for comp in self.whitelist.values():
            haystack = f"{comp.name} {comp.category} {comp.package} {json.dumps(comp.params, ensure_ascii=False)}".lower()
            if kw and kw not in haystack:
                continue
            if not _match_filters(comp, filters):
                continue
            hits.append(comp)
            if len(hits) >= limit:
                break
        return hits

    # ---------- 闸 3：放置前强制校验 ----------
    def guard(self, lcsc_id: str) -> Component:
        """放置器件前的硬拦截。不在白名单 → 直接拒绝，返回错误让 LLM 重选。"""
        comp = self.whitelist.get(lcsc_id)
        if not comp:
            raise PermissionError(
                f"拒绝放置未实查的器件 '{lcsc_id}'。"
                f"器件编号可能为 AI 编造。请先调用 search() 获取真实候选，再从 candidates 中选择。"
                f"当前白名单共 {len(self.whitelist)} 颗。"
            )
        if comp.stock is not None and comp.stock <= 0:
            raise PermissionError(
                f"器件 {comp.name}({comp.lcsc_id}) 库存为 0，无法贴片。请调用 alternatives() 换料。"
            )
        if not comp.library_uuid or not comp.name:
            raise PermissionError(
                f"器件 {comp.name}({comp.lcsc_id}) 缺少放置所需库坐标（library_uuid/name），"
                f"可能来自预置白名单而非实查。放置需要实查结果，请重新 search()。"
            )
        return comp

    def stock(self, lcsc_id: str) -> dict[str, Any]:
        comp = self.whitelist.get(lcsc_id)
        if not comp:
            return {"ok": False, "error": f"{lcsc_id} 不在白名单，请先 search()"}
        return {"ok": True, **comp.as_dict()}

    def alternatives(self, lcsc_id: str, limit: int = 5) -> dict[str, Any]:
        """换料：同类别、非零库存的替代品（对应规则 SEL-003 / DFM-002）。

        注意：库存未知（None）不视为缺货——实查接口未返回库存字段时诚实标注，
        不假装知道。params 全等匹配过于苛刻（真实场景参数名不统一），放宽为类别匹配。
        """
        origin = self.whitelist.get(lcsc_id)
        if not origin:
            return {"ok": False, "error": f"{lcsc_id} 不在白名单"}
        cands = [
            c.as_dict()
            for c in self.whitelist.values()
            if c.lcsc_id != lcsc_id and c.stock != 0 and c.category == origin.category
        ][:limit]
        return {"ok": bool(cands), "origin": origin.as_dict(), "alternatives": cands}

    def audit(self) -> dict[str, Any]:
        """BOM 合规审计：全立创编号 + 有货（官方验收硬指标）。"""
        no_stock = [
            c.as_dict() for c in self.whitelist.values()
            if c.stock is not None and c.stock <= 0
        ]
        unknown_stock = [
            c.as_dict() for c in self.whitelist.values()
            if c.stock is None
        ]
        return {
            "ok": not no_stock,
            "total_admitted": len(self.whitelist),
            "queries": self._queries,
            "out_of_stock": no_stock,
            "stock_unknown": unknown_stock,
        }


def _infer_category(name: str, description: str, footprint: str) -> str:
    """从型号/描述/封装粗分类别（供 alternatives 同类匹配与规则引擎）。

    2026-12-08 实机采样补充判据：
        - description 含"容值"→ 电容（电解/钽电容型号里常无 capacitor 字样，
          如 10UF50VC110GL 曾被误判为 resistor）
        - description 含"阻值"→ 电阻
        - footprint 以 CAP- 开头 → 电容；R0603/R0805 等 → 电阻
    """
    hay = f"{name} {description} {footprint}".lower()
    if "电容" in hay or "capacitor" in hay or "容值" in hay or footprint.upper().startswith("CAP-") \
            or " mlcc" in hay:
        return "capacitor"
    if "电阻" in hay or "resistor" in hay or "阻值" in hay:
        return "resistor"
    if "inductor" in hay or "电感" in hay or "磁珠" in hay or "bead" in hay:
        return "inductor"
    if "led" in hay or "发光" in hay:
        return "led"
    if "diode" in hay or "二极管" in hay:
        return "diode"
    if "connector" in hay or "插座" in hay or "排针" in hay or "usb" in hay.replace(" ", ""):
        return "connector"
    if "regulator" in hay or "ldo" in hay or "稳压" in hay:
        return "regulator"
    if "crystal" in hay or "晶振" in hay:
        return "crystal"
    return "ic"


# description 结构化参数键 → params 标准键（2026-12-08 实测：
# 立创实查的 description 形如 "容值:10uF;精度:±20%;额定电压:50V;..."，
# 解析后喂给规则引擎 —— SEL-002 耐压校验等依赖 voltage/capacitance 参数）
_PARAM_KEY_MAP = {
    "容值": "capacitance", "精度": "tolerance", "额定电压": "voltage",
    "耐压": "voltage", "阻值": "resistance", "功率": "power",
    "额定电流": "current", "类型": "dielectric",
}


def _parse_description_params(description: str) -> dict[str, str]:
    """从 description 解析 key:value;... 结构化参数（尽力而为，解析不出不报错）。"""
    params: dict[str, str] = {}
    for seg in str(description or "").replace("；", ";").split(";"):
        if ":" not in seg and "：" not in seg:
            continue
        seg = seg.replace("：", ":")
        key, _, value = seg.partition(":")
        key, value = key.strip(), value.strip()
        if not key or not value:
            continue
        std = _PARAM_KEY_MAP.get(key)
        if std:
            # voltage/current/power 存纯数值（规则引擎 SEL-002 直接 float()）；
            # capacitance/resistance 保留原串（引擎的 _parse_component_value 认 10uF/5.1k）
            params[std] = _leading_number(value) if std in ("voltage", "current", "power") else value
    return params


def _leading_number(text: str) -> str:
    """提取前导数值：'50V'→'50'，'±20%'→'20'，'120mA@100KHz'→'120'。提不出返回空串。"""
    import re
    m = re.search(r"\d+(?:\.\d+)?", str(text))
    return m.group(0) if m else ""


def is_real_lcsc(supplier_id: str) -> bool:
    """判定是否为立创商城真编号（2026-12-08 实机采样校准，翻车记录 #8）。

    实测规律：
        真编号   C + 6~9 位数字（C504549 / C2859604 / C55186584 / C48970423）
        社区伪编号 C99 + 8 位数字，共 11 位（C9900024222 / C9900089298）
                 —— 社区贡献库的本地序号，立创商城查无此料，下单即翻车。
    判据：长度 ≤9 且不以 C99 开头。宁可判伪误杀（让用户换关键词），
    不可放行伪编号进白名单 —— BOM 合规是官方验收硬指标。
    """
    s = str(supplier_id or "").strip()
    if not s.startswith("C") or not s[1:].isdigit():
        return False
    if len(s) > 10:            # C99xxxxxxxx = 11 位，全部为社区伪编号
        return False
    if s.startswith("C99"):
        return False
    return True


def _parse_live_items(items: list[dict[str, Any]]) -> list[Component]:
    """解析 search_device 的实测返回（2026-12-08 于 4.1.126 采样）。

    字段：name / uuid / supplierId(=立创编号) / libraryUuid / symbolUuid /
          symbolLibraryUuid / footprintUuid / footprintName / description
    注意：接口不返回库存与价格 → stock/price 置 None（诚实：未知≠缺货）。
    伪编号过滤：is_real_lcsc() 硬过滤 —— 实查接口是模糊搜索，社区库伪编号
    （C99 开头 11 位）经常排在前面（实测 '0603 1k 电阻' 前 8 条全是伪编号），
    必须在这里挡住，否则白名单形同虚设。
    """
    out: list[Component] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        lcsc = str(item.get("supplierId") or "").strip()
        if not is_real_lcsc(lcsc):
            continue
        footprint = str(item.get("footprintName") or "")
        description = str(item.get("description") or "")
        name = str(item.get("name") or "")
        out.append(
            Component(
                lcsc_id=lcsc,
                name=name,
                package=footprint,
                category=_infer_category(name, description, footprint),
                stock=None,
                price=None,
                params=_parse_description_params(description),
                device_uuid=str(item.get("uuid") or ""),
                library_uuid=str(item.get("libraryUuid") or ""),
                symbol_uuid=str(item.get("symbolUuid") or ""),
                symbol_library_uuid=str(item.get("symbolLibraryUuid") or item.get("libraryUuid") or ""),
                footprint_uuid=str(item.get("footprintUuid") or ""),
                description=description,
            )
        )
    return out


def _match_filters(comp: Component, filters: dict[str, Any]) -> bool:
    for key, want in filters.items():
        got = comp.params.get(key)
        if got is None:
            got = getattr(comp, key, None)
        if got is None:
            continue
        if str(got).lower() != str(want).lower():
            return False
    return True
