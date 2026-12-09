"""会员空间平台 · 服务中断应急预案工具包。

模块划分：
- models       数据模型（场景、动作、通报、恢复判据）
- scenarios   5 个服务中断场景的唯一事实源
- degradation  降级策略矩阵与降级判定
- probes       依赖可用性探测（Redis / TCP）
- recovery    恢复判据评估
- rto         RTO / RPO 目标与达成评估
- notify      对内与对外通报模板
- checklist   预案启动记录表
- render      由事实源渲染 Markdown 预案与表格
"""

__version__ = "1.0.0"
