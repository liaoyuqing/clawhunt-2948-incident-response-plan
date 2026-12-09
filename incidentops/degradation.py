"""降级策略矩阵与降级判定。

三类依赖必须覆盖：AI 工具、短信通道、Redis。
每条降级策略说明：触发条件、关闭/开启的开关、受影响功能、不受影响的主流程、
恢复后的回切动作、降级生效判据。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

# 依赖类别标识
DEP_AI = "ai_tool"
DEP_SMS = "sms_channel"
DEP_REDIS = "redis"


@dataclass(frozen=True)
class DegradationRule:
    """一条降级策略。"""

    dependency: str
    dependency_name: str
    trigger: str
    action: str
    switch: str
    degraded_features: List[str]
    unaffected_flows: List[str]
    fallback: str
    rollback: str
    verify: str
    component_rto_minutes: int = 30


@dataclass(frozen=True)
class DegradationState:
    """某个依赖当前的降级状态。"""

    dependency: str
    available: bool
    degraded: bool
    reason: str
    detail: str = ""
    switched_at: Optional[str] = None

    @property
    def mode(self) -> str:
        if not self.available:
            return "unavailable"
        if self.degraded:
            return "degraded"
        return "normal"


#: 降级策略矩阵（唯一事实源，文档与判定脚本共用）
RULES: List[DegradationRule] = [
    DegradationRule(
        dependency=DEP_AI,
        dependency_name="AI 工具",
        trigger="AI 模型服务连续 3 次调用超时或返回 5xx，健康探针 2/3 失败",
        action="工作台与小程序隐藏 AI 助手入口，展示提示文案「AI 助手暂不可用」，不发起模型请求",
        switch="FEATURE_AI_ASSISTANT_ENABLED=0（按环境变量降级，无需重新发布）",
        degraded_features=["AI 摘要生成", "AI 知识库问答", "AI 商机推荐"],
        unaffected_flows=["会员档案维护", "活动报名与签到", "商机流转与跟进", "SOP 工作台执行"],
        fallback="保留人工录入入口，AI 生成结果字段留空并标注「待人工补充」",
        rollback="探针连续 3 次成功且错误率回落至 1% 以下后，置 FEATURE_AI_ASSISTANT_ENABLED=1 并抽样复核 10 条结果",
        verify="入口隐藏且不产生模型调用请求；主流程冒烟用例全部通过",
    ),
    DegradationRule(
        dependency=DEP_SMS,
        dependency_name="短信通道",
        trigger="短信网关连续 3 次发送失败或超时，通道健康检查失败率超过 50%",
        action="延后非关键短信通知并入队重试；关键验证类短信切换备用验证方式",
        switch="SMS_CHANNEL_ENABLED=0 + 启用备用验证通道（邮件验证）",
        degraded_features=["非关键营销短信", "非紧急进度提醒", "批量通知"],
        unaffected_flows=["会员账号注册与登录", "关键身份验证（切换备用方式）", "活动报名提交", "商机提交与流转"],
        fallback="备用验证方式：邮箱验证码 + 后台人工核验；短信任务进入重试队列，最多保留 24 小时",
        rollback="备用通道稳定运行 30 分钟后恢复短信主通道，先回放积压队列再切回",
        verify="关键流程不因短信不可用而中断；非关键短信进入延迟队列且可观测",
    ),
    DegradationRule(
        dependency=DEP_REDIS,
        dependency_name="Redis",
        trigger="Redis 连接失败率超过 80%，或健康探针 PING 连续 3 次超时",
        action="关闭缓存读写，改为数据库直读，并开启限流（保护数据库）",
        switch="CACHE_ENABLED=0 + RATE_LIMIT_ENABLED=1",
        degraded_features=["热点数据缓存加速", "会话写入缓存", "分布式锁", "计数器类实时统计"],
        unaffected_flows=["会员档案增删改查", "活动报名与名单核对", "商机流转与审批", "SOP 工作台读写", "知识库检索（改为数据库直读）"],
        fallback="数据库直读 + 应用层限流；限流阈值取缓存命中前的默认配额，超出返回「系统繁忙，请稍后重试」并提示重试间隔",
        rollback="Redis 恢复后先预热热点键，确认命中率回升且数据库 QPS 回落到基线，再置 CACHE_ENABLED=1",
        verify="缓存读路径全部落到数据库；写路径无失败；限流生效且主流程冒烟用例全部通过",
    ),
]

RULES_BY_DEPENDENCY: Dict[str, DegradationRule] = {r.dependency: r for r in RULES}


def get_rule(dependency: str) -> DegradationRule:
    """按依赖标识取降级规则，未知依赖抛 KeyError。"""
    return RULES_BY_DEPENDENCY[dependency]


def list_dependencies() -> List[str]:
    """返回已覆盖的依赖标识列表。"""
    return [r.dependency for r in RULES]


def evaluate(dependency: str, available: bool, reason: str = "", detail: str = "") -> DegradationState:
    """依据依赖可用性给出降级状态。

    依赖不可用 => 立即进入降级（unavailable）；
    依赖可用 => 正常态（normal），不自动回切，避免抖动。
    """
    if dependency not in RULES_BY_DEPENDENCY:
        raise KeyError("未登记的依赖类别: {0}".format(dependency))
    if not available:
        return DegradationState(
            dependency=dependency,
            available=False,
            degraded=True,
            reason=reason or "依赖不可用",
            detail=detail,
        )
    return DegradationState(
        dependency=dependency,
        available=True,
        degraded=False,
        reason=reason or "依赖正常",
        detail=detail,
    )


def degraded_dependencies(states: List[DegradationState]) -> List[str]:
    """从状态列表里筛出处于降级的依赖标识。"""
    return [s.dependency for s in states if s.degraded]
