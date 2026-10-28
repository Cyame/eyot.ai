# Eyot 产品设计 SPEC 与实现缺口审计

审计基线：2026-10-24，`main` 提交 `852be65`，产品版本 `0.5.4.dev1`。结论覆盖现行设计、实现计划、后端、Portal、Instance Host、测试、构建和 orbstack 现场。后续变更需重新核验对应条目。

后续复验：2026-10-25 的 `0.5.5.dev1` 已关闭 G01–G04，见[边界固化验收](2026-10-25-boundary-hardening.md)。2026-10-26 的 `0.5.6.dev1` 已关闭 G05–G11、G19，见[执行闭环验收](2026-10-26-execution-hardening.md)。2026-10-27 的 `0.5.7.dev1` 已关闭本次范围内 G12–G16，见[基因与学习验收](2026-10-27-gene-hardening.md)；`0.5.8.dev1` 已关闭 G18，见[协作与调度验收](2026-10-27-collaboration-hardening.md)。下文保留审计时的发现与依据；G17、G20、G21 已由2026-10-28的0.5.9.dev1按修订范围关闭，见[工序E验收](2026-10-28-lifecycle-hardening.md)。

工序 C 的后续用户决策见本文 §8（2026-10-26）。工序 D 的六项用户决策和执行授权见 [协作与调度契约](../collaboration-hardening.md)（2026-10-27）；G18 已完成实施验收。

2026-10-28 用户修订工序 E：`.omo/`、`.github/` 和现有忽略规则是明确设计，CI/CD 目前不维护，不再作为本轮 G20 缺陷。需要持久化的设计与执行计划移到[设计主本](../specs/README.md)及[计划目录](../plans/README.md)。当前所有测试 namespace 已获擦除授权；空库初始化后验证当前机制，无需历史数据兼容。G17/G20/G21 依[修订契约](../lifecycle-delivery-hardening.md)实施，本文保留原审计依据，不回写历史结论。

设计补充（2026-10-26）：用户确认接入层须遵守[后裔统一接入契约](../runtime-integration.md)。定制 pi Host 是当前实现与验收基础；公共消息、控制回执和执行上报面向所有后续 harness/engine，包括自研 ReAct agent。该约束适用于 G06 及 G05–G12 关联补足；下文的 pi 源码发现不变，未据此关闭任何缺口。

**Eyot 已有较完整的领域模型和操作界面，主要缺口集中在租户边界、真实运行体的输入与控制、经验回流，以及故障后的状态一致性。** 当前材料中的“已交付”“功能闭环”需要附上更细的限定：目录 CRUD、入队和事件落库已经存在，但它们不能证明 pi 实际收到任务、应用能力、执行控制或留下可复用记忆。

建议先处理 G01–G04 的权限和文件边界，再以真实 pi 执行为验收基础推进现有“中枢 → gene → 协作”固化程序。多模态、外接运行时、工单入口继续按既有门禁排队。本报告不打开新版本号，不更改已签核的产品范围。

## 1 审计依据与实际基线

设计依据按以下顺序解释：现行路线与固化程序、功能设计 SoT、命名决策、具体切片中的签核决议、当前实现。历史验收记录用于追溯，不能替代本次源码和现场检查。

| 材料 | 本次用途 |
|---|---|
| [产品设计](../design.zh.md)、[架构](../architecture.zh.md)、[路线图](../roadmap.md) | 产品承诺、运行时分层和当前范围 |
| [功能设计 SoT](../../.omo/evidence/audit-product-design.md)、[命名决策](../../.omo/evidence/v5-rename-decisions.md) | D1–D16、两条学习链、角色和执行体约束 |
| [0.x 总图](../../.omo/plans/0x-roadmap.md)、[固化程序](../../.omo/plans/0-5-x-hardening.md) | 开工顺序、版本授权和多模态门禁 |
| [0.5.4 proposal](../../.omo/plans/0-5-4-dependency-watchdog.md)、[现场验收](../../.omo/evidence/0-5-4-watchdog-acceptance.md) | 已打开的 dev 波次及关闭状态 |
| [现有 Stub 清单](../functional-stubs.md) | S1–S7 逐项复核，补充清单以外的问题 |
| [API 约定](../api-architecture.md)、[可观测约定](../observability.md)、[术语](../terminology.zh.md) | 接口、审计和领域语义 |
| `.omo/plans/archive/0x-gen/v4-*.md`、`v5-*.md` | 追溯具体签核；归档不修改 |
| 两份 capability map、旧审计和 nodeskclaw 对照 | 历史背景；不把已拒绝的对标功能重新列为必做 |

全量目录与 AST 清点得到 41 个 ORM 表类、213 个带 HTTP 或 WebSocket 路由装饰器的处理函数；集群库有 42 张表，其中包含 `alembic_version`。这些是实现规模，不是功能完成率。关键链路逐段核验；没有把所有历史文档、每个端点和所有异常排列都宣称为已实测。

### 1.1 orbstack 现场

通过 `kubectl --context=orbstack` 只读检查，数据库查询使用 `BEGIN READ ONLY`。没有修改业务数据、迁移、部署或清理资源。

| 项目 | 结果 |
|---|---|
| 控制面 | backend、portal、postgres 均 Running / Ready |
| 实际数据库 | 集群 PostgreSQL 的 `eyot_dev` |
| 迁移头 | `5f5406b9dcf8`，与仓库唯一基线一致 |
| 后端源码 | Pod 内 187 个 Python 文件与本地 `app/` 逐文件 SHA-256 一致 |
| schema 对比 | 在只读连接上用 Alembic `compare_metadata`，返回 0 个差异；另有 organizations/provider 外键循环排序警告 |
| 当前实例记录 | 共 2 个，均未软删：`creating` 1 个、`failed` 1 个 |
| 心智与记忆 | 活跃 loop state 0 条，Memory 0 条，活跃 inject queue 0 条 |
| 后裔 Pod | 另有 5 个 Running / Ready Pod，其 namespace 中的实例 ID 前缀在当前实例表中均无对应记录 |
| 历史 namespace | `eyot-inst-*` 59 个、`cocoa-inst-*` 466 个；不能仅凭 namespace 数量断言每个都持有运行资源 |

现场证明控制面和 schema 可访问，也证明存在运行资源与当前业务身份脱节。**这次没有可与当前数据库身份对应的运行中后裔，因此没有把真实 pi 多 Agent 业务闭环记为现场通过。** 历史残留不能直接归因于某一次删除操作。

## 2 产品能力覆盖情况

| 产品面 | 已存在的实现 | 仍欠缺的结果或约束 |
|---|---|---|
| 大陆、区域、生境 | 表、CRUD、路由、选择与切换界面 | 多处资源接口未执行租户授权，见 G01 |
| 始祖、血脉、后裔 | 三层模型、junction、创生工厂、活跃唯一索引 | 继承、有效配置和失步检测口径不统一，见 G13 |
| 用户基因与合同 | 原子目录、Org/NS Contract、权限 helper、赋权界面 | 并非所有入口都使用 helper；部分写路径仍能修改全局目录，见 G01 |
| 领地地图 | 在场、兽道、移动、连线、删除、发光 | 运行状态缺少真实 Host loop 反馈，见 G06、G11 |
| Composer | 文本指令、Tunnel 聊天、SSE、转录、活动回显 | 并发 turn、晚订阅重复、断线终态和离线模拟，见 G08–G09 |
| Markdown | `marked` + DOMPurify 渲染，开关和测试 | 已有基础渲染，不应继续写成“完全没有富文本”；编辑器和多模态仍未交付 |
| 信号塔和粮仓 | 四区 API、文件 CRUD、共享挂载、标本归档恢复 | 目录边界、Host 工具接线和双写失败恢复，见 G02、G05、G11 |
| 小脑 | 区域级 Entity、每生境物化、重启服务 | 特殊身份保护不足；无兽道真实业务为显式延期，见 G19、§4 |
| 能力与基因 | 类型表单、目录 CRUD、attach/detach、manifest 打包 | 打包丢执行配置；未转为 pi 原生能力资产，见 G12 |
| Knowledge | 独立表、覆盖链、has/require、创生快照与提示 | SYSTEM 和 env 注入来源分叉，管理面不完整，见 G14 |
| 记忆和学习 | Memory 表、notepad helper、distill/promote/transmute/combine | pi 主路径缺记忆读写回路，内容链和 gene 写回不完整，见 G07、G15 |
| 协作投递 | DB 队列、三种模式、poll/ACK、事件 | Node Host 不消费；Python 旁路只日志与 ACK，见 G05、G10 |
| Harness | 状态表、registry、四熔断器、控制 API | 控制与真实 pi 执行、用量及 checkpoint 未贯通，见 G06 |
| Boulder | snapshot 字段、校验、超时扫描 | 没有恢复执行，见 G11 |
| 会议与定时 | CRUD、生命周期、cron runner、注入入队 | 不能证明参与者实际执行；任务输入和失败语义不足，见 G18 |
| Provider | 大陆目录、模型目录、配置和测试界面 | 默认绑定可跨大陆取用，proxy 配置未接执行端，见 G04 |
| 副本 | 四种 clone、权限检查、审计；无 Instance clone | 大陆副本引用回源、知识字段漏拷贝，见 G16 |
| 部署与依赖监控 | 九步管线、DeployRecord、SSE ping、watchdog | Ready 与业务可执行未区分；删除与回收未闭环，见 G11、G17 |

## 3 实现缺口与关闭标准

优先级：P0 为租户或存储边界破坏、真实执行主链阻断；P1 为固化必须补齐的正确性与可靠性问题；P2 为后续工程优化。下列条目是开发候选，涉及新增产品行为的部分仍须 proposal。

### G01 P0 资源接口缺少完整授权

`CurrentUserDep` 只确认用户已登录，不等于拥有目标资源的权限。区域和生境的部分读、改、删接口没有调用租户权限 helper；Membership、Passage、消息入口也存在类似缺口。Entity、Memory、Events、Composer transcript 和部分基因详情只按资源 ID 查询，未形成统一的可见性边界。区域列表的旧 `org_id` 参数还能覆盖已解析的当前大陆。

纯内存调用已复现：一个非超管、无目标合同的合成身份，能修改目标 Workspace、Namespace，并读取外大陆 AiGene。未在现网执行越权写入。

另有两条授权旁路：任一大陆的 `can_manage_genes` 可进入全局 UserGene 更新，更新函数没有落实其注释中的 builtin slug/kind 保护；AiGene 的 `attach-base-class` 在目标为 system 始祖时跳过目标权限检查，允许租户基因挂到全局始祖。定时任务也未校验 payload 中实例与所属生境的关系。

依据：[认证依赖](../../eyot-backend/app/api/deps.py#L47)、[生境接口](../../eyot-backend/app/api/v1/workspaces.py#L185)、[区域接口](../../eyot-backend/app/api/v1/namespaces.py#L201)、[记忆](../../eyot-backend/app/api/v1/memory.py#L44)、[事件](../../eyot-backend/app/api/v1/events.py#L61)、[UserGene 更新](../../eyot-backend/app/api/v1/user_genes.py#L168)、[始祖绑定旁路](../../eyot-backend/app/api/v1/ai_genes.py#L282)。对应设计 D1、D5、D12–D16。

关闭标准：所有租户资源的 list/get/write/action 都经过同一资源祖先解析与授权；无合同、零原子、只读、被撤权、异大陆 ID、异区域 ID 均有负例；system 资源的关联写入也受只读规则约束；测试直接请求 API，不能依靠隐藏 UI 按钮。

### G02 P0 粮仓绝对路径可逃出共享目录

文件名 schema 只限制长度，路径 helper 只拒绝 `..`。`mirror_abs_path` 最终使用 `os.path.join`，绝对文件名会覆盖前面的共享根目录。合成输入 `name=/tmp/eyot-audit-outside.txt` 被 schema 接受，解析结果即为该绝对路径。创建、移动和移除共用这条路径。

依据：[文件 schema](../../eyot-backend/app/schemas/fornix_file.py#L16)、[路径解析](../../eyot-backend/app/services/fornix_sync.py#L28)、[创建时写盘](../../eyot-backend/app/api/v1/central_hubs.py#L403)。本次只计算路径，没有执行逃逸写盘。

关闭标准：name 为单个合法文件名；规范化后的目标必须仍在该 Workspace 的共享根下；覆盖绝对路径、父目录、符号链接、rename/archive/restore 和内部工具入口；验证失败返回标准 4xx。

### G03 P0 Agent 内部接口没有绑定调用实例身份

所有后裔共享 `EYOT_API_TOKEN`。部分 internal 接口直接信任调用方给出的 `instance_id`、`workspace_id` 或 `queue_ids`；持有共享 token 的运行体可以请求别的运行体的控制队列、ACK 或共享目录，并上报任意 actor/resource 的事件。K8s namespace 隔离不能替代这层业务授权。

依据：[内部认证与事件上报](../../eyot-backend/app/api/v1/internal.py#L64)、[poll 与 ACK](../../eyot-backend/app/api/v1/internal.py#L131)、[Hub 读](../../eyot-backend/app/api/v1/internal.py#L485)、[Hub 写](../../eyot-backend/app/api/v1/internal.py#L535)、[token 注入](../../eyot-backend/app/services/deploy_service.py#L270)。

关闭标准：生产调用身份绑定一个活跃 Instance，由服务端推导生境和大陆；禁止跨实例 poll/ACK/Hub 访问和 actor 冒充；实例删除、撤销或换代后旧凭据失效。可信运维入口与 Agent 入口的授权范围需在 SPEC 中明确。

### G04 P0 Provider 默认绑定仍带有单大陆假设

`BaseClassProviderDefault` 只按 `base_class_id` 唯一，没有大陆维度；更新接口仍要求超管并只接受 `default` 大陆的 Provider。运行时先查询这条全局绑定，返回 Provider 前没有核对它与当前 Instance 的大陆是否一致。因此，使用同一系统始祖的另一大陆实例可能取到源大陆的模型与凭据。

此外，`use_proxy/proxy_host` 等字段存在于表、CRUD 和 clone 中，但未被当前 Provider/Host 环境构建路径消费；配置成功不能表示执行请求走了该代理。

依据：[绑定模型](../../eyot-backend/app/models/base_class_provider_default.py#L13)、[默认配置写入](../../eyot-backend/app/api/v1/base_classes.py#L185)、[运行时选择](../../eyot-backend/app/services/llm/instance_pi_env.py#L115)、[环境构建](../../eyot-backend/app/services/llm/instance_pi_env.py#L194)。

关闭标准：先锁定租户内 Provider 选择顺序，所有候选验证归属；A/B 大陆共用系统始祖时各用自己的凭据；后台连接测试与真实 Host 使用相同有效配置；proxy 有执行端证据。自定义 Provider 还需实际经过 pi 的 provider/model 解析，不能只验后台 HTTP 请求。

### G05 P0 协作投递和上报没有接入实际 Host

DB 队列、三态、poll/ACK 和内部 Hub/topology/report API 已存在。当前 Node Host 处理 Tunnel 的 chat/control，没有 inject 消费器或这些协作 API 的工具封装；Python 旁路的 `_apply_inject` 只记录日志并 ACK，注释明确把进入真实模型上下文留待以后。

所以“入队成功”“applied 事件出现”不能证明模型实际看见了注入。会议、定时任务和能力注入共同依赖此处。

依据：[Python 占位消费](../../eyot-backend/app/agent_runtime/loop.py#L239)、[Host 消息处理](../../eyot-instance-host/src/chat-bridge.ts#L76)、[Host 入口](../../eyot-instance-host/src/main.ts#L37)、[队列](../../eyot-backend/app/core/inject_queue.py#L59)。对应 D9、S2；v4.7 的验收记录只展示接口和入队，没有展示真实 Host 应用。

关闭标准：`notify` 不唤醒；`soft_inject` 在 pi 工具结果配对完成后应用；`wake` 能启动正确运行体；模型的下一轮行为能证明看见载荷；成功后才 ACK。至少跑一次真实后裔读写粮仓、查询邻居、结构化上报。

### G06 P0 控制状态与真实执行未贯通（当前实现：pi Host）

pause/resume/interrupt 修改数据库和事件；resume 启动后端 Python checkpoint loop。`TunnelHub.send_control` 只有定义，没有生产调用方；Host 只处理 interrupt 到 `pi.kill()`，没有 pause/resume。熔断器发出事件，也没有可靠的实际 pi 停止与回执链。

依据：[控制 API](../../eyot-backend/app/api/v1/harness.py#L128)、[Supervisor](../../eyot-backend/app/core/harness_supervisor.py#L150)、[控制下行](../../eyot-backend/app/services/tunnel/tunnel_hub.py#L104)、[Host 控制](../../eyot-instance-host/src/chat-bridge.ts#L81)、[熔断](../../eyot-backend/app/core/harness_breakers.py#L41)。对应 S3。

关闭标准：命令区分 requested/accepted/applied/failed；实际运行中 pause、resume、interrupt、熔断均可验证，控制成功后模型和工具行为符合状态；不得在同一 Instance 上同时启动另一条 Python 执行回路。

设计约束与追加验收（2026-10-26）：先定义 Eyot 中立的控制、回执、执行状态、用量及 checkpoint 契约，再实现 pi 映射。公共接口不能要求接入方模拟 pi RPC、事件或 session 格式；不支持的操作明确失败，不能无操作后报 applied。pause/resume 安全点、唯一执行者、请求关联、超时/断线与旧部署回执均须有状态规则。用独立于 pi 的最小测试执行者验证同一契约，并保留真实 pi 的执行验收；测试 fixture 不等于第二种生产 runtime 已接入。详见[接入契约 §4–§6](../runtime-integration.md#4-g06控制请求与执行事实分开)。G06 仍开放。

### G07 P1 pi 主路径缺少血脉记忆回路

Memory 和 notepad 的后端资产真实存在，但 Host 主路径只转发聊天文本和活动；配置物化只复制 SYSTEM/AGENTS/settings，`memory/` 仅建目录，pi 使用 `--no-session`。找到的部署和聊天主路径没有把血脉 Memory 读回 pi，也没有将真实 pi 的 checkpoint、任务经验或 notepad 写回 Memory。完成聊天只更新 Composer transcript。

角色镜像和 subagent 集合已落地；“每只后裔内部具有可观测的角色 harness”仍缺 checkpoint、用量、记忆和恢复的执行端接线。

依据：[工作区物化](../../eyot-instance-host/src/workspace-bootstrap.ts#L27)、[pi 启动](../../eyot-instance-host/src/pi-rpc.ts#L36)、[聊天收尾](../../eyot-backend/app/core/composer_turns.py#L316)、[bundle](../../eyot-backend/app/services/deploy_service.py#L187)、[checkpoint 写回旁路](../../eyot-backend/app/core/harness_handlers.py#L28)。

关闭标准：一个真实任务留下可解释的经验，重启或在同区域另一生境物化后能再次使用；明确保存什么、何时提交、去重键和跨后裔并发规则。转录、Memory、checkpoint 各有职责，不能用模拟 checkpoint 文案充当任务经验。

### G08 P1 消息寻址与并发执行不满足当前领域模型

Entity slug 只在区域内唯一，但 `route_message` 和多处 directive 分支按全局 slug 查询；前者使用 `scalar_one_or_none`，两个区域出现同 slug 会导致多结果异常，其他分支可能先选到错误区域的血脉。

邻接成功时还会同时创建 inject queue 项和直接发送 `chat.request`。后者绕过投递三态；一旦补通队列消费者，同一输入有重复执行风险。Host 只有一个 `active` 字段，收到第二个请求直接覆盖第一个。合成 Host 复现中，A 的响应被标到 B 的 turn。

依据：[区域内唯一](../../eyot-backend/app/models/entity.py#L23)、[寻址](../../eyot-backend/app/core/message_router.py#L163)、[双路径投递](../../eyot-backend/app/core/message_router.py#L331)、[directive 寻址](../../eyot-backend/app/core/directive_router.py#L167)、[active 覆盖](../../eyot-instance-host/src/chat-bridge.ts#L113)。

关闭标准：先由 Workspace 解析 Namespace，再解析目标 Entity/Instance；同一输入只有一个执行入口；同 Instance 的并发请求按已签核规则排队、注入或明确拒绝；两个用户和后台任务并发时，响应不能串 turn。

### G09 P1 Composer 流式回复与失败终态不可靠

SSE 先回放 `history`，再读取同一批帧已经进入的 `queue`。晚订阅且尚未结束的流会重复已有 token；合成复现为产生 `A`、接收 `AA`。多个订阅者还共享一个消费队列。进程内 `_TURNS/history` 没有回收路径，后端重启会丢失活动 turn。

Host 没有把 pi 的进程 exit 转为当前 turn 的失败；Tunnel 下线也没有在该调度链上终结所有相关 turn。转录查询则固定返回最早的一批消息，默认 200、最多 500，无翻页游标，长对话的近期记录无法完整恢复。

离线 fallback 也改变了产品语义：Tunnel 未连接或发送失败后，控制面改用全局环境中的 Provider；没有 API key 时生成 `[stub]` 回显并标记 completed。该路径没有运行目标后裔，也不使用它的完整角色、工具和记忆。后端 Python loop 则生成 checkpoint 状态更新，不能视为等价任务执行器。

依据：[帧双存](../../eyot-backend/app/core/composer_turns.py#L50)、[SSE 回放](../../eyot-backend/app/api/v1/composer.py#L180)、[Host 事件监听](../../eyot-instance-host/src/chat-bridge.ts#L64)、[进程 exit](../../eyot-instance-host/src/pi-rpc.ts#L60)、[转录排序与限额](../../eyot-backend/app/services/composer_transcript.py#L209)、[离线模拟](../../eyot-backend/app/core/composer_turns.py#L349)、[checkpoint 旁路](../../eyot-backend/app/agent_runtime/loop.py#L340)。对应 S6、S7。

关闭标准：事件有序号，订阅和重连不重不漏；会话终态可恢复，进程退出与断线有明确失败或重试状态；完成 turn 有保留期限；超过 500 条消息仍能加载最新记录及更早分页；模拟须显式启用并标识，生产离线不能伪装成后裔执行成功。这些可在现有 Composer 内固化，不必先重建 Session engine v2。

### G10 P1 持久队列缺少投递恢复和正确游标

poll 将 pending 改成 delivered 后，丢失响应或 Host 崩溃会使消息停在 delivered；当前过期函数只处理 pending，没有 delivered 租约重投。清扫函数存在，但未接入生命周期调度。control poll 的参数是整数，Event ID 却是 UUID 字符串；Python 消费端也只推进整数 ID，无法形成正确增量游标。

依据：[poll 与过期](../../eyot-backend/app/core/inject_queue.py#L137)、[清扫函数](../../eyot-backend/app/core/inject_queue.py#L234)、[控制游标](../../eyot-backend/app/api/v1/internal.py#L131)、[消费端游标](../../eyot-backend/app/agent_runtime/loop.py#L270)。

关闭标准：明确租约、重试、幂等应用、顺序和过期策略；delivered 未 ACK 可以恢复；并发 claim 不重复占有；游标采用实际有序字段；清扫可观测且自动运行。不能把“有 DB 表”等同于可靠投递。

### G11 P1 Boulder 恢复与可执行就绪仍缺失

continuation 目前只发事件，handler 更新时间，没有加载 snapshot 并恢复 pi。实际 Host 不提供这套 checkpoint 协议。九步部署以 `ready_replicas` 为成功依据，动态生成的 Instance Deployment 没有 readiness/liveness probe；Host 自身 healthz 也固定返回 ok，不表示 Tunnel 鉴权或 pi 配置有效。

粮仓另有双写恢复问题：先修改磁盘、后提交数据库，没有覆盖后续提交失败的补偿；pi 直接写共享挂载也没有被索引/刷新回 DB 的完整路径。因此 Portal 的 DB 视图和共享文件系统可能分叉。

依据：[continuation](../../eyot-backend/app/core/continuation.py#L1)、[恢复事件 handler](../../eyot-backend/app/core/harness_handlers.py#L166)、[动态 Deployment](../../eyot-backend/app/services/k8s/resource_builder.py#L165)、[部署成功判断](../../eyot-backend/app/services/deploy_service.py#L713)、[Host healthz](../../eyot-instance-host/src/main.ts#L22)、[双写](../../eyot-backend/app/services/fornix_sync.py#L1)。对应 S4。

关闭标准：从有效 snapshot 恢复一个真实任务；失败和 breaker 规则不互相掩盖；区分进程存活、Host 在线、agent 可执行、任务成功；粮仓明确唯一真源和双向刷新/补偿规则。这里只需保证现有 orbstack 单节点语义，不必自动扩大为分布式存储工程。

### G12 P1 能力打包丢配置且没有物化为执行资产

能力表单可以保存 skill 正文、MCP command/args/env 等 `config_template`。但 `build_capabilities_manifest` 只保留 name/type/description，打成 AiGene 后丢失执行配置和 `required_knowledge`；纯函数复现已确认。基因展开也只返回这三个字段。当前 bundle 将能力作为 JSON 文本写进 SYSTEM，Host 没有把目录中的能力转换成 SKILL.md、工具注册或 MCP 配置。

依据：[表单序列化](../../eyot-portal/src/components/namespaces/CatalogGeneCrudPanels.tsx#L94)、[打包](../../eyot-backend/app/core/capabilities.py#L29)、[展开](../../eyot-backend/app/core/capabilities.py#L64)、[bundle](../../eyot-backend/app/services/deploy_service.py#L187)、[Host 物化](../../eyot-instance-host/src/workspace-bootstrap.ts#L27)。

关闭标准：先定义各能力类型的可执行契约及版本；“目录 → 绑定 → 基因打包 → 创生/重启 → pi 实际使用”不丢必要字段；先完整验证一个 skill，再按需求验证 MCP 等类型。未实现的执行类型应显示明确支持状态，不能仅靠可填写表单宣称支持。

### G13 P1 继承和有效配置指纹缺少统一口径

overlay 声称只认血脉绑定，但能力读取又实时并入始祖上的基因能力；gene refs 的另一条读路径只查 Entity junction。这样，界面展示、有效能力、基因列表和 SPEC 的“自有绑定”未统一。Entity 可以对始祖默认绑定做什么增删，也缺明确的禁用/覆盖表达。

`migration_hash` 目前只含展开后的 capabilities 和 Entity.system_prompt，没有完整覆盖 gene 集合及始祖有效 prompt；Entity 普通 PATCH 后也不重算 hash。能力目录更新没有统一向所有使用者传播失步标记。结果是配置已变而 outdated 仍可能为 false。

依据：[overlay](../../eyot-backend/app/core/overlay.py#L58)、[实时继承](../../eyot-backend/app/core/capabilities.py#L79)、[gene refs](../../eyot-backend/app/core/capabilities.py#L218)、[hash](../../eyot-backend/app/core/migration_hash.py#L93)、[Entity PATCH](../../eyot-backend/app/api/v1/entities.py#L339)。

关闭标准：签核“创建时复制”或“运行时继承加覆盖”的唯一口径，所有 API/Portal/Host 共用一个 effective config resolver；每条影响执行内容的写路径更新指纹；实例只有在真实应用成功后才记录 applied hash。

### G14 P1 Knowledge 的 SYSTEM 与 env 注入已分叉

创生时按 has 集合解析 Knowledge 并保存 runtime_config 快照。部署时 env 读取该旧快照，SYSTEM 则重新查询当前所有可见、符合绑定条件的 Knowledge，没有使用同一 has 集合。重启 bundle 只刷新 agent_config，未重新执行创生时的 Knowledge 快照构建。因此，编辑知识再重启后，prompt 与 env 可能看到不同版本，has 的实际约束也不一致。

Portal 有独立 Knowledge 管理页，但 `has_knowledge` 数组在当前 UI 主要出现在类型和结果展示中，缺少与始祖/血脉管理直接对应的完整编辑入口。

依据：[has 解析](../../eyot-backend/app/core/knowledge_spawn.py#L160)、[SYSTEM 查询](../../eyot-backend/app/core/prompt_compose.py#L136)、[env 快照](../../eyot-backend/app/services/deploy_service.py#L296)、[重建 bundle](../../eyot-backend/app/services/deploy_service.py#L187)、[重启](../../eyot-backend/app/services/instance_restart.py#L80)。

关闭标准：在 start/restart 时生成一个带版本的有效 Knowledge 结果，同时供 SYSTEM、env、文件使用；require 缺失保持非阻断提示；明确 has 为空与未声明的区别；编辑界面能维护两维度。运行中热更新不属于本条默认范围。

### G15 P1 学习落库没有完成运行时写回

distill 的 heuristic 与 LLM 分支都是真实存在的，不能列为固定回复 stub。但该端点把候选写到能力目录后，没有同步绑定到源运行体或它的血脉，也没有发起真实应用。promote 聚合 capability 与 has knowledge，未完整处理运行期 gene 增量；fork 也没有复制 gene junction。配置晋升与实际执行版本之间仍缺闭环。

依据：[distill](../../eyot-backend/app/api/v1/learning.py#L331)、[promote](../../eyot-backend/app/api/v1/learning.py#L740)、[fork](../../eyot-backend/app/api/v1/learning.py#L887)、[transmute](../../eyot-backend/app/api/v1/learning.py#L1035)。对应设计 §2.5 的内容链与身份链。

关闭标准：分别验证“记忆 → 能力 → 基因”和“后裔 → 血脉 → 始祖”；绑定、has、gene、hash 与审计原子更新，真实应用另有确认；预览零写入、重复提交幂等；不用扩大为另一个 Gene LLM 蒸馏产品。

### G16 P1 大陆副本仍引用源大陆资产

clone_organization 先复制 Entity 并保留原 `preset_slug`，随后为自建 BaseClass 生成新 slug，却没有回写映射；junction 复制保留源 gene/capability ID。目标大陆因而可能继续依赖源大陆私有资产。普通 BaseClass/Entity clone 及大陆 clone 也遗漏 `has_knowledge`。

Workspace clone 仅保留人类诱导子图、去掉实例节点，符合 v4.4 H5 决议，不应误报为缺少 Instance clone。

依据：[副本实现](../../eyot-backend/app/services/clone.py#L90)、[大陆映射](../../eyot-backend/app/services/clone.py#L159)、[Workspace 子图](../../eyot-backend/app/services/clone.py#L288)、[签核范围](../../.omo/plans/archive/0x-gen/v4-4-clone-ops.md)。

关闭标准：system 公共资产可共享；私有资产按签核策略复制并重映射，副本不回源读取；新增业务字段进入复制清单；源大陆不可见或删除后，副本仍自洽；继续禁止复制 Instance 和他人的合同。

### G17 P1 业务删除和运行资源回收没有闭环

大陆删除明确把 Pod 清理留为 no-op；生境删除只软删 Instance，注释将 K8s teardown 留给单实例删除路径，但此路径随后无法再通过正常活跃实例入口完成清理。区域删除也没有完整级联其生境、血脉、实例和调度。大陆级软删未覆盖全部私有目录及 Hub 子树。

现场已有 5 个无当前数据库身份的运行后裔和大量历史 namespace。它们证明需要核对与回收机制，但不能据此断言由某一个函数造成。

依据：[大陆删除](../../eyot-backend/app/api/v1/organizations.py#L1238)、[生境删除](../../eyot-backend/app/api/v1/workspaces.py#L232)、[区域删除](../../eyot-backend/app/api/v1/namespaces.py#L223)、[单实例 teardown](../../eyot-backend/app/services/deploy_service.py#L843)。对应 S5，但范围比大陆删除更大。

关闭标准：删除先撤销执行能力，再可重试地清理运行资源并完成软删；存储保留规则明确；失败可见，周期性 reconciliation 能发现孤儿；孤儿清理先产出具体资源清单并按仓库规则获得确认。不要用一次性手工删除代替代码修复。

### G18 P1 调度成功不等于任务执行成功

会议和定时 API 已经不是 501。问题在于 wake 最终依赖 G05/G06，不能证明真实参与者执行。cron runner 接受自由 payload，缺 instance_id 时只日志后继续推进 last_run_at 并发出 fired；无效 cron 可得到空 next_run_at。没有覆盖“任务未派发”和“执行失败”的完整产品状态。

依据：[会议唤醒](../../eyot-backend/app/core/meeting_wake.py#L52)、[cron 派发](../../eyot-backend/app/core/brainstem_runner.py#L61)、[推进与 fired](../../eyot-backend/app/core/brainstem_runner.py#L109)、[创建](../../eyot-backend/app/api/v1/central_hubs.py#L1068)。

关闭标准：创建/编辑校验 cron、目标归属和动作 schema；区分 due/dispatched/applied/completed/failed；真实任务有结果和错误关联；暂停、重试和服务重启不会造成无声丢失或重复执行。不需要在此引入通用 task-DAG 平台。

### G19 P1 小脑身份没有被 API 完整保护

每区域最多一个小脑的索引已存在，重启也复用了真实实例部署服务。可是 Entity list 在不传参数时未默认排除小脑；通用 Create/Update schema 允许修改 `is_cerebellum`，普通更新可以改其 preset/prompt，没有实现“系统预设不可动态变”的边界。

依据：[列表](../../eyot-backend/app/api/v1/entities.py#L93)、[可写 schema](../../eyot-backend/app/schemas/entity.py#L10)、[通用更新](../../eyot-backend/app/api/v1/entities.py#L233)、[真实重启](../../eyot-backend/app/api/v1/central_hubs.py#L1240)。

关闭标准：普通列表默认过滤，系统身份字段由系统 hook 管理，普通 CRUD 不可将其改成普通血脉或反向冒充。无兽道 `@` 的真实业务应另提 proposal，不能用这次保护修复顺带扩建。

### G20 P1 规格状态和验收机制不足以防止缺口回归

README、roadmap 和固化程序仍称 `0.5.3.dev1`、第一张 proposal 未打开，但源码、release notes 和已实施的 watchdog proposal 已是 `0.5.4.dev1`。capability map 仍是 P0–P15 的旧快照；`audit-conclusions` 的“v4.9 后无功能洞”与当前已登记 Stub 不一致。中文架构称 Host 轮询 ACK，实际 Node Host 没有这条路径。

关键设计 SoT 和执行计划在被忽略的 `.omo/`；`.github/` 也被忽略，当前 `git ls-files .github .omo` 没有记录。本地 CI 骨架仍有 `pytest || true`，不能视为已启用的持续集成保障。pytest 固定使用本机 5432 和固定模板库，缺少面向 orbstack 的可配置隔离运行入口。

部署脚本还允许 k3d/minikube/kind 上下文，与 AGENTS 的“Eyot 只用 orbstack”规则不一致；执行门禁应与文字约定一致。

依据：[忽略规则](../../.gitignore#L61)、[本地 CI 骨架](../../.github/workflows/ci.yml#L43)、[测试数据库配置](../../eyot-backend/tests/conftest.py#L22)、[上下文门禁](../../scripts/deploy-to-orbstack.sh#L49)、[现行路线](../roadmap.md#L238)、[已实施 proposal](../../.omo/plans/0-5-4-dependency-watchdog.md#L1)。

关闭标准：维护一份可随代码交付的最小规范与当前能力矩阵；冻结历史记录，新增纠偏记录；CI 真正运行且失败阻断；测试 DSN 可配置、每次运行使用独立模板和克隆库；每项 Done 关联“规范条目 → 源码 → 自动测试 → 现场结果”。文档维护可以先做，运行时修复仍按用户打开的 proposal 执行。

### G21 P2 前端构建和校验尚有可控工程债

本次 Portal 类型检查、生产构建和 304 项测试通过，Host 构建和 11 项测试通过。Portal lint 因一个测试文件格式不符失败。生产 JS 主 chunk 为 1,341.21 kB，gzip 420.96 kB；构建报告两处无效动态导入，说明当前加载并未按路由有效拆分。

依据：[路由静态导入](../../eyot-portal/src/router/index.tsx#L1)、[lint 位置](../../eyot-portal/src/e2e/dev1-flows.test.tsx#L93)。这些不构成重新开启视觉世代的理由。

关闭标准：恢复 lint 全绿；按首屏、IDE、管理面评估真实加载成本，再做有收益的拆包；权限和运行失败用明确 UI 状态呈现，避免 catch 后显示成正常空态。

## 4 SPEC 冲突与显式延期

以下事项需要区别处理，不能把所有“尚无实现”都并入固化。

原 Stub 清单对应关系：S1 见下表的显式延期；S2 → G05；S3 → G06；S4 → G11；S5 → G17；S6/S7 → G09，并与 G06/G07 的执行回路问题关联。

| 事项 | 当前判断 | 后续处理 |
|---|---|---|
| 无兽道转真实小脑业务 | `audit-product-design` §9、v4.7 V47-2/8 和固化程序明确接受模板 + notify-only | S1 是后续业务扩展；不能按 P0 漏实现自动开工。模板文案应准确反映未执行状态 |
| 未引入血脉的 `@` | v5 命名 SoT 仍写自动创建持久 Instance；v5.0 N3 签核为显式确认引入、后端不隐式创建 | 对齐活 SoT 与后续签核。当前后端返回空 delivery，也未落实 N3 所说的明确错误 |
| 始祖基因继承 | 架构声称 Entity-only，读取代码存在实时继承，gene refs 又有另一条路径 | 在 G13 先锁一致语义；不能只改一段聚合代码 |
| Workspace clone 拓扑 | 早期总设计容易读成复制全部座位；H5 明确人类诱导子图 | 按 H5 解释；无 Instance clone 是正确实现 |
| Composer 富文本 | 基础 Markdown 渲染已存在，多模态与编辑器未交付 | 更新“已有/待做”的范围；保持多模态门禁 |
| 内外 harness | 当前产品文档将角色循环放在后裔内；AGENTS 部分旧文字仍称 Workspace 对标 senpi | 外层 Eyot 组网、内层角色 harness；pi 是当前首个驱动适配。2026-10-26 明确统一接入契约，据此补 G05–G07，后续 harness/engine 遵守同一语义 |
| Voice、外接运行时、工单入口、Session engine v2 | 明确远期 | 保留设计约束，不作为当前缺陷补全 |
| file-touch、邀请、配额、OTel、备份、S3 | 延后或需独立 proposal | 按真实使用需求排队，不照搬 nodeskclaw 全平台 |
| 节点频道、Workspace 广播、subagent 拓扑节点、Instance clone | 已拒绝 | 不加入开发清单 |

协作参考补读了 jcode 的 [Soft Interrupt](https://api.github.com/repos/1jehuang/jcode/contents/docs/SOFT_INTERRUPT.md) 与 [Swarm Architecture](https://api.github.com/repos/1jehuang/jcode/contents/docs/SWARM_ARCHITECTURE.md)：它们支持安全点应用、显式唤醒和结构化交接的对照。约定中的 `docs/SWARM_TASK_GRAPH.md` 在当前上游返回 404，后续应固定可访问的历史提交；外部参考不改变 Eyot 已签核范围。

## 5 开工前需补齐的最小 SPEC

| 契约 | 必须回答的问题 | 对应缺口 |
|---|---|---|
| 资源和调用身份 | 每个 endpoint 的可见性、所需原子、资源祖先、system 例外、内部实例身份 | G01–G04 |
| 有效配置 | 始祖默认如何成为血脉绑定，如何移除继承项；cap/gene/knowledge 的版本与指纹 | G12–G16 |
| 执行与控制 | runtime 中立的公共接口与各 adapter 映射；一个 Instance 的唯一执行者；基础设施、Host、loop、turn 各状态含义；控制何时算成功 | G05–G09、G11；见[统一接入契约](../runtime-integration.md) |
| 投递 | 三态转换、唯一执行入口、队列租约、ACK 含义、幂等、重试和过期 | G05、G08、G10 |
| 经验提交 | 什么经验入 Memory、何时写回、如何读回、跨生境并发如何处理 | G07、G15 |
| 文件和生命周期 | 粮仓真源、写入原子性、索引刷新；删除、凭据撤销、存储保留和孤儿回收 | G02、G11、G17 |
| 完成与失败 | 会议/调度的派发与业务结果如何关联；中断和重启后谁负责收尾 | G09、G18 |

每份契约保持短小，列出正常路径、失败路径和可执行验收。先冻结符合 Eyot 消息规则的统一接入契约，以现有 pi Host 完成首个适配和真实验收；公共接口不得绑定 pi。不预建通用 runtime 插件框架，也不引入广播总线。

## 6 建议的开发推进顺序

下表是候选工作包，不代替用户 proposal，也不预定 `0.5.N`。

| 顺序 | 工作包 | 交付范围 | 退出条件 |
|---|---|---|---|
| A | 修复访问和存储边界 | G01–G04；补统一授权、调用实例身份、目录约束和 Provider 归属 | 双大陆负例矩阵通过；越权请求无副作用；现有正常路径回归通过 |
| B | 贯通中枢与真实运行体 | G05–G11、G19；先定义中立接入契约，以 pi Host 为首个生产适配，补控制、反馈、记忆和最小恢复 | 真实后裔接任务、用工具、留经验、暂停恢复、断线失败；UI 与执行事实一致；pi 独立的测试执行者通过同一公共契约 |
| C | 固化 gene 与学习 | G12–G16；统一有效配置，先跑通一个 skill 的完整生命周期 | 原子能力和基因打包等价；重启应用有版本确认；两条学习链和 clone 不丢资产、不回源越权 |
| D | 固化协作与调度 | 验证 B 的队列机制，再完成 G18 和两只真实后裔协作 | 兽道门、三态、安全点、结构化结果、调度失败恢复均有真实执行证据 |
| E | 固化生命周期与交付 | G17、G20，按收益处理 G21 | 删除和孤儿回收可重试；CI 阻断回归；文档与部署可追溯到同一版本 |
| 后续 | 评估多模态放行 | 独立 Composer proposal | 中枢、gene、协作达到以下验收，再决定模态范围与协议 |

G20 中的测试隔离入口和规范索引应从 A 起同步建设，避免等到 E 才补。G17 的撤销与资源归属也应前置设计，实际回收验收可在 E 收口。

### 6.1 用一条真实任务验收产品价值

1. 普通用户建立自己的大陆和区域，配置租户内 Provider，创生一只海狸后裔；另一大陆无法读写其资源。
2. 后裔完成一个需要工具的任务，把产物放入粮仓，Portal 能刷新并读取同一内容。
3. 执行中发送 soft_inject，模型后续行为使用该输入，工具调用与结果配对完整；notify 不唤醒。
4. pause/resume/interrupt 和一个 breaker 都能影响真实执行，并产生准确终态。
5. 留下经验，完成 promote/distill/combine；重启或再次物化后实际使用该经验和能力。
6. 引入第二只后裔，按兽道协作并提交结构化结果；无兽道路径保持签核中的模板范围。
7. 主动测试断线、Host 退出、后端重启和重复请求，验证恢复、去重与错误呈现。
8. 在隔离测试资源上验证生命周期清理；控制面 `eyot` 和用户数据保持运行。

这条验收通过后，才有依据把“身份、记忆、协作闭环”列为可重复工作的产品能力。

### 6.2 完成标准

每项缺口关闭至少附：对应 SPEC 条目、实际源码、正反自动测试、真实 Host 证据、部署镜像或源码版本、结果与残留范围。实现波遵守 commit → merge main → orbstack 部署 → 现场核验；现网修复不得使用手工 SQL。

不再以“表存在”“API 返回 202”“产生 applied 事件”“Pod Ready”单独作为业务完成证据。它们分别只证明存储、受理、事件和基础设施阶段。

## 7 本次验证结果与边界

| 检查 | 结果 |
|---|---|
| 后端 ruff | 通过 |
| 后端无 DB 定向 pytest | 35 passed；覆盖 slash schema、LLM mock、模型目录、部署静态清单和 safe-point guard |
| Portal 类型检查 | 通过 |
| Portal Vitest | 46 个文件、304 项通过 |
| Portal lint | 失败：`src/e2e/dev1-flows.test.tsx:93` 格式问题 |
| Portal build | 通过；主 JS 1,341.21 kB / gzip 420.96 kB，有拆包警告 |
| Host test | 11 项通过 |
| Host build | 通过 |
| 合成验证 | 复现越权更新/读取、粮仓绝对路径逃逸、基因打包字段丢失、SSE `A → AA`、并发 turn 覆盖 |
| 集群只读检查 | 控制面 Ready，schema 无 diff，源码一致，运行体身份有残留缺口 |

前端与 Host 验证使用本机已有 Node `24.18.0`，符合 Host 的 Node >=24 要求。初次沙箱限制导致的 localhost/IPC 错误，经授权在沙箱外复跑后通过，没有计作产品失败。

**没有运行全量后端 DB 测试、没有新建真实业务任务、没有浏览器现场验收。** 后端 fixture 固定连接本机 5432，且会重建固定模板库；本次按要求通过 kubectl 检查集群，不将该 suite 指向现网 `eyot_dev`。后续应先提供集群可达的测试 DSN 与独立 `eyot_test_*` 模板/克隆运行方式，再补全量基线。

现场没有停库、改密钥、清理 namespace、应用迁移或重部署；因此本次结论是审计发现和开发建议，不是这些缺口已经修复。结构化验证摘要见 [verification.json](2026-10-24-verification.json)。

## 8 工序 C 用户决策（2026-10-26）

范围为 G12–G16：有效配置、能力与基因物化、Knowledge、学习写回及资产克隆。以下六项由用户确认；本次只记录设计，不打开产品版本、不修改运行时、不关闭缺口。

| 项目 | 已确认口径 |
|---|---|
| 始祖与血脉 | 创建血脉时复制 gene/capability 默认绑定，此后血脉自行增删；始祖默认绑定变化不自动传播到已有血脉。prompt 继承单独保留，不能把绑定复制扩展为全部字段冻结。 |
| 基因版本与升级 | 基因显示 `v0.x.x + 八位 hash`，内部保留完整内容 hash。保留旧版本，更新后允许手动升级，并维护 `migrate` 动作处理依赖变化、旧数据格式或结构变化。基因打包保留完整执行配置快照，原能力修改不静默改写已绑定的基因版本。直接绑定能力按前述建议在目录更新后标记待应用；基因版本采用手动升级。 |
| 能力类型 | C 纳入 skill、mcp、command、tool、lsp 五类，均需定义可执行契约、实现适配和真实验收，不能以表单或目录 CRUD 代替执行支持。公共资产契约保持 runtime 中立，pi 原生格式留在 adapter。 |
| 应用时机 | 学习写回和配置变化在显式重启后生效，并提供明确的生效回显。普通配置更新不自动重启同血脉其它后裔，不改变当前任务的执行配置；共享数据升级由显式升级流程统一协调相关后裔（见 §8.1）。只有实际应用成功才确认新配置版本。 |
| Knowledge | 未声明表示继承，显式空集合表示不携带，显式列表表示采用该集合。start/restart 生成统一版本供 SYSTEM、env、文件使用。require 缺失仍按既定规则提示、不阻断。 |
| 克隆 | 普通知识内容及私有资产依赖复制并重映射，system 公共资产可共享；凭据类知识或凭据引用需在目标重新绑定，不能通过副本回源获取凭据。不复制 Instance 或他人的合同。 |

### 8.1 基因升级与 migrate（用户已确认）

2026-10-26 用户进一步接受版本、升级流程、失败处理及回显设计，并确认共享数据迁移统一协调。以下为已确认行为：

- 版本标识：显示可读的 `v0.x.x + 八位 hash`，内部保留完整内容 hash；保留旧版本，不通过原地覆盖制造隐式升级。
- 升级流程：手动选择目标版本 → 检查依赖与迁移路径 → 显式重启时执行 migrate → 加载新版 → 确认生效。
- 共享数据：同血脉多个后裔使用待迁移的共享数据时，统一协调相关后裔停机、迁移和后续启动，不能逐个无协调升级。仅改变某个后裔私有数据时允许单独升级。
- 失败处理：迁移失败不启动新版，保留旧数据并回显原因；迁移须支持幂等重试，不能默认降级可逆，也不能未经兼容性确认恢复旧版执行。
- 生效回显：明确显示当前实际版本、目标版本，以及待迁移、待重启、已生效或失败；同时提供迁移进度与失败原因。真实应用确认沿用工序 B 的身份与回执边界。

实现 proposal 仍需细化迁移声明（来源/目标版本、依赖变化、数据作用域）、共享数据的协调锁与唯一迁移执行者、停机确认和重试恢复。基因资产 migrate 与 Eyot 数据库 schema 的 Alembic 迁移分别管理。上述实现细节不得改变已确认的显式升级、统一协调和真实应用确认语义。

五类能力的依赖安装、命令调用、工具注册、MCP 连接及 LSP 消费方式也须在 proposal 列明。尤其不能将“启动 LSP 进程”等同于执行者已能使用其诊断或查询结果。
