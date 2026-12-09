
"""预案启动记录表。

每次启动预案填写一行：场景、启动时间、启动角色、关键动作、通报发送记录、
解除时间、恢复判据结论、事后复盘编号。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from .models import Scenario

#: 记录表列定义（与文档中的表头一致）
COLUMNS: List[str] = [
    "记录编号",
    "场景编号",
    "影响范围",
    "启动时间",
    "启动角色",
    "前 15 分钟关键动作",
    "对内通报时间",
    "对外通报时间",
    "降级动作",
    "解除时间",
    "恢复判据结论",
    "复盘任务编号",
]


@dataclass
class IncidentRecord:
    """一次预案启动的记录行。"""

    record_id: str
    scenario_code: str
    impact_scope: str
    started_at: str
    started_by: str
    key_actions: str
    internal_notice_at: str = ""
    external_notice_at: str = ""
    degradation_action: str = ""
    closed_at: str = ""
    recovery_verdict: str = ""
    postmortem_id: str = ""

    def row(self) -> List[str]:
        return [
            self.record_id,
            self.scenario_code,
            self.impact_scope,
            self.started_at,
            self.started_by,
            self.key_actions,
            self.internal_notice_at,
            self.external_notice_at,
            self.degradation_action,
            self.closed_at,
            self.recovery_verdict,
            self.postmortem_id,
        ]


@dataclass
class IncidentLog:
    """预案启动记录表：可追加、可导出 Markdown 表格。"""

    records: List[IncidentRecord] = field(default_factory=list)

    def append(self, record: IncidentRecord) -> None:
        self.records.append(record)

    def next_id(self) -> str:
        return "INC-{0:04d}".format(len(self.records) + 1)

    def to_markdown(self) -> str:
        head = "| " + " | ".join(COLUMNS) + " |"
        sep = "| " + " | ".join(["---"] * len(COLUMNS)) + " |"
        rows = [head, sep]
        for r in self.records:
            rows.append("| " + " | ".join(r.row()) + " |")
        if not self.records:
            rows.append("| " + " | ".join(["（暂无记录）"] + [""] * (len(COLUMNS) - 1)) + " |")
        return "\n".join(rows)

    def blank_record(self, scenario: Scenario, started_at: str, started_by: str) -> IncidentRecord:
        """按场景生成一条待填写的记录行。"""
        return IncidentRecord(
            record_id=self.next_id(),
            scenario_code=scenario.code,
            impact_scope=scenario.impact_scope,
            started_at=started_at,
            started_by=started_by,
            key_actions="",
        )
