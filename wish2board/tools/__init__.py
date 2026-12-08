"""工具层：eda.*（CLI 封装）/ lib.*（器件实查+幻觉防护）/ arch.* / report.*。"""

from __future__ import annotations

from .eda import CLIDetect, EDAClient, EDAError
from .lib import Component, ComponentLibrary

__all__ = ["CLIDetect", "EDAClient", "EDAError", "Component", "ComponentLibrary"]
