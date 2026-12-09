#!/usr/bin/env python3
"""把降级策略表、通报模板、演练记录与 RTO/RPO 目标分别渲染成交付文档。

用法：
  python scripts/render_docs.py

退出码：0 = 全部文档已写出；1 = 有文档写出失败。
"""
from __future__ import annotations

import json
import os
import sys
from typing import List, Optional

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from incidentops import degradation, render  # noqa: E402
from incidentops.notify import CHANNEL_NOTES, TEMPLATE_VARIABLES  # noqa: E402
from incidentops.scenarios import SCENARIOS  # noqa: E402


def _write(path: str, text: str) -> None:
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    print("已写出 {0}（{1} 字符）".format(path, len(text)))


def render_degradation_doc() -> str:
    out: List[str] = []
    out.append("# 降级策略表")
    out.append("")
    out.append("覆盖三类依赖：AI 工具、短信通道、Redis。每条策略说明触发条件、降级动作、开关、受影响功能、不受影响的主流程、替代方案、回切动作与降级生效判据。")
    out.append("")
    out.append("## 总览")
    out.append("")
    out.append("| 依赖类别 | 降级动作 | 开关 | 单组件 RTO |")
    out.append("| --- | --- | --- | --- |")
    for rule in degradation.RULES:
        out.append("| {0} | {1} | {2} | {3} 分钟 |".format(
            rule.dependency_name, rule.action, rule.switch, rule.component_rto_minutes
        ))
    out.append("")
    out.append("## 明细")
    out.append("")
    for rule in degradation.RULES:
        out.append("### {0}".format(rule.dependency_name))
        out.append("")
        out.append("| 项 | 内容 |")
        out.append("| --- | --- |")
        out.append("| 依赖标识 | {0} |".format(rule.dependency))
        out.append("| 触发条件 | {0} |".format(rule.trigger))
        out.append("| 降级动作 | {0} |".format(rule.action))
        out.append("| 开关 | {0} |".format(rule.switch))
        out.append("| 受影响功能 | {0} |".format("；".join(rule.degraded_features)))
        out.append("| 不受影响的主流程 | {0} |".format("；".join(rule.unaffected_flows)))
        out.append("| 替代方案 | {0} |".format(rule.fallback))
        out.append("| 回切动作 | {0} |".format(rule.rollback))
        out.append("| 降级生效判据 | {0} |".format(rule.verify))
        out.append("")
    return "\n".join(out)


def render_notice_doc() -> str:
    out: List[str] = []
    out.append("# 对内与对外通报模板")
    out.append("")
    out.append("模板正文只写角色与占位符，不含任何真实名称或联系方式。")
    out.append("")
    out.append("## 渠道说明")
    out.append("")
    for note in CHANNEL_NOTES:
        out.append("- {0}".format(note))
    out.append("")
    out.append("## 模板变量")
    out.append("")
    out.append("、".join(TEMPLATE_VARIABLES))
    out.append("")
    for sc in SCENARIOS:
        out.append("## 场景 {0}：{1}".format(sc.code, sc.title))
        out.append("")
        out.append("### 对内通报")
        out.append("")
        out.append("| 渠道 | 阶段 | 模板正文 |")
        out.append("| --- | --- | --- |")
        for n in sc.internal_notices:
            out.append("| {0} | {1} | {2} |".format(n.channel, n.phase, n.body))
        out.append("")
        out.append("### 对外通报")
        out.append("")
        out.append("| 渠道 | 阶段 | 模板正文 |")
        out.append("| --- | --- | --- |")
        for n in sc.external_notices:
            out.append("| {0} | {1} | {2} |".format(n.channel, n.phase, n.body))
        out.append("")
    return "\n".join(out)


def render_drill_doc() -> str:
    path = os.path.join(REPO_ROOT, "docs", "checks", "redis-drill.json")
    if not os.path.exists(path):
        return "# Redis 不可用场景 · 本地演练记录\n\n演练摘要缺失，请先运行 scripts/redis_drill.py。\n"
    with open(path, "r", encoding="utf-8") as fh:
        drill = json.load(fh)
    out: List[str] = []
    out.append("# Redis 不可用场景 · 本地演练记录")
    out.append("")
    out.append("演练环境：本地启动 Redis 协议桩（仅实现 PING / ECHO / SET / GET / DEL / SETEX / QUIT），绑定本机回环地址的随机空闲端口；随后关闭桩的监听套接字制造真实不可用。降级后的数据库直读路径使用本地 SQLite，表结构沿用统一技术约定的业务表字段。全程不连接外部服务，不需要账号或密钥。")
    out.append("")
    out.append("## 演练结论")
    out.append("")
    out.append("| 项 | 值 |")
    out.append("| --- | --- |")
    out.append("| 场景 | {0} |".format(drill["scenario"]))
    out.append("| 依赖 | {0} |".format(drill["dependency"]))
    out.append("| 断言总数 | {0} |".format(drill["assertion_total"]))
    out.append("| 通过 | {0} |".format(drill["assertion_passed"]))
    out.append("| 失败 | {0} |".format(drill["assertion_failed"]))
    out.append("| 降级生效耗时 | {0:.3f} 毫秒 |".format(drill["degrade_effective_ms"]))
    out.append("| 演练总耗时 | {0:.3f} 毫秒 |".format(drill["total_ms"]))
    out.append("| 结论 | {0} |".format(drill["result"]))
    out.append("")
    out.append("## 断言明细")
    out.append("")
    out.append("| 断言 | 期望值 | 实测值 | 结果 |")
    out.append("| --- | --- | --- | --- |")
    for a in drill["assertions"]:
        out.append("| {0} | {1} | {2} | {3} |".format(
            a["assertion"], a["expected"], a["actual"], a["result"]
        ))
    out.append("")
    out.append("## 各阶段耗时")
    out.append("")
    out.append("| 阶段 | 耗时 |")
    out.append("| --- | --- |")
    for s in drill["stages"]:
        out.append("| {0} | {1:.3f} 毫秒 |".format(s["name"], s["elapsed_ms"]))
    out.append("")
    out.append("机器可读日志：docs/checks/redis-drill.log；摘要：docs/checks/redis-drill.json。")
    out.append("")
    return "\n".join(out)


def main(argv: Optional[List[str]] = None) -> int:
    docs = os.path.join(REPO_ROOT, "docs", "runbooks")
    targets = [
        (os.path.join(docs, "degradation-strategy.md"), render_degradation_doc()),
        (os.path.join(docs, "notification-templates.md"), render_notice_doc()),
        (os.path.join(docs, "redis-unavailable-drill.md"), render_drill_doc()),
        (os.path.join(docs, "rto-rpo-targets.md"), render.render_rto()),
    ]
    failed = []
    for path, text in targets:
        try:
            _write(path, text)
        except OSError as exc:
            failed.append(path)
            print("写出失败 {0}: {1}".format(path, exc))
    if failed:
        return 1
    print("全部文档写出完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
