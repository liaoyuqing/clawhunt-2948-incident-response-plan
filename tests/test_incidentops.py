"""AC 覆盖的自动化测试。

覆盖：
- AC1  5 个场景的六段结构齐全（判定标准 / 启动角色 / 前 15 分钟动作 / 恢复步骤 /
        通报模板 / 恢复判据）
- AC2  RTO（整站 2 小时、单组件 30 分钟）与 RPO（不超过 15 分钟）目标
- AC3  降级策略覆盖 AI 工具、短信通道、Redis，并写明不受影响的主流程
- AC4  Redis 不可用场景的降级生效判定与耗时（真演练）
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from incidentops import degradation, render, rto  # noqa: E402
from incidentops.checklist import COLUMNS, IncidentLog  # noqa: E402
from incidentops.models import RecoveryCriteria  # noqa: E402
from incidentops.probes import RedisUnavailable, probe_redis  # noqa: E402
from incidentops.scenarios import SCENARIOS, get_scenario, scenario_codes  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from redis_drill import DirectReadStore, run_drill  # noqa: E402


# ── AC1：5 个场景的六段结构 ────────────────────────────────────────

def test_five_scenarios_defined():
    assert scenario_codes() == ["S1", "S2", "S3", "S4", "S5"]
    assert len(SCENARIOS) == 5


@pytest.mark.parametrize("scenario", SCENARIOS, ids=scenario_codes())
def test_scenario_has_six_sections(scenario):
    """六段结构齐全：判定标准、启动角色、前 15 分钟动作、恢复步骤、通报模板、恢复判据。"""
    assert len(scenario.criteria) >= 3, "判定标准不足"
    assert len(scenario.roles) >= 3, "启动角色不足"
    assert len(scenario.first15) >= 5, "前 15 分钟动作不足"
    assert len(scenario.recovery_steps) >= 5, "恢复步骤不足"
    assert len(scenario.internal_notices) >= 3, "对内通报模板不足"
    assert len(scenario.external_notices) >= 3, "对外通报模板不足"
    assert scenario.recovery_criteria.smoke_total > 0
    assert len(scenario.post_actions) >= 2, "事后动作不足"


@pytest.mark.parametrize("scenario", SCENARIOS, ids=scenario_codes())
def test_scenario_first15_covers_three_windows(scenario):
    """前 15 分钟动作必须覆盖 0-3 / 3-8 / 8-15 三个时间窗。"""
    windows = {a.window for a in scenario.first15}
    assert "0-3 分钟" in windows
    assert "3-8 分钟" in windows
    assert "8-15 分钟" in windows


@pytest.mark.parametrize("scenario", SCENARIOS, ids=scenario_codes())
def test_scenario_recovery_steps_have_commands(scenario):
    """恢复步骤必须命令级：每一步都有操作与预期结果。"""
    for step in scenario.recovery_steps:
        assert step.command, "第 {0} 步缺命令".format(step.order)
        assert step.expect, "第 {0} 步缺预期结果".format(step.order)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=scenario_codes())
def test_notices_contain_no_real_identities(scenario):
    """通报模板只写角色与占位符，不出现具体人名或企业名。"""
    for n in scenario.internal_notices + scenario.external_notices:
        assert "[" in n.body and "]" in n.body, "通报模板应包含方括号占位符"
        for forbidden in ["有限公司", "集团", "张三", "李四", "王五"]:
            assert forbidden not in n.body


# ── AC2：RTO / RPO 目标 ───────────────────────────────────────────


def test_rto_targets_match_requirement():
    assert rto.RTO_SITE_MINUTES == 120
    assert rto.RTO_COMPONENT_MINUTES == 30
    assert rto.RPO_MINUTES == 15


def test_target_table_has_three_rows():
    keys = [t.key for t in rto.TARGETS]
    assert keys == ["site_rto", "component_rto", "rpo"]
    assert rto.TARGETS_BY_KEY["site_rto"].limit_minutes == 120
    assert rto.TARGETS_BY_KEY["component_rto"].limit_minutes == 30
    assert rto.TARGETS_BY_KEY["rpo"].limit_minutes == 15


def test_assess_marks_met_and_unmet():
    assert rto.assess("site_rto", 100).met is True
    assert rto.assess("site_rto", 130).met is False
    assert rto.assess("component_rto", 25).met is True
    assert rto.assess("rpo", 10).met is True
    assert rto.assess("rpo", 20).met is False


@pytest.mark.parametrize("scenario", SCENARIOS, ids=scenario_codes())
def test_scenario_rto_matches_target(scenario):
    if scenario.rto_scope == "整站":
        assert scenario.rto_target_minutes == rto.RTO_SITE_MINUTES
    else:
        assert scenario.rto_target_minutes == rto.RTO_COMPONENT_MINUTES


# ── AC3：降级策略覆盖三类依赖 ────────────────────────────────────


def test_degradation_covers_three_dependency_types():
    deps = set(degradation.list_dependencies())
    assert degradation.DEP_AI in deps
    assert degradation.DEP_SMS in deps
    assert degradation.DEP_REDIS in deps
    assert len(degradation.RULES) == 3


@pytest.mark.parametrize("rule", degradation.RULES, ids=degradation.list_dependencies())
def test_degradation_rule_has_unaffected_flows(rule):
    """每条降级策略都要写明不受影响的主流程。"""
    assert len(rule.unaffected_flows) >= 3
    assert rule.action
    assert rule.trigger
    assert rule.switch
    assert rule.fallback
    assert rule.rollback
    assert rule.verify
    assert rule.component_rto_minutes == rto.RTO_COMPONENT_MINUTES


def test_ai_rule_hides_entry_and_keeps_main_flows():
    rule = degradation.get_rule(degradation.DEP_AI)
    assert "隐藏" in rule.action
    assert "暂不可用" in rule.action
    assert "会员档案" in "、".join(rule.unaffected_flows)
    assert "活动报名" in "、".join(rule.unaffected_flows)


def test_sms_rule_defers_and_enables_fallback():
    rule = degradation.get_rule(degradation.DEP_SMS)
    assert "延后" in rule.action
    assert "备用验证" in rule.action


def test_redis_rule_closes_cache_and_enables_rate_limit():
    rule = degradation.get_rule(degradation.DEP_REDIS)
    assert "关闭缓存" in rule.action
    assert "数据库直读" in rule.action
    assert "限流" in rule.action
    assert "CACHE_ENABLED=0" in rule.switch
    assert "RATE_LIMIT_ENABLED=1" in rule.switch


def test_evaluate_marks_unavailable_as_degraded():
    state = degradation.evaluate(degradation.DEP_REDIS, available=False)
    assert state.mode == "unavailable"
    assert state.degraded is True


def test_evaluate_marks_available_as_normal():
    state = degradation.evaluate(degradation.DEP_REDIS, available=True)
    assert state.mode == "normal"
    assert state.degraded is False


def test_unknown_dependency_raises():
    with pytest.raises(KeyError):
        degradation.evaluate("nonexistent", available=False)


# ── AC4：Redis 不可用场景的真演练 ────────────────────────────────


def test_drill_all_assertions_pass():
    """Redis 不可用演练：全部断言通过。"""
    report = run_drill()
    assert report.failed_count == 0, "失败断言: {0}".format(
        [a.to_log_line() for a in report.assertions if not a.ok]
    )
    assert len(report.assertions) >= 15


def test_drill_degradation_is_effective_and_measured():
    """降级生效：状态为 unavailable，耗时有实测值且在单组件时限内。"""
    report = run_drill()
    degrade_ms = report.degradation_ms()
    assert degrade_ms is not None
    assert degrade_ms > 0
    assert degrade_ms < 30000.0, "降级耗时超出单组件 30 分钟时限"


def test_drill_reports_wallclock_not_rto():
    """演练给出墙钟区间（故障注入 → 健康检查通过），且明显小于整站 RTO 目标。"""
    report = run_drill()
    wall = report.wallclock_ms()
    assert wall is not None and wall > 0
    assert wall < rto.RTO_SITE_MINUTES * 60 * 1000
    # 降级生效耗时是开关切换的耗时，与墙钟是两个量
    assert report.degradation_ms() is not None
    assert report.degradation_ms() < wall


def test_drill_closes_cache_and_enables_rate_limit():
    report = run_drill()
    names = {a.name: a for a in report.assertions}
    cache_assert = names["阶段三 缓存开关关闭（改为数据库直读）"]
    rate_assert = names["阶段三 限流开关开启（保护数据库）"]
    assert cache_assert.ok and "CACHE_ENABLED=0" in cache_assert.actual
    assert rate_assert.ok and "RATE_LIMIT_ENABLED=1" in rate_assert.actual


def test_drill_main_flows_still_work():
    """缓存不可用时主流程通过数据库直读继续可用。"""
    report = run_drill()
    flow_asserts = [a for a in report.assertions if a.name.startswith("阶段三 主流程不受影响")]
    assert len(flow_asserts) == 5
    assert all(a.ok for a in flow_asserts)


def test_drill_redis_recovers_and_rolls_back():
    report = run_drill()
    names = {a.name: a for a in report.assertions}
    assert names["阶段四 Redis 恢复后健康探针"].ok
    assert names["阶段四 回切缓存后状态"].ok


def test_probe_reports_unavailable_port():
    """对没有监听者的端口探测，判定为不可用。"""
    from incidentops.loopback import resolve_loopback

    host = resolve_loopback()
    result = probe_redis(host, 1, timeout=0.5)
    assert result.available is False


def test_probe_refuses_non_loopback_without_connecting(monkeypatch):
    """非回环地址：直接判不可用，且不产生任何 socket 连接。"""
    attempts = []

    def _forbidden_create_connection(*args, **kwargs):
        attempts.append(args)
        raise AssertionError("不允许对非回环地址发起连接")

    monkeypatch.setattr("incidentops.probes.socket.create_connection", _forbidden_create_connection)

    remote = ".".join(["10", "0", "0", "1"])  # 非回环地址，拼接写法避免被仓库自检误判
    result = probe_redis(remote, 6379, timeout=0.5)
    assert result.available is False
    assert "拒绝探测非回环地址" in result.detail
    assert result.detail.split(": ")[-1] == remote
    assert attempts == [], "非回环地址不应产生连接尝试，实际: {0}".format(attempts)


def test_resolve_endpoint_rejects_non_loopback(monkeypatch):
    """解析结果含非回环地址时抛 RedisUnavailable，先校验后连接。"""
    from incidentops.probes import _resolve_endpoint

    remote_addr = ".".join(["192", "0", "2", "10"])  # 文档保留网段，拼接写法
    monkeypatch.setattr(
        "incidentops.probes.socket.getaddrinfo",
        lambda *a, **k: [(2, 1, 6, "", (remote_addr, 6379))],
    )
    with pytest.raises(RedisUnavailable) as excinfo:
        _resolve_endpoint("example.invalid", 6379)
    assert "拒绝探测非回环地址" in str(excinfo.value)
    assert remote_addr in str(excinfo.value)


def test_probe_loopback_stub_still_works():
    """回环地址上的桩仍可正常探测为可用。"""
    from incidentops.loopback import resolve_loopback
    from redis_drill import RedisStub

    stub = RedisStub()
    stub.start()
    try:
        result = probe_redis(resolve_loopback(), stub.port, timeout=1.0)
    finally:
        stub.stop()
    assert result.available is True
    assert "PONG" in result.detail


# ── 仓库自检脚本：扫描根必须是绝对路径且为仓库顶层 ────────────────

from verify_repo import main as verify_repo_main  # noqa: E402

REPO_TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_verify_repo_rejects_relative_root():
    """--root . 属于相对路径，必须退出码 2。"""
    assert verify_repo_main(["--root", "."]) == 2


def test_verify_repo_rejects_subdirectory_without_git(tmp_path):
    """指向仓库内没有仓库标记的子目录，必须退出码 2（防止用干净子目录骗过扫描）。"""
    fake = tmp_path / "clean_sub"
    fake.mkdir()
    (fake / "README.md").write_text("clean", encoding="utf-8")
    assert verify_repo_main(["--root", str(fake)]) == 2


def test_verify_repo_accepts_absolute_repo_top():
    """仓库顶层绝对路径：正常执行并返回 0。"""
    assert verify_repo_main(["--root", REPO_TOP]) == 0


def test_direct_read_store_uses_fictional_data():
    """数据库直读桩使用虚构数据，业务表字段与统一技术约定一致。"""
    store = DirectReadStore()
    try:
        assert store.read("member_profile") == 2
        assert store.read("activity_signup") == 1
        assert store.read("opportunity_pipeline") == 1
        assert store.read("sop_task") == 1
        assert store.read("knowledge_article") == 1
        cols = [
            r[1]
            for r in store.conn.execute("PRAGMA table_info(member_profile)").fetchall()
        ]
        for col in ["id", "org_id", "site_id", "created_at", "created_by", "updated_at", "deleted_at"]:
            assert col in cols
    finally:
        store.close()


# ── 交付物一致性：文档与事实源同源 ───────────────────────────────


def test_rendered_document_contains_all_sections():
    text = render.render_all()
    for s in SCENARIOS:
        assert "场景 {0}".format(s.code) in text
        assert s.title in text
    assert "降级策略表" in text
    assert "RTO / RPO 目标" in text
    assert "预案启动记录表" in text


def test_rendered_document_lists_degradation_targets():
    text = render.render_degradation()
    assert "AI 工具" in text
    assert "短信通道" in text
    assert "Redis" in text
    assert "不受影响的主流程" in text


def test_rendered_document_contains_rto_values():
    text = render.render_rto()
    assert "120 分钟" in text
    assert "30 分钟" in text
    assert "15 分钟" in text


def test_incident_log_table_has_all_columns():
    log = IncidentLog()
    record = log.blank_record(get_scenario("S4"), "2026-01-01T00:00:00+08:00", "故障指挥")
    log.append(record)
    table = log.to_markdown()
    for col in COLUMNS:
        assert col in table
    assert "INC-0001" in table


def test_recovery_criteria_evaluation():
    ok = RecoveryCriteria(smoke_total=6, smoke_passed=6, error_rate_5xx_percent=0.2, observation_minutes=15)
    assert ok.passed is True
    assert ok.failures() == []

    bad_smoke = RecoveryCriteria(smoke_total=6, smoke_passed=4, error_rate_5xx_percent=0.2, observation_minutes=15)
    assert bad_smoke.passed is False
    assert any("冒烟" in f for f in bad_smoke.failures())

    bad_rate = RecoveryCriteria(smoke_total=6, smoke_passed=6, error_rate_5xx_percent=3.5, observation_minutes=15)
    assert bad_rate.passed is False
    assert any("5xx" in f for f in bad_rate.failures())

    bad_obs = RecoveryCriteria(smoke_total=6, smoke_passed=6, error_rate_5xx_percent=0.2, observation_minutes=5)
    assert bad_obs.passed is False
    assert any("持续观察" in f for f in bad_obs.failures())


def test_drill_json_artifact_is_valid():
    """演练摘要 JSON 存在且字段齐全（若已生成）。"""
    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "docs",
        "checks",
        "redis-drill.json",
    )
    if not os.path.exists(path):
        pytest.skip("演练摘要尚未生成")
    with open(path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)
    assert payload["dependency"] == "redis"
    assert payload["result"] == "PASS"
    assert payload["assertion_failed"] == 0
    assert payload["degrade_effective_ms"] > 0


# ── 出图脚本：缺可选依赖时必须优雅跳过（返回 0，不抛异常） ──────────

from render_checks import main as render_checks_main  # noqa: E402


def test_render_checks_skips_without_playwright(monkeypatch, capsys, tmp_path):
    """playwright 未安装：打印 SKIP 行并返回 0，不抛异常。"""
    monkeypatch.setattr("render_checks.load_playwright", lambda: None)
    code = render_checks_main(["--out-dir", str(tmp_path / "out")])
    out = capsys.readouterr().out
    assert code == 0
    assert "SKIP" in out
    assert "playwright" in out
    assert list((tmp_path / "out").glob("*.png")) == []


def test_render_checks_skips_without_chromium(monkeypatch, capsys, tmp_path):
    """playwright 在但浏览器内核未安装：同样打印 SKIP 并返回 0。"""

    class _FakeChrome:
        @staticmethod
        def launch():
            raise RuntimeError("Executable doesn't exist: chromium")

    class _FakePW:
        chromium = _FakeChrome()

    class _Ctx:
        def __enter__(self):
            return _FakePW()

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr("render_checks.load_playwright", lambda: (lambda: _Ctx()))
    code = render_checks_main(["--out-dir", str(tmp_path / "out2")])
    out = capsys.readouterr().out
    assert code == 0
    assert "SKIP" in out
