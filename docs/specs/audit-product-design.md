# Eyot 产品设计规格书（Audit · Design Correction）

> 持久主本：2026-10-28 按用户要求从 `.omo/evidence/audit-product-design.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> **地位**：v3.5.x design correction 后的**产品设计 SoT**（2026-08-01）。  
> **依据**：`docs/specs/audit-review.md` + 决策日志 D1–D11（见 `audit-conclusions.md`）。  
> **实现真相**仍以 `audit-implementation.md` 为准（本波不改）。实现与本设计的差距见 `audit-cross-reference.md`。  
> **实现波**：v4 系列 plan（`.omo/plans/v4-*.md`）。纯视觉 → v5 / 3.6。

---

## 〇、锁定决策摘要

| ID | 锁定 |
|---|---|
| D1 | 权限真源 = **原子 UserGene (`can_*`)** + **OrganizationContract / NamespaceContract** 授权；废除静态 role |
| D2 | BaseClass / Entity 以 gene + capability FK 为真源（完整 schema 重构） |
| D3 | 独立 Knowledge 表 + 维度/绑定 + Management UI；**scope 列 + 小范围优先 override** |
| D4 | Fornix = pod `shared/` 挂载；`work/` = tmp；完成后进 shared |
| D5 | 真多 Organization + Namespace 隔离 + Contract/gene；Org 选择页 + 成员赋基因（无邮件邀请也可闭环） |
| D6 | 独立 dashboard / index；Namespace 页只管理次元资源 |
| D7 | 小脑：首 workspace 建 Entity+Instance；后续只加 Instance；Entity 预设不可动态变；**`is_cerebellum` flag，不进一般眷族管理** |
| D8 | Meetings + scheduled-tasks 真实现 |
| D9 | CLI/tool → backend 上报 + 主脑/拓扑协同完整；**投递三态** `notify` / `soft_inject` / `wake`（对照 jcode，见 v4.7） |
| D10 | 深拷贝神职/眷族/世界/空间；**化身不可拷贝**；拓扑仅随 workspace 副本；clone 需独立 `can_*` + 记 user_id |
| D11 | 文档纠偏 = v3.5.x design correction；实现 = v4；视觉 = v5 |
| D12 | UserGene **目录中性**；授权在 **OrganizationContract**；后端原子 gene；**前端 form 编组**（无 Pack 表） |
| D13 | 登录默认 **Org 选择页**；可自建 Org（获 org-owner 基因组）；`default_org_id` 可选 |
| D14 | Org 管理员 / 超管：user search + 赋基因 + org 内 gene CRUD |
| D15 | 资源 scope 默认 list=`ns∪org∪system`；新建默认 org；system 仅预置只读 |
| D16 | Knowledge：scope 列 + id 可空可编；override **workspace > namespace > org > system** |

歧义原文 → 锁定语义：`audit-ambiguity-clarifications.md`。

---

## 一、世界体系（四层租户）

### 1.1 System —— 逻辑控制面

**是什么**：跨 Organization 的平台管控平面（非独立业务表）。

**承载**：
- 系统预设 BaseClass / AiGene / Capability / Knowledge（`scope=system`，**不可改 scope**）
- User 注册（用户可跨世界；超管 `is_super_admin`）
- 平台级默认与内置目录

**可见性**：System 资源对所有 Organization **只读可见**（预设不进前端「商店」可售卖流，但仍可被引用）。

### 1.2 Organization（世界）

**是什么**：租户隔离顶层边界。

**隔离内容**：Namespace、Workspace、自建 BaseClass（`scope=org`）、自建 gene/capability、OrganizationProvider、世界级 proxy 设置、**OrganizationContract（世界契印）**、其下 NamespaceContract、System 中枢配置。

**真多租户（D5 / D13）**：支持多 Organization 创建 / 切换 / 管理页；运行时按 org 边界隔离，不再永久钉死 `slug="default"` 为唯一运营态（`default` 可保留为兼容种子）。**生命周期（决议 M6）**：Org 支持**软删**且级联软删其下子树（Namespace / Workspace / 资源等）；删除需持 **`can_manage_organization`** 原子；Org **suspend**（停用）非 v4 必做。登录后默认进入 **Org 选择页**；用户只能看见自己持有 **OrganizationContract 且有效原子 gene≥1** 的世界。允许用户 **自建 Org**（创建者获得预置 `org-owner` 基因组 = 全部 `effect_scope∈{org,namespace,workspace}` 的原子 `can_*`）。`User.default_org_id`（上次打开）为可选增强，MVP 可省略。

**成员（D14）**：Org 管理员（持相应 `can_*`）或超管可将**已注册 User** 加入本 Org：创建/更新 OrganizationContract + 赋原子 gene（UI 可勾选基因组展开）。无邮件/SMS 邀请亦可产品闭环。

**副本（D10）**：可深拷贝 Organization 结构（namespaces / 自建神职与绑定等按 plan 定义）；**不拷贝**运行中 Instance；**不拷贝**他人 OrganizationContract（克隆者在新 org 获 owner 基因组）。

### 1.3 Namespace（次元）

**是什么**：Organization 内的**场景分区**（如 coding / social-media），不是 env。

**子资源**：Entity、Workspace、NamespaceContract、场景级 Knowledge 绑定、该次元的小脑 Entity（隐式，见 3.4）。

**IA（D6）**：登录后主入口为 **Dashboard / Index**（新建）。`/namespaces`（或等价）只做该次元资源管理，不再塞全局 tab（神职商店 / 能力市场 / Debug 等迁到 dashboard 或世界管理）。

### 1.4 Workspace（空间）

**是什么**：次元内具体工作流容器。

**子资源（表述消歧）**：
- **Instance（化身）**：运行体，挂在 Workspace
- **Membership（在场关系）**：画布节点；一端是**觉醒者**（User）或**迷失者**（绑定 Instance），`user_id XOR instance_id`
- Passage、CentralHub（四脑区）、Vault

Membership **不是**与 Instance 并列的第二种「业务实体种类」，而是拓扑上的在场边节点。

**副本（D10）**：深拷贝含 Membership + Passage 拓扑骨架；**不**创建/拷贝任何 Instance（化身不可拷贝）。副本空间内迷失者节点需重新 introduce / 部署后才有化身。

---

## 二、神职 · 眷族 · 化身

### 2.1 神职（BaseClass）

**是什么**：业务无关的角色原型。**不是**产品说明书里的「模板」叙事——对模型只说「你是某某神职、行为方式、工作模式」。

**Scope（D2 / review 1.1）**：`system | org | namespace`（可见/归属范围）。
- 系统预设：`scope=system`，**禁止改 scope**；详细字段可存 DB，预置项部分字段可为 null
- 炼化 / 人工新建：默认落在 **organization**（世界级管理）

**字段真源（FK-only）**：
| 直出字段 | 说明 |
|---|---|
| `provider` / `version` / `system_prompt` | 身份与模型绑定 |
| `group`（原外层 tags） | 一级分组枚举/标签；与 gene/capability 内 tags 分层，避免双 tags 同名 |
| gene FKs | `BaseClassAiGene` 等 junction |
| capability FKs | 独立能力引用 |

**禁止**在神职表内嵌 skills / tools / commands / scripts / 大块 runtime_config 作为第二真源。这些由 **gene / capability 按 type** 展开；运行时 `@property` 式聚合。

**LLM**：以 OrganizationProvider + 神职 provider 绑定为准；不另搞语义不清的独立 `llm` 大字段（若需覆盖，走 provider 默认表）。

**商店**：系统预设不出现在前端能力/基因「可售卖」商店；org 自建可管。

**Prompt 融合**：世界中枢融合用的 system_prompt **只融合设定**，不把「模板 / Eyot 产品结构」带进对模型可见文本。

**副本**：深拷贝配置与 gene/capability **绑定副本**（不关联原件）。

### 2.2 眷族（Entity）

**是什么**：场景特化身份。神职是预设包；眷族**自有** gene / capability 绑定（可在神职基础上增删）。

**字段**：
- 继承/引用 BaseClass
- 自有 gene FK + capability FK（与神职同构）
- `system_prompt` 等直出覆盖
- **废除**把 skills/tools 塞进 `config_override` 当第二真源的语义；override 改为对 gene/capability/knowledge **绑定层**的差异，可写回

**migration_hash**：`SHA-256(独立 capabilities + gene 展开后的 capabilities + prompt + genes)`；promote / gene 变更时 bump。

**副本**：深拷贝；不关联原 Entity。

### 2.3 化身（Instance）

**是什么**：Workspace 内运行体（pod + runtime）。

**Knowledge**：生效在 Instance，但内容来自 Knowledge 表**动态注入**，不把整棵知识树死写入 `runtime_config`（见 2.3b）。

**不可拷贝（D10）**：无 Instance clone API；任何「复制化身」需求改为：复制空间拓扑后重新 introduce / deploy。

### 2.3b Knowledge 系统（D3 / D16）

**独立表**记录从 system → org → namespace → workspace 各层内容；namespace / workspace 层可再绑定 entity / instance。

**双维度（v4.9.3 用户定稿，与 §2.5 knowledge 双维度对齐）**：knowledge 分 **require**（绑 gene/capability，声明能力/基因发挥所需知识，键值 = capability/gene `slug` == Instance `env key`）与 **has**（绑 BaseClass / Entity / Instance，各层级实际拥有，DB 存，神职→眷族→化身向下继承，spawn 时写入 `runtime_config["knowledge"]`）；两维度**分开管理**（各自独立 CRUD / UI / 校验，不混合）；自洽检查点 = spawn Instance（has ⊇ required 并集，不满足 → 非阻断提示缺哪些 slug）。

| 概念 | 说明 |
|---|---|
| 维度 | knowledge 的分类/维度（可管理 UI 修改） |
| **scope 列** | `system \| org \| namespace \| workspace`（与 gene/capability 对齐） |
| 归属 id | 创建时尽量写入 `organization_id` / `namespace_id` / `workspace_id` / 可选 `entity_id` / `instance_id`；**允许 null**，后续可编辑补齐 |
| 绑定 | 挂在哪一层、绑哪个 entity/instance |
| 注入 | 拉起 Instance / compose SYSTEM 时按绑定链**动态合成**，禁止只存死 JSON 副本为唯一真源 |
| **Override** | 同名 key：**workspace > namespace > org > system**（小范围覆盖大范围；system 最后置） |

**隔离**：Org-A 的 org/ns/ws 层 knowledge 对 Org-B **不可见**。`scope=system` 对全体只读可见可用，不可被租户编辑。

**注入时机（自决 AM）**：默认在下次 Instance start / SYSTEM compose 生效；绑定变更不热改当前 turn。

Management UI：查看并修改维度与绑定（v4.2）。

### 2.4 渐进特化

```
L1 BaseClass  scope=system|org|…   gene+capability FK
L2 Entity     namespace-scoped      自有 gene+capability FK
L3 Instance   workspace-scoped     动态注入 knowledge + 运行态
```

### 2.5 Promote / Transmute / Chain A·B（与 §7 对齐）

**三环节分工（v4.9.3 用户定稿）**：

| 环节 | 语义 | 产物 |
|---|---|---|
| **distill** | Entity memory → **capability_market** | 结构化能力（带 `required_knowledge` 声明，`created_via=distill`，org scope）；**不携带 has knowledge** |
| **promote** | Instance → Entity（化身→眷族，回魂/派生） | 含 **has-knowledge 聚合写回**（化身→眷族方向） |
| **transmute** | Entity → BaseClass（眷族→神职） | **gene 非空**（`default_gene_refs` 从 Entity gene 集合提炼写 junction）+ **has-knowledge 挂载** |

**Chain A（内容）**：distill Memory → capability（+ gene）。**Chain B（身份）**：promote Instance → Entity + transmute Entity → BaseClass。走 A 时**同步更新** Instance 侧 gene/capability 绑定。

**Promote 写回**：把运行期 override（含 knowledge 绑定差异、gene/capability 增量）**写回 Entity**（entity_capabilities + entity_ai_genes + has knowledge，原子提交）。Transmute 同理写回/生成 BaseClass（org scope）。表结构必须支持回写，否则蒸馏体系无法闭环。

**knowledge 双维度（v4.9.3 用户定稿）**：

| 维度 | 绑定 | 说明 |
|---|---|---|
| **require knowledge** | gene / capability | 能力/基因声明「发挥所需的知识要求」；**键值统一 = capability/gene `slug` == Instance `env key`**；基因的 required = 自身声明 ∪ 其 capabilities 的 required（运行时展开去重） |
| **has knowledge** | BaseClass / Entity / Instance | 各层级实际**拥有**的知识（DB 存）；神职→眷族→化身**向下继承**；Instance 不新增列，spawn 时把解析后的 has 写入 `runtime_config["knowledge"] = {"env": {slug: value}, "files": [...]}` |

**自洽约束（检查点 = spawn，非阻断）**：spawn Instance 时校验 `has knowledge ⊇ 其 gene/capability 的 required knowledge 并集`，不满足 → 提示缺哪些 slug，**不阻断创建/运行**（上游不自洽不影响实际系统，仅提示）。

**两维度分开管理**：各自独立 CRUD / UI / 校验，不混合（require 在 gene/capability 编辑面；has 在 baseclass/entity/instance 编辑面）。

---

## 三、主脑四脑区与穹窿

主脑（CentralHub）四脑区必须列全：

1. **穹窿 Fornix** — 共享目录挂载（见下）
2. **额叶 Frontal Lobe** — Kanban
3. **脑干 Brainstem** — 调度
4. **小脑 Cerebellum** — 内置系统 agent（传话约束见 3.4）

另：**冰封库 Vault** 为冷归档，与穹窿配合。

### 3.1 穹窿（Fornix）（D4）

**不再**以「重型 DB 虚拟文件系统照搬 nodeskclaw」为产品叙事。

Pod `data/`：
| 路径 | 语义 |
|---|---|
| `shared/` | **穹窿挂载**（跨节点共享） |
| `work/` | **私有 tmp**；完成并 commit 的工作须迁入 `shared/` |
| `memory/` | Entity 共享记忆目录面 |
| `.pi/` | runtime 私有 |

DB `FornixFile` 可作为缓存/索引，**不是**人类唯一交互面。人类对穹窿目录必须有 **Portal CRUD**。

穹隆相关事件：**触发刷新时统计即可，不要求实时推送**（§14）。

### 3.2 / 3.3 额叶 · 脑干

看板与调度保持；scheduled-tasks / meetings 产品面见 §五补充与 v4.8。

### 3.4 小脑（D7）

**Cardinality（锁定）**：
- 每个 **Namespace** 一个小脑 **Entity**（系统预设神职，**不可动态改 Entity**）
- **第一个** Workspace 创建时：创建该 Entity + Instance #1
- **后续** Workspace：仅为同一 Entity 创建新 Instance
- 「短期不展开」= 不做运行时可变的小脑眷族；按系统预设情形
- **DB**：partial unique index 保证每 NS 至多一个活跃小脑 Entity（防竞态）

**特殊 flag**：Entity（或等价列）标记 `is_cerebellum=true`（名称可微调）。带此 flag 的眷族：
- **不出现**在一般眷族 list / 管理 CRUD
- API 默认过滤；仅系统 hook / 显式 include 可见
- 日后若要单独管理页，另开切片

**实现迁移**：现有 per-workspace `cerebellum_agents` **按新模型改写，允许 break**；数据迁到 NS 级 Entity + per-WS Instance 后废弃旧表或只读过渡。

**字段**：与普通 Entity 对齐（gene + capability FK + 可选 knowledge）；只继承**预置** gene/capability；不发明第二套能力结构。

**传话**：概念上主脑连所有 pod，存在隐性传话能力；**prompt 严格禁止越权传话**。

**世界中枢**：短会话文字处理即可（带提示词的 model），与 workspace 小脑（真 agent）区分。

### 3.5 Vault

冷归档；Portal 需管理面（v4.5）。

### 3.6 权限（D1 / D12–D14）

**废除** Membership / NamespaceContract / 任何表上的**静态 role 列**作为授权真源（**物理删除** `memberships.role` 等）。

#### 目录 vs 授权（分层）

| 层 | 表/概念 | 作用 |
|---|---|---|
| **目录（中性）** | `UserGene` | 只描述原子权限：`slug`（如 `can_create_workspace`）、`effect_scope`（`platform \| org \| namespace \| workspace`）、展示名等。**不绑 org，不表示某人拥有它** |
| **基因组（编组）** | **前端 form 辅助（v4 不做 Pack 表）** | 一级多选选项：勾选后展开为多个原子 UserGene 写入 Contract。系统预置编组名如 `org-owner` 仅前端/常量配置。鉴权**只认原子** |
| **授权（从属）** | `OrganizationContract` | `org_id + user_id` + 原子 gene FK（及可选 pack 展开写入）。**无此行 = 未加入该世界 = org 不可见**；有效原子 gene 数为 0 = **无权访问**（与未加入同等拒绝业务 API） |
| **次元细化** | `NamespaceContract` | 在已具备 OrgContract 的前提下，可增补/收窄次元级原子 gene；**向下继承**：默认继承 OrgContract 原子集合，再与 NS 授予合并（实现：并集；若未来要 deny-list 另议，v4 不做 deny） |

`is_super_admin` 保留为**平台破例**（跨 org 运维），不替代 OrgContract 日常授权。

#### 鉴权 API 形态

```text
require_permission(
  user_id,
  permission_key: "can_*",
  *,
  organization_id=?,
  namespace_id=?,
  workspace_id=?,
)
```

从传入的资源 id **向上解析祖先**；按基因 `effect_scope` 在对应层的 Contract 展开原子中查找。**禁止**旧式 `require_workspace_role(user, workspace, "editor")` 作为真源。

UI「超管 / 管理员态」等展示：按当前 org 上下文下展开后的 `can_*` **计算**，不落静态 role。

#### 成员管理

- Org 管理员（持 `can_manage_org_members` 或等价原子）或超管：user search → 创建/更新 OrganizationContract → 赋**原子**基因（UI 可用前端编组多选展开）
- Org 内权限基因目录：原子 CRUD（受 scope 规则 D15 约束）；**无** UserGenePack 后端 CRUD（v4）

---

## 四、Membership 与拓扑

### 4.1 Membership

在场关系节点：觉醒者（User）或迷失者（Instance 绑定）。表述避免与「Workspace 子资源列表把 Instance 与 Membership 写成两种并列业务实体」混淆——见 1.4。

### 4.2 无静态 Role

见 3.6。`memberships.role` **物理删除**（migration drop column）；禁止保留「装饰 role」以免回流鉴权。

### 4.3 坐标与发光

`posx/posy` + glow←loop_status 保持。

### 4.4 交互模式

Select / Connect / Move；并须支持：
- **删除连线**（Passage 可选中）
- **删除节点**（Membership）

### 4.5 Passage

Membership ↔ Membership 有向边；CorridorNode 已移除，不再设计。

---

## 五、消息与指令

### 5.3 ContentRef 命名

| 旧名 | 新名 |
|---|---|
| blackboard | **hub** |
| workspace（易混） | **instance**（指化身侧内容时） |

选中 hub 时：从共享存储**异步刷新**再读。

### 5.x Meetings / Scheduled-tasks（D8）

产品必须真实现 + UI（非 501）。可与 Brainstem 调度对齐，但用户路径可点可用。

---

## 六、基因系统

### 6.1 觉醒基因 UserGene（原子）与前端编组

- **UserGene**：权限**原子**（`can_*`）；目录中性；带 `effect_scope`。
- **前端编组**（非 DB）：Portal 赋权表单的多选辅助（如 `org-owner`）；展开后只写原子 FK。v4 **不**建 `UserGenePack` 表；日后角色分档另开切片。
- **授权真源**：OrganizationContract（+ NamespaceContract 继承），不是「全局 User↔UserGene 一张表打天下」。遗留全局 User↔UserGene junction 若存在则废弃或仅用于平台级（`effect_scope=platform`）超管工具，日常租户授权走 Contract。

### 6.2 深海基因 AiGene

能力包；内联 capability；与独立 Capability 条目一起构成「实际能力集合」。

**能力打包 = manifest 内联为唯一载体（v4.9.2 用户拍板）**：基因（AiGene）的能力打包**全走 manifest 内联**（`gene_refs` / `skills` / `tools` / `commands` 序列化进 manifest），**不建 `ai_gene_capabilities` junction**。manifest 是唯一真源，避免双真源；与 `combine` 端点（N 能力 → 1 基因）的内联模式天然一致，无新迁移、无 junction 维护成本。

**运行时只读展开**：从 manifest **只读展开** AiGene 内联 capabilities 并入实体能力集合（`AiGeneOut` 含派生 `capabilities` 数组，从 manifest 读取，非独立表）。存量基因全部生效（含 v4.9.2 之前 combine 产物）。

**能力集合去重**：运行时能力集合合并（实体直接 capabilities ∪ 各基因 manifest 内联 capabilities）**按 slug/name 去重（set union）**——同一能力同时来自「基因内含」与「单独 apply」（Entity / BaseClass 直接 capabilities 绑定）只注入一次；写路径（attach capability / attach gene）校验或去重，UI 规避重复勾选（已由基因包含的能力标记/禁选，反向 attach 提示）。

**同构契约**：`combine` 端点（N 能力 → 1 基因）与表单能力多选**共用同一序列化 schema**（同一 schema 序列化能力内联条目），运行时展开只认这一种结构——combine 与表单多选产物严格同构。

### 6.3 Scope（D15）

gene / capability / BaseClass / Knowledge 同样 `system | org | namespace`（Knowledge 另含 `workspace`，见 D16）。

| 规则 | 锁定 |
|---|---|
| List 默认 | 返回当前上下文可见的 `namespace ∪ org ∪ system`（可切换筛选） |
| 新建默认 | `scope=org`；创建者手动可改（在允许范围内） |
| system | **仅系统预置**；可见可用；**禁止**一般用户新建/编辑；API 写路径 4xx |
| 预设改 scope | **禁止** |

### 6.3b Slug 改名规则（v4.9.4 落地）

**name 永远可改（无引用语义）**：所有 4 资源（BaseClass / Entity / Organization / Workspace）的 `name` 全可改，无唯一约束，重名允许。

**slug 条件化可改，按资源分层**：

| 资源 | slug 规则 |
|---|---|
| **BaseClass** | `scope=system` → 403；新 slug 全局重名 → 409；存在 `Entity.preset_slug` 引用（**含软删**，soft-delete 永不 purge → **永久锁定语义**）→ 409 + details 阻塞明细 |
| **Entity** | `(namespace_id, slug)` 重名 → 409；有下游（`Instance.workspace_path LIKE '.pi/workspace/{旧slug}-%'` 或 `ComposerMessage.target_entity`，**含软删**）→ 409 + details |
| **Organization** | `slug=="default"` → 403（种子兼容值禁改）；全局重名 → 409；不做下游保护（下游全 FK，无断链风险） |
| **Workspace** | 已支持 + 唯一性 |

**slug 格式统一 kebab-case 校验** `^[a-z0-9]+(-[a-z0-9]+)*$`（create / update / clone + portal 全输入入口）；历史数据不回溯校验。

**clone system 神职 → 副本降级为 `scope=org`**（不继承 system 只读枷锁）。目标 org = `X-Organization-Id` 头优先 → 无则 `resolve_current_org_id` → 皆无 403；目标 org 校验 `can_manage_organization`。非 system 源 clone 行为不变（scope/org/ns 继承 source）。

**CRITICAL v5 例外条款（2026-08-07 用户明确要求）**：以上「system / `default` slug 永不可改」为基线规则。**v5.0 授权例外**：5 系统始祖（mi-shi / zhu-jin / heng-pan / ling-shi 等 5 动物 slug）的更名由 **grill-me 决策授权**。v5.0 将把这 5 个 system 神职 slug 从旧名（如 `mi-shi` / `fox`）更改为新 5 动物 slug（`fox` 等）。此 v5.0 更名是本「system slug 永不可改」规则的**授权例外**。Cross-reference：`docs/plans/0x-roadmap.md` 硬规则 10 + `docs/specs/v5-rename-decisions.md`。

### 6.4 关联

- BaseClass ↔ AiGene / Capability（junction）
- Entity ↔ AiGene / Capability（**自有** junction）
- OrganizationContract / NamespaceContract ↔ UserGene（原子）
- （无）UserGenePack 表 — v4 前端编组 only
- （无）`ai_gene_capabilities` junction（v4.9.2 拍板）— AiGene 能力打包**全走 manifest 内联**，运行时从 manifest 只读展开并入实体能力集合（见 6.2）

### 6.5 人工 CRUD（v4.1）

能力市场与 gene **完整增删改查**（人工）；预设只读且不进商店售卖流；**list 必须 scope 感知**（见 D15）。

---

## 七、能力生命周期

与 2.5 对齐。CapabilityMarket 是可管理目录（CRUD），不只是只读聚合。

**注入入口（补充）**：向运行中 pod **注入**新 gene/capability 的路径必须设计（不仅有「出口」蒸馏）；事件与 harness 协作见 §9 / §14。

---

## 八、记忆与 Notepad（§9 合并）

Memory（append-only）与 Harness Notepad **合成同一记忆/笔记系统**（统一产品叙事与存储策略；细节在 v4.6 / v4.7）。不再并行两套互不相关的「笔记」。

---

## 九、Harness 与协作（D9）

Supervisor、熔断器、Boulder、control downlink 保留。

**接入准则（2026-10-26 用户确认）**：后裔通过 Eyot 统一的消息、投递、控制回执和执行上报契约接入。当前不同定制化 pi 实例是首个适配和真实验收基础；后续其它 harness/engine、最小 ReAct 自研 agent 遵守同一规则。pi 命令、事件、session 与原生配置留在 adapter；G06 补足时先定义公共契约，控制须实际生效才确认 applied，resume 使用同一权威执行者。完整约束与追加验收见 `docs/runtime-integration.md`。本条补充 D9，不表示 G06 或关联缺口已经关闭，不自动打开多 runtime 实现波。

**新增闭环**（可执行切片：`.omo/plans/v4-7-harness-collab.md`）：
- Instance 侧 **CLI 封装**请求
- 经 **tool 调用 backend** 上报内容（Hub / Fornix / 拓扑状态 / 结构化 report）
- 与**主脑**（Hub 四区 / 穹窿）交互
- 与 **Workspace 拓扑**交互（读写在场/通道状态等）
- **注入入口 + 控制出口成对**：gene/capability（及有界协作载荷）可注入运行中 pod；与现有 control downlink 成对

**投递语义（v4.7 设计稿锁定方向）**：

| `delivery_mode` | 含义 |
|---|---|
| `notify` | 落事件 / Hub 线索；**不**打断、**不**单独唤醒 idle turn |
| `soft_inject` | 在 Host 安全点注入（默认：当前 tool_use 批次的 tool_results 齐后、下一次 provider call 前） |
| `wake` | 对 idle/completed 显式开 turn；若已在跑则降级为 soft_inject（硬中断仍走 `/interrupt`） |

**no-passage**：人类 `@` 无通道时 **不得**静默代理到目标 Host；走小脑路径（审计 + composer + **模板引导**，MVP **notify-only**，见 v4.7 V47 签核）。禁止 workspace 级 agent 广播总线。

**外部对照**（借模式、不借产品面）：[jcode](https://github.com/1jehuang/jcode) — soft interrupt、typed handoff、file-touch、分层观测；拒绝 topic channel / 全场广播 / 千员 deep swarm。与 oh-my-openagent（Workspace loop harness peer）、pi（化身 driver）分层不同：jcode 只服务 **协作投递 / 注入** 设计对照。

---

## 十、Composer 与 Portal IA

- IDE 布局保留；视觉大改 → v5
- StatusBar ← `GET /auth/me` 的 **`org_identity.atoms`**（有 `X-Organization-Id` 时），非 Membership.role / 非 extra_gene_slugs 真源
- **路由**：路径式 `/orgs/:orgId/...`；Header 仅 API 细节（见 `v4-3-tenant-dashboard-ia.md`）
- Dashboard / Index：Org 名 + 统计 + 空态 CTA + 快捷入口
- 世界管理、能力/基因管理、Knowledge、Debug（**世界级**）独立入口
- **契印分层**：世界契印 `/orgs/:orgId/members`；次元契印 `.../namespaces/:nsId/contracts?include_inherited=`
- **拓扑**：仅 Workspace IDE 内；非 Namespace 侧栏、非 NS 聚合视图
- Org 切换 → 目标 Org Dashboard（可确认）

---

## 十一、Provider

OrganizationProvider = **世界级注册表**（注册 provider，不是「只能只读 catalog」）。

新增：
- 是否使用 **proxy**
- 世界设置存标准 proxy：`http` / `https` / `all` / `no`

### 12.4 Host

使用 proxy 经 Host；Host **预留**审计与观测扩展点（v4 至少留接口/事件位）。

---

## 十三、契印

### 13.1 OrganizationContract（世界契印，D12）

Organization ↔ User。**不记录 role**。列原子 UserGene FK（可多）；可选记录展开来源 pack 仅作审计。permission 运行时按 `effect_scope` 计算。

### 13.2 NamespaceContract（次元契印）

Namespace ↔ User。**不记录 role**。须已存在对应 OrgContract。列原子 UserGene FK；与 Org 授权**并集继承**（v4）。

---

## 十四、事件

- 穹隆：刷新时统计，非实时强制
- 学习侧：晋升 / 炼化 / 蒸馏 / 组合等 **操作审计**
- 基因/能力：**注入入口**与出口事件成对

---

## 十五、API 惯例

保持 `docs/api-architecture.md` 约定（软删、错误信封、Stripe 动作风格等）。v4 新增：`POST .../clone`（禁止 Instance）、Knowledge CRUD、Capability 写路径、多 org 路由等见各 v4 plan。

---

## 附录 A：Clone 边界（D10）

| 资源 | Clone |
|---|---|
| BaseClass | 深拷贝，不关联原件 |
| Entity | 深拷贝，不关联原件 |
| Organization | 深拷贝结构 |
| Workspace | 深拷贝 + Membership/Passage 拓扑 |
| Instance | **禁止** |

## 附录 B：文档权威

| 文档 | 角色 |
|---|---|
| 本文件 | 设计 SoT（纠偏后） |
| `audit-implementation.md` | 实现基线（只读本波） |
| `audit-cross-reference.md` | 设计↔实现差距 |
| `audit-conclusions.md` | 决策与 v4 映射 |
| `audit-review.md` | 用户 review 原文 |
| `audit-ambiguity-clarifications.md` | 歧义锁定 |
| `.omo/plans/v4-*.md` | 可执行实现切片 |
| `docs/archive/*` | v3 及更早 PRD 归档 |
| 外部参考 | nodeskclaw / oh-my-openagent / pi / **jcode**（路径见 `AGENTS.md` §0.1、`docs/roadmap.md` § External references） |

## 附录 C：四脑区与在场称呼

- 在场人类：优先称 **觉醒者**
- 主脑列举必须含穹窿 / 额叶 / 脑干 / 小脑 四者
