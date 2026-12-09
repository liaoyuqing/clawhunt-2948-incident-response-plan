"""服务中断应急预案的数据模型。

本模块只描述结构，不含判定逻辑，便于测试、演练脚本与文档渲染复用同一份事实源。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


@dataclass(frozen=True)
class Criterion:
    """判定标准的一条：告警来源 + 成立条件 + 阈值。"""

    source: str
    condition: str
    threshold: str


@dataclass(frozen=True)
class Role:
    """启动角色：角色位与职责，联系方式写为通讯录槽位。"""

    role: str
    duty: str
    contact_slot: str


@dataclass(frozen=True)
class Action:
    """前 15 分钟动作清单的一条。"""

    window: str
    owner: str
    action: str
    command: str = ""


@dataclass(frozen=True)
class RecoveryStep:
    """恢复步骤的一条（命令级）。"""

    order: int
    owner: str
    action: str
    command: str = ""
    expect: str = ""


@dataclass(frozen=True)
class Notice:
    """通报模板：渠道 + 阶段 + 正文（正文只含角色与模板变量）。"""

    channel: str
    phase: str
    body: str


@dataclass(frozen=True)
class RecoveryCriteria:
    """恢复判据：冒烟用例 + 5xx 错误率 + 持续观察时长。"""

    smoke_total: int
    smoke_passed: int
    error_rate_5xx_percent: float
    observation_minutes: int
    smoke_required: Optional[int] = None
    error_rate_limit_percent: float = 1.0
    observation_required_minutes: int = 15

    @property
    def smoke_ok(self) -> bool:
        """冒烟用例必须全部通过；smoke_required 为 None 时按总数判定。"""
        required = self.smoke_total if self.smoke_required is None else self.smoke_required
        return self.smoke_passed >= required

    @property
    def error_rate_ok(self) -> bool:
        return self.error_rate_5xx_percent < self.error_rate_limit_percent

    @property
    def observation_ok(self) -> bool:
        return self.observation_minutes >= self.observation_required_minutes

    @property
    def passed(self) -> bool:
        return self.smoke_ok and self.error_rate_ok and self.observation_ok

    def failures(self) -> List[str]:
        out: List[str] = []
        if not self.smoke_ok:
            out.append(
                "冒烟用例未全部通过：{0}/{1}".format(self.smoke_passed, self.smoke_total)
            )
        if not self.error_rate_ok:
            out.append(
                "5xx 错误率 {0}% 未低于 {1}%".format(
                    self.error_rate_5xx_percent, self.error_rate_limit_percent
                )
            )
        if not self.observation_ok:
            out.append(
                "持续观察 {0} 分钟未达到 {1} 分钟".format(
                    self.observation_minutes, self.observation_required_minutes
                )
            )
        return out


@dataclass(frozen=True)
class Scenario:
    """一个服务中断场景，字段与预案文档的六段结构一一对应。"""

    code: str
    title: str
    impact_scope: str
    criteria: List[Criterion]
    roles: List[Role]
    first15: List[Action]
    recovery_steps: List[RecoveryStep]
    internal_notices: List[Notice]
    external_notices: List[Notice]
    recovery_criteria: RecoveryCriteria
    post_actions: List[str]
    rto_scope: str
    rto_target_minutes: int
