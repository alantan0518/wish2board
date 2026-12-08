"""全局配置：路径、Provider 配置、EDA 客户端探测结果。

配置文件查找顺序（后者覆盖前者）：
    1. 内置默认值
    2. $WISH2BOARD_CONFIG 指向的 JSON
    3. ~/.wish2board/config.json
    4. 环境变量 WISH2BOARD_*

用 JSON 而非 TOML：tomllib 需 Python 3.11+，我们要支持 3.10。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CONFIG_DIR = Path(os.environ.get("WISH2BOARD_HOME", Path.home() / ".wish2board"))
DEFAULT_CONFIG_PATH = CONFIG_DIR / "config.json"

# 官方 CLI Skill 明确说明：Source API 写入是异步生效的，
# 网表 / DRC / 区域查询等接口异步刷新，通常需等待约 1 秒。
# 我们把屏障时间设为略大于 1 秒，避免把旧快照当成写入失败。
SOURCE_API_BARRIER_SECONDS = 1.2

# 收敛控制器上限：超过即诚实报告 + 求助用户，不假装成功
MAX_CONVERGE_ROUNDS = 8

# 案例范围纪律：只做 2 层、<=50 器件的开发板类窄域，保证 DRC 清零可控
CASE_MAX_COMPONENTS = 50
CASE_MAX_LAYERS = 2


@dataclass
class Config:
    """运行时配置。"""

    # ---- EDA ----
    eda_executable: str | None = None          # lceda-pro / easyeda-pro 完整路径；None = 自动探测
    eda_timeout_seconds: int = 900             # 官方文档：autorouting 上限 900s
    eda_min_version: str = "4.1.118"           # 画布一致性等待屏障需要；CLI 本身 4.1.70+

    # ---- 工作目录 ----
    workspace_dir: Path = Path("./wish2board-workspace")

    # ---- LLM Provider ----
    providers: dict[str, dict[str, Any]] = field(default_factory=dict)
    default_provider: str = "deepseek"

    # ---- 器件白名单（幻觉防护）----
    component_whitelist: Path | None = None

    # ---- 规则库 ----
    rules_path: Path | None = None

    @classmethod
    def load(cls, path: str | os.PathLike[str] | None = None) -> "Config":
        """按查找顺序加载配置。"""
        cfg = cls()

        candidates: list[Path] = []
        env_path = os.environ.get("WISH2BOARD_CONFIG")
        if env_path:
            candidates.append(Path(env_path))
        candidates.append(DEFAULT_CONFIG_PATH)
        if path:
            candidates.append(Path(path))

        for candidate in candidates:
            if candidate and candidate.is_file():
                try:
                    data = json.loads(candidate.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                cfg._apply(data)

        cfg._apply_env()
        return cfg

    def _apply(self, data: dict[str, Any]) -> None:
        if "eda_executable" in data:
            self.eda_executable = data["eda_executable"]
        if "eda_timeout_seconds" in data:
            self.eda_timeout_seconds = int(data["eda_timeout_seconds"])
        if "workspace_dir" in data:
            self.workspace_dir = Path(data["workspace_dir"]).expanduser()
        if "providers" in data and isinstance(data["providers"], dict):
            self.providers.update(data["providers"])
        if "default_provider" in data:
            self.default_provider = data["default_provider"]
        if "component_whitelist" in data:
            self.component_whitelist = Path(data["component_whitelist"]).expanduser()
        if "rules_path" in data:
            self.rules_path = Path(data["rules_path"]).expanduser()

    def _apply_env(self) -> None:
        """环境变量覆盖。Provider 密钥只从环境变量读，绝不写进工程文件或提交。"""
        if exe := os.environ.get("WISH2BOARD_EDA_EXE"):
            self.eda_executable = exe
        if ws := os.environ.get("WISH2BOARD_WORKSPACE"):
            self.workspace_dir = Path(ws).expanduser()
        if default := os.environ.get("WISH2BOARD_PROVIDER"):
            self.default_provider = default

        # WISH2BOARD_<NAME>_API_KEY / _BASE_URL / _MODEL 形式的 Provider 声明
        for key, value in os.environ.items():
            if not key.startswith("WISH2BOARD_") or not key.endswith("_API_KEY"):
                continue
            name = key[len("WISH2BOARD_"):-len("_API_KEY")].lower()
            entry = self.providers.setdefault(name, {})
            entry["api_key_env"] = key
            entry.setdefault("base_url", os.environ.get(f"WISH2BOARD_{name.upper()}_BASE_URL", ""))
            entry.setdefault("model", os.environ.get(f"WISH2BOARD_{name.upper()}_MODEL", ""))

    def api_key(self, name: str) -> str | None:
        """取 Provider 密钥。只从环境变量或凭据存储读，不落盘到工程。"""
        entry = self.providers.get(name, {})
        env_name = entry.get("api_key_env")
        if env_name:
            return os.environ.get(env_name)
        # 约定式回退：<NAME>_API_KEY
        return os.environ.get(f"{name.upper()}_API_KEY")

    def ensure_dirs(self) -> None:
        self.workspace_dir.mkdir(parents=True, exist_ok=True)


def rules_search_paths(cfg: Config) -> list[Path]:
    """规则库 YAML 的查找顺序。"""
    here = Path(__file__).resolve().parent
    paths: list[Path] = []
    if cfg.rules_path:
        paths.append(Path(cfg.rules_path))
    paths += [
        here / "rules.yaml",
        here.parent / "rules" / "rules_v1.yaml",
        here.parent.parent / "rules" / "rules_v1.yaml",
    ]
    return paths
