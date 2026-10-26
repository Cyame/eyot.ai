# 后裔统一接入契约（G06 设计约束）

2026-10-26 用户确认：当前以不同定制化的 pi 实例为实现和验收基础；后续可接入其它 harness、engine 或基于最小 ReAct 循环自研的 agent。**接入方遵守 Eyot 的消息与控制契约，pi Host 是首个适配实现。公共契约由 Eyot 的领域规则定义。**

本文补充[产品设计 §9](design.zh.md#9-运行时协议中立身体不热切换)及命名 SoT §七。设计准则已落实于 0.5.6.dev1 工序 B；实现与真实运行证据见[执行闭环验收](audits/2026-10-26-execution-hardening.md)。pi 为当前生产 adapter，独立非 pi 执行者只用于契约验证。

## 1. 接入边界

| 层 | 负责什么 |
|---|---|
| Eyot 控制面 | 租户与 Instance 身份、Namespace 内寻址、Passage 门、投递策略、控制请求、事实投影、审计和经验存储 |
| 公共接入契约 | 任务输入、`delivery_mode`、控制及回执、turn 关联、状态与用量、checkpoint、结构化结果及错误；当前承载为 Tunnel WS 和实例身份绑定的 internal API |
| Instance Host 适配实现 | 把公共输入映射到所接入 harness/engine，执行安全点调度，把执行事实映射回公共契约；可以是独立 Host，也可以内嵌在自研 agent 中 |
| 当前 pi 实现 | pi RPC、事件名、进程控制、session 文件、extensions、模型配置等内部细节 |

Instance 仍是唯一领域执行体；同一 Instance 同时只有一个权威任务执行者。内部 subagent 仍是该执行者的模块。接入其它 harness 不新增一种身份或拓扑节点，不改变始祖 → 血脉 → 后裔关系。

runtime 在创生/attach 时绑定，同一 Instance 生命周期内不热切换。未来需要更换时另行定义重新物化；统一接口不承诺跨引擎迁移私有会话或 checkpoint。

## 2. 实施前设计与源码核对（历史基线）

| 核对点 | 依据与判断 |
|---|---|
| 已有中立信封 | [Python 协议](../eyot-backend/app/services/tunnel/protocol.py#L16)和 [TypeScript 协议](../eyot-instance-host/src/protocol.ts#L9)使用 `chat.request`、`control`、`chat.response.*`；可作为公共契约起点，但尚无完整控制回执与执行反馈 |
| pi 耦合的位置 | [ChatBridge](../eyot-instance-host/src/chat-bridge.ts#L8)直接依赖 PiRpc，并在内部翻译 pi 事件。具体适配实现依赖 pi 合理；这些依赖不能成为其它接入方必须模拟的协议 |
| G06 实际接线缺口 | [控制发送](../eyot-backend/app/services/tunnel/tunnel_hub.py#L125)只有定义；[Host](../eyot-instance-host/src/chat-bridge.ts#L81)只处理 interrupt；[resume](../eyot-backend/app/api/v1/harness.py#L128)另起后端 Python loop；[熔断器](../eyot-backend/app/core/harness_breakers.py#L41)的事件链不能单独证明实际执行已停止 |
| 设计表述偏差 | 原 G06 和工作包 B 以“真实 pi”为标题和执行入口；命名 SoT 虽已要求协议中立，仍容易把“首个验收实现”读成“永久协议边界”。后续按本文解释 |

本节保留实施前审查，不代表 0.5.6 当前接线状态。原始发现见[2026-10-24 审计](audits/2026-10-24-design-spec-implementation.md#3-实现缺口与关闭标准)。

## 3. 所有接入方遵守的消息规则

- 身份复用 G01–G04 已固化的边界：调用方绑定活跃 Instance 及其部署身份，服务端推导生境、区域和大陆；公共消息中的自报 ID 不能扩大权限。旧部署或撤销身份的回执不能覆盖当前执行事实。
- 从 Workspace 解析 Namespace，再寻址 Entity/Instance；协作经过 Passage 门。无兽道保持已签核的小脑模板与 notify-only 行为；任何 adapter 都不能添加静默代理或广播旁路。
- 一次业务输入只有一个执行入口。Tunnel 直发与 DB 队列可以承载不同阶段，但不能分别触发同一任务。关联消息 ID、turn ID、队列项及控制请求，保留因果关系；重试必须去重，不能串 turn。
- `ContentRef` 使用 `hub` / `instance`，Hub、粮仓、拓扑和结构化 report 复用现有受身份约束的接口；不能借 runtime 私有消息通道绕过领域规则。

| 投递模式 | 公共语义 | 适配实现必须证明 |
|---|---|---|
| `notify` | 留事件或 Hub 线索，不启动、不恢复、不打断 turn | idle 不被唤醒；不能用一次 prompt 来模拟通知成功 |
| `soft_inject` | 在执行安全点将载荷放入后续模型上下文 | 当前 provider 流结束，当前工具批次的调用/结果完整配对后、下一次模型调用前应用；不同引擎映射到满足同一约束的安全点 |
| `wake` | idle/completed 时显式开 turn；running 时按 soft_inject 处理 | 只调度该 Instance 的权威执行者；paused/interrupted/failed 的处理需在 proposal 状态表明确，不能绕过暂停或熔断策略 |

`soft_inject` / `wake` 的 applied/ACK 只在实际应用成功后产生。传输写入成功、runtime 接受入队和模型收到载荷是不同阶段；验收需用后续行为或受控上下文观测证明载荷可见。notify 的记录成功也不能标成模型已读取。

## 4. G06：控制请求与执行事实分开

公共控制使用 `pause` / `resume` / `interrupt` / `status` / `snapshot` 等 Eyot 语义。pi 的 `abort`、`steer`、`compact`、`kill()`、信号和原生事件只出现在适配实现内部。外层 Supervisor 负责策略与观测，内层执行者负责把控制落实。

| 控制 | 何时可确认已生效 |
|---|---|
| pause | 执行者已到可保持上下文的调度屏障，此后不再发起新的模型调用或工具执行。当前在途工作是完成还是取消，需由 proposal 固定并如实回报；等待安全点时只算 accepted |
| resume | 解除同一执行者的暂停并继续其上下文；不会启动另一条 Python loop 或复制当前 turn。需要进程重建时，必须走明确的恢复路径（G11） |
| interrupt | 目标执行范围内的模型/工具工作已停止，并报告受影响 turn 的终态；无法确认停止时不能标 applied。已完成的外部副作用不因中断自动回滚 |
| breaker | 按同一控制路径落实停止，携带原因并取得实际回执；不能只写 `loop_stopped` 事件就认为已停 |
| status / snapshot | 状态来自执行事实；snapshot 区分公共进度与 adapter 私有恢复数据，并说明是否真正可恢复。已有 DB 行或空快照不能证明恢复能力 |

0.5.6 控制请求区分以下阶段；实际字段为 `control_status`，回执与原请求 ID 关联。

| 阶段 | 意义 |
|---|---|
| requested | 控制面已记录请求与目标 |
| accepted | 权威执行者已校验并接收，可能仍在等待安全点 |
| applied | 执行者已落实目标语义，回执可关联原请求和执行身份 |
| failed | 明确拒绝、能力不支持或执行失败，附中立错误与原因 |

发送超时、断线或回执丢失时，请求结果需标明未确认；保留最后确认状态及其时效，不能推断 loop 已暂停或已停止。过期、重复、乱序和旧部署回执的处置、deadline 与重试规则必须写进实现 proposal。

基础设施 `Instance.status`、Host 连接、loop 状态、turn 状态各有含义。控制请求状态不能直接冒充实际 loop 状态，Host 在线也不代表 agent 可执行。

## 5. 上报、资产与能力差异

- loop 生命周期、工具活动、用量、continuation、checkpoint 和结构化结果上报使用 Eyot 语义，由 adapter 归一化。用量须说明实际值或估算值及累计范围；缺失值不能伪造为 0，否则 token breaker 也不能声称有效。
- 公共 checkpoint 保存任务进度、关联信息和恢复引用；原生会话状态由 adapter 负责。恢复能力按同一绑定验证，不要求控制面解析 pi 会话文件，不承诺跨 runtime 恢复。
- G07 的 Memory 读取/经验提交、G12 的能力和 gene 物化也沿此边界实现。领域资产与绑定保持中立，pi 原生目录、extension 和配置文件由 pi adapter 生成；其它实现可以采用自己的执行格式。
- 接入实现应列明所支持的操作及限制。不能实现的控制或能力类型必须明确拒绝，不能无操作后返回 applied。可先用固定支持清单和部署校验，不因此预建动态 capability 协商、adapter 市场或插件平台；不满足该角色必需能力的实现不能通过可执行就绪验收。
- Tunnel 公共类型、字段、错误码及控制逻辑不依赖 runtime 名、pi 命令或原生事件结构。必要诊断单独脱敏记录，不能要求控制面/Portal 按引擎解析错误才能判断结果。

## 6. 后续补缺口的门禁

G06 proposal 必须先提交公共操作/字段、状态转换、回执关联、安全点、支持范围、失败与重连规则，再落实 pi 映射。统一接口从本轮补缺口起定义和验证；Session engine v2 可演进协议，不能成为推迟这条边界的理由。

当前 Tunnel 信封和 internal API 是承载起点。优先兼容扩展既有字段，Python/TypeScript schema 同步验证。新增消息类型或破坏性变更必须在 proposal 中说明版本与兼容策略；本文不直接新增线上 wire type，也不能把控制回执伪装成聊天完成帧。

| 验收 | 必须提供的证据 |
|---|---|
| 公共契约独立 | 控制面和契约测试不导入 PiRpc、不解析 pi 原始事件；不同定制 pi 的差异封装在 adapter 内 |
| 独立实现可遵守 | 用不依赖 pi 的最小测试执行者/适配 fixture 跑同一组输入、控制、回执和失败契约，原生事件结构与 pi 不同；这不算第二种生产 runtime 已交付 |
| 当前真实实现 | 实际 pi Host 完成 pause/resume/interrupt/breaker；模型和工具行为符合回执；resume 没有第二个执行者 |
| 消息规则一致 | 兽道门、notify 不唤醒、安全点注入、running wake、去重和 turn 关联的正反例；同一输入不会走双路径执行 |
| 故障事实准确 | 不支持、离线、执行退出、超时、重复请求、旧部署和乱序回执不会制造成功状态；实际用量/活动可驱动相应 breaker |
| 关联缺口边界 | G05/G08/G10 的投递、G07 的经验、G11 的恢复、G12 的资产分别验收；单项 G06 通过不自动关闭这些条目 |

原则已锁定，具体接线仍按用户打开的固化 proposal 实施，并遵守测试、commit → merge main → orbstack 部署和现场验收流程。多 runtime 产品入口、attach、热切换和通用插件框架不由本文启动。

安全点与显式唤醒的外部对照已核对 jcode 固定提交 `1c49905a831e2082df2e66527891cb4502d9e2b9` 的 [Soft Interrupt](https://github.com/1jehuang/jcode/blob/1c49905a831e2082df2e66527891cb4502d9e2b9/docs/SOFT_INTERRUPT.md) 与 [Swarm Architecture](https://github.com/1jehuang/jcode/blob/1c49905a831e2082df2e66527891cb4502d9e2b9/docs/SWARM_ARCHITECTURE.md)。仅借投递与安全点模式；Eyot 的 Passage、notify-only 和产品范围仍以自身签核为准。

## 7. 0.5.6 接入方式

部署清单和 `.env.example` 启用 `EYOT_RUNTIME_V2_ENABLED=true`。新 Host 只接受 contract version 2；控制面在该模式明确拒绝旧契约，不能通过降级连接替换权威 owner。配置类保留 false 供旧契约回归与显式回退；回退需要匹配旧版 Host。

中立 adapter 接口在 `eyot-instance-host/src/runtime-contract.ts`；公共 Python 字段在 `eyot-backend/app/schemas/runtime.py`。接入方声明支持操作，并通过身份绑定的 Tunnel 发送事实。模型工具经 `/api/v1/internal/runtime/context` 和 `/api/v1/internal/runtime/tools` 读取上下文或执行，服务端从身份推导作用域。pi RPC、原生事件、session 路径和进程树管理均留在适配层。

暂停等待在途模型响应和整个工具批次完成，再持久化 checkpoint。控制 30 秒未获确认标为 unconfirmed；已 accepted 的长批次可以晚到真实 applied，不能仅因超时声称已停。恢复需要旧执行者停机证明、支持 restore、校验通过的安全 checkpoint，以及无未知工具副作用；续接保留累计用量。公共协议不要求其它执行器解析 pi 快照。
