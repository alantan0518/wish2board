"""LLM Provider 抽象层。

统一走 OpenAI-compatible 协议（chat/completions + tools）。
关键事实：DeepSeek / 阿里云百炼 / 智谱 GLM / 月之暗面 Kimi / OpenAI 均提供
OpenAI-compatible 端点 → 抽象成本极低，这正是"独立 Agent"相比"宿主 Skill"
的战略优势：只有自接 API 才能完成官方要求的跨厂商横测拿兼容性加分。

零第三方 HTTP 依赖：直接用标准库 urllib，避免评审环境缺包。

⚠️ 安全：API Key 只从环境变量/凭据存储读，绝不写进工程文件或提交。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..config import Config


@dataclass
class ProviderSpec:
    """一家模型厂商的接入规格。"""

    name: str                 # 内部标识，如 "deepseek"
    vendor: str               # 写进兼容性矩阵的厂商名，如 "DeepSeek"
    base_url: str             # OpenAI-compatible 根地址
    model: str                # 模型名 + 版本（官方要求注明版本）
    api_key: str | None = None
    supports_tools: bool = True
    timeout: int = 180
    extra_headers: dict[str, str] = field(default_factory=dict)


# 内置已知厂商的 base_url 与默认模型（可被配置文件/环境变量覆盖）。
# 官方要求"注明模型名称及版本"，这里 model 仅作占位，实测时应锁定具体版本。
KNOWN_PROVIDERS: dict[str, dict[str, str]] = {
    "deepseek": {"vendor": "DeepSeek", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    "dashscope": {"vendor": "阿里云（通义千问）", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-max"},
    "zhipu": {"vendor": "智谱AI（GLM）", "base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-4-plus"},
    "moonshot": {"vendor": "月之暗面（Kimi）", "base_url": "https://api.moonshot.cn/v1", "model": "moonshot-v1-32k"},
    "openai": {"vendor": "OpenAI", "base_url": "https://api.openai.com/v1", "model": "gpt-4o"},
    "anthropic": {"vendor": "Anthropic", "base_url": "https://api.anthropic.com/v1", "model": "claude-3-5-sonnet"},
}


class LLMError(RuntimeError):
    pass


def build_providers(cfg: Config) -> dict[str, ProviderSpec]:
    """从配置 + 内置默认构造可用 Provider 表。"""
    specs: dict[str, ProviderSpec] = {}
    for name, known in KNOWN_PROVIDERS.items():
        entry = cfg.providers.get(name, {})
        specs[name] = ProviderSpec(
            name=name,
            vendor=entry.get("vendor", known["vendor"]),
            base_url=entry.get("base_url", known["base_url"]).rstrip("/"),
            model=entry.get("model", known["model"]),
            api_key=cfg.api_key(name),
            supports_tools=entry.get("supports_tools", True),
        )
    # 允许配置里出现内置表之外的自定义/本地 provider（如 ollama / vllm）
    for name, entry in cfg.providers.items():
        if name in specs:
            continue
        specs[name] = ProviderSpec(
            name=name,
            vendor=entry.get("vendor", name),
            base_url=entry.get("base_url", "http://localhost:11434/v1").rstrip("/"),
            model=entry.get("model", ""),
            api_key=cfg.api_key(name),
            supports_tools=entry.get("supports_tools", True),
        )
    return specs


@dataclass
class Message:
    role: str                              # system / user / assistant / tool
    content: str = ""
    tool_calls: list[dict] | None = None   # assistant 发起的工具调用
    tool_call_id: str | None = None        # tool 角色对应的调用 id
    name: str | None = None


class Provider:
    """单个厂商的 OpenAI-compatible 客户端。"""

    def __init__(self, spec: ProviderSpec):
        self.spec = spec

    # ---- 底层 chat ----
    def chat(
        self,
        messages: Iterable[Message],
        tools: list[dict] | None = None,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        if not self.spec.api_key and self.spec.name not in ("ollama",):
            raise LLMError(
                f"Provider '{self.spec.vendor}' 缺少 API Key。"
                f"请设置环境变量 WISH2BOARD_{self.spec.name.upper()}_API_KEY，"
                f"或在 ~/.wish2board/config.json 的 providers.{self.spec.name} 配置。"
            )
        payload: dict[str, Any] = {
            "model": self.spec.model,
            "messages": [_msg_to_dict(m) for m in messages],
            "temperature": temperature,
        }
        if tools and self.spec.supports_tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        url = f"{self.spec.base_url}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.spec.api_key}",
            **self.spec.extra_headers,
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.spec.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")
            raise LLMError(f"{self.spec.vendor} HTTP {e.code}: {detail}") from e
        except urllib.error.URLError as e:
            raise LLMError(f"{self.spec.vendor} 连接失败: {e.reason}") from e

        choice = body.get("choices", [{}])[0]
        msg = choice.get("message", {})
        return {
            "content": msg.get("content", ""),
            "tool_calls": msg.get("tool_calls") or [],
            "usage": body.get("usage", {}),
            "raw": body,
        }

    def label(self) -> str:
        return f"{self.spec.vendor} / {self.spec.model}"


def _msg_to_dict(m: Message) -> dict[str, Any]:
    d: dict[str, Any] = {"role": m.role}
    if m.content:
        d["content"] = m.content
    if m.tool_calls:
        d["tool_calls"] = m.tool_calls
    if m.tool_call_id:
        d["tool_call_id"] = m.tool_call_id
    if m.name:
        d["name"] = m.name
    return d


def select_provider(cfg: Config, name: str | None = None) -> Provider:
    """按名字（或默认）选出 Provider 实例。"""
    specs = build_providers(cfg)
    key = name or cfg.default_provider
    if key not in specs:
        raise LLMError(f"未知 Provider '{key}'；可用：{', '.join(specs)}")
    return Provider(specs[key])
