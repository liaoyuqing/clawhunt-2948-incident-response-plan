"""RTO / RPO 目标与达成评估。

目标来自工单：整站 RTO 2 小时、单组件 30 分钟、RPO 不超过 15 分钟。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

RTO_SITE_MINUTES = 120
RTO_COMPONENT_MINUTES = 30
RPO_MINUTES = 15


@dataclass(frozen=True)
class Target:
    """一条恢复目标。"""

    key: str
    name: str
    limit_minutes: int
    scope: str
    description: str


TARGETS: List[Target] = [
    Target(
        key="site_rto",
        name="整站 RTO",
        limit_minutes=RTO_SITE_MINUTES,
        scope="整站",
        description="整站从中断判定成立到恢复对外服务的目标时长",
    ),
    Target(
        key="component_rto",
        name="单组件 RTO",
        limit_minutes=RTO_COMPONENT_MINUTES,
        scope="单组件",
        description="单个故障组件在 30 分钟内恢复，或在 30 分钟内完成降级切换",
    ),
    Target(
        key="rpo",
        name="RPO",
        limit_minutes=RPO_MINUTES,
        scope="数据",
        description="可接受的最大数据丢失窗口，超过即触发数据核对与补录流程",
    ),
]

TARGETS_BY_KEY = {t.key: t for t in TARGETS}


@dataclass(frozen=True)
class TargetAssessment:
    """单个目标的达成评估。"""

    key: str
    limit_minutes: int
    actual_minutes: Optional[int]
    degraded_accepted: bool = False

    @property
    def met(self) -> bool:
        if self.actual_minutes is None:
            return False
        return self.actual_minutes <= self.limit_minutes

    def note(self) -> str:
        if self.actual_minutes is None:
            return "未评估"
        if self.met:
            return "达成"
        if self.degraded_accepted:
            return "超出时限，但已在时限内完成降级切换，视为单组件目标达成"
        return "未达成"


def assess(key: str, actual_minutes: Optional[int], degraded_accepted: bool = False) -> TargetAssessment:
    """评估单个恢复目标是否达成。"""
    if key not in TARGETS_BY_KEY:
        raise KeyError("未登记的恢复目标: {0}".format(key))
    return TargetAssessment(
        key=key,
        limit_minutes=TARGETS_BY_KEY[key].limit_minutes,
        actual_minutes=actual_minutes,
        degraded_accepted=degraded_accepted,
    )
