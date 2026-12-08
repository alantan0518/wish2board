"""工具层：eda.*（CLI 封装）/ lib.*（器件实查+幻觉防护）/ write.*（回写动作）/ session（工程上下文）。"""

from __future__ import annotations

from .eda import CLIDetect, EDAClient, EDAError
from .lib import Component, ComponentLibrary
from .session import BoardSession
from .write import EdaWriter, WriteError

__all__ = [
    "CLIDetect", "EDAClient", "EDAError",
    "Component", "ComponentLibrary",
    "BoardSession", "EdaWriter", "WriteError",
]
