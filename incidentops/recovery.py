"""恢复判据评估。

判据来自工单：冒烟用例全部通过 + 5xx 错误率 < 1% + 持续 15 分钟。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from .models import RecoveryCriteria


@dataclass(frozen=True)
class SmokeResult:
    """冒烟用例执行结果。"""

    name: str
    passed: bool
    detail: str = ""


@dataclass(frozen=True)
class RecoveryEvaluation:
    """一次恢复判据评估的结论。"""

    criteria: RecoveryCriteria
    smoke_results: List[SmokeResult]
    component_rto_minutes: Optional[int] = None
    site_rto_minutes: Optional[int] = None

    @property
    def passed(self) -> bool:
        return self.criteria.passed

    @property
    def failed_items(self) -> List[str]:
        return self.criteria.failures()

    def summary(self) -> str:
        if self.passed:
            return "恢复判据全部满足，可以关闭预案并解除对外公告"
        return "恢复判据未满足: " + "; ".join(self.failed_items)
