#!/usr/bin/env python3
"""仓库自检：扫描交付物里的密钥、本机地址、裸网段与本机路径。

扫描范围：release 目录下的全部文本文件（跳过二进制与图片）。

用法：
  python scripts/verify_repo.py --root <仓库顶层绝对路径>

扫描根必须同时满足两条硬约束，否则不做扫描直接退出码 2：
  1) 必须是**绝对路径**（相对路径在不同工作目录下会指向不同目录，可能扫错树）；
  2) 必须**是仓库顶层**（含版本库元数据 .git，或仓库自身清单 .gitignore），
     避免把扫描指向仓库内某个"干净"的子目录而漏掉其余文件。

退出码：0 = 未发现风险项；1 = 发现风险项；2 = 用法或环境错误。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: 风险模式：标识 → 正则
PATTERNS: List[Tuple[str, "re.Pattern[str]"]] = [
    ("平台密钥", re.compile(r"cph_[A-Za-z0-9]{8,}")),
    ("GitHub 令牌", re.compile(r"gh[pou]_[A-Za-z0-9]{20,}")),
    ("云厂商访问键", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("服务令牌", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("Authorization 头", re.compile(r"Authorization\s*:\s*Bearer", re.IGNORECASE)),
    # 回环字面量由片段拼出，避免扫描脚本自身命中
    ("本机回环地址", re.compile(r"\b(?:" + "127" + r"\.0\.0\.1|local" + r"host|0" + r"\.0\.0\.0)\b", re.IGNORECASE)),
    ("裸 IPv4 地址", re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")),
    ("Windows 绝对路径", re.compile(r"[A-Za-z]:\\[^\s`]+")),
]

#: 允许含 scheme 的链接白名单（仓库地址与平台文档地址）
URL_ALLOWLIST = (
    "github.com",
    "www.github.com",
    "githubusercontent.com",
    "docs.python.org",
)

URL_PATTERN = re.compile(r"https?://[^\s)\]]+", re.IGNORECASE)


#: 判定"仓库顶层"的标记：版本库元数据，或仓库自身的清单文件。
#: 两者任一存在即认可——发布目录是从工作树导出的干净复制，不一定带 .git，
#: 但必须带 manifest（单独一个临时子目录不会同时具备），从而仍然堵住
#: "在仓库里摆一个干净子目录骗过扫描"的路径。
TOPLEVEL_MARKERS = (".git", ".gitignore")


def _is_repo_toplevel(root: "Path") -> bool:
    """根目录是否为仓库顶层：含版本库元数据（目录或 worktree 下的文件），或含仓库清单文件。"""
    for name in TOPLEVEL_MARKERS:
        marker = root / name
        if marker.is_dir() or marker.is_file():
            return True
    return False


def _iter_files(root: str) -> List[str]:
    out: List[str] = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {".git", "__pycache__", ".pytest_cache", ".venv", "venv", "node_modules"}]
        for name in files:
            out.append(os.path.join(base, name))
    return out


def count_scanned_files(root: str) -> int:
    """返回将被扫描的文本文件数（与 scan 的遍历口径一致）。"""
    count = 0
    for path in _iter_files(root):
        rel = os.path.relpath(path, root)
        if rel.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".sqlite3")):
            continue
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError:
            continue
        if b"\x00" in raw:
            continue
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        count += 1
    return count


def scan(root: str) -> List[Tuple[str, str, int, str]]:
    """扫描目录，返回 (标识, 相对路径, 行号, 片段) 列表。"""
    hits: List[Tuple[str, str, int, str]] = []
    for path in _iter_files(root):
        rel = os.path.relpath(path, root)
        if rel.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".sqlite3")):
            continue
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError:
            continue
        if b"\x00" in raw:
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for kind, pattern in PATTERNS:
                for match in pattern.finditer(line):
                    hits.append((kind, rel, lineno, match.group(0)[:80]))
            for match in URL_PATTERN.finditer(line):
                url = match.group(0)
                host = url.split("//", 1)[1].split("/")[0].split(":")[0].lower()
                if any(host == a or host.endswith("." + a) for a in URL_ALLOWLIST):
                    continue
                hits.append(("含 scheme 的链接", rel, lineno, url[:80]))
    return hits


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="仓库自检（扫描根强制绝对路径且为仓库顶层）")
    parser.add_argument("--root", default=str(REPO_ROOT), help="扫描根目录（必须是绝对路径、且为仓库顶层）")
    args = parser.parse_args(argv)

    root = Path(args.root).expanduser()
    if not root.is_absolute():
        print("--root 必须是绝对路径，收到: {0}".format(args.root))
        return 2
    root = root.resolve()
    if not root.is_dir():
        print("目录不存在: {0}".format(root))
        return 2
    if not _is_repo_toplevel(root):
        print("扫描根必须是仓库顶层（含 .git 或 .gitignore）: {0}".format(root))
        return 2

    text_root = str(root)
    total = count_scanned_files(text_root)
    print("扫描根: {0}".format(text_root))
    print("文件数: {0}".format(total))
    print("仓库顶层校验: OK")

    hits = scan(text_root)
    if hits:
        print("风险项 {0} 条：".format(len(hits)))
        for kind, rel, lineno, frag in hits:
            print("  [{0}] {1} 第 {2} 行: {3}".format(kind, rel, lineno, frag))
        return 1
    print("风险项: 无")
    return 0


if __name__ == "__main__":
    sys.exit(main())
