"""收敛控制器：校验 → 根因聚类 → 修复 → 重跑，直到 CLEAN 或诚实放弃。"""

from __future__ import annotations

from .controller import (
    ConvergenceController,
    ConvergeResult,
    FixFn,
    Round,
    State,
)

__all__ = ["ConvergenceController", "ConvergeResult", "FixFn", "Round", "State"]
