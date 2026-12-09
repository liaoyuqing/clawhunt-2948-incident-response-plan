"""命令行入口：降级判定、预案渲染、记录表导出。

用法：
  python -m incidentops.cli degrade --dependency redis --unavailable
  python -m incidentops.cli render --out docs/runbooks/incident-response-plan.md
  python -m incidentops.cli log-table --out docs/incident-log-table.md
  python -m incidentops.cli scenarios
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from . import degradation, render, rto
from .checklist import IncidentLog
from .scenarios import SCENARIOS


def _cmd_degrade(args: argparse.Namespace) -> int:
    """降级判定：输出依赖状态、降级动作与受影响/不受影响的主流程。"""
    available = not args.unavailable
    state = degradation.evaluate(args.dependency, available, reason=args.reason)
    rule = degradation.get_rule(args.dependency)
    payload = {
        "dependency": rule.dependency,
        "dependency_name": rule.dependency_name,
        "mode": state.mode,
        "available": state.available,
        "degraded": state.degraded,
        "trigger": rule.trigger,
        "action": rule.action,
        "switch": rule.switch,
        "degraded_features": rule.degraded_features,
        "unaffected_flows": rule.unaffected_flows,
        "fallback": rule.fallback,
        "rollback": rule.rollback,
        "verify": rule.verify,
        "component_rto_minutes": rule.component_rto_minutes,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print("依赖类别      : {0}（{1}）".format(rule.dependency_name, rule.dependency))
    print("当前模式      : {0}".format(state.mode))
    print("降级是否生效  : {0}".format("是" if state.degraded else "否"))
    print("触发条件      : {0}".format(rule.trigger))
    print("降级动作      : {0}".format(rule.action))
    print("开关          : {0}".format(rule.switch))
    print("受影响功能    : {0}".format("、".join(rule.degraded_features)))
    print("不受影响主流程: {0}".format("、".join(rule.unaffected_flows)))
    print("替代方案      : {0}".format(rule.fallback))
    print("回切动作      : {0}".format(rule.rollback))
    print("生效判据      : {0}".format(rule.verify))
    print("单组件 RTO    : {0} 分钟".format(rule.component_rto_minutes))
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    """把完整预案渲染成 Markdown。"""
    text = render.render_all()
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print("已写出 {0}，字符数 {1}".format(args.out, len(text)))
    else:
        print(text)
    return 0


def _cmd_log_table(args: argparse.Namespace) -> int:
    """导出预案启动记录表。"""
    log = IncidentLog()
    text = log.to_markdown()
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print("已写出 {0}".format(args.out))
    else:
        print(text)
    return 0


def _cmd_scenarios(args: argparse.Namespace) -> int:
    """列出场景与其恢复目标。"""
    rows = []
    for s in SCENARIOS:
        rows.append(
            {
                "code": s.code,
                "title": s.title,
                "rto_scope": s.rto_scope,
                "rto_target_minutes": s.rto_target_minutes,
                "criteria": len(s.criteria),
                "roles": len(s.roles),
                "first15_actions": len(s.first15),
                "recovery_steps": len(s.recovery_steps),
                "notices": len(s.internal_notices) + len(s.external_notices),
                "smoke_total": s.recovery_criteria.smoke_total,
                "observation_minutes": s.recovery_criteria.observation_minutes,
            }
        )
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    print("场景数: {0}".format(len(rows)))
    for r in rows:
        print(
            "{0} {1} | {2} RTO {3} 分钟 | 判定 {4} 条 | 角色 {5} 个 | 前15分钟动作 {6} 条 | 恢复步骤 {7} 步 | 通报模板 {8} 条".format(
                r["code"],
                r["title"],
                r["rto_scope"],
                r["rto_target_minutes"],
                r["criteria"],
                r["roles"],
                r["first15_actions"],
                r["recovery_steps"],
                r["notices"],
            )
        )
    return 0


def _cmd_targets(args: argparse.Namespace) -> int:
    """列出 RTO / RPO 目标。"""
    payload = [
        {
            "key": t.key,
            "name": t.name,
            "scope": t.scope,
            "limit_minutes": t.limit_minutes,
        }
        for t in rto.TARGETS
    ]
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="incidentops", description="会员空间平台服务中断应急预案工具")
    sub = parser.add_subparsers(dest="command")

    p_degrade = sub.add_parser("degrade", help="降级判定")
    p_degrade.add_argument("--dependency", required=True, choices=sorted(degradation.list_dependencies()))
    p_degrade.add_argument("--unavailable", action="store_true", help="把依赖标记为不可用（触发降级）")
    p_degrade.add_argument("--reason", default="", help="判定原因")
    p_degrade.add_argument("--json", action="store_true", help="以 JSON 输出")
    p_degrade.set_defaults(func=_cmd_degrade)

    p_render = sub.add_parser("render", help="渲染完整预案文档")
    p_render.add_argument("--out", default=None, help="输出文件路径")
    p_render.set_defaults(func=_cmd_render)

    p_log = sub.add_parser("log-table", help="导出预案启动记录表")
    p_log.add_argument("--out", default=None, help="输出文件路径")
    p_log.set_defaults(func=_cmd_log_table)

    p_scen = sub.add_parser("scenarios", help="列出场景")
    p_scen.add_argument("--json", action="store_true", help="以 JSON 输出")
    p_scen.set_defaults(func=_cmd_scenarios)

    p_t = sub.add_parser("targets", help="列出 RTO / RPO 目标")
    p_t.set_defaults(func=_cmd_targets)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
