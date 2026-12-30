"""Agent 核心：agent loop + 阶段规划 + 工具调度。

本 Agent 的 loop 不是"让 LLM 自由发挥"，而是【阶段驱动 + 收敛控制】：
    1. 由 Planner 决定当前阶段（spec / arch / schematic / pcb / verify / export）
    2. 每阶段只暴露该阶段允许的工具子集（收窄 LLM 的行动空间 = 降低幻觉与跑偏）
    3. 关键阶段之间插入【确认点】，把错误拦在扩散之前
    4. 校验类工具是确定性代码，不走 LLM（可复现、可测试、可信）
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..config import Config
from ..provider import Message, Provider, select_provider


class ConfirmInterrupt(Exception):
    """确认点：Agent 主动停下，把材料交给用户确认。"""

    def __init__(self, stage: str, payload: str, artifact: str | None = None):
        super().__init__(payload)
        self.stage = stage
        self.payload = payload
        self.artifact = artifact


@dataclass
class Stage:
    """一个工作阶段。"""

    name: str
    instruction: str                     # 注入给 LLM 的阶段目标
    allowed_tools: list[str]             # 本阶段可用工具（收窄行动空间）
    confirm_after: bool = False          # 阶段结束后是否插入确认点
    max_turns: int = 40


@dataclass
class Trace:
    """单次运行的完整轨迹（评审可复现证据）。"""

    provider_label: str = ""
    started_at: float = field(default_factory=time.time)
    stages: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    converged: bool = False
    drc_errors_final: int | None = None

    def record_tool(self, tool: str, args: dict, ok: bool, detail: str = "") -> None:
        self.tool_calls.append(
            {"tool": tool, "args": _safe(args), "ok": ok, "detail": detail[:400], "t": time.time()}
        )

    def dump(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "provider": self.provider_label,
            "started_at": self.started_at,
            "duration_seconds": round(time.time() - self.started_at, 1),
            "converged": self.converged,
            "drc_errors_final": self.drc_errors_final,
            "stages": self.stages,
            "tool_calls": self.tool_calls,
            "errors": self.errors,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _safe(obj: Any) -> Any:
    try:
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        return str(obj)


class AgentLoop:
    """Wish2Board 的主循环。"""

    def __init__(
        self,
        cfg: Config,
        tools: dict[str, "ToolDef"],
        stages: list[Stage],
        system_prompt: str,
        provider_name: str | None = None,
        on_confirm: Callable[[ConfirmInterrupt], bool] | None = None,
        verbose: bool = True,
    ):
        self.cfg = cfg
        self.tools = tools
        self.stages = stages
        self.system_prompt = system_prompt
        self.provider: Provider = select_provider(cfg, provider_name)
        self.on_confirm = on_confirm or (lambda ci: True)
        self.verbose = verbose
        self.trace = Trace(provider_label=self.provider.label())
        self._history: list[Message] = [Message(role="system", content=system_prompt)]
        # v24：当前阶段白名单（run_stage 设置；None=不限，兼容旧测试直接调 _invoke）
        self._current_allowed: set[str] | None = None

    # ---------- 工具 schema ----------
    def tool_schemas(self, allowed: list[str]) -> list[dict]:
        schemas = []
        for name in allowed:
            tool = self.tools.get(name)
            if tool:
                schemas.append(tool.openai_schema())
        return schemas

    # ---------- 执行一个阶段 ----------
    def run_stage(self, stage: Stage, user_input: str) -> str:
        self._history.append(
            Message(role="user", content=f"【当前阶段：{stage.name}】\n{stage.instruction}\n\n用户诉求：\n{user_input}")
        )
        schemas = self.tool_schemas(stage.allowed_tools)
        last_content = ""
        # v24：阶段白名单硬校验——之前只在 schema 里收窄可见工具，LLM 仍可
        # 调用阶段外的已注册工具（555 第 8 跑实测：pcb/converge 阶段调 eda_wire
        # 改原理图 → 与 PCB 网表脱节）。这里把白名单挂到实例上，_invoke 硬拦。
        self._current_allowed = set(stage.allowed_tools)

        for turn in range(stage.max_turns):
            resp = self.provider.chat(self._history, tools=schemas or None)
            content = resp.get("content") or ""
            calls = resp.get("tool_calls") or []
            if content:
                last_content = content

            assistant_msg = Message(role="assistant", content=content)
            if calls:
                assistant_msg.tool_calls = calls
            self._history.append(assistant_msg)

            if not calls:
                break

            for call in calls:
                fn = call.get("function", {})
                name = fn.get("name", "")
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                result_text, ok, detail = self._invoke(name, args)
                self._history.append(
                    Message(role="tool", content=result_text, tool_call_id=call.get("id"), name=name)
                )
                if self.verbose:
                    flag = "✓" if ok else "✗"
                    print(f"    {flag} {name}{_brief(args)}")
        else:
            # v24 修①（555 第 9 跑：schematic 40 轮全花在连线上，finalize 没来得及调
            # 就静默跳进 verify/PCB，原理图 DRC 从未跑过）。轮次用尽时不再静默跳阶段：
            # 给 LLM 最后一次【收尾回合】——告知预算耗尽，要求它只做必要收尾
            # （如 eda_save_schematic / eda_finalize_schematic / eda_export_netlist），
            # 执行完后才允许进入下一阶段。
            self.trace.errors.append(f"阶段 {stage.name} 达到最大轮次 {stage.max_turns} 仍未结束")
            self._history.append(Message(
                role="user",
                content=(
                    f"【阶段 {stage.name} 轮次预算已用完（{stage.max_turns} 轮）】"
                    "现在给你最后一个【收尾回合】：只做本阶段必须的收尾动作"
                    "（如保存 / eda_finalize_schematic / eda_export_netlist），"
                    "不要开始新工作。收尾完成后输出一句总结即可。"
                ),
            ))
            try:
                resp = self.provider.chat(self._history, tools=schemas or None)
                content = resp.get("content") or ""
                calls = resp.get("tool_calls") or []
                assistant_msg = Message(role="assistant", content=content)
                if calls:
                    assistant_msg.tool_calls = calls
                self._history.append(assistant_msg)
                if content:
                    last_content = content
                for call in calls:
                    fn = call.get("function", {})
                    name = fn.get("name", "")
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    result_text, ok, detail = self._invoke(name, args)
                    self._history.append(
                        Message(role="tool", content=result_text,
                                tool_call_id=call.get("id"), name=name)
                    )
                    if self.verbose:
                        flag = "✓" if ok else "✗"
                        print(f"    {flag} {name}{_brief(args)}（收尾回合）")
            except Exception as exc:  # noqa: BLE001 —— 收尾回合失败不崩整条链
                self.trace.errors.append(f"收尾回合失败: {type(exc).__name__}: {exc}")

        if stage.confirm_after:
            ci = ConfirmInterrupt(stage.name, last_content)
            approved = self.on_confirm(ci)
            if not approved:
                raise ConfirmInterrupt(stage.name, "用户在确认点拒绝了当前结果，需要修正后重来。")
            self._history.append(Message(role="user", content="用户已确认该阶段结果，请继续下一阶段。"))

        self.trace.stages.append({"stage": stage.name, "turns": turn + 1, "summary": last_content[:500]})
        return last_content

    def _invoke(self, name: str, args: dict) -> tuple[str, bool, str]:
        # v24 阶段白名单硬校验：阶段外工具一律拒绝（回灌 LLM 而非执行）。
        allowed = getattr(self, "_current_allowed", None)
        if allowed is not None and name not in allowed:
            detail = (f"工具 {name} 不属于当前阶段（允许：{', '.join(sorted(allowed))}）"
                      f"——阶段外工具禁止调用。若要改原理图请按阶段流程回退/走同步路径。")
            self.trace.record_tool(name, args, False, detail)
            self.trace.errors.append(f"阶段外工具被拒: {name}")
            return json.dumps({"ok": False, "error": detail}, ensure_ascii=False), False, detail
        tool = self.tools.get(name)
        if not tool:
            detail = f"未知工具 {name}"
            self.trace.record_tool(name, args, False, detail)
            return json.dumps({"ok": False, "error": detail}, ensure_ascii=False), False, detail
        try:
            result = tool.run(**args)
            ok = bool(result.get("ok", True)) if isinstance(result, dict) else True
            # v24 修③（555 第 9 跑：run_rule_scan 返回 {"ok": False, "error": "没有网表：
            # 先调用 eda_export_netlist…"} 但 detail 为空 → trace 记录丢失错误原因，
            # LLM 也看不到补救指引）。detail 为空时回退读 error / message / note。
            detail = ""
            if isinstance(result, dict):
                detail = str(result.get("detail") or result.get("error")
                             or result.get("message") or result.get("note") or "")
            self.trace.record_tool(name, args, ok, detail)
            return json.dumps(result, ensure_ascii=False, default=str), ok, detail
        except Exception as exc:  # noqa: BLE001 —— 工具异常必须回灌给 LLM 而不是崩溃
            detail = f"{type(exc).__name__}: {exc}"
            self.trace.record_tool(name, args, False, detail)
            self.trace.errors.append(f"{name}: {detail}")
            return json.dumps({"ok": False, "error": detail}, ensure_ascii=False), False, detail

    # ---------- 全流程 ----------
    def run(self, wish: str) -> Trace:
        """从一句话跑完整链路。遇确认点会回调 on_confirm。"""
        for stage in self.stages:
            if self.verbose:
                print(f"\n=== [{stage.name}] {stage.instruction.splitlines()[0]} ===")
            self.run_stage(stage, wish)
        return self.trace


class ToolDef:
    """一个可被 LLM 调用的工具定义。"""

    def __init__(
        self,
        name: str,
        description: str,
        parameters: dict[str, Any],
        handler: Callable[..., Any],
    ):
        self.name = name
        self.description = description
        self.parameters = parameters
        self.handler = handler

    def openai_schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def run(self, **kwargs: Any) -> Any:
        return self.handler(**kwargs)


def _brief(args: dict, limit: int = 60) -> str:
    if not args:
        return "()"
    s = ", ".join(f"{k}={v!r}" for k, v in args.items())
    return f"({s[:limit]}{'…' if len(s) > limit else ''})"
