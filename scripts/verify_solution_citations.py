#!/usr/bin/env python3
"""交付正文自检：正文里的源码切片必须与仓库文件逐字一致。

正文里用如下标记引用仓库源码：

    ```python
    <<<FILE:incidentops/degradation.py:120-138>>>
    ...源码原文...
    ```

本脚本解析正文中的标记，按行号到仓库文件取对应区间，逐字比对。
比对结果完全一致才返回 0。

用法：
  python scripts/verify_solution_citations.py --text <正文路径>

退出码：0 = 全部切片 EXACT=True；1 = 有切片不一致；2 = 用法或环境错误。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from typing import List, Optional, Tuple

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MARKER_RE = re.compile(r"^<<<FILE:(?P<path>[^:]+):(?P<start>\d+)-(?P<end>\d+)>>>$")


def _read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read().replace("\r\n", "\n")


def _slice(repo_file: str, start: int, end: int) -> str:
    lines = _read_text(os.path.join(REPO_ROOT, repo_file)).split("\n")
    return "\n".join(lines[start - 1:end])


def check(text: str) -> Tuple[List[Tuple[str, int, int, bool, str]], int]:
    """比对正文里的每个源码切片，返回 (结果列表, 切片数)。"""
    results: List[Tuple[str, int, int, bool, str]] = []
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines):
        m = MARKER_RE.match(lines[i].strip())
        if not m:
            i += 1
            continue
        repo_file = m.group("path")
        start = int(m.group("start"))
        end = int(m.group("end"))
        body: List[str] = []
        j = i + 1
        while j < len(lines) and not lines[j].strip().startswith("```"):
            body.append(lines[j])
            j += 1
        quoted = "\n".join(body)
        actual = _slice(repo_file, start, end)
        exact = quoted.strip("\n") == actual.strip("\n")
        results.append((repo_file, start, end, exact, "" if exact else quoted[:120]))
        i = j + 1
    return results, len(results)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="交付正文源码切片逐字比对")
    parser.add_argument("--text", required=True, help="交付正文路径")
    args = parser.parse_args(argv)
    if not os.path.exists(args.text):
        print("正文不存在: {0}".format(args.text))
        return 2
    results, total = check(_read_text(args.text))
    print("源码切片数: {0}".format(total))
    bad = 0
    for repo_file, start, end, exact, frag in results:
        status = "EXACT=True" if exact else "EXACT=False"
        print("  {0} {1}:{2}-{3} {4}".format(status, repo_file, start, end, frag))
        if not exact:
            bad += 1
    print("一致: {0} / 不一致: {1}".format(total - bad, bad))
    if total == 0:
        print("正文里没有源码切片标记")
        return 2
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
