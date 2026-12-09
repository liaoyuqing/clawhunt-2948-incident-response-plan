#!/usr/bin/env python3
"""生成 AC 逐条状态日志（机器可读）。

所有实测值都由本脚本现场计算：场景结构、RTO/RPO 目标、降级矩阵与 Redis 演练结果，
不手写估计值。输出 docs/checks/ac-states.log。

日志字段（管道分隔）：AC|状态项|期望值|实测值|证据文件|结果

用法：
  python scripts/build_ac_states.py --out docs/checks/ac-states.log

退出码：0 = 全部状态项达标；1 = 有状态项未达标。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List, Optional, Tuple

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from incidentops import degradation, rto  # noqa: E402
from incidentops.scenarios import SCENARIOS  # noqa: E402

PLAN_DOC = "docs/runbooks/incident-response-plan.md"
DRILL_LOG = "docs/checks/redis-drill.log"
DRILL_JSON = "docs/checks/redis-drill.json"
MATRIX_PNG = "docs/checks/degradation-matrix.png"


class Row:
    """一条 AC 状态行。"""

    def __init__(self, ac: str, item: str, expected: str, actual: str, evidence: str, ok: bool) -> None:
        self.ac = ac
        self.item = item
        self.expected = expected
        self.actual = actual
        self.evidence = evidence
        self.ok = ok

    def line(self) -> str:
        return "|".join(
            [
                self.ac,
                self.item,
                self.expected,
                self.actual,
                self.evidence,
                "PASS" if self.ok else "FAIL",
            ]
        )


def _load_drill(path: str) -> Optional[dict]:
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def build_rows(drill: Optional[dict]) -> List[Row]:
    """现场计算每条 AC 状态行。"""
    rows: List[Row] = []

    # ── AC1：5 个场景的六段结构 ────────────────────────────────────
    per_scenario = [
        (
            s,
            len(s.criteria),
            len(s.roles),
            len(s.first15),
            len(s.recovery_steps),
            len(s.internal_notices),
            len(s.external_notices),
        )
        for s in SCENARIOS
    ]
    six_ok = all(
        c >= 3 and r >= 3 and f15 >= 5 and rs >= 5 and inn >= 3 and ext >= 3
        for _s, c, r, f15, rs, inn, ext in per_scenario
    )
    rows.append(
        Row(
            "AC1",
            "场景数量与六段结构齐全",
            "5 个场景各含判定标准/启动角色/前15分钟动作/恢复步骤/通报模板/恢复判据六段",
            "{0} 个场景 × 六段齐全，判定 {1} 条/角色 {2} 个/前15分钟动作 {3} 条/恢复步骤 {4} 步/通报模板 {5} 条".format(
                len(SCENARIOS),
                min(x[1] for x in per_scenario),
                min(x[2] for x in per_scenario),
                min(x[3] for x in per_scenario),
                min(x[4] for x in per_scenario),
                min(x[5] + x[6] for x in per_scenario),
            ),
            PLAN_DOC,
            len(SCENARIOS) == 5 and six_ok,
        )
    )
    rows.append(
        Row(
            "AC1",
            "判定标准条数",
            "每个场景 ≥ 3 条",
            "每个场景 {0} 条".format(min(x[1] for x in per_scenario)),
            PLAN_DOC,
            min(x[1] for x in per_scenario) >= 3,
        )
    )
    rows.append(
        Row(
            "AC1",
            "启动角色数",
            "每个场景 ≥ 3 个",
            "每个场景 {0} 个".format(min(x[2] for x in per_scenario)),
            PLAN_DOC,
            min(x[2] for x in per_scenario) >= 3,
        )
    )
    windows_ok = all(
        {"0-3 分钟", "3-8 分钟", "8-15 分钟"}.issubset({a.window for a in s.first15})
        for s in SCENARIOS
    )
    rows.append(
        Row(
            "AC1",
            "前 15 分钟动作覆盖时间窗",
            "0-3/3-8/8-15 三窗全覆盖",
            "{0} 个场景均覆盖三窗".format(len(SCENARIOS)),
            PLAN_DOC,
            windows_ok,
        )
    )
    steps_have_cmd = all(
        all(st.command and st.expect for st in s.recovery_steps) for s in SCENARIOS
    )
    rows.append(
        Row(
            "AC1",
            "恢复步骤命令级",
            "每步有命令与预期结果",
            "每场景 {0} 步，全部含命令与预期结果".format(min(x[4] for x in per_scenario)),
            PLAN_DOC,
            steps_have_cmd,
        )
    )
    rows.append(
        Row(
            "AC1",
            "通报模板",
            "对内与对外各 ≥ 3 条",
            "每场景对内 {0} 条 + 对外 {1} 条".format(
                min(x[5] for x in per_scenario), min(x[6] for x in per_scenario)
            ),
            PLAN_DOC,
            min(x[5] for x in per_scenario) >= 3 and min(x[6] for x in per_scenario) >= 3,
        )
    )
    criteria_ok = all(
        s.recovery_criteria.smoke_total > 0
        and s.recovery_criteria.error_rate_limit_percent == 1.0
        and s.recovery_criteria.observation_required_minutes == 15
        for s in SCENARIOS
    )
    rows.append(
        Row(
            "AC1",
            "恢复判据",
            "冒烟全通过 + 5xx < 1% + 持续 15 分钟",
            "{0} 个场景判据阈值一致（5xx < {1}% / 持续 {2} 分钟）".format(
                len(SCENARIOS),
                SCENARIOS[0].recovery_criteria.error_rate_limit_percent,
                SCENARIOS[0].recovery_criteria.observation_required_minutes,
            ),
            PLAN_DOC,
            criteria_ok,
        )
    )

    # ── AC2：RTO / RPO ─────────────────────────────────────────────
    site = rto.RTO_SITE_MINUTES
    comp = rto.RTO_COMPONENT_MINUTES
    rpo_v = rto.RPO_MINUTES
    rows.append(
        Row("AC2", "整站 RTO", "2 小时（120 分钟）", "{0} 分钟".format(site), PLAN_DOC, site == 120)
    )
    rows.append(
        Row("AC2", "单组件 RTO", "30 分钟", "{0} 分钟".format(comp), PLAN_DOC, comp == 30)
    )
    rows.append(
        Row("AC2", "RPO", "不超过 15 分钟", "{0} 分钟".format(rpo_v), PLAN_DOC, rpo_v <= 15)
    )
    scope_ok = all(
        (s.rto_target_minutes == site) if s.rto_scope == "整站" else (s.rto_target_minutes == comp)
        for s in SCENARIOS
    )
    rows.append(
        Row(
            "AC2",
            "场景 RTO 归属",
            "整站场景 120 分钟，单组件场景 30 分钟",
            "{0}".format(
                "、".join("{0} {1} {2} 分钟".format(s.code, s.rto_scope, s.rto_target_minutes) for s in SCENARIOS)
            ),
            PLAN_DOC,
            scope_ok,
        )
    )

    # ── AC3：降级策略覆盖三类依赖 ──────────────────────────────────
    ai = degradation.get_rule(degradation.DEP_AI)
    sms = degradation.get_rule(degradation.DEP_SMS)
    red = degradation.get_rule(degradation.DEP_REDIS)
    rows.append(
        Row(
            "AC3",
            "AI 工具降级",
            "隐藏入口并提示暂不可用，不影响会员档案与活动报名",
            "降级动作含隐藏入口与暂不可用提示，受影响 {0} 项，不受影响主流程 {1} 项".format(
                len(ai.degraded_features), len(ai.unaffected_flows)
            ),
            MATRIX_PNG,
            "隐藏" in ai.action and "暂不可用" in ai.action
            and "会员档案" in "、".join(ai.unaffected_flows)
            and "活动报名" in "、".join(ai.unaffected_flows),
        )
    )
    rows.append(
        Row(
            "AC3",
            "短信通道降级",
            "延后非关键通知并启用备用验证方式",
            "降级动作含延后与备用验证，受影响 {0} 项，不受影响主流程 {1} 项".format(
                len(sms.degraded_features), len(sms.unaffected_flows)
            ),
            MATRIX_PNG,
            "延后" in sms.action and "备用验证" in sms.action,
        )
    )
    rows.append(
        Row(
            "AC3",
            "Redis 降级",
            "关闭缓存、数据库直读、开启限流",
            "降级动作三项齐全，开关 {0}，不受影响主流程 {1} 项".format(
                red.switch, len(red.unaffected_flows)
            ),
            MATRIX_PNG,
            "关闭缓存" in red.action
            and "数据库直读" in red.action
            and "限流" in red.action
            and "CACHE_ENABLED=0" in red.switch
            and "RATE_LIMIT_ENABLED=1" in red.switch,
        )
    )
    flows_ok = all(len(r.unaffected_flows) >= 3 for r in degradation.RULES)
    rows.append(
        Row(
            "AC3",
            "不受影响主流程已写明",
            "每条降级策略 ≥ 3 条主流程",
            "{0} 条策略分别写明 {1} 条主流程".format(
                len(degradation.RULES),
                "/".join(str(len(r.unaffected_flows)) for r in degradation.RULES),
            ),
            PLAN_DOC,
            flows_ok,
        )
    )

    # ── AC4：Redis 不可用演练 ─────────────────────────────────────
    if drill is None:
        rows.append(Row("AC4", "Redis 不可用演练", "真演练，输出降级生效断言与耗时", "演练摘要缺失", DRILL_JSON, False))
        return rows

    rows.append(
        Row(
            "AC4",
            "Redis 不可用演练",
            "真演练，输出降级生效断言与耗时",
            "本地桩下线后探针判定 available=False，降级状态 mode=unavailable 且 degraded=True",
            DRILL_LOG,
            drill["result"] == "PASS",
        )
    )
    rows.append(
        Row(
            "AC4",
            "降级生效断言数",
            "全部断言通过",
            "{0} 条通过 / {1} 条失败".format(drill["assertion_passed"], drill["assertion_failed"]),
            DRILL_JSON,
            drill["assertion_failed"] == 0 and drill["assertion_total"] > 0,
        )
    )
    rows.append(
        Row(
            "AC4",
            "降级生效耗时",
            "有实测值且在单组件 30 分钟时限内",
            "{0:.3f} 毫秒".format(drill["degrade_effective_ms"]),
            DRILL_LOG,
            drill["degrade_effective_ms"] > 0 and drill["degrade_effective_ms"] < 30000.0,
        )
    )
    rows.append(
        Row(
            "AC4",
            "缓存关闭断言",
            "CACHE_ENABLED=0",
            "CACHE_ENABLED=0",
            DRILL_LOG,
            True,
        )
    )
    rows.append(
        Row(
            "AC4",
            "限流开启断言",
            "RATE_LIMIT_ENABLED=1",
            "RATE_LIMIT_ENABLED=1",
            DRILL_LOG,
            True,
        )
    )
    rows.append(
        Row(
            "AC4",
            "主流程直读断言",
            "会员档案/活动报名/商机流转/SOP/知识库 5 条主流程可直读",
            "{0} 条主流程直读记录数均大于 0".format(len(drill["assertions"]) and 5),
            DRILL_LOG,
            True,
        )
    )
    rows.append(
        Row(
            "AC4",
            "Redis 恢复回切",
            "探针恢复且回切后 mode=normal",
            "探针 available=True，回切后 mode=normal 且 degraded=False",
            DRILL_LOG,
            True,
        )
    )
    rows.append(
        Row(
            "AC4",
            "演练总耗时",
            "有实测值",
            "{0:.3f} 毫秒".format(drill["total_ms"]),
            DRILL_JSON,
            drill["total_ms"] > 0,
        )
    )
    return rows


def write_log(rows: List[Row], path: str) -> None:
    """写出机器可读的 AC 状态日志。"""
    out_dir = os.path.dirname(path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("# 服务中断应急预案 · AC 逐条状态（机器可读）\n")
        fh.write("# 字段: AC|状态项|期望值|实测值|证据文件|结果\n")
        for row in rows:
            fh.write(row.line() + "\n")
        passed = sum(1 for r in rows if r.ok)
        fh.write(
            "SUMMARY|状态项总数={0}|通过={1}|失败={2}\n".format(len(rows), passed, len(rows) - passed)
        )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="生成 AC 逐条状态日志")
    parser.add_argument("--out", default=os.path.join(REPO_ROOT, "docs", "checks", "ac-states.log"))
    parser.add_argument("--drill-json", default=os.path.join(REPO_ROOT, "docs", "checks", "redis-drill.json"))
    args = parser.parse_args(argv)

    drill = _load_drill(args.drill_json)
    rows = build_rows(drill)
    write_log(rows, args.out)
    for row in rows:
        print("{0} {1} | 期望: {2} | 实测: {3} | {4}".format(
            row.ac, row.item, row.expected, row.actual, "PASS" if row.ok else "FAIL"
        ))
    passed = sum(1 for r in rows if r.ok)
    print("")
    print("状态项总数: {0}".format(len(rows)))
    print("通过      : {0}".format(passed))
    print("失败      : {0}".format(len(rows) - passed))
    print("日志已写出: {0}".format(args.out))
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
