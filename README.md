# 会员空间平台 · 服务中断应急预案

工单：【S4-GO-025】服务中断类应急预案：宕机、数据库故障、磁盘写满与依赖不可用。

本仓库交付一套可复跑的服务中断应急预案：5 个场景的六段结构预案、RTO / RPO 目标、
降级策略表、预案启动记录表、对内与对外通报模板，以及 Redis 不可用场景的本地演练记录。
预案正文与判定逻辑由同一份事实源生成（`incidentops` 包），避免文档与代码漂移。

## 目录结构

```
incidentops/            预案与判定的事实源（Python 包）
  models.py            数据模型：判定标准 / 角色 / 动作 / 恢复步骤 / 通报 / 恢复判据
  scenarios.py         5 个场景（S1-S5）的唯一事实源
  degradation.py       降级策略矩阵（AI 工具 / 短信通道 / Redis）与降级判定
  rto.py               RTO / RPO 目标与达成评估
  probes.py            Redis 可用性探测（TCP + RESP PING）
  recovery.py          恢复判据评估（冒烟 / 5xx / 持续观察）
  notify.py            通报模板与模板变量
  checklist.py         预案启动记录表
  loopback.py          本机回环地址运行时解析
  render.py            由事实源渲染 Markdown 预案
  cli.py               命令行入口
scripts/
  redis_drill.py       Redis 不可用场景的本地演练（AC4）
  build_ac_states.py   生成 AC 逐条状态日志
  render_checks.py     把实测结果渲染成 PNG 汇总图
  render_docs.py       渲染降级策略表 / 通报模板 / 演练记录等交付文档
docs/
  runbooks/            交付文档（预案、降级策略表、通报模板、记录表、演练记录）
  checks/              机器可读日志（ac-states.log、redis-drill.log）与 PNG 汇总图
tests/
  test_incidentops.py  覆盖四条验收标准的自动化测试
```

## 依赖与运行环境

命令按依赖分成三组，**照第一组跑就能完成全部验收复现**；第二组只用于重新生成图片，可以跳过。

| 组 | 依赖 | 对应命令 |
| --- | --- | --- |
| 必装 | Python 3.11+ 与标准库；零运行时第三方库。跑测试需 `pytest`（8.4.2 已钉在 `requirements.txt`） | 跑测试、Redis 演练、AC 状态日志、文档渲染、仓库自检 |
| 需要 playwright（仅重渲染图片，可跳过） | `playwright` 与 chromium 内核 | `scripts/render_checks.py` |
| 可选 | Docker、数据库与 Redis 实例 | 本单不需要；桩演练不依赖任何外部实例 |

```bash
pip install -r requirements.txt                  # 必装组：pytest
pip install playwright && python -m playwright install chromium   # 仅需要重渲染图片时
```

三张 PNG（见交付物清单）**已随仓库提交**，复现 AC 不要求重渲染；`render_checks.py` 在缺
playwright 或 chromium 时打印 `SKIP: playwright/chromium 未安装，跳过 PNG 渲染；仓库已提交 docs/checks/*.png`
并返回退出码 0（有依赖时照旧渲染三张图并返回 0）。

## 运行与测试

### 1. 跑测试

```bash
python -m pytest tests -q
```

预期输出：`61 passed`，退出码 0。

### 2. 跑 Redis 不可用场景的本地演练（AC4）

```bash
python scripts/redis_drill.py --log docs/checks/redis-drill.log --json docs/checks/redis-drill.json
```

预期输出：15 条断言全部 PASS，降级生效耗时有毫秒级实测值，退出码 0。
演练产物：`docs/checks/redis-drill.log`（机器可读断言日志）、`docs/checks/redis-drill.json`（摘要）。

### 3. 生成 AC 逐条状态日志

```bash
python scripts/build_ac_states.py --out docs/checks/ac-states.log
```

预期输出：23 个状态项全部 PASS，退出码 0。

### 4. 仓库自检（扫描根必须是绝对路径且为仓库顶层）

```bash
python scripts/verify_repo.py --root <仓库顶层绝对路径>
```

预期输出（退出码 0）：

```
扫描根: <绝对路径>
文件数: N
仓库顶层校验: OK
风险项: 无
```

`--root` 给相对路径（如 `.`）会直接打印「--root 必须是绝对路径」并退出码 2；
指向仓库内某个没有仓库标记（`.git` 或 `.gitignore`）的子目录（例如摆一个"干净"子目录来绕过扫描）同样退出码 2。
两条约束都有对应的测试用例。

### 5. 渲染交付文档

```bash
python -m incidentops.cli render --out docs/runbooks/incident-response-plan.md
python scripts/render_docs.py
```

### 6. 重新生成 PNG 汇总图（需要 playwright；可跳过，属第二组命令）

```bash
python scripts/render_checks.py --out-dir docs/checks
```

产物：`docs/checks/redis-drill-summary.png`、`docs/checks/ac-states-summary.png`、
`docs/checks/degradation-matrix.png`。图片内容全部来自实际运行结果，且三张图**已随仓库提交**，
不需要重渲染即可看到。

未安装 playwright 或 chromium 时脚本不会报错，而是打印
`SKIP: playwright/chromium 未安装，跳过 PNG 渲染；仓库已提交 docs/checks/*.png` 并返回退出码 0
（两条对应测试用例覆盖：导入失败、浏览器内核缺失）。

### 7. 降级判定命令行

```bash
python -m incidentops.cli degrade --dependency redis --unavailable
python -m incidentops.cli degrade --dependency ai_tool --unavailable
python -m incidentops.cli degrade --dependency sms_channel --unavailable
python -m incidentops.cli scenarios
```

## 交付物清单与对应文件

| 交付物 | 文件 |
| --- | --- |
| 服务中断类应急预案文档（5 个场景） | `docs/runbooks/incident-response-plan.md` |
| 降级策略表 | `docs/runbooks/degradation-strategy.md` |
| 预案启动记录表 | `docs/runbooks/incident-log-table.md` |
| 对内与对外通报模板 | `docs/runbooks/notification-templates.md` |
| Redis 不可用场景的本地演练记录 | `docs/runbooks/redis-unavailable-drill.md`、`docs/checks/redis-drill.log`、`docs/checks/redis-drill.json` |
| RTO / RPO 目标 | `docs/runbooks/rto-rpo-targets.md` |
| 结果截图（真实数据可视化） | `docs/checks/redis-drill-summary.png`、`docs/checks/ac-states-summary.png`、`docs/checks/degradation-matrix.png` |
| AC 逐条状态（机器可读） | `docs/checks/ac-states.log` |

## 对接点（mock 与接口桩说明）

本单交付的是应急预案与降级判定，不接入生产中间件。涉及外部依赖的部分一律用本地桩先行，
对接点如下，后续接入真实环境时替换桩即可，预案正文与判定逻辑不需要改：

| 对接点 | 当前实现 | 接入真实环境时 |
| --- | --- | --- |
| Redis | `scripts/redis_drill.py` 内的本地 Redis 协议桩（PING / ECHO / SET / GET / DEL / SETEX / QUIT） | 把 `incidentops.probes.probe_redis` 的主机与端口指向实例地址，凭据只从环境变量读 |
| 数据库直读路径 | `scripts/redis_drill.py` 内的本地 SQLite，表结构沿用统一技术约定的业务表字段 | 换成 PostgreSQL 16 连接串（口令只从环境变量读） |
| 短信通道 | 未接入，降级策略以开关 `SMS_CHANNEL_ENABLED` 表达 | 在工单指定的对接单里接入网关客户端 |
| 小程序消息接口 | 未接入，属场景 S5 的外部依赖判定项 | 同上 |
| AI 模型服务 | 未接入，降级策略以开关 `FEATURE_AI_ASSISTANT_ENABLED` 表达 | 同上 |
| 网关 / 主机探针 | 未接入，场景 S1 的判定标准以告警名称描述 | 接入监控告警回调 |

所有降级开关都是环境变量驱动的配置项，配置文件与密钥只从环境变量读取。

## 已知边界与安全约束

- **演练是进程内桩演练，不是真机演练**：故障注入用的是进程内的 `RedisStub`（同进程线程，
  只注入连接拒绝 / 超时 / 空响应三种故障），**不建立任何外部 socket、不启停任何真实进程、
  不 docker stop、不跨主机**。所以单次演练总耗时在毫秒量级是合理的，它证明的是"降级路径确实生效"，
  **不是生产 RTO**。真实 Redis 上的同款验证步骤见 `docs/runbooks/redis-unavailable-drill.md`
  的「真实环境演练步骤」一节；本仓库**只在桩上跑过**，真机耗时由买方环境执行，本单不提供。

- **探针只连回环地址**：`incidentops.probes._resolve_endpoint` 对系统解析返回的每一个地址做
  `ipaddress.ip_address(address).is_loopback` 校验，**先校验后连接**；只要出现非回环地址就抛
  `RedisUnavailable('拒绝探测非回环地址: <地址>')`，不会调用 `socket.create_connection`。
  因此本仓库的探测与演练**不会对任何外部主机发起连接**。
- **扫描根强制绝对路径且必须是仓库顶层**：顶层认 `.git`（目录，或 worktree 下的文件）或仓库清单 `.gitignore`；单个临时子目录不具备这些标记，扫描器直接退出码 2，防止把扫描指向仓库内一个干净子目录而漏扫真实文件。
- 演练桩绑定回环地址的随机空闲端口，关闭监听套接字来制造真实的不可用，不使用任何外部实例。

## 数据与保密

- 全部测试数据为虚构数据（成员名、组织标识、站点标识、活动编码均为占位性质的虚构值）。
- 交付物中不出现任何客户名称、真实企业信息或个人姓名。
- 通报模板只写角色与方括号占位符。
- 仓库内不含任何密钥、口令或账号信息。

## 设计说明

1. **单一事实源**：场景、降级矩阵、RTO/RPO 目标都在 `incidentops` 包里定义，
   `incidentops.cli render` 与 `scripts/render_docs.py` 由它们渲染 Markdown。
   改事实源后重新渲染，文档与判定逻辑不会漂移。
2. **判定可测**：判定标准、恢复判据、降级状态都是可执行断言，测试直接断言结构与阈值，
   不是只检查文档里有没有某句话。
3. **演练真实**：Redis 不可用场景不是文字描述，而是本地起桩、下线监听、
   探针判定、跑降级、断言主流程仍可直读、回切恢复，并测出毫秒级耗时。
4. **演练桩不写死网段**：回环地址在运行时由 `incidentops/loopback.py` 按字节构造，
   仓库里没有任何具体网段字面量。
