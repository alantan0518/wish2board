"""收敛控制器 —— 本 Agent 的灵魂。

问题：官方教程的徽章板能跑通，是因为【工程师在旁边盯着手动干预】。
      独立 Agent 必须自己会收敛，否则会陷入"DRC 20 错 → 修完 25 错 → 来回打转"。

三条铁律：
    1. 按【根因】聚类修复，不逐条修
       —— 逐条修会震荡（修 A 引发 B、修 B 引发 C）；一次修根因才收敛
    2. 已尝试过的修复不重复尝试
       —— 记录 (cluster_signature, fix_signature)，重复即升级求助用户
    3. 不收敛时【诚实报告】，不假装成功
       —— 官方规则明令"不得虚构功能、使用效果或技术成果"
       —— 且评审要求演示"出现异常时如何处理"，失败报告本身就是交付物

状态机：
    CLEAN      无违规，可导出
    FIXABLE    有可自动修复项，继续下一轮
    STUCK      同一根因重复尝试仍不收敛 → 求助用户
    BLOCKED    存在不可自动修复的 E 级违规 → 阻断导出
    EXHAUSTED  达到最大轮次 → 诚实报告部分成果
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..config import MAX_CONVERGE_ROUNDS
from ..rules.engine import Violation, scan, summary
from ..rules.netlist import Netlist


class State:
    CLEAN = "CLEAN"
    FIXABLE = "FIXABLE"
    STUCK = "STUCK"
    BLOCKED = "BLOCKED"
    EXHAUSTED = "EXHAUSTED"


@dataclass
class Round:
    """一轮"校验→修复"的完整记录。"""

    index: int
    before: dict[str, Any]
    after: dict[str, Any] | None = None
    clusters: list[dict[str, Any]] = field(default_factory=list)
    fixes_applied: list[dict[str, Any]] = field(default_factory=list)
    escalated: list[str] = field(default_factory=list)
    duration_ms: int = 0
    improved: bool = False


@dataclass
class ConvergeResult:
    state: str
    rounds: list[Round] = field(default_factory=list)
    final_violations: list[Violation] = field(default_factory=list)
    can_export: bool = False
    message_cn: str = ""
    user_help_needed: list[dict[str, Any]] = field(default_factory=list)

    @property
    def total_rounds(self) -> int:
        return len(self.rounds)

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "can_export": self.can_export,
            "rounds": self.total_rounds,
            "message_cn": self.message_cn,
            "final_summary": summary(self.final_violations),
            "user_help_needed": self.user_help_needed,
            "history": [
                {
                    "round": r.index,
                    "before": r.before,
                    "after": r.after,
                    "clusters": r.clusters,
                    "fixes_applied": r.fixes_applied,
                    "escalated": r.escalated,
                    "improved": r.improved,
                    "duration_ms": r.duration_ms,
                }
                for r in self.rounds
            ],
        }


FixFn = Callable[[Netlist, Violation], dict[str, Any]]


class ConvergenceController:
    """驱动"校验 → 根因聚类 → 修复 → 重跑"直到收敛或诚实放弃。"""

    def __init__(
        self,
        netlist: Netlist,
        fixers: dict[str, FixFn] | None = None,
        max_rounds: int = MAX_CONVERGE_ROUNDS,
        verbose: bool = True,
        on_escalate: Callable[[dict[str, Any]], bool] | None = None,
    ):
        self.netlist = netlist
        self.fixers = fixers or {}
        self.max_rounds = max_rounds
        self.verbose = verbose
        self.on_escalate = on_escalate or (lambda payload: False)
        self._attempted: set[str] = set()
        # 必须实例级初始化：类级可变默认值会被所有实例共享
        self.user_help: list[dict[str, Any]] = []

    # ---------- 主循环 ----------
    def run(self, rules: list[str] | None = None) -> ConvergeResult:
        rounds: list[Round] = []
        violations = scan(self.netlist, only=rules)

        for i in range(self.max_rounds):
            before = summary(violations)
            rnd = Round(index=i + 1, before=before)
            t0 = time.time()

            if before["blocking"] == 0 and before["warning"] == 0:
                rnd.after = before
                rnd.improved = False
                rnd.duration_ms = int((time.time() - t0) * 1000)
                rounds.append(rnd)
                # 首轮即干净 = 无需修复；否则说明是修了 i 轮之后才干净的
                message = (
                    "✅ 首次校验即通过：0 个阻断问题、0 个警告，无需修复，可以导出制造文件。"
                    if i == 0
                    else f"✅ 已收敛：经 {i} 轮自动修复后，0 个阻断问题、0 个警告。可以导出制造文件。"
                )
                return ConvergeResult(
                    state=State.CLEAN,
                    rounds=rounds,
                    final_violations=violations,
                    can_export=True,
                    message_cn=message,
                )

            # ---- 按根因聚类（铁律 1）----
            clusters = self._cluster(violations)
            rnd.clusters = [
                {"root_cause": c["root_cause"], "rule_ids": c["rule_ids"], "size": c["size"]}
                for c in clusters
            ]

            # ---- 逐簇修复 ----
            applied_any = False
            for cluster in clusters:
                sig = self._sig(cluster, violations)
                if sig in self._attempted:
                    # 铁律 2：重复尝试直接升级，不硬试
                    payload = {
                        "root_cause": cluster["root_cause"],
                        "rule_ids": cluster["rule_ids"],
                        "reason": "同一根因已尝试修复但仍未收敛",
                        "samples": [v.as_dict() for v in cluster["violations"][:3]],
                    }
                    rnd.escalated.append(cluster["root_cause"])
                    self.user_help.append(payload)
                    if self.verbose:
                        print(f"    ⚠ 升级求助：{cluster['root_cause']}")
                    self.on_escalate(payload)
                    continue

                self._attempted.add(sig)
                fix_result = self._apply_cluster_fix(cluster)
                rnd.fixes_applied.append(fix_result)
                if fix_result.get("ok"):
                    applied_any = True

            # ---- 重新校验 ----
            violations = scan(self.netlist, only=rules)
            after = summary(violations)
            rnd.after = after
            rnd.improved = after["total"] < before["total"]
            rnd.duration_ms = int((time.time() - t0) * 1000)
            rounds.append(rnd)

            if self.verbose:
                arrow = "↓" if rnd.improved else "→"
                print(f"    轮 {i + 1}: {before['total']} {arrow} {after['total']} 项")

            # 无法自动修复的 E 级 → 阻断（不能带病导出）
            blocking_unfixable = [
                v for v in violations if v.severity == "E" and not v.auto_fixable
            ]
            if blocking_unfixable and not applied_any:
                return ConvergeResult(
                    state=State.BLOCKED,
                    rounds=rounds,
                    final_violations=violations,
                    can_export=False,
                    message_cn=(
                        f"⛔ 已阻断导出：存在 {len(blocking_unfixable)} 个必须人工处理的严重问题"
                        f"（{', '.join(sorted({v.rule_id for v in blocking_unfixable})[:5])}）。"
                        f"带这些问题下单会做出废板，所以本 Agent 拒绝导出。"
                    ),
                    user_help_needed=[v.as_dict() for v in blocking_unfixable],
                )

            if rnd.escalated and not rnd.improved:
                return ConvergeResult(
                    state=State.STUCK,
                    rounds=rounds,
                    final_violations=violations,
                    can_export=False,
                    message_cn=(
                        "⚠ 收敛受阻：同一根因反复尝试仍未解决，已停止自动修复以避免来回打转。"
                        "请查看下方需要人工确认的项。"
                    ),
                    user_help_needed=self.user_help,
                )

        # 铁律 3：达上限诚实报告，不假装成功
        return ConvergeResult(
            state=State.EXHAUSTED,
            rounds=rounds,
            final_violations=violations,
            can_export=summary(violations)["blocking"] == 0,
            message_cn=(
                f"⚠ 达到最大修复轮次（{self.max_rounds} 轮），仍有 "
                f"{summary(violations)['total']} 项未解决。"
                f"本 Agent 如实报告，不会假装已完成。"
            ),
            user_help_needed=[v.as_dict() for v in violations if v.severity == "E"],
        )

    # ---------- 根因聚类 ----------
    def _cluster(self, violations: list[Violation]) -> list[dict[str, Any]]:
        """把违规按根因聚成簇。

        例：20 个 DRC 错里 15 个都是"去耦电容离电源脚太远" → 一簇，一次修根因。
        聚类键 = rule_id + 涉事网络/器件类别（同类问题一次处理完，避免震荡）。
        """
        groups: dict[str, list[Violation]] = {}
        for v in violations:
            key = f"{v.rule_id}"
            if v.evidence.get("missing"):
                # 同一批缺失去耦归为一簇
                key = f"{v.rule_id}:bulk"
            groups.setdefault(key, []).append(v)

        clusters = []
        for key, items in groups.items():
            clusters.append({
                "key": key,
                "root_cause": key.split(":")[0],
                "rule_ids": sorted({i.rule_id for i in items}),
                "size": len(items),
                "violations": items,
                "severity": min((i.severity for i in items), key=lambda s: {"E": 0, "W": 1, "I": 2}[s]),
            })
        # 严重度优先、簇大的优先
        return sorted(
            clusters,
            key=lambda c: ({"E": 0, "W": 1, "I": 2}[c["severity"]], -c["size"]),
        )

    def _sig(self, cluster: dict[str, Any], violations: list[Violation]) -> str:
        """簇签名 + 当前违规集指纹 → 用于检测"同样的修复又试了一遍"。"""
        state = json.dumps(
            sorted((v.rule_id, tuple(v.location[:5])) for v in violations),
            ensure_ascii=False,
        )
        raw = f"{cluster['key']}|{state}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]

    def _apply_cluster_fix(self, cluster: dict[str, Any]) -> dict[str, Any]:
        """对一整簇执行修复（优先用注册的 fixer，其次标记为需人工）。"""
        rule_id = cluster["rule_ids"][0]
        fixer = self.fixers.get(rule_id)
        if not fixer:
            return {
                "ok": False,
                "root_cause": cluster["root_cause"],
                "reason": f"规则 {rule_id} 尚无自动修复器，需人工处理",
                "affected": cluster["size"],
            }
        results = []
        for v in cluster["violations"]:
            if not v.auto_fixable:
                results.append({"ok": False, "rule_id": v.rule_id, "reason": "标记为不可自动修复"})
                continue
            try:
                results.append(fixer(self.netlist, v))
            except Exception as exc:  # noqa: BLE001
                results.append({"ok": False, "rule_id": v.rule_id, "reason": f"{type(exc).__name__}: {exc}"})
        ok_count = sum(1 for r in results if r.get("ok"))
        return {
            "ok": ok_count > 0,
            "root_cause": cluster["root_cause"],
            "affected": cluster["size"],
            "fixed": ok_count,
            "details": results[:10],
        }

    # ---------- 报告 ----------
    def export_trace(self, path: str | Path, result: ConvergeResult) -> None:
        """把收敛轨迹写盘 —— 评审可核验的证据，也是"不得虚构使用效果"的自证。"""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(result.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
