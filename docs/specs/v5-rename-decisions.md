# v5 更名与抽象决策（Design Direction · 2026-08-05 立项 · 2026-08-07 闭环）

> 持久主本：2026-10-28 按用户要求从 `.omo/evidence/v5-rename-decisions.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> **来源**：茶目口述 + 设计讨论（2026-08-05 会话）→ **2026-08-07 grill-me 会话闭环全部待定项**。
> 本文件为 **v5 方向性决策 SoT**，供 v5 切片开工时直接消费；与 audit-product-design.md（v4 设计 SoT）不冲突的部分即日生效，冲突部分以本文为准。
> **相关**：`docs/terminology.md`（活命名基线，v5 版）、`docs/metaphor-name-table.md`（v5 版）、`.omo/drafts/archive/phase-15d-naming-system.md`（15d 命名归档）、`eyot-vs-nodeskclaw-drift.md`、`docs/roadmap.md` §5。
> **执行总图**：`docs/plans/0x-roadmap.md`（四切片：命名 → 定义 → UIUX → 视觉）。

---

## 一、更名动机与范围

| 项 | 决策 |
|---|---|
| 动机 | ①更好记忆与识别；②「上得了台面」——神秘学命名不适合对外/对领导；③保留作为 SYC 后续计划一部分的可能（命名中性化）；④修正英文显示名与中文不对应的问题 |
| 范围 | 结构术语显示名 + 三层名（始祖/血脉/后裔）+ 5 常驻始祖动物名 + 职级 rank（取消）+ slug 体系（5 个）+ **其余 15d 术语全量重新命名**（2026-08-07 确认）；**项目名 Cocoa 不改**（仓库名/DB/K8s namespace/镜像前缀均不动）——注：此「项目名不改」决策已被 2026-08-17 Cocoa→Eyot 改名重置推翻，见 AGENTS.md 改名注记 |
| 代码名 | **只改 UI 显示名（i18n）与 5 个动物 slug**；后端代码名（Organization/Namespace/Workspace/BaseClass/Entity/Instance/NamespaceContract/CentralHub/Vault 等）与 DB 表名/API 路径**一律不动**（2026-08-07 确认） |
| 版本归属 | v5 完整世代：**先命名（v5.0）→ 再定义（v5.1）→ 再 UIUX（v5.2）→ 最后视觉（v5.3）**；MAJOR bump 5.x（2026-08-07 确认） |

## 二、世界观：山海 + 生物（观兽地图意象，非观鸟）

结构术语 v5 方向（15d 克苏鲁 → 自然地理/生物隐喻；2026-08-07 终稿）：

| 概念 | 15d 克苏鲁 | v5 终稿 | 说明 |
|---|---|---|---|
| Organization | 世界 | **大陆** | 顶级租户边界 |
| Namespace | 次元 | **区域** | 场景分区（非 env） |
| Workspace | 空间 | **生境** | 具体工作流 |
| 场景（Portal 拓扑背景） | — | **迁徙路线** | 动物通用意象 |
| Membership user 行 | 觉醒者 | **智人** | 生物学人属物种名 |
| Membership instance 行 | 迷失者 | **生物** | 各动物种 |

- 真人 = **智人**；AI 成员 = **生物**（各动物种）
- 隐喻统一为「观兽地图」：迁徙路线即场景、生境即空间、大陆为顶级地理
- 地理意象不再限定鸟类（广义动物世界观），「山脉/流域/巢域」等鸟类/陆生狭义词废弃

## 三、三层名：始祖 / 血脉 / 后裔（2026-08-07 终稿）

| 抽象层 | 15d 名称 | v5 终稿 | 大小直觉 | 生物学语义 |
|---|---|---|---|---|
| BaseClass | 神职 | **始祖** | 最大（源头） | 物种原型（11 → **5** 个） |
| Entity | 眷族 | **血脉** | 中（传承线） | 始祖下的身份/记忆传承 |
| Instance | 化身 | **后裔** | 最小（个体） | 血脉的具体运行个体 |

- 方向确认：**从大到小 始祖 > 血脉 > 后裔**
- 选词理由：「始祖」有起源感；「血脉」贴 Entity = 身份 + Memory 传承；「后裔」有生命运行感（优于「个体/品种」的静态感）
- **词形旅程**（2026-08-07 grill-me 会话）：物种/变种 → 种群/族群 → 谱系/分支 → 物种/家族 → 祖先/亚种/品种 → **始祖/血脉/后裔**。淘汰理由逐条：类群/种群/物种太生物学术语非专业难辨大小；谱系/分支有进化论味；种群/族群/家族「群/族」字堆叠且大小模糊；「个体」不好听；用户 pivot 到进化/血统主题后选出「始祖/血脉/后裔」（优雅 + 血脉=身份与记忆传承、后裔=有生命运行感）
- 排他：不用「类群/种群/物种」（生物学术语，非专业人士大小难辨）、不用「谱系/分支」（进化论感）、不用「种群/族群/家族」（群/族字堆叠、大小模糊）

## 四、5 常驻始祖 → 5 动物（2026-08-07 终稿）

> 2026-08-05 草案为 11 神职全鸟映射；2026-08-07 经 grilling 确认 **仅 5 常驻神职保留命名**（详见 §六），动物表缩减为 5 格。
> **背景澄清（R1，2026-08-09 会话确认）**：用户的原始意图就是**广义动物映射**（不限于鸟类）；纯鸟类表是 2026-08-05 未留档的偏离，正是触发重提映射的原因。当前命名规则（5 常驻 + 广义动物）基于该意图。

| Slug（终稿） | 显示 | 15d 神职 | 角色 | 逻辑 |
|---|---|---|---|---|
| `fox` | 狐狸 | 密士 | 战略规划 | 谋略狡黠 |
| `beaver` | 海狸 | 暗行 | 单人全栈编码 | 孜孜不倦的建造者 |
| `sparrow` | 麻雀 | 暗影 | 高效快速响应 | 常见小体型、行动敏捷 |
| `coyote` | 郊狼 | 铸金 | 自主深度工作 | 耐力（长途奔跑著称） |
| `lion` | 狮子 | 旧日 | 委派监控 | 百兽之王=最高指挥 |

- 选词约束：广义动物（哺乳/鸟/鱼/爬不限）、知名度高、中英 slug 对应、显示名二字词
- **麻雀定位文案**（2026-08-09 grill-me 修正，R8）：UI/i18n **不写「廉价」**，改正面语义标签（「高效快速响应」）——暗示模型成本会引发性能下降的负面预期；`builtin_presets.py` sparrow description / `Step1DivinityCards` 相关文案随 v5.2 同步
- 2026-08-05 草案中的其余 6 格（鹦鹉/雕鸮/天鹅/猎犬/大象/游隼）**不再作为始祖名**——对应神职（唤灵/灵视/衡判/游魂/潜知/百瞳）降级为 subagent 能力（§六），**不命名**
- 原 11 神职拼音 slug（mi-shi/an-xing/an-ying/zhu-jin/jiu-ri）→ 对应新动物 slug；另 6 个拼音 slug 随神职降级退出命名体系

## 五、slug 规则

- 5 常驻始祖 slug = **英文动物名 kebab-case**（`fox` / `beaver` / `sparrow` / `coyote` / `lion`）
- **存量直接改名 + UPDATE**（2026-08-07 确认）：存量 Entity / learning skill slug / 镜像 tag 随改名迁移；旧 slug 不再可用，不做别名兼容
- **迁移幂等双匹配**（2026-08-07 三堂会审闭环）：`UPDATE ... WHERE slug IN ('mi-shi','fox')`，不假设旧 slug 一定存在；因旧 alembic 迁移执行时 import 活代码 `builtin_presets.py`，改名会改变从零建库的 seed 结果，须显式说明
- **slug 引用 4 种存储形态**（三堂会审闭环，迁移必须全部覆盖）：
  1. `base_classes.slug`（5 行主键位）
  2. `entities.preset_slug`（字符串软引用，无 FK）
  3. distilled preset 自身 slug `{source}-skill-{target}`（`learning.py:537`；`mi-shi-skill-%` → `fox-skill-%`）
  4. distilled preset 的 manifest JSONB `manifest->>'source_preset_slug'`（`learning.py:535-546`，JSONB path 更新最易漏）
- **硬编码 slug 落点必须同切片改**（三堂会审闭环，非纯数据迁移）：`agent_runtime/loop.py:68`（mi-shi fallback，改名后静默降级 stub client）、`Step1DivinityCards.tsx:34-183`（FALLBACK_BASE_CLASSES / ICON_FOR_SLUG / DEFAULT_TAGS_FOR_SLUG）、`preset_registry.py` docstring。v5.3 资产为 5 张始祖头像 SVG（`eyot-portal/public/assets/progenitors/`）；portal 此前全用 lucide，无按 15d slug 命名的图片库存。
- 前端新建时默认填充拼音、可编辑（沿用 v4.9.4 kebab 校验）
- 镜像 tag 跟随 slug（镜像体系在 v5.1 落地；v5.0 只做 DB slug 迁移与 tag 命名约定预留）

## 六、职级 rank 取消 + 常驻/Subagent 架构（2026-08-07 重大修正）

### 6.1 rank 全量退役

- 浅识者（intern）/深潜者（researcher）**不存在**；`entity.rank` 列退役；本体栈「职阶」轴删除
- **全量退役范围**（2026-08-07 确认）：DROP 列 + 代码 + API + UI 同一切片完成
- **统一行为语义**（2026-08-07 三堂会审后用户拍板）：rank 删除后 @ 提及无实例 Entity → **统一创建持久 Instance 并沉淀 Memory**；删除 intern 热加载分支（`activation.py:189` / `directive_router.py:174`）；所有 Instance 同构（无形态差异）。删除顺序固定：先定语义 → 删代码分支 → 删列 → 删 UI → 改测试，单一切片不留中间态
- 「运行形态」概念一并取消（2026-08-05 推翻早前「rank=运行形态」说法）
- **cerebellum_migration.py:184,294** 硬编码 `rank=researcher` 且 import `EntityRank`——删除枚举后需同步处理（归档注明不可重跑，或改用 `is_cerebellum` 标志）

### 6.2 5 常驻始祖 + 6 Subagent 能力（2026-08-07 终稿）

**判定标准：是否需要长久记忆。** 纯单元任务型不纳入始祖体系、不做 pod 层瞬态调度，**直接在 pod 内以 subagent 机制实现**。

> **瞬态角色因果链**（2026-08-07 grill-me round-9 核心逻辑，执行时必须遵守）：**瞬态（随起随收）→ 不纳拓扑管理 → 不算神职/始祖 → 甚至不需要定义名称 → 只在内部做 subagent**。反推即：任何「常驻、有名字、占拓扑」的角色必须有长久记忆。v5.1 落地 subagent 时不得把 6 能力做成可见节点 / 命名 / Entity 卡片（对应 §八）。

| 类别 | 成员 | 处置 |
|---|---|---|
| **5 常驻始祖**（需要长久记忆，有动物名，常驻 Instance） | 密士 / 暗行 / 暗影 / 铸金 / 旧日 | 保留 BaseClass 体系，可实例化、占拓扑、Memory 沉淀 |
| **6 Subagent 能力**（纯单元任务，不命名、不占拓扑、无 Entity 卡片） | 唤灵 / 灵视 / 衡判 / 游魂 / 潜知 / 百瞳 | **退出 BaseClass 体系**，降级为 runtime 内部 subagent 机制，由 Host adapter 映射为「模块功能」 |

- **降级时间点**（2026-08-07 三堂会审后用户拍板）：**v5.0 即从 `BUILTIN_PRESETS` 移除 6 个**（降级提前到命名波），v5.1 只做 subagent 策略落地；onboarding 变 5 始祖卡片；存量 6 类 Entity 在 v5.0 同步停用
- 6 个 subagent 能力的**归属方式**（2026-08-07 确认）：**per-始祖声明 subagent 策略**（能否用/模板/约束，写在始祖 manifest 的 `subagent_strategy` 段），如暗行携带检索/参考/调试/审阅，旧日可带全部
- **「能力标记」机制**（2026-08-07 三堂会审闭环）：= 对 6 降级 Entity 软删除 + 在 5 始祖 manifest 增加 `subagent_strategy` 段；**不建新表、不新增生命周期状态**；停用判定 = `preset_slug IN (6个降级slug)`
- **存量数据**（2026-08-07 确认）：已创建的降级始祖 Entity 在 **v5.0** 软删停用；已有 Instance 停止部署；拓扑座位移除；~~Memory 经验回流主始祖的数据迁移列入 v5.1~~（**v5.1 作废**：v5.0 已物理删光 6 降级 Memory，无数据可回流——迁移 `78137b7985e5` M2 执行 `DELETE FROM memories WHERE entity_id = ANY(:eids)`）
- 产品交互：用户在 Composer 对话常驻始祖，其 subagent 能力在其 pod 内部被调用——**不出现「@游魂」这类独立唤起**（降级 Entity 停用后 `directive_router` 自然不路由，无需新代码）

### 6.3 域模型不变式

- 域模型只有一种执行体——**Instance（后裔，生境成员）**
- subagent/task 是 runtime 内部机制（pi task tool / opencode 子代理 / Claude Task 各不同），由 Host adapter 映射为「模块功能」；**不进拓扑、不进 Tunnel 协议、不进 Memory/蒸馏链**（subagent 经验回流所属主始祖或血脉）
- 每个始祖 manifest 携带 subagent 策略（能否 subagent、模板、约束）

## 七、runtime 选择与接入（协议中立纪律，不做运行时热切换）

- **Tunnel WS 是事实上的 runtime 接入面**：信封 `{id,type,reply_to,turn_id,payload,ts}` + 下行 `chat.request`/`control` + 上行 `chat.response.chunk/done/error` 均 runtime 中性；pi 事件（message_update/text_delta/agent_end…）全部在 `eyot-instance-host/src/chat-bridge.ts` 内部消化，不进入协议；delivery_mode 三态 / loop_status 为 Eyot 侧语义
- **运行时绑定语义**：runtime 类型、镜像或外接目标在 Instance 创生/attach 时选择并绑定；同一 Instance 生命周期内不做 runtime 热切换，重启沿用原绑定。若需要另一个 runtime，走后续定义的显式重新物化流程，不在当前语义里原地重绑同一 Instance。
- 纪律：
  1. Tunnel 当公共契约：改消息类型必须版本化（`TunnelMessageType` 枚举）；新增语义**加字段不加类型**
  2. `control` action 用 jcode 中立原语（interrupt / typed handoff / file-touch / soft-inject），pi 命令名（abort/steer/compact）不泄漏进协议
  3. **公共接入契约从当前 G06 补足起定义并验证**；session-engine-v2（multimodal day-1）是后续协议演进窗口，不能用来推迟接入中立性（2026-10-26 用户确认）
  4. **不预建通用框架**：无通用 runtime 接口基类 / adapter 市场 / 插件系统 / 动态 capability 协商协议；公共契约、具体 adapter 边界和固定支持清单仍须明确
  5. 第二种生产 runtime 在真实需要接管时实现同一公共契约，**从差异提取最小代码复用**。当前先用定制 pi 适配和独立于 pi 的测试执行者验证契约，不要求现在交付第二种生产 runtime
- **v5 落地范围**（2026-08-07 确认）：**纪律写入 SoT + Tunnel 协议清理**（清理已泄漏的 pi 特定语义，如有）；不新增协议类型

### 7.1 v5.1 Tunnel 协议清理（2026-08-09 落地，提交 a3f0b85）

> v5 落地范围的执行记录：清理已泄漏的 runtime 特定语义，Tunnel 恢复为纯 runtime 中立的公共契约（§七 纪律 1/2 的落实）。以下为 **T6 实际落地终稿**，非计划旧值。

**泄漏/清理清单**：

| 泄漏点 | 位置 | 清理动作 |
|---|---|---|
| 错误码 `pi_spawn_error` | `chat-bridge.ts:68` | 重命名为 `host_spawn_error` |
| 错误码 `pi_stdin_closed` | `chat-bridge.ts:112` | 重命名为 `host_stdin_closed` |
| 错误码 `prompt_rejected` | `chat-bridge.ts:127` | 重命名为 `turn_rejected`（fallback 文案同步；判定改为不依赖命令名，`!success` 即本轮 turn 失败） |
| 错误码 `pi_error` | `chat-bridge.ts:243` | 重命名为 `host_error` |
| done payload 携带 `finish_reason:"stop"` | `chat-bridge.ts:229`（Tunnel 面） | 删除该行，done payload 不含 finish_reason |
| control action `"kill"` | `chat-bridge.ts:79-81` | 改为中立原语 `"interrupt"`（`this.pi.kill()` 调用保留，注释说明 interrupt→pi.kill 为宿主内部映射） |
| finish_reason 透传 | `tunnel_hub.py:135` | 删除透传行；`send_control` 加 docstring（通用 action 通道，值用中立原语） |
| `setdefault("finish_reason","stop")` | `composer_turns.py:99` | 删除（offline LLM 兜底路径 L252/259/274/352/354 保留） |
| 文档列 `kill` | `event_types.py:29-31` | 改为 `interrupt\|pause\|resume`，注明 HTTP poll 路径可发 `kill`（引用 `harness_supervisor.handle_interrupt`） |

**中立错误码契约**：协议信封内**禁止出现 runtime 名**（pi / opencode / claude 等一律不得进入 Tunnel 错误码）。

| 错误码（终稿） | 原值（已清理） | 语义 |
|---|---|---|
| `host_spawn_error` | `pi_spawn_error` | 宿主侧 spawn 实例失败 |
| `host_stdin_closed` | `pi_stdin_closed` | 宿主 stdin 通道关闭 |
| `turn_rejected` | `prompt_rejected` | 本轮 turn 被拒绝 |
| `host_error` | `pi_error` | 宿主侧通用错误 |

**finish_reason 规则**：
- Tunnel done payload **不发 finish_reason**（协议面，`chat-bridge.ts` 已删）
- offline LLM 兜底路径（内部 SSE，`composer_turns.py` L252/259/274/352/354）**保留** finish_reason——属宿主内部实现，不进协议

**control action 纪律**：
- 协议侧 `control` action 用 jcode 中立原语（interrupt / typed handoff / file-touch / soft-inject）；当前仅 `interrupt\|pause\|resume`
- HTTP poll 路径（`harness_supervisor.py:160`）的 `{action:"kill"}` 为 **ops 内部非协议值**，保留不动（G12 决策）
- `send_control(` 全仓仅定义处 1 命中，无调用方传 `"kill"`——dead code 在调用侧，协议面无残留

### 7.2 外接 / 离体后裔运行时（远期方向，2026-08-27）

用户补充的长期意图：始祖 → 血脉创生出的后裔，除了当前由 Eyot 托管拉起的线上沙箱运行时，还应能接入一个已经存在于本机或远程的运行时进程。初始目标仍是 **pi**：

- **spawn / 托管运行时**：Eyot 创建并管理沙箱化的后裔运行时；这是当前实现路径。
- **attach / 外接运行时**：Eyot 不负责创建进程，而是把一个已运行的本机或远程 runtime 绑定为该后裔的执行体；逻辑上仍是同一个 `Instance`，不新增另一种领域执行体。
- 运行时选择发生在 `spawn` / `attach` 时；同一 `Instance` 绑定后不做 runtime 热切换。若确需另一个 runtime，另行定义重新物化流程；是否复用会话或数据留待后续设计。
- 初始接入对象可以是本机已启动的 pi，也可以是远程已启动的 pi；两者都应复用 runtime-neutral Tunnel / Host 接入面，而不是把 pi 命令泄漏到公共协议。
- 本机目录能力不是 attach 的隐含副作用：需要显式的目录 allowlist、读写模式、授权/撤销与审计。可评估直接目录桥接、将目录挂载进沙箱，或通过同步/文件桥接暴露；远程 runtime 不能默认访问本机目录。
- 这是一条远期扩展方向，不预建 runtime 接口基类、adapter 市场或插件平台；先以一个真实外接场景验证 attach 语义，再从与当前 pi Host 的差异中提取最小抽象。

### 7.3 G06 统一接入契约（2026-10-26 用户确认）

当前以不同定制化的 pi 实例为基础，后续可接入其它 harness、engine 或基于最小 ReAct 循环自研的 agent。**公共接口以 Eyot 的消息、投递和控制规则为准，pi Host 是首个适配实现。** 约束与验收持久记录于 `docs/runtime-integration.md`，同时适用于 G05–G12 的关联补足。

下行任务、三态投递和控制，上行回执、loop/turn 状态、用量、checkpoint 与结构化结果必须中立。pi 原生 RPC/事件/session/能力格式留在 adapter；unsupported 不得伪装 applied，resume 不得另起第二执行者。创生/attach 绑定与不热切换规则不变。统一接口当前就定义，通用平台与第二种生产实现仍按实际需求排队。本条澄清早期“不预建抽象”的范围，G06 未因此关闭。

## 八、subagent 不成为节点

- 域模型只有一种执行体——**Instance（后裔，生境成员）**
- subagent/task 是 runtime 内部机制，由 Host adapter 映射为「模块功能」；**不进拓扑、不进 Tunnel 协议、不进 Memory/蒸馏链**
- 每个始祖镜像携带 subagent 策略（能否 subagent、模板、约束）
- （§六.2 为本条的产品级落实：6 个工具/咨询型角色整体降级为 subagent 能力）

## 九、始祖 = base image（双层定义）

- BaseClass（始祖）= **静态环境（image）+ 动态参数（manifest）**两层
- 镜像层嵌：预置 tool、prompt 资产、extension、plugins、subagent 策略——随镜像版本化、digest 可审计
- manifest 层保留：Entity（血脉）config_override 与实例级变量
- 构建：**共享 base + 5 始祖薄层**（`FROM eyot-instance-base:{engine-v}`），避免镜像爆炸；本地 orbstack registry
- **规模**（2026-08-07 确认）：**完整落地 1+5 镜像**（eyot-instance-base + 5 始祖薄层）+ **orbstack 本地 registry（保留，2026-08-07 用户否决 Oracle「砍掉 registry」建议）** + 构建脚本 + DeployService 镜像名改造
- **原子落地红线**（三堂会审闭环）：DeployService 改造（`deploy_service.py:600` 硬编码 `eyot-instance:{version}` → per-始祖镜像解析）与 1+5 构建脚本**必须同一切片同 commit**，验收 = 一次真实实例部署成功（9 步管线 300s 超时 + 失败即 teardown namespace，顺序错一步全量部署不可用）
- 镜像内容层 runtime 中立：镜像封内容资产（脚本/CLI/prompt/策略声明），runtime 特定格式（pi extensions 等）留在引擎层/adapter——选择 runtime 时只换引擎层；同一 Instance 绑定后不热切换，始祖镜像不动
- 实现节奏：v5.1 定义波

## 十、nodeskclaw ≤ Eyot 功能取舍（2026-08-05 评估，v5 不产生工作）

| 功能 | 决策 | 理由 |
|---|---|---|
| Voice | **不做**（暂不考虑） | 不在当前规划 |
| channels（Feishu/Lark/Discord/Slack 节点级） | **不做**；最多 composer 层做输入/输出通道 | 没必要给每个节点加 channel |
| 运行期模型发现（Hermes 式） | **不做**；先静态 provider 配置 | 无必要，先做静态 |
| Tunnel | **已覆盖**——以 Host 形式（instance-host RPC + Tunnel WS） | Eyot 已有 own 实现 |
| Knowledge scopes | **不移植**——Eyot 已优于 nodeskclaw（scope 列 + override 链） | 见 audit-product-design D3/D16 |
| nodeskclaw 定位 | **灵感来源**（设计源头），非代码来源 | 代码为 Eyot 自研；Apache 2.0 合规（若引用则注明） |

## 十一、术语新词全表（2026-08-07 终稿，UI 显示名全量替换）

> 后端代码名不动；下表为 i18n 显示名映射。15d 版全表见 `docs/archive/metaphor-name-table-15d.md`。

### 结构术语

| 后端代码 | 15d 显示 | v5 显示 | 备注 |
|---|---|---|---|
| Organization | 世界 | **大陆** | 顶级租户 |
| Namespace | 次元 | **区域** | 场景分区 |
| Workspace | 空间 | **生境** | 具体工作流 |
| （场景意象）| — | **迁徙路线** | Portal 拓扑背景 |
| Membership user | 觉醒者 | **智人** | 真人 |
| Membership instance | 迷失者 | **生物** | AI 成员 |

### 三层名

| 后端代码 | 15d 显示 | v5 显示 |
|---|---|---|
| BaseClass | 神职 | **始祖** |
| Entity | 眷族 | **血脉** |
| Instance | 化身 | **后裔** |

### 5 常驻始祖

| Slug | 显示 | 15d 神职名 |
|---|---|---|
| `fox` | **狐狸** | 密士 |
| `beaver` | **海狸** | 暗行 |
| `sparrow` | **麻雀** | 暗影 |
| `coyote` | **郊狼** | 铸金 |
| `lion` | **狮子** | 旧日 |

### 其余术语

| 后端代码 | 15d 显示 | v5 显示 | 备注 |
|---|---|---|---|
| NamespaceContract | 契印 | **成员**（概念化）| 不造专有名词：用户是某区域的成员 |
| CentralHub | 主脑 | **信号塔** | 协作信号中继 |
| Vault | 冰封库 | **标本** | 冷存档 |
| Fornix | 穹窿 | **粮仓** | 共享文件区（活跃） |
| Event | 印痕 | **足迹** | 审计事件 |
| DeployRecord | 降世记录 | **诞生记录** | 后裔部署记录 |
| Topology | 心灵图景 | **领地地图** | 空间可视化 |
| promotion | 晋升 | **蜕变** | Instance→Entity 经验融入 |
| transmutation | 炼化 | **演化** | Entity→BaseClass 新始祖诞生 |
| distill | 蒸馏 | **领悟** | Memory→capability；P10「学习」页面同步改「领悟」 |
| Passage | 通道 | **兽道** | 邻接边 |
| Memory | 记忆沉淀 | **记忆** | 保留（中性词）|
| LoopState | 心智状态 | **心智状态** | 保留（中性词）|

### 排他清单（明确不用）

- 类群/种群/物种、谱系/分支、种群/族群/家族（大小难辨或群族堆叠）
- 山脉/流域/巢域/栖息地（鸟类/陆生狭义，广义动物世界观不适用）
- 爪印（契印候选，晦涩）；蜂巢（主脑候选，改信号塔）；凝练（蒸馏候选，改领悟）

## 十二、v5 切片规划（2026-08-07 终稿，含三堂会审修正）

> 执行总图与详细切片：`docs/plans/0x-roadmap.md`。每切片独立可验收：feature 分支 → 测试 → merge main → `scripts/deploy-to-orbstack.sh` → 用户验收。

| 切片 | 版本 | 内容 | 验收 |
|---|---|---|---|
| **v5.0 命名波** | 5.0 | ①5 动物 slug 迁移（幂等双匹配 + 4 存储形态 + 硬编码落点）②rank 全量退役（统一持久实例语义）③**6 降级神职从 BUILTIN_PRESETS 移除 + 存量 Entity 停用（提前到 v5.0）** ④全量 i18n 新词替换（含硬编码词接入 + display_name 迁移） | grep/断言可执行检查（旧 slug 残留 = 0、行数一致、fresh/存量双路径）；pytest/portal 全绿；orbstack 部署 + 用户验收 onboarding「5 始祖卡片」 |
| **v5.1 定义波** | 5.1 | ①6 subagent 能力落地（per-始祖 `subagent_strategy` + 命令级映射 + Memory 回流迁移）②镜像体系 1+5（含 registry，DeployService 原子落地）③Tunnel 协议清理（先泄漏盘点）+ 中立纪律写入 | subagent 能力可用（@旧 slug 404/拓扑节点减少）；1+5 镜像真实部署成功一次；协议无回归 |
| **v5.2 UIUX 波** | 5.2 | 结构/布局/交互层命名收尾（拓扑节点 label/Composer 分段/卡片字段）+ subagent 能力交互 | 交互闭环可人测 |
| **v5.3 视觉波**（原 3.6）| 5.3 | 视觉 SoT + `@theme` token + dark/light 双主题 + 壳层现代化 + **5 始祖头像资产（AI 生成）** + Avatar 体系 + 密度/空态/一致性 pass | 视觉验收（用户审阅）|

**依赖**：v5.0 → v5.1 → v5.2 → v5.3（顺序依赖）；v4.9.5 closeout 先行（2026-08-07 确认；其写入的「system slug 永不可改」规则需同片补充 v5 例外）。

## 十三、待定项闭环记录（2026-08-07 grill-me 会话）

| 原待定项（2026-08-05）| 闭环结论 |
|---|---|
| 1. 11 神职动物映射逐格确认 | **改为 5 常驻始祖映射**（狐狸/海狸/麻雀/郊狼/狮子）；另 6 神职降级 subagent 不命名 |
| 2. 类群/种群/物种 ↔ 眷族/化身/神职 方向复核 | **改为 始祖/血脉/后裔**，从大到小，通俗词一眼可辨 |
| 3. DB 存量迁移方案 | **直接改名 + 存量 UPDATE**；旧 slug 不再可用；无别名兼容；幂等双匹配 + 4 存储形态 |
| 4. 「栖息地 vs 巢域」等结构术语最终词形 | **大陆/区域/生境/迁徙路线**；其余术语全量重新命名（§十一） |
| 5. 镜像体系与更名的落地顺序 | **命名 v5.0 先行（slug 迁移含 tag 预留），镜像体系 v5.1 完整落地** |

## 十四、三堂会审闭环记录（2026-08-07：momums / metis / oracle）

三堂会审发现与处置（完整清单见 `docs/plans/0x-roadmap.md` §审查闭环）：

| 决策项 | 三堂会审发现 | 处置（2026-08-07 拍板） |
|---|---|---|
| rank 统一行为语义 | rank 驱动 intern 热加载分叉未定 | **统一为持久实例**（@ 无实例 Entity → 创建持久 Instance 沉淀 Memory） |
| 6 降级神职时间点 | v5.0 命名空窗 | **v5.0 即移除**（降级提前；v5.1 只做 subagent 策略） |
| orbstack registry | Oracle 建议砍掉（单节点共享 daemon 无需 registry） | **保留**（用户否决砍掉建议） |
| 「能力标记」机制 | DB 语义空白 | 软删降级 Entity + manifest `subagent_strategy`，不建新表 |
| slug 迁移幂等性 | 旧迁移 import 活代码，fresh/存量库分叉 | 幂等双匹配 + fresh/存量双路径验收 |
| i18n 替换范围 | 概念表 ≠ key 清单，16 处硬编码漏网 | 开工前置全量 grep 词条清单 |
| system slug 规则冲突 | v4.9.5 将写入「永不可改」 | v5 例外条款同片 amend |

---

*最后更新：2026-08-07（grill-me 会话闭环全部待定项 + 常驻/subagent 架构修正 + 术语新词全表 + 四切片规划 + 三堂会审闭环）；2026-08-09（§七.1 v5.1 Tunnel 协议清理落地 + §六.2「Memory 经验回流」条目作废）。*
