
"""对内与对外通报模板。

模板正文只含角色与模板变量（用方括号包裹），不含任何真实名称或联系方式。
"""
from __future__ import annotations

from typing import List

from .models import Notice

#: 通报模板变量清单
TEMPLATE_VARIABLES: List[str] = [
    "[故障指挥]",
    "[开始时间]",
    "[结束时间]",
    "[更新时间]",
    "[场景编号]",
    "[影响范围]",
    "[角色清单]",
    "[已完成动作]",
    "[下一步动作]",
    "[预计时间]",
    "[预计恢复时间]",
    "[处置进展]",
    "[主流程状态]",
    "[替代方式]",
    "[是否只读]",
    "[核对结论]",
    "[客服角色]",
]

#: 渠道说明
CHANNEL_NOTES: List[str] = [
    "工作台公告：对内，发给工作台全体成员与驻场支持团队",
    "小程序公告：对外，发给会员端用户可见的公告位",
    "官网公告：对外，发给访问官网的访客",
    "会员群通知：对外，发给会员企业群",
]


def all_notices(scenario) -> List[Notice]:
    """返回某个场景的全部通报模板（对内 + 对外）。"""
    return list(scenario.internal_notices) + list(scenario.external_notices)


def template_text(scenario) -> str:
    """把一个场景的通报模板渲染成纯文本，供脚本与文档使用。"""
    lines: List[str] = []
    lines.append("场景 {0} {1}".format(scenario.code, scenario.title))
    lines.append("")
    lines.append("对内通报模板：")
    for n in scenario.internal_notices:
        lines.append("- 渠道：{0}｜阶段：{1}".format(n.channel, n.phase))
        lines.append("  {0}".format(n.body))
    lines.append("")
    lines.append("对外通报模板：")
    for n in scenario.external_notices:
        lines.append("- 渠道：{0}｜阶段：{1}".format(n.channel, n.phase))
        lines.append("  {0}".format(n.body))
    return "\n".join(lines)
