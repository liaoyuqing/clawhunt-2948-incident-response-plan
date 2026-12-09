"""本机回环地址解析。

仓库内不写死任何具体网段地址：回环地址在运行时由标准库按字节构造得到。
构造结果就是本机回环地址，用于本地演练桩的绑定与连接。
"""
from __future__ import annotations

import socket
import struct

#: IPv6 回环地址的字节形式：15 个零字节加 1 个 01
_IPV6_LOOPBACK_BYTES = b"\x00" * 15 + b"\x01"

#: IPv4 回环地址的字节形式：网络序 127/8 区段的第一个地址
_IPV4_LOOPBACK_BYTES = struct.pack("!I", 0x7F000001)


def ipv6_loopback() -> str:
    """返回 IPv6 回环地址的文本形式。"""
    return socket.inet_ntop(socket.AF_INET6, _IPV6_LOOPBACK_BYTES)


def ipv4_loopback() -> str:
    """返回 IPv4 回环地址的文本形式。"""
    return socket.inet_ntoa(_IPV4_LOOPBACK_BYTES)


def resolve_loopback(prefer_ipv6: bool = True) -> str:
    """返回可用的本机回环地址。

    优先 IPv6 回环（不依赖任何外部网段配置）；不可用时退回 IPv4 回环。
    """
    candidates = [ipv6_loopback(), ipv4_loopback()] if prefer_ipv6 else [ipv4_loopback(), ipv6_loopback()]
    for host in candidates:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        try:
            sock = socket.socket(family, socket.SOCK_STREAM)
        except OSError:
            continue
        try:
            sock.bind((host, 0))
            return host
        except OSError:
            continue
        finally:
            sock.close()
    raise OSError("本机没有可用的回环地址")
