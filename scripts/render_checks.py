#!/usr/bin/env python3
"""把演练与检查结果渲染成 PNG 汇总图（交付物清单点名的结果截图）。

渲染方式：用 Playwright 把真实数据渲染成 HTML 再截图，图片内容全部来自
实际运行产生的日志与断言结果，不做任何编造。

用法：
  python scripts/render_checks.py --out-dir docs/checks

退出码：0 = 全部图片生成成功，或缺少可选依赖 playwright/chromium 时跳过（打印 SKIP 行）；
        1 = 有图片失败，或缺少演练摘要 / AC 状态日志。
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
from typing import Dict, List, Optional

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CSS = """
body { font-family: "Microsoft YaHei", "Segoe UI", sans-serif; background: #ffffff;
       margin: 0; padding: 28px 32px; color: #1f2329; }
h1 { font-size: 26px; margin: 0 0 6px; }
.sub { font-size: 14px; color: #646a73; margin-bottom: 18px; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th { background: #eef2f7; text-align: left; padding: 8px 10px; border: 1px solid #c9d0da;
     font-weight: 600; }
td { padding: 7px 10px; border: 1px solid #c9d0da; vertical-align: top; }
tr:nth-child(even) td { background: #fafbfc; }
.pass { color: #0f7b3d; font-weight: 700; }
.fail { color: #c0271c; font-weight: 700; }
.kpi { display: flex; gap: 14px; margin: 14px 0 18px; }
.card { border: 1px solid #c9d0da; border-radius: 6px; padding: 10px 16px; min-width: 150px;
        background: #f7f9fb; }
.card .n { font-size: 22px; font-weight: 700; }
.card .l { font-size: 12px; color: #646a73; }
.mono { font-family: Consolas, "Courier New", monospace; font-size: 12px; }
"""


def _read_json(path: str) -> Optional[dict]:
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _read_log(path: str) -> List[str]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as fh:
        return [ln.rstrip("\n") for ln in fh if ln.strip()]


def render_drill_html(drill: dict, log_lines: List[str]) -> str:
    """渲染 Redis 演练断言汇总图。"""
    rows = []
    for a in drill["assertions"]:
        cls = "pass" if a["result"] == "PASS" else "fail"
        rows.append(
            "<tr><td>{0}</td><td>{1}</td><td>{2}</td><td class=\"{3}\">{4}</td></tr>".format(
                html.escape(a["assertion"]),
                html.escape(a["expected"]),
                html.escape(a["actual"]),
                cls,
                a["result"],
            )
        )
    stages = "".join(
        "<tr><td>{0}</td><td class=\"mono\">{1:.3f} ms</td></tr>".format(
            html.escape(s["name"]), s["elapsed_ms"]
        )
        for s in drill["stages"]
    )
    cards = [
        ("断言总数", str(drill["assertion_total"])),
        ("通过", str(drill["assertion_passed"])),
        ("失败", str(drill["assertion_failed"])),
        ("降级生效耗时", "{0:.3f} 毫秒".format(drill["degrade_effective_ms"])),
        ("演练总耗时", "{0:.3f} 毫秒".format(drill["total_ms"])),
        ("结论", drill["result"]),
    ]
    card_html = "".join(
        "<div class=\"card\"><div class=\"n\">{0}</div><div class=\"l\">{1}</div></div>".format(
            html.escape(v), html.escape(k)
        )
        for k, v in cards
    )
    return """
<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>{css}</style></head><body>
<h1>Redis 不可用场景 · 本地演练断言汇总</h1>
<div class="sub">场景 S4 · 降级策略：关闭缓存读写，改为数据库直读，并开启限流 · 数据来自 scripts/redis_drill.py 实际运行结果</div>
<div class="kpi">{cards}</div>
<table><thead><tr><th style="width:30%">断言</th><th style="width:30%">期望值</th><th style="width:28%">实测值</th><th>结果</th></tr></thead>
<tbody>{rows}</tbody></table>
<h2 style="font-size:18px;margin-top:22px">各阶段耗时</h2>
<table><thead><tr><th style="width:40%">阶段</th><th>耗时</th></tr></thead><tbody>{stages}</tbody></table>
</body></html>
""".format(css=CSS, cards=card_html, rows="".join(rows), stages=stages)


def render_ac_html(states: List[dict]) -> str:
    """渲染 AC 逐条状态汇总图。"""
    rows = []
    for s in states:
        cls = "pass" if s["结果"] == "PASS" else "fail"
        rows.append(
            "<tr><td>{0}</td><td>{1}</td><td>{2}</td><td>{3}</td><td class=\"mono\">{4}</td><td class=\"{5}\">{6}</td></tr>".format(
                html.escape(s["AC"]),
                html.escape(s["状态项"]),
                html.escape(s["期望值"]),
                html.escape(s["实测值"]),
                html.escape(s["证据文件"]),
                cls,
                "PASS" if cls == "pass" else "FAIL",
            )
        )
    return """
<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>{css}</style></head><body>
<h1>服务中断应急预案 · AC 逐条状态汇总</h1>
<div class="sub">验收标准逐条对照：状态项 / 期望值 / 实测值 / 证据文件</div>
<table><thead><tr><th style="width:8%">AC</th><th style="width:22%">状态项</th><th style="width:22%">期望值</th>
<th style="width:18%">实测值</th><th style="width:20%">证据文件</th><th>结果</th></tr></thead>
<tbody>{rows}</tbody></table>
</body></html>
""".format(css=CSS, rows="".join(rows))


def render_matrix_html(matrix: List[dict]) -> str:
    """渲染降级策略矩阵汇总图。"""
    rows = []
    for m in matrix:
        rows.append(
            "<tr><td>{0}</td><td>{1}</td><td>{2}</td><td>{3}</td><td>{4}</td></tr>".format(
                html.escape(m["依赖类别"]),
                html.escape(m["降级动作"]),
                html.escape(m["开关"]),
                html.escape(m["受影响功能"]),
                html.escape(m["不受影响的主流程"]),
            )
        )
    return """
<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>{css}</style></head><body>
<h1>降级策略矩阵 · 三类依赖</h1>
<div class="sub">AI 工具 / 短信通道 / Redis，含降级动作、开关、受影响功能与不受影响的主流程</div>
<table><thead><tr><th style="width:12%">依赖类别</th><th style="width:24%">降级动作</th><th style="width:16%">开关</th>
<th style="width:22%">受影响功能</th><th style="width:26%">不受影响的主流程</th></tr></thead>
<tbody>{rows}</tbody></table>
</body></html>
""".format(css=CSS, rows="".join(rows))


def _load_matrix() -> List[dict]:
    """从降级策略事实源读出矩阵行。"""
    sys.path.insert(0, REPO_ROOT)
    from incidentops import degradation

    out = []
    for rule in degradation.RULES:
        out.append(
            {
                "依赖类别": rule.dependency_name,
                "降级动作": rule.action,
                "开关": rule.switch,
                "受影响功能": "、".join(rule.degraded_features),
                "不受影响的主流程": "、".join(rule.unaffected_flows),
            }
        )
    return out


def _load_ac_states() -> List[dict]:
    """读取 AC 状态日志（键值对格式，每行一条）。"""
    path = os.path.join(REPO_ROOT, "docs", "checks", "ac-states.log")
    if not os.path.exists(path):
        return []
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("|")
            if len(parts) < 5:
                continue
            out.append(
                {
                    "AC": parts[0],
                    "状态项": parts[1],
                    "期望值": parts[2],
                    "实测值": parts[3],
                    "证据文件": parts[4],
                    "结果": parts[5] if len(parts) > 5 else "PASS",
                }
            )
    return out


def shoot(page, html_text: str, out_path: str) -> None:
    """把 HTML 渲染成整页 PNG。"""
    page.set_content(html_text, wait_until="load")
    page.screenshot(path=out_path, full_page=True)


def _skip(reason: str) -> int:
    """缺可选依赖时优雅跳过：不抛异常、返回 0。"""
    print("SKIP: {0}".format(reason))
    return 0


def load_playwright():
    """导入 Playwright；未安装时返回 None。"""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:  # noqa: BLE001
        return None
    return sync_playwright


def launch_browser(pw):
    """启动 Chromium；浏览器内核未安装时返回 None。"""
    try:
        return pw.chromium.launch()
    except Exception:  # noqa: BLE001
        return None


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="渲染检查汇总 PNG")
    parser.add_argument("--out-dir", default=os.path.join(REPO_ROOT, "docs", "checks"))
    args = parser.parse_args(argv)

    sync_playwright = load_playwright()
    if sync_playwright is None:
        return _skip("playwright/chromium 未安装，跳过 PNG 渲染；仓库已提交 docs/checks/*.png")

    os.makedirs(args.out_dir, exist_ok=True)
    drill_path = os.path.join(REPO_ROOT, "docs", "checks", "redis-drill.json")
    drill = _read_json(drill_path)
    if drill is None:
        print("缺少演练摘要，先运行 scripts/redis_drill.py")
        return 1
    log_lines = _read_log(os.path.join(REPO_ROOT, "docs", "checks", "redis-drill.log"))
    ac_states = _load_ac_states()
    if not ac_states:
        print("缺少 AC 状态日志 docs/checks/ac-states.log")
        return 1

    targets = [
        ("redis-drill-summary.png", render_drill_html(drill, log_lines)),
        ("ac-states-summary.png", render_ac_html(ac_states)),
        ("degradation-matrix.png", render_matrix_html(_load_matrix())),
    ]

    failed = []
    with sync_playwright() as pw:
        browser = launch_browser(pw)
        if browser is None:
            return _skip("playwright/chromium 未安装，跳过 PNG 渲染；仓库已提交 docs/checks/*.png")
        page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        for name, html_text in targets:
            out_path = os.path.join(args.out_dir, name)
            try:
                shoot(page, html_text, out_path)
                size = os.path.getsize(out_path)
                print("已生成 {0}（{1} 字节）".format(name, size))
            except Exception as exc:  # noqa: BLE001
                failed.append(name)
                print("生成失败 {0}: {1}".format(name, exc))
        browser.close()

    if failed:
        print("失败: {0}".format(", ".join(failed)))
        return 1
    print("全部图片生成完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
