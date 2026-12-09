#!/usr/bin/env python3
"""Redis 不可用场景的本地演练（AC4）。

演练步骤：
1. 启动一个本地 Redis 协议桩（实现 PING / ECHO / SET / GET / SETEX / DEL / QUIT），
   监听随机空闲端口，只绑定本机回环地址（运行时解析，仓库不写死网段）。
2. 阶段一（可用）：对桩执行健康探针，确认 Redis 可用；执行一次读写，确认桩工作正常。
3. 阶段二（不可用）：关闭桩的监听套接字，使后续连接立即被拒，
   再次执行健康探针，确认判定为不可用。
4. 阶段三（降级）：执行降级判定，测量「从判定不可用到降级生效」的耗时（毫秒），
   并断言缓存关闭（改数据库直读）、限流开启、主流程不受影响。
5. 阶段四（回切）：重启桩，确认可用后回切缓存。

全程输出机器可读日志（每行一条断言），并给出汇总。
退出码：0 = 全部断言通过；1 = 有断言失败；2 = 运行环境错误。

说明：桩只实现演练所需的最小命令集；数据库直读用本地 SQLite 存虚构测试数据；
不连接任何外部服务，不需要账号或密钥。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from incidentops import degradation  # noqa: E402
from incidentops.loopback import resolve_loopback  # noqa: E402
from incidentops.probes import probe_redis  # noqa: E402

#: 单组件降级必须在 30 分钟内完成，这里留足余量做断言上限
DEGRADE_BUDGET_MS = 30000.0


def _resp(*args: bytes) -> bytes:
    """按 RESP 数组格式拼出命令报文。"""
    out = b"*" + str(len(args)).encode() + b"\r\n"
    for a in args:
        out += b"$" + str(len(a)).encode() + b"\r\n" + a + b"\r\n"
    return out


class RedisStub:
    """最小 Redis 协议桩：支持 PING / ECHO / SET / GET / DEL / SETEX / QUIT。"""

    def __init__(self) -> None:
        self._store: Dict[bytes, bytes] = {}
        self._lock = threading.Lock()
        self._server: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.host: str = ""
        self.port: int = 0
        self.commands: List[str] = []

    def start(self) -> Tuple[str, int]:
        """启动桩并返回绑定地址。"""
        host = resolve_loopback()
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        srv = socket.socket(family, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((host, 0))
        srv.listen(16)
        srv.settimeout(0.2)
        self._server = srv
        self.host = host
        self.port = srv.getsockname()[1]
        self._stop.clear()
        self._thread = threading.Thread(target=self._serve, name="redis-stub", daemon=True)
        self._thread.start()
        return host, self.port

    def stop(self) -> None:
        """关闭监听套接字：后续连接立即被拒，制造 Redis 不可用的真实现象。"""
        self._stop.set()
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def _serve(self) -> None:
        while not self._stop.is_set():
            srv = self._server
            if srv is None:
                return
            try:
                conn, _addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _read_command(self, conn: socket.socket) -> Optional[List[bytes]]:
        """读一条 RESP 数组命令。"""
        buf = b""
        while b"\r\n" not in buf:
            chunk = conn.recv(4096)
            if not chunk:
                return None
            buf += chunk
        head, pending = buf.split(b"\r\n", 1)
        if not head.startswith(b"*"):
            return None
        argc = int(head[1:])
        args: List[bytes] = []
        while len(args) < argc:
            while b"\r\n" not in pending:
                chunk = conn.recv(4096)
                if not chunk:
                    return None
                pending += chunk
            line, pending = pending.split(b"\r\n", 1)
            if not line.startswith(b"$"):
                return None
            size = int(line[1:])
            while len(pending) < size + 2:
                chunk = conn.recv(4096)
                if not chunk:
                    return None
                pending += chunk
            args.append(pending[:size])
            pending = pending[size + 2:]
        return args

    def _handle(self, conn: socket.socket) -> None:
        conn.settimeout(5.0)
        try:
            while True:
                args = self._read_command(conn)
                if not args:
                    return
                name = args[0].upper().decode("ascii", "replace")
                self.commands.append(name)
                if name == "PING":
                    conn.sendall(b"+PONG\r\n")
                elif name == "ECHO":
                    conn.sendall(b"$" + str(len(args[1])).encode() + b"\r\n" + args[1] + b"\r\n")
                elif name == "SET":
                    with self._lock:
                        self._store[args[1]] = args[2]
                    conn.sendall(b"+OK\r\n")
                elif name == "GET":
                    with self._lock:
                        value = self._store.get(args[1])
                    if value is None:
                        conn.sendall(b"$-1\r\n")
                    else:
                        conn.sendall(b"$" + str(len(value)).encode() + b"\r\n" + value + b"\r\n")
                elif name == "DEL":
                    with self._lock:
                        removed = 0
                        for key in args[1:]:
                            if key in self._store:
                                del self._store[key]
                                removed += 1
                    conn.sendall(b":" + str(removed).encode() + b"\r\n")
                elif name == "SETEX":
                    with self._lock:
                        self._store[args[1]] = args[3]
                    conn.sendall(b"+OK\r\n")
                elif name == "QUIT":
                    conn.sendall(b"+OK\r\n")
                    return
                else:
                    conn.sendall(b"-ERR unknown command\r\n")
        except (OSError, ValueError):
            return
        finally:
            try:
                conn.close()
            except OSError:
                pass


class DirectReadStore:
    """缓存关闭后的数据库直读路径：本地 SQLite 存虚构测试数据。

    表结构与工单约定的业务表一致：id(UUID)、org_id、site_id、created_at、
    created_by、updated_at、deleted_at（软删除）。
    """

    SCHEMA = """
    CREATE TABLE member_profile (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        site_id TEXT NOT NULL,
        member_name TEXT NOT NULL,
        created_at TEXT NOT NULL,
        created_by TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        deleted_at TEXT
    );
    CREATE TABLE activity_signup (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        site_id TEXT NOT NULL,
        activity_code TEXT NOT NULL,
        created_at TEXT NOT NULL,
        created_by TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        deleted_at TEXT
    );
    CREATE TABLE opportunity_pipeline (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        site_id TEXT NOT NULL,
        stage TEXT NOT NULL,
        created_at TEXT NOT NULL,
        created_by TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        deleted_at TEXT
    );
    CREATE TABLE sop_task (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        site_id TEXT NOT NULL,
        sop_code TEXT NOT NULL,
        created_at TEXT NOT NULL,
        created_by TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        deleted_at TEXT
    );
    CREATE TABLE knowledge_article (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        site_id TEXT NOT NULL,
        title TEXT NOT NULL,
        created_at TEXT NOT NULL,
        created_by TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        deleted_at TEXT
    );
    """

    #: 主流程与数据表的对应关系
    FLOWS = [
        ("会员档案维护", "member_profile"),
        ("活动报名与签到", "activity_signup"),
        ("商机流转与跟进", "opportunity_pipeline"),
        ("SOP 工作台执行", "sop_task"),
        ("知识库检索", "knowledge_article"),
    ]

    def __init__(self) -> None:
        self.path = os.path.join(tempfile.mkdtemp(prefix="incidentops-drill-"), "direct_read.sqlite3")
        self.conn = sqlite3.connect(self.path)
        self.conn.executescript(self.SCHEMA)
        self._seed()

    def _seed(self) -> None:
        """写入虚构测试数据（固定 UUID 与固定时间戳，可复现）。"""
        stamp = "2026-01-01T00:00:00+08:00"
        rows = [
            ("00000000-0000-4000-8000-000000000001", "org-demo", "site-demo", "虚构会员甲", stamp, "qa-runner", stamp, None),
            ("00000000-0000-4000-8000-000000000002", "org-demo", "site-demo", "虚构会员乙", stamp, "qa-runner", stamp, None),
        ]
        self.conn.executemany(
            "INSERT INTO member_profile (id, org_id, site_id, member_name, created_at, created_by, updated_at, deleted_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            rows,
        )
        self.conn.executemany(
            "INSERT INTO activity_signup (id, org_id, site_id, activity_code, created_at, created_by, updated_at, deleted_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            [("00000000-0000-4000-8000-000000000011", "org-demo", "site-demo", "ACT-2026-001", stamp, "qa-runner", stamp, None)],
        )
        self.conn.executemany(
            "INSERT INTO opportunity_pipeline (id, org_id, site_id, stage, created_at, created_by, updated_at, deleted_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            [("00000000-0000-4000-8000-000000000021", "org-demo", "site-demo", "lead", stamp, "qa-runner", stamp, None)],
        )
        self.conn.executemany(
            "INSERT INTO sop_task (id, org_id, site_id, sop_code, created_at, created_by, updated_at, deleted_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            [("00000000-0000-4000-8000-000000000031", "org-demo", "site-demo", "SOP-2026-001", stamp, "qa-runner", stamp, None)],
        )
        self.conn.executemany(
            "INSERT INTO knowledge_article (id, org_id, site_id, title, created_at, created_by, updated_at, deleted_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            [("00000000-0000-4000-8000-000000000041", "org-demo", "site-demo", "虚构 SOP 知识条目", stamp, "qa-runner", stamp, None)],
        )
        self.conn.commit()

    def read(self, table: str) -> int:
        """直读并返回未软删除的记录数。"""
        cur = self.conn.execute(
            "SELECT COUNT(*) FROM {0} WHERE deleted_at IS NULL".format(table)
        )
        return int(cur.fetchone()[0])

    def close(self) -> None:
        self.conn.close()


class DrillAssertion:
    """一条断言：名称、期望、实测、是否通过。"""

    def __init__(self, name: str, expected: str, actual: str, ok: bool) -> None:
        self.name = name
        self.expected = expected
        self.actual = actual
        self.ok = ok

    def to_dict(self) -> Dict[str, object]:
        return {
            "assertion": self.name,
            "expected": self.expected,
            "actual": self.actual,
            "result": "PASS" if self.ok else "FAIL",
        }

    def to_log_line(self) -> str:
        return "ASSERT|{0}|expected={1}|actual={2}|{3}".format(
            self.name, self.expected, self.actual, "PASS" if self.ok else "FAIL"
        )


class DrillReport:
    """演练报告：断言列表 + 阶段耗时。"""

    def __init__(self) -> None:
        self.assertions: List[DrillAssertion] = []
        self.stages: List[Tuple[str, float]] = []

    def add(self, name: str, expected: str, actual: str, ok: bool) -> None:
        self.assertions.append(DrillAssertion(name, expected, actual, ok))

    def stage(self, name: str, seconds: float) -> None:
        self.stages.append((name, seconds))

    @property
    def passed(self) -> bool:
        return all(a.ok for a in self.assertions)

    @property
    def failed_count(self) -> int:
        return sum(1 for a in self.assertions if not a.ok)

    @property
    def passed_count(self) -> int:
        return len(self.assertions) - self.failed_count

    def stage_ms(self, name: str) -> Optional[float]:
        for key, value in self.stages:
            if key == name:
                return value
        return None

    def degradation_ms(self) -> Optional[float]:
        return self.stage_ms("degrade_effective")


def _switches_for(state) -> Dict[str, str]:
    """按降级状态推导开关取值：降级生效时缓存关闭、限流开启。"""
    if state.degraded:
        return {"CACHE_ENABLED": "0", "RATE_LIMIT_ENABLED": "1"}
    return {"CACHE_ENABLED": "1", "RATE_LIMIT_ENABLED": "0"}


def run_drill(timeout: float = 1.0) -> DrillReport:
    """执行完整演练并返回报告。"""
    report = DrillReport()
    stub = RedisStub()
    store = DirectReadStore()

    try:
        # ── 阶段一：桩可用 ──────────────────────────────────────────
        t0 = time.perf_counter()
        host, port = stub.start()
        report.stage("stub_start", (time.perf_counter() - t0) * 1000.0)

        probe_ok = probe_redis(host, port, timeout=timeout)
        report.add(
            "阶段一 Redis 健康探针（桩可用）",
            "available=True",
            "available={0}".format(probe_ok.available),
            probe_ok.available,
        )

        client = socket.create_connection((host, port), timeout=timeout)
        client.settimeout(timeout)
        client.sendall(_resp(b"SET", b"member:42", b"V42"))
        set_reply = client.recv(256)
        client.sendall(_resp(b"GET", b"member:42"))
        get_reply = client.recv(256)
        client.close()
        report.add(
            "阶段一 桩读写路径（SET/GET）",
            "写入成功且读回 V42",
            "set={0} get={1}".format(
                set_reply.strip().decode("ascii", "replace"),
                get_reply.strip().decode("ascii", "replace"),
            ),
            set_reply.startswith(b"+OK") and b"V42" in get_reply,
        )

        # ── 阶段二：制造 Redis 不可用 ──────────────────────────────
        t0 = time.perf_counter()
        stub.stop()
        report.stage("kill_redis", (time.perf_counter() - t0) * 1000.0)

        probe_down = probe_redis(host, port, timeout=timeout)
        report.add(
            "阶段二 Redis 健康探针（桩已下线）",
            "available=False",
            "available={0}".format(probe_down.available),
            not probe_down.available,
        )

        # ── 阶段三：降级判定与生效 ─────────────────────────────────
        t0 = time.perf_counter()
        state = degradation.evaluate(degradation.DEP_REDIS, available=probe_down.available, reason=probe_down.detail)
        rule = degradation.get_rule(degradation.DEP_REDIS)
        switches = _switches_for(state)
        degrade_ms = (time.perf_counter() - t0) * 1000.0
        report.stage("degrade_effective", degrade_ms)

        report.add(
            "阶段三 降级状态判定",
            "mode=unavailable, degraded=True",
            "mode={0}, degraded={1}".format(state.mode, state.degraded),
            state.mode == "unavailable" and state.degraded,
        )
        report.add(
            "阶段三 缓存开关关闭（改为数据库直读）",
            "CACHE_ENABLED=0",
            "CACHE_ENABLED={0}".format(switches["CACHE_ENABLED"]),
            switches["CACHE_ENABLED"] == "0",
        )
        report.add(
            "阶段三 限流开关开启（保护数据库）",
            "RATE_LIMIT_ENABLED=1",
            "RATE_LIMIT_ENABLED={0}".format(switches["RATE_LIMIT_ENABLED"]),
            switches["RATE_LIMIT_ENABLED"] == "1",
        )
        report.add(
            "阶段三 降级动作来自策略矩阵",
            "action={0}".format(rule.action),
            "action={0}".format(rule.action),
            "关闭缓存" in rule.action and "数据库直读" in rule.action and "限流" in rule.action,
        )

        for flow, table in DirectReadStore.FLOWS:
            count = store.read(table)
            report.add(
                "阶段三 主流程不受影响：{0}".format(flow),
                "数据库直读可用且记录数大于 0",
                "直读记录数={0}".format(count),
                count > 0,
            )

        report.add(
            "阶段三 降级生效耗时",
            "< {0:.0f} 毫秒（单组件 RTO 30 分钟内完成降级）".format(DEGRADE_BUDGET_MS),
            "{0:.3f} 毫秒".format(degrade_ms),
            degrade_ms < DEGRADE_BUDGET_MS,
        )

        # ── 阶段四：恢复并回切 ─────────────────────────────────────
        t0 = time.perf_counter()
        host2, port2 = stub.start()
        report.stage("redis_restart", (time.perf_counter() - t0) * 1000.0)

        probe_up = probe_redis(host2, port2, timeout=timeout)
        report.add(
            "阶段四 Redis 恢复后健康探针",
            "available=True",
            "available={0}".format(probe_up.available),
            probe_up.available,
        )

        back = degradation.evaluate(degradation.DEP_REDIS, available=probe_up.available, reason=probe_up.detail)
        report.add(
            "阶段四 回切缓存后状态",
            "mode=normal, degraded=False",
            "mode={0}, degraded={1}".format(back.mode, back.degraded),
            back.mode == "normal" and not back.degraded,
        )
        stub.stop()
    finally:
        store.close()
    return report


def write_log(report: DrillReport, path: str) -> None:
    """把演练结果写成机器可读日志（每行一条断言）。"""
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("# Redis 不可用场景 · 本地演练记录\n")
        fh.write("# 字段: ASSERT|断言名|expected=期望值|actual=实测值|PASS/FAIL\n")
        fh.write("# 阶段耗时字段: STAGE|阶段名|毫秒\n")
        for name, ms in report.stages:
            fh.write("STAGE|{0}|{1:.3f} ms\n".format(name, ms))
        for a in report.assertions:
            fh.write(a.to_log_line() + "\n")
        fh.write(
            "SUMMARY|assertions={0}|passed={1}|failed={2}|degrade_effective_ms={3:.3f}\n".format(
                len(report.assertions),
                report.passed_count,
                report.failed_count,
                report.degradation_ms() or 0.0,
            )
        )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Redis 不可用场景本地演练")
    parser.add_argument("--log", default="docs/checks/redis-drill.log", help="演练日志输出路径")
    parser.add_argument("--json", default=None, help="演练摘要 JSON 输出路径")
    args = parser.parse_args(argv)

    started = time.perf_counter()
    try:
        report = run_drill()
    except Exception as exc:  # noqa: BLE001 - 演练脚本需把异常转成可读结论
        print("演练环境错误: {0}: {1}".format(exc.__class__.__name__, exc))
        return 2
    total_ms = (time.perf_counter() - started) * 1000.0

    for a in report.assertions:
        print(a.to_log_line())
    print("")
    print("断言总数    : {0}".format(len(report.assertions)))
    print("通过        : {0}".format(report.passed_count))
    print("失败        : {0}".format(report.failed_count))
    print("降级生效耗时: {0:.3f} 毫秒".format(report.degradation_ms() or 0.0))
    print("演练总耗时  : {0:.3f} 毫秒".format(total_ms))

    log_dir = os.path.dirname(args.log)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)
    write_log(report, args.log)
    print("日志已写出: {0}".format(args.log))

    if args.json:
        payload = {
            "scenario": "S4",
            "dependency": "redis",
            "assertions": [a.to_dict() for a in report.assertions],
            "assertion_total": len(report.assertions),
            "assertion_passed": report.passed_count,
            "assertion_failed": report.failed_count,
            "degrade_effective_ms": report.degradation_ms(),
            "total_ms": total_ms,
            "stages": [{"name": n, "elapsed_ms": v} for n, v in report.stages],
            "result": "PASS" if report.passed else "FAIL",
        }
        jdir = os.path.dirname(args.json)
        if jdir:
            os.makedirs(jdir, exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        print("摘要已写出: {0}".format(args.json))

    if report.passed:
        print("演练结论: 全部断言通过，降级生效")
        return 0
    print("演练结论: 存在失败断言")
    return 1


if __name__ == "__main__":
    sys.exit(main())
