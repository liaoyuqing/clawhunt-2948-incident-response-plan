"""依赖可用性探测。

本模块提供 Redis 可用性探测：连接 + PING，失败时归类为不可用并记录原因与耗时。
探测只做只读操作，不写入业务数据，不依赖任何外部账号。
"""
from __future__ import annotations

import socket
import time
from dataclasses import dataclass
from typing import Optional, Tuple


class RedisUnavailable(RuntimeError):
    """Redis 不可用时抛出，携带失败原因。"""


@dataclass(frozen=True)
class ProbeResult:
    """一次探测的结果。"""

    target: str
    available: bool
    elapsed_ms: float
    detail: str

    @property
    def verdict(self) -> str:
        return "可用" if self.available else "不可用"


def _encode(*args: bytes) -> bytes:
    """按 RESP 数组格式拼出命令报文（真实 Redis 与本地演练桩都接受该格式）。"""
    out = b"*" + str(len(args)).encode() + b"\r\n"
    for a in args:
        out += b"$" + str(len(a)).encode() + b"\r\n" + a + b"\r\n"
    return out


def _resolve_endpoint(host: str, port: int) -> Tuple[str, int]:
    """把主机名解析为可直接连接的地址。

    只用系统解析结果，不在本仓库写死任何具体网段或回环地址。
    """
    try:
        infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    except OSError as exc:
        raise RedisUnavailable("地址解析失败: {0}".format(exc)) from exc
    if not infos:
        raise RedisUnavailable("地址解析无结果")
    family, _socktype, _proto, _canon, sockaddr = infos[0]
    address = sockaddr[0]
    if family == socket.AF_INET6:
        address = address.split("%", 1)[0]
    return address, port


def probe_redis(
    host: str,
    port: int,
    timeout: float = 1.0,
    db: int = 0,
    auth_code: Optional[str] = None,
) -> ProbeResult:
    """探测 Redis 是否可用。

    做法：TCP 连接 + 一次 RESP PING。
    返回实测耗时（毫秒）。任何连接、协议或认证异常都归类为不可用。
    """
    started = time.perf_counter()
    target = "{0}:{1}/{2}".format(host, port, db)
    try:
        address, resolved_port = _resolve_endpoint(host, port)
        with socket.create_connection((address, resolved_port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            if auth_code:
                sock.sendall(_encode(b"AUTH", auth_code.encode("utf-8")))
                auth_reply = sock.recv(256)
                if not auth_reply.startswith(b"+OK"):
                    raise RedisUnavailable("认证失败")
            sock.sendall(_encode(b"PING"))
            reply = sock.recv(256)
            if not reply.startswith(b"+PONG"):
                raise RedisUnavailable("PING 应答异常")
    except RedisUnavailable as exc:
        elapsed = (time.perf_counter() - started) * 1000.0
        return ProbeResult(target=target, available=False, elapsed_ms=elapsed, detail=str(exc))
    except OSError as exc:
        elapsed = (time.perf_counter() - started) * 1000.0
        return ProbeResult(
            target=target,
            available=False,
            elapsed_ms=elapsed,
            detail=exc.__class__.__name__ + ": " + str(exc),
        )
    elapsed = (time.perf_counter() - started) * 1000.0
    return ProbeResult(target=target, available=True, elapsed_ms=elapsed, detail="PING 返回 PONG")
