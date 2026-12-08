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
    stock: int = 0
    price: float = 0.0
    params: dict[str, Any] = field(default_factory=dict)   # 阻值/容值/耐压等

    def as_dict(self) -> dict[str, Any]:
        return {
            "lcsc_id": self.lcsc_id,
            "name": self.name,
            "package": self.package,
            "category": self.category,
            "stock": self.stock,
            "price": self.price,
            "params": self.params,
        }


class ComponentLibrary:
    """器件库：实查 + 白名单 + 库存校验。"""

    def __init__(self, eda: EDAClient, whitelist_path: Path | None = None):
        self.eda = eda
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

        try:
            results = self._search_live(keyword, filters, limit)
        except Exception as exc:  # noqa: BLE001 —— 网络/接口不可用时必须降级，不能让整条链路崩
            error = f"{type(exc).__name__}: {exc}"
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
        """经嘉立创EDA客户端查询器件库（客户端本身能访问立创器件库网络）。

        具体 invoke 的函数名必须运行时从 `lceda-pro doc api` / `--help` 发现，
        不可凭记忆硬编码 → 这里先探测，探测不到就抛错触发降级。
        """
        try:
            help_text = self.eda.discover_commands("lib")
        except EDAError as exc:
            raise RuntimeError(f"无法发现器件查询命令: {exc}") from exc

        value = str(help_text.get("value", ""))
        if not value.strip():
            raise RuntimeError("CLI 未返回器件查询相关命令")

        # 运行时发现的命令存在才调用；具体函数名以本机版本为准
        for func in ("LIB_Search.search", "LIB_Device.search", "LIB_Component.search"):
            if func.split(".")[0] in value:
                try:
                    resp = self.eda.invoke(
                        func, {"keyword": keyword, "limit": limit, **filters}
                    )
                    return _parse_search_value(resp.get("value"))
                except EDAError:
                    continue
        raise RuntimeError("本机 CLI 版本未暴露可用的器件搜索函数，请查阅 lceda-pro doc api")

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
        if comp.stock <= 0:
            raise PermissionError(
                f"器件 {comp.name}({comp.lcsc_id}) 库存为 0，无法贴片。请调用 alternatives() 换料。"
            )
        return comp

    def stock(self, lcsc_id: str) -> dict[str, Any]:
        comp = self.whitelist.get(lcsc_id)
        if not comp:
            return {"ok": False, "error": f"{lcsc_id} 不在白名单，请先 search()"}
        return {"ok": True, **comp.as_dict()}

    def alternatives(self, lcsc_id: str, limit: int = 5) -> dict[str, Any]:
        """换料：同参数、有货的替代品（对应规则 SEL-003 / DFM-002）。"""
        origin = self.whitelist.get(lcsc_id)
        if not origin:
            return {"ok": False, "error": f"{lcsc_id} 不在白名单"}
        cands = [
            c.as_dict()
            for c in self.whitelist.values()
            if c.lcsc_id != lcsc_id and c.stock > 0 and c.category == origin.category
            and c.params == origin.params
        ][:limit]
        return {"ok": bool(cands), "origin": origin.as_dict(), "alternatives": cands}

    def audit(self) -> dict[str, Any]:
        """BOM 合规审计：全立创编号 + 有货（官方验收硬指标）。"""
        no_stock = [c.as_dict() for c in self.whitelist.values() if c.stock <= 0]
        return {
            "ok": not no_stock,
            "total_admitted": len(self.whitelist),
            "queries": self._queries,
            "out_of_stock": no_stock,
        }


def _parse_search_value(value: Any) -> list[Component]:
    """把 CLI 返回的搜索结果解析成 Component 列表。"""
    items: list[Any] = []
    if isinstance(value, list):
        items = value
    elif isinstance(value, dict):
        for key in ("list", "items", "data", "result", "components"):
            if isinstance(value.get(key), list):
                items = value[key]
                break

    out: list[Component] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lcsc = str(
            item.get("lcsc") or item.get("lcscId") or item.get("productCode") or item.get("id") or ""
        ).strip()
        if not lcsc:
            continue
        out.append(
            Component(
                lcsc_id=lcsc,
                name=str(item.get("name") or item.get("title") or ""),
                package=str(item.get("package") or item.get("encapStandard") or ""),
                category=str(item.get("category") or item.get("catalogName") or ""),
                stock=int(item.get("stock") or item.get("inventory") or 0),
                price=float(item.get("price") or 0),
                params={k: v for k, v in item.items() if k in ("resistance", "capacitance", "voltage", "value")},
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
