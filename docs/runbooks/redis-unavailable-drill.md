# Redis 不可用场景 · 本地演练记录

演练环境：本地启动 Redis 协议桩（仅实现 PING / ECHO / SET / GET / DEL / SETEX / QUIT），绑定本机回环地址的随机空闲端口；随后关闭桩的监听套接字制造真实不可用。降级后的数据库直读路径使用本地 SQLite，表结构沿用统一技术约定的业务表字段。全程不连接外部服务，不需要账号或密钥。

## 演练结论

| 项 | 值 |
| --- | --- |
| 场景 | S4 |
| 依赖 | redis |
| 断言总数 | 15 |
| 通过 | 15 |
| 失败 | 0 |
| 降级生效耗时 | 0.023 毫秒 |
| 演练总耗时 | 1086.199 毫秒 |
| 结论 | PASS |

## 断言明细

| 断言 | 期望值 | 实测值 | 结果 |
| --- | --- | --- | --- |
| 阶段一 Redis 健康探针（桩可用） | available=True | available=True | PASS |
| 阶段一 桩读写路径（SET/GET） | 写入成功且读回 V42 | set=+OK get=$3
V42 | PASS |
| 阶段二 Redis 健康探针（桩已下线） | available=False | available=False | PASS |
| 阶段三 降级状态判定 | mode=unavailable, degraded=True | mode=unavailable, degraded=True | PASS |
| 阶段三 缓存开关关闭（改为数据库直读） | CACHE_ENABLED=0 | CACHE_ENABLED=0 | PASS |
| 阶段三 限流开关开启（保护数据库） | RATE_LIMIT_ENABLED=1 | RATE_LIMIT_ENABLED=1 | PASS |
| 阶段三 降级动作来自策略矩阵 | action=关闭缓存读写，改为数据库直读，并开启限流（保护数据库） | action=关闭缓存读写，改为数据库直读，并开启限流（保护数据库） | PASS |
| 阶段三 主流程不受影响：会员档案维护 | 数据库直读可用且记录数大于 0 | 直读记录数=2 | PASS |
| 阶段三 主流程不受影响：活动报名与签到 | 数据库直读可用且记录数大于 0 | 直读记录数=1 | PASS |
| 阶段三 主流程不受影响：商机流转与跟进 | 数据库直读可用且记录数大于 0 | 直读记录数=1 | PASS |
| 阶段三 主流程不受影响：SOP 工作台执行 | 数据库直读可用且记录数大于 0 | 直读记录数=1 | PASS |
| 阶段三 主流程不受影响：知识库检索 | 数据库直读可用且记录数大于 0 | 直读记录数=1 | PASS |
| 阶段三 降级生效耗时 | < 30000 毫秒（单组件 RTO 30 分钟内完成降级） | 0.023 毫秒 | PASS |
| 阶段四 Redis 恢复后健康探针 | available=True | available=True | PASS |
| 阶段四 回切缓存后状态 | mode=normal, degraded=False | mode=normal, degraded=False | PASS |

## 各阶段耗时

| 阶段 | 耗时 |
| --- | --- |
| stub_start | 3.774 毫秒 |
| kill_redis | 0.597 毫秒 |
| degrade_effective | 0.023 毫秒 |
| redis_restart | 0.756 毫秒 |

机器可读日志：docs/checks/redis-drill.log；摘要：docs/checks/redis-drill.json。
