"""依赖可用性探测。

本模块提供 Redis 可用性探测：连接 + PING，失败时归类为不可用并记录原因与耗时。
探测只做只读操作，不写入业务数据，不依赖任何外部账号。

安全约束：探测目标**只允许回环地址**（IPv4 回环网段或 IPv6 回环地址）。解析结果中只要出现
非回环地址，立即判为不可用并拒绝连接，不会对任何外部主机发起网络探测。
"""
from __future__ import annotations

import ipaddress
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
    """把主机名解析为可直接连接的地址，并校验其落在回环网段内。

    约束：**先校验后连接**。对 getaddrinfo 返回的每一个地址做回环校验，
    一旦发现非回环地址立即抛 RedisUnavailable，调用方不会执行任何 connect；
    因此真正的 socket 连接只可能指向 IPv4 回环网段或 IPv6 回环地址。
    地址字面量由系统解析结果给出，本仓库不写死任何具体网段。
    """
    try:
        infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    except OSError as exc:
        raise RedisUnavailable("地址解析失败: {0}".format(exc)) from exc
    if not infos:
        raise RedisUnavailable("地址解析无结果")
    for _family, _socktype, _proto, _canon, sockaddr in infos:
        address = str(sockaddr[0]).split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError as exc:
            raise RedisUnavailable("地址解析结果非法: {0}".format(address)) from exc
        if not ip.is_loopback:
            raise RedisUnavailable("拒绝探测非回环地址: " + address)
    family, _socktype, _proto, _canon, sockaddr = infos[0]
    address = str(sockaddr[0])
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
    # 连接前完成回环校验：校验失败直接返回不可用，不消耗连接超时
    try:
        address, resolved_port = _resolve_endpoint(host, port)
    except RedisUnavailable as exc:
        elapsed = (time.perf_counter() - started) * 1000.0
        return ProbeResult(target=target, available=False, elapsed_ms=elapsed, detail=str(exc))
    try:
        result = _roundtrip(address, resolved_port, timeout, auth_code)
    except RedisUnavailable as exc:
        result = (False, str(exc))
    except OSError as exc:
        result = (False, exc.__class__.__name__ + ": " + str(exc))
    elapsed = (time.perf_counter() - started) * 1000.0
    available, detail = result
    if available:
        return ProbeResult(target=target, available=True, elapsed_ms=elapsed, detail="PING 返回 PONG")
    return ProbeResult(target=target, available=False, elapsed_ms=elapsed, detail=detail)



def _roundtrip(address: str, port: int, timeout: float, auth_code: Optional[str]) -> Tuple[bool, str]:
    """建立一次连接并完成 AUTH/PING 往返。

    - 任何连接或协议异常都以 (False, 原因) 返回，并当场关闭套接字；
    - 超时值按「连接 + 收尾」整体预算计算，单次探测不会因二次等待而翻倍。
    """
    budget = max(timeout, 0.05)
    deadline = time.perf_counter() + budget
    with socket.create_connection((address, port), timeout=budget) as sock:
        # 每次收发的超时取剩余预算，整体不超过 timeout，避免「连接 + 读」各等一份
        sock.settimeout(max(deadline - time.perf_counter(), 0.001))
        if auth_code:
            sock.sendall(_encode(b"AUTH", auth_code.encode("utf-8")))
            sock.settimeout(max(deadline - time.perf_counter(), 0.001))
            if not sock.recv(256).startswith(b"+OK"):
                return False, "认证失败"
        sock.sendall(_encode(b"PING"))
        sock.settimeout(max(deadline - time.perf_counter(), 0.001))
        reply = sock.recv(256)
        if not reply.startswith(b"+PONG"):
            return False, "PING 应答异常"
    return True, "PING 返回 PONG"
