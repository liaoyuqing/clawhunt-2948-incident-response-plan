"""由事实源渲染 Markdown 交付文档。

渲染结果与 docs/ 下的静态文档同源：改事实源后重新渲染即可，
避免文档与代码漂移。
"""
from __future__ import annotations

from typing import List

from . import degradation, rto
from .checklist import COLUMNS as LOG_COLUMNS
from .models import Scenario
from .notify import CHANNEL_NOTES, TEMPLATE_VARIABLES
from .scenarios import SCENARIOS


def render_scenario(scenario: Scenario) -> str:
    """渲染单个场景的六段结构预案。"""
    out: List[str] = []
    out.append("## 场景 {0}：{1}".format(scenario.code, scenario.title))
    out.append("")
    out.append("**影响范围**：{0}".format(scenario.impact_scope))
    out.append("")
    out.append("**恢复目标归属**：{0} RTO {1} 分钟".format(scenario.rto_scope, scenario.rto_target_minutes))
    out.append("")
    out.append("### 1. 判定标准（告警或现象成立即启动预案）")
    out.append("")
    out.append("| 告警来源 | 成立条件 | 阈值 |")
    out.append("| --- | --- | --- |")
    for c in scenario.criteria:
        out.append("| {0} | {1} | {2} |".format(c.source, c.condition, c.threshold))
    out.append("")
    out.append("### 2. 启动角色")
    out.append("")
    out.append("| 角色 | 职责 | 联系方式 |")
    out.append("| --- | --- | --- |")
    for r in scenario.roles:
        out.append("| {0} | {1} | {2} |".format(r.role, r.duty, r.contact_slot))
    out.append("")
    out.append("### 3. 前 15 分钟动作清单（止血优先）")
    out.append("")
    out.append("| 时间窗 | 责任人 | 动作 | 命令/操作 |")
    out.append("| --- | --- | --- | --- |")
    for a in scenario.first15:
        out.append("| {0} | {1} | {2} | {3} |".format(a.window, a.owner, a.action, a.command))
    out.append("")
    out.append("### 4. 恢复步骤（命令级）")
    out.append("")
    out.append("| 序号 | 责任人 | 步骤 | 命令/操作 | 预期结果 |")
    out.append("| --- | --- | --- | --- | --- |")
    for s in scenario.recovery_steps:
        out.append("| {0} | {1} | {2} | {3} | {4} |".format(s.order, s.owner, s.action, s.command, s.expect))
    out.append("")
    out.append("### 5. 通报模板（对内与对外）")
    out.append("")
    out.append("**对内**")
    out.append("")
    out.append("| 渠道 | 阶段 | 模板正文 |")
    out.append("| --- | --- | --- |")
    for n in scenario.internal_notices:
        out.append("| {0} | {1} | {2} |".format(n.channel, n.phase, n.body))
    out.append("")
    out.append("**对外**")
    out.append("")
    out.append("| 渠道 | 阶段 | 模板正文 |")
    out.append("| --- | --- | --- |")
    for n in scenario.external_notices:
        out.append("| {0} | {1} | {2} |".format(n.channel, n.phase, n.body))
    out.append("")
    out.append("### 6. 恢复判据")
    out.append("")
    out.append("| 项 | 要求 | 目标值 |")
    out.append("| --- | --- | --- |")
    out.append("| 冒烟用例 | 全部通过 | {0}/{1} 通过".format(scenario.recovery_criteria.smoke_passed, scenario.recovery_criteria.smoke_total))
    out.append("| 5xx 错误率 | 低于阈值 | < {0}%".format(scenario.recovery_criteria.error_rate_limit_percent))
    out.append("| 持续观察 | 达标时长 | {0} 分钟".format(scenario.recovery_criteria.observation_required_minutes))
    out.append("")
    out.append("### 7. 事后动作（3 个工作日内复盘）")
    out.append("")
    for p in scenario.post_actions:
        out.append("- {0}".format(p))
    out.append("")
    return "\n".join(out)


def render_degradation() -> str:
    """渲染降级策略表。"""
    out: List[str] = []
    out.append("## 降级策略表")
    out.append("")
    out.append("覆盖依赖类别：AI 工具、短信通道、Redis。")
    out.append("")
    for rule in degradation.RULES:
        out.append("### {0}（{1}）".format(rule.dependency_name, rule.dependency))
        out.append("")
        out.append("| 项 | 内容 |")
        out.append("| --- | --- |")
        out.append("| 触发条件 | {0} |".format(rule.trigger))
        out.append("| 降级动作 | {0} |".format(rule.action))
        out.append("| 开关 | {0} |".format(rule.switch))
        out.append("| 受影响功能 | {0} |".format("；".join(rule.degraded_features)))
        out.append("| 不受影响的主流程 | {0} |".format("；".join(rule.unaffected_flows)))
        out.append("| 替代方案 | {0} |".format(rule.fallback))
        out.append("| 回切动作 | {0} |".format(rule.rollback))
        out.append("| 降级生效判据 | {0} |".format(rule.verify))
        out.append("| 单组件 RTO | {0} 分钟内恢复或完成降级 |".format(rule.component_rto_minutes))
        out.append("")
    return "\n".join(out)


def render_rto() -> str:
    """渲染 RTO / RPO 目标表。"""
    out: List[str] = []
    out.append("## RTO / RPO 目标")
    out.append("")
    out.append("| 目标 | 范围 | 目标值 | 说明 |")
    out.append("| --- | --- | --- | --- |")
    for t in rto.TARGETS:
        out.append("| {0} | {1} | {2} 分钟 | {3} |".format(t.name, t.scope, t.limit_minutes, t.description))
    out.append("")
    out.append("| 场景 | 归属 | 目标 |")
    out.append("| --- | --- | --- |")
    for s in SCENARIOS:
        out.append("| {0} {1} | {2} | {3} 分钟 |".format(s.code, s.title, s.rto_scope, s.rto_target_minutes))
    out.append("")
    return "\n".join(out)


def render_notice_guide() -> str:
    """渲染通报模板使用说明与变量清单。"""
    out: List[str] = []
    out.append("## 通报模板使用说明")
    out.append("")
    for c in CHANNEL_NOTES:
        out.append("- {0}".format(c))
    out.append("")
    out.append("模板变量清单：")
    out.append("")
    out.append("、".join(TEMPLATE_VARIABLES))
    out.append("")
    return "\n".join(out)


def render_log_table() -> str:
    """渲染预案启动记录表（空表模板）。"""
    out: List[str] = []
    out.append("## 预案启动记录表")
    out.append("")
    out.append("| " + " | ".join(LOG_COLUMNS) + " |")
    out.append("| " + " | ".join(["---"] * len(LOG_COLUMNS)) + " |")
    out.append("| " + " | ".join(["（示例行）", "S4", "缓存与会话写入不可用", "[开始时间]", "[故障指挥]", "关闭缓存、开启限流", "[对内通报时间]", "[对外通报时间]", "关闭缓存+限流", "[解除时间]", "判据全部满足", "[复盘任务编号]"]) + " |")
    out.append("")
    return "\n".join(out)


def render_all() -> str:
    """渲染完整应急预案文档。"""
    parts: List[str] = []
    parts.append("# 会员空间平台 · 服务中断应急预案")
    parts.append("")
    parts.append("适用场景：服务中断类故障。文档由 incidentops 包内的场景事实源渲染生成。")
    parts.append("")
    parts.append("## 目录")
    parts.append("")
    for s in SCENARIOS:
        parts.append("- 场景 {0}：{1}".format(s.code, s.title))
    parts.append("- 降级策略表")
    parts.append("- RTO / RPO 目标")
    parts.append("- 通报模板使用说明")
    parts.append("- 预案启动记录表")
    parts.append("")
    for s in SCENARIOS:
        parts.append(render_scenario(s))
    parts.append(render_degradation())
    parts.append(render_rto())
    parts.append(render_notice_guide())
    parts.append(render_log_table())
    return "\n".join(parts)
