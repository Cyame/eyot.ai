# v4 Design Audit — 设计缺陷与不一致性独立评审

> 持久主本：2026-10-28 按用户要求从 `.omo/evidence/audit-v4-design-review.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> **日期**: 2026-08-02（初稿）→ 2026-08-02（纳入 Metis / Momus / Oracle 交叉评审）
> **范围**: `audit-product-design.md`（设计 SoT）+ `v4-roadmap.md` + 全部 v4.0–v4.10 plan + `audit-conclusions.md` + `audit-cross-reference.md` + `audit-implementation.md` + 当前 `master` 代码
> **目的**: 在 v4 开工前找出设计层面的缺陷、逻辑冲突、计划空白。本章仅列问题，不提供具体修改方案。
> **状态**: 交叉评审已完成（附录 A）。**人工决策见附录 B**（2026-08-02）；受影响 SoT/plan 已同步修订。

---

## 〇、问题总览

| 级别 | 数量 | 核心主题 |
|------|------|----------|
| **BLOCKER** | 3 | 权限无资源级作用域、User↔Org 关系缺失、无成员加入机制 → 多租户无法业务闭环 |
| **HIGH** | 5 | 小脑 cardinality 与实现冲突、scope 过滤在 plan 间断层、Knowledge 缺多租户隔离、Clone 缺权限定义、role 列去留模糊 |
| **MEDIUM** | 7 | 隔离实现方式模糊、proxy 归属无 plan、scope 可见性张力、Memory∪Notepad 合并不清、v4.7 依赖未落地 v4.6、缺 Org delete、文档过期 |
| **LOW** | 3 | Prompt 旧术语、Vault UI 简略、事件命名跨 plan 对齐 |

---

## 一、BLOCKER（影响多租户业务闭环，不修则产品不可用）

### B1. 权限体系无资源级作用域

**涉及文档**: `audit-product-design.md` §3.6 / §六 / §十三、`v4-0-schema-auth-scope.md`、`audit-conclusions.md` D1

**问题描述**:

D1 决策「UserGene-only 鉴权；废除静态 role；契印 gene FK」。但 UserGene 表设计为全局权限包：

```
UserGene: slug, name, kind, permission_keys (JSONB)
User ↔ UserGene: N:N junction
```

`permission_keys` 如 `["can_create_workspace", "can_manage_capability"]`，没有 `org_id`、没有 scope 字段。这意味着一旦给某人赋值 "admin" gene，他在**所有 Organization** 都有管理员权限。

契印（NamespaceContract）是当前唯一的作用域机制：`namespace_id + user_id + [gene FK...]`。但：

1. **无 Org 级契印**。Organization 表没有 Contract 概念。谁管理 Org 本身的设置（provider、proxy、小脑默认值）？从哪个 authorized source 判定？
2. **可见性反查无路径**。v4.3 acceptance 写「Two orgs cannot see each other's namespaces/entities」，但 plan 只说「Enforce org/namespace isolation on queries」——怎么知道 user 能看见哪些 org？从 Contract 反查吗？Contract 只在 namespace 级。
3. **业务直觉冲突**。「一个人肯定只能是某个团队或公司的负责人，不可能负责每一个公司的某个阶段」——当前设计无法表达这个现实约束。

**影响范围**: v4.0 (schema/auth)、v4.3 (multi-tenant isolation)、v4.1 (gene CRUD UI)、v4.8 (meetings participant 可见性)

**关键问题**:
- UserGene 是否应加 `org_id` scope？
- 还是通过 OrgContract（新表）承载 org 级授权，NamespaceContract 继承/override？
- 用户登录后如何确定「可访问的 org 集合」？

---

### B2. User ↔ Organization 关系完全缺失

**涉及文档**: `audit-product-design.md` §一、§十三、`v4-0-schema-auth-scope.md`、`v4-3-tenant-dashboard-ia.md`

**问题描述**:

一个用户注册后不属于任何 Organization。当前实现 `GET /organizations` 无鉴权过滤——所有人看见所有 org。v4 设计没有回答：

1. 用户的「默认 org」是什么？
2. 注册后第一个资源挂在哪个 org 下？
3. 登录后 Dashboard 显示什么（如果用户不属于任何 org）？

当前 `POST /auth/register` 只创建 User + 分配 identity gene，不创建任何 Org/Namespace/Contract 关联。在单租户 `default` org 时代这 OK；多租户下不 OK。

**影响范围**: v4.0 (auth)、v4.3 (Dashboard IA)

**关键问题**:
- 注册时自动创建 Personal Org？挂到 `default`？还是必须由超管在已有 org 中发 Contract 后才能使用？
- User 表是否需要 `default_org_id` 或类似的 home org 概念？

---

### B3. 无成员加入/邀请机制 = 多租户产品不可用

**涉及文档**: `audit-conclusions.md` D5、`v4-3-tenant-dashboard-ia.md`、`v4-9-closure-gate.md`

**问题描述**:

D5 明确将「邀请 / SMS / 配额」排除在 v4 scope 外，认为真多 org + 隔离 + Contract/gene 即可算闭环。但：

- 没有邀请/加入流程，多租户**无法投入使用**——管理员怎么把已注册用户加到自己的 org？
- 唯一可用路径：超管在数据库里手动写 NamespaceContract 行。这不是产品。
- Portal 上的 Contract UI（v4.3）如果只能 list 不能 search user + assign gene，等于没用。

**判断**: 排除复杂邀请流（邮件验证、SMS）是合理的，但**至少需要一个可用的最简路径**让 Org 管理员给已注册用户赋基因 + 发契印。否则 v4.9 声称「功能闭换为零洞」不成立——因为没有一个 org 能从「创始人只有一个人」扩展到「有第二个成员」。

**影响范围**: v4.3 (Contract UI)、v4.9 (closure gate)

**关键问题**:
- v4.3 Contract write UI 是否包含 user search + gene assign？
- 是否接受「超管手动操作」作为正式路径？

---

## 二、HIGH（设计不一致或逻辑冲突，可能导致 rework）

### H1. 小脑 Cardinality 与当前实现硬冲突

**涉及文档**: `audit-product-design.md` §3.4 (D7)、`audit-ambiguity-clarifications.md` §1、`v4-3-tenant-dashboard-ia.md`

**问题描述**:

D7 锁定：每 Namespace 一个小脑 Entity；首 Workspace 建 Entity+Instance；后续只建 Instance；Entity 不可动态变。

当前 `master` 实现（`workspaces.py:679-691`）：`POST /workspaces` 创建时自动 `CerebellumAgent(central_hub_id=hub.id)`——每 Workspace 一个 CerebellumAgent。

v4.3 plan 写了 Workspace 创建 hook 的新逻辑，但没有说明：
1. 现有 `cerebellum_agents` 表怎么处理？废弃？迁移数据到 Entity + Instance？
2. 删除 Workspace 时，小脑 Instance 是否一并软删除？（按 D7，只有所有 Workspace 都删了才能删 Entity）
3. 小脑 Entity 的 `preset_slug` 是什么？当前 `cerebellum-baseclass`——这个 BaseClass 的 scope 是 system 还是 namespace？

**影响范围**: v4.0 (cerebellum Entity model)、v4.3 (create hook)、v4.9 (E2E 验证)

**关键问题**:
- `cerebellum_agents` 表是否变为 deprecated？还是保留为 Instance 的运行时状态镜像？
- 小脑 Entity 是否需要特殊的 `is_cerebellum` flag 来防止被当成普通眷族管理？

---

### H2. Capability/Gene scope 在 v4.0 与 v4.1 之间断层

**涉及文档**: `v4-0-schema-auth-scope.md`、`v4-1-capability-gene-crud.md`、`audit-product-design.md` §六

**问题描述**:

v4.0 说给 BaseClass / AiGene / CapabilityMarketEntry 加 `scope` 列（`system|org|namespace`）。v4.1 说做 Capability CRUD。

但 v4.1 plan 的 scope/acceptance **完全没有 scope 过滤**：
- `CapabilityMarketEntry: POST/PATCH/DELETE (+ list filters by scope)`——只提了 filter，没有说默认行为
- `AiGene / UserGene: ensure create/update/delete`——没有说创建的 gene 默认 scope 是什么
- Acceptance 没有「List returns only items in current org scope」之类的条目

如果 v4.0 加了 scope 列，v4.1 的 list API 不做 scope 感知，就会出现 org-A 的 capability 被 org-B 看见并引用的问题。

**影响范围**: v4.0、v4.1 (CRUD API)

**关键问题**:
- `GET /capability-market` 默认 scope filter 是什么？`?scope=org` 自动限定为 current org？
- 新创建的 gene/capability 默认 scope 是什么？org？手动选择？
- system scope 的条目：list 中可见但标记为 read-only，还是完全隐藏在常规 list 里？

---

### H3. Knowledge 系统没有多租户隔离设计

**涉及文档**: `v4-2-knowledge-system.md`、`audit-product-design.md` §2.3b (D3)

**问题描述**:

设计说 Knowledge 有 system→org→namespace→workspace 四层绑定，v4.2 plan 说创建 Knowledge/Binding CRUD。但 plan 完全没有提：

1. Org 间隔离：Org-A 绑定的 knowledge 对 Org-B 不可见——这个是通过 binding 的 target org 隐式实现，还是需要显式的 scope 列？
2. System 层 knowledge：对所有 org 只读可见，还是仅对绑定了的 org 可见？
3. 动态注入时，解析链是 `system → org → namespace → workspace` 逐级合并，但 namespace/workspace 如有同名 key 怎么 override？plan 没定义合并策略。

**影响范围**: v4.2、v4.5 (inject path)、v4.6 (knowledge write-back)

**关键问题**:
- Knowledge 表是否需要 scope 列（与 gene/capability 对齐），还是完全依赖 binding target 推断？
- 同名 key 在不同层级的合并/override 策略？

---

### H4. Clone 操作完全缺少权限模型

**涉及文档**: `v4-4-clone-ops.md`、`audit-product-design.md` 附录 A (D10)

**问题描述**:

v4.4 定义了四个 clone 端点（BC / Entity / Org / Workspace），但没有定义**谁可以调用**。当前 plan 中没有任何一条 acceptance 涉及权限：

- `POST /organizations/{id}/clone`——谁可以复制整个 Org？超管？Org 内任何成员？
- `POST /workspaces/{id}/clone`——Org 内任何成员都能 clone 任意 Workspace？

Clone 是重量级操作（复制全部子资源），缺少权限约束 = 安全漏洞。

**影响范围**: v4.4

**关键问题**:
- 各类 clone 的调用者需要什么权限？（建议：org clone → 超管；workspace clone → org 内拥有管理基因者）
- Clone 的事件审计是否记录触发者 user_id？（plan 没提）

---

### H5. Membership.role 列的去留与鉴权迁移路径不明确

**涉及文档**: `v4-0-schema-auth-scope.md`、`audit-product-design.md` §3.6 / §4.2

**问题描述**:

v4.0 写「Membership / NamespaceContract: drop role as auth」。但 v4.0 plan 的 acceptance 是「no role required for auth」——没有说 role 列是物理删除还是保留不用。

当前 `permissions.py` 的核心函数 `require_workspace_role(db, user_id, workspace_id, "editor")` 被几十个端点调用。v4.0 废掉 role-based auth 意味着：

1. `require_workspace_role()` 需要重写为 gene-based（可能变成 `require_gene(db, user_id, namespace_id, "can_edit")`）
2. 所有调用点需要签名迁移
3. `memberships.role` 列需要决策：删（migration 风险）还是留（技术债）

v4.0 plan 的「Key files」只列了 `core/permissions.py`，但实际影响面远超这一个文件。plan 低估了工作量。

**影响范围**: v4.0、所有调用 `require_workspace_role` 的 API 端点

**关键问题**:
- `memberships.role` 列物理删除还是保留为装饰字段？
- gene-based auth 的签名是什么？从哪里取 namespace_id（当前 `require_workspace_role` 只收 workspace_id）？

---

## 三、MEDIUM（边界不清、细节缺失，可能阻塞具体实施）

### M1. v4.3「Enforce org/namespace isolation」实现方式完全空白

**问题**: plan 中「Enforce org/namespace isolation on queries」是一句话，但实际涉及几十个 list/get endpoint 的 query filter 改造。没有说明是通过 SQLAlchemy 的 query filter、FastAPI dependency、还是 middleware 实现。这是 v4.3 中工作量最大的一项但 plan 体量最小。

### M2. Provider proxy 配置没有归属 plan

**问题**: 设计 §11 要求 OrganizationProvider 加 `use_proxy` + 世界级 proxy 设置。v4.0 和 v4.3 plan 的 scope 都没提 proxy。当前 OrganizationProvider 表无 proxy 字段。

### M3. 「系统预设不进商店但可被引用」的语义张力

**问题**: 设计说系统 preset 不在前端商店出现，但 API 返回 list 时包含它们（scope=system, read-only）。前端如何区分「可引用但非售卖」与「org 自建可管理」？需要一个 `is_listed_in_shop` 之类的 flag，或在 Portal 按 scope 做分类过滤。v4.1 plan 没讨论这层 UI 逻辑。

### M4. v4.6 Memory ∪ Notepad 合并策略过于简略

**问题**: v4.6 plan 只有一句话「Merge notepad into memory system」。但 Notepad 是 Harness 运行时概念（`loop_state.notepad_refs` JSON），Memory 是 Entity 的 append-only 表。结构完全不同。合并策略（Notepad 写入 Memory 表？还是只改产品叙事？）决定 schema 变更规模，plan 没展开。

### M5. v4.7 依赖 v4.6 完成但 v4.6 细节不确定

**问题**: v4.7 plan 写「Memory∪Notepad story from v4.6 should already be settled or land in parallel without conflicting schemas」——如果 v4.6 的合并导致 Memory schema 变更，v4.7 的 `report_event`、`hub_read/write` 等工具可能要对齐新的 Memory 模型。这个依赖在串行执行下风险可控，但 plan 本身没有收敛方案。

### M6. Organization 的删除/停用没有设计

**问题**: 有 `POST /organizations` 和 `POST /organizations/{id}/clone`，但没有 DELETE 或 suspend。多租户系统必然有「停用/删除租户」的运维需求。是软删除全级联？还是 suspend（保留数据但拒绝访问）？

### M7. `docs/roadmap.md` §4 仍大量引用 `prd-v2.md` 作为 target architecture

**问题**: v4 的设计 SoT 已是 `audit-product-design.md`，但 roadmap §4「Target architecture (PRD-v2 condensed)」仍以 PRD-v2 为准。roadmap §3.2 gap list 与 `audit-cross-reference.md` 不完全一致，容易误导新 reader（该看哪个？）。

---

## 四、LOW（可延后但建议在 plan 中标注）

### L1. v4.10 Default Prompt inventory 中神职 prompt 含旧术语

**问题**: `P-BC-01` 等 prompt 仍写「CentralHub」「灵格」，在 15d 命名后应为「主脑」「眷族」。v4.10 plan 意识到了这点（「15d naming 一致性」），但 inventory 快照本身仍是旧版。

### L2. Vault UI 描述过于简略

**问题**: v4.5 plan 只说「Vault UI」「browsable」。作为冷归档系统，至少应有搜索、过滤、恢复操作。plan 没有最低 UI 行为定义。

### L3. 事件命名跨 plan 未对齐

**问题**: 设计 §14 要求基因/能力注入入口事件与出口成对。v4.7 定义了 `harness.inject_requested/applied/failed`，但没有定义 learning 侧的注入事件（如 `learning.capability_injected`）。v4.6 和 v4.7 的事件命名需要在同一 family，plan 中没有交叉检查。

---

## 五、未覆盖的已知审计项（cross-ref 已有，本文不重复）

以下 gap 已在 `audit-cross-reference.md` 中标记，各 v4 plan 已分配 slice，本文不再展开：

- FK-only BaseClass/Entity + scope（v4.0）
- Knowledge 表不存在（v4.2）
- Fornix 语义从 DB-VFS 改为 shared/ 挂载（v4.5）
- Promote 写回 override 表结构不支持（v4.6）
- Org 级神职管理（v4.1）
- Dashboard 拆分（v4.3）
- Meetings/scheduled-tasks 501（v4.8）
- ContentRef 命名 blackboard→hub（v4.5）
- CorridorNode 已移除 已完成

---

## 六、阅读指引

| 角色 | 建议阅读顺序 |
|------|-------------|
| 决策者（人工 review） | 全文问题总览 → 附录 A.5 严重性校准表 → 交叉审查补充（AA–AO）→ 决定优先修哪些 |
| v4.0/v4.1/v4.3 实施者 | 重点关注 AD（鉴权真空期）、AC（数据迁移）、B1（权限作用域）、H5（role 迁移范围） |
| v4.4 实施者 | AI（Org clone 泄露）、AJ（迷失者节点）——这两项影响 clone spec |
| v4.6/v4.7 实施者 | AH（相互依赖）——需先解耦再并行实施 |
| v4 项目管理 | A.3 计划完备性评分 + AA（依赖图错误）——优先修 roadmap

---

## 七、相关文档

| 文档 | 角色 |
|------|------|
| `audit-product-design.md` | 设计 SoT（本文对照基准） |
| `audit-conclusions.md` | D1–D11 决策日志 |
| `audit-ambiguity-clarifications.md` | 歧义锁定 |
| `audit-cross-reference.md` | 设计↔实现差距（本文的互补视角） |
| `audit-implementation.md` | 当前实现基线 |
| `v4-roadmap.md` | v4 总图与依赖 |
| `.omo/plans/v4-*.md` | 各 slice 可执行计划 |

---

*本文后续步骤：~~交由多个智能体交叉评审~~ 已完成 → ~~收集反馈~~ 已完成 → **人工决策修订（进行中，见附录 B）** → 更新受影响 plan。*

---

## 附录 B：人工决策决议（2026-08-02）

> 决策者对 B1–B3、H1–H5 的锁定如下。MEDIUM/LOW/附录 A 补充项由实现顾问自决并回写 SoT/plan（见 B.2）。  
> **权威落点**：`audit-product-design.md`（修订）· `audit-conclusions.md` D12–D16 · `audit-ambiguity-clarifications.md` §14+ · 各 `v4-*.md`。

### B.1 用户锁定（BLOCKER / HIGH）

| 编号 | 决议 | 落点 |
|------|------|------|
| **B1** | **UserGene 目录中性**（不绑 org）。**授权**由新表 **OrganizationContract（世界契印）** 承载，向下继承到 Namespace；登录后以用户的 OrgContract **列表**决定可见 org——无 Contract = 未加入 = **不可见**；某 org 下有效原子 gene 数为 0 = **无权限不可访问**。后端只存 **原子 `can_*` gene**；前端可做 **基因组（一级）/ 基因（二级）** 编组，勾选基因组 = 展开多个原子。 | D12 · v4.0 / v4.1 / v4.3 |
| **B2** | 从属/可见性按 B1。登录默认进 **Org 选择页**；无可选 org 时置空，并允许用户 **自建 Org**（创建者自动获得该 org 下全部 org 作用域 `can_*` 原子）。`default_org_id`（上次打开）为可选增强；**MVP 可先不做，默认进选择页**。 | D13 · v4.3 |
| **B3** | 需要 **Org 管理员**将已有 User 加为成员并赋基因的动作（及对应 `can_*`）。接受 **超管**为正式路径之一。UI：user search + gene assign + org 内权限基因 CRUD。邮件/SMS 邀请仍排除。 | D14 · v4.1 / v4.3 · 修正原 D5「无加入路径」解读 |
| **H1** | 按新 cardinality **全量改实现，允许 break**。小脑 Entity 加 **特殊 flag**（如 `is_cerebellum` / `kind=cerebellum`），**不参与**一般眷族管理 UI/API；日后若要单独管理再开切片。`cerebellum_agents` 行迁到 Entity+Instance 模型后废弃或仅作过渡。 | D7 补强 · v4.0 / v4.3 |
| **H2** | List **默认**可见 `namespace∪org∪system`（可切换筛选）。**新建**手动选 scope，**默认 org**；一般用户 **不可**建 `system`。`system` 仅系统预置：可见可用，**禁止**人工编辑/新建。 | D15 · v4.0 / v4.1 |
| **H3** | Knowledge **对齐隔离**；override：**workspace > namespace > org > system**（小范围优先）。表上要有 **scope 列**；创建时尽量标齐 `system/org/namespace/workspace`（及可选 entity/instance）相关 id，**允许 null**，便于后期编辑。 | D16 · v4.2 |
| **H4** | Clone 使用**独立 `can_*` 基因**鉴权；事件必须记录 **触发者 `user_id`**。 | v4.4 |
| **H5** | **物理删除** `memberships.role`（及 Contract 上静态 role）。鉴权改为 `require_permission(...)`：按基因声明的 **effect_scope**（platform/org/namespace/workspace）从资源祖先解析，**不能**只传 `workspace_id` 糊弄。 | D1 修订 · v4.0 |

### B.2 顾问自决（MEDIUM / LOW / 附录 A）

| 编号 | 自决 |
|------|------|
| **M1** | 隔离 = FastAPI **依赖**解析「当前 org」（header/session）+ 各 list/get **强制 org/NS 过滤**；禁止仅靠前端藏 UI。 |
| **M2** | Provider `use_proxy` + 世界 proxy 设置落入 **v4.3** Org 设置；schema 列可在 v4.0 预留。 |
| **M3** | `scope=system` 在 API list **可见**且标只读；Portal 按 scope 分栏；商店卖流仍排除 system（已有设计）。不另加 `is_listed_in_shop` 除非 UI 不够用。 |
| **M4** | Memory∪Notepad：**产品叙事合一**；Notepad 条目 **append 进 Memory**（`kind=notepad` 或等价）；`loop_state.notepad_refs` 保留指针。不做两套平行 UI。 |
| **M5 / AH** | **串行**：v4.6 先冻结 Memory 目标 schema → v4.7 按目标实现工具 → 再完成合并迁移。Roadmap 补边。 |
| **M6** | Org **软删** + 子树软删级联；需 `can_manage_organization`（或等价原子）。suspend 另议，非 v4 必做。 |
| **M7** | `docs/roadmap.md` §4 改为指向 **audit-product-design**；PRD-v2 段标归档。 |
| **AA** | 修正依赖图：v4.2→v4.5；v4.6→v4.7；v4.8 prefer after v4.7。 |
| **AB** | v4.7 V47-1…11 **已签核**；实现仍 Depends on v4.5 + v4.6 Memory 目标 schema。 |
| **AC** | v4.0 增加 **数据迁移**：builtin manifest skills/tools/commands → gene/capability 行；Entity `config_override` 技能键迁移或废弃警告。 |
| **AD** | **逻辑事务**：v4.0 schema + auth API 可合入，但 orbstack「纯 gene 切流」与 OrgContract UI 以 **v4.0+v4.1+v4.3 同波验证**为准；过渡期允许 dual-read（role 列删前先 dual-write 禁止——role 直接删，用 super_admin + 迁移脚本给存量用户补 OrgContract）。 |
| **AE** | 由 B2 覆盖（选择页 + 自建 org）；注册不再自动塞进他人 org。 |
| **AF** | 由 B1 覆盖（授权不在全局 UserGene 上）。 |
| **AG** | Namespace 级小脑 Entity：**partial unique index**（如 `uq_ns_cerebellum_entity` where flag）。 |
| **AI** | Org clone：**不复制**他人 OrgContract；克隆者（及可选超管）在新 org 获 owner 基因组。 |
| **AJ** | Workspace clone：觉醒者 Membership+Passage 保持同构；**迷失者**位清空（待 introduce）；仅连迷失者的边丢弃并记事件。验收改「觉醒者子图同构」。 |
| **AK** | 由 H3 覆盖。 |
| **AL** | `migration_hash`：Instance start / promote 时比较；不匹配 → `outdated` 标记 + Portal 提示 redeploy。 |
| **AM** | Knowledge 注入时机：默认 **下次 compose SYSTEM / Instance start**；绑定变更不热改当前 turn（除非后续 soft_inject）。 |
| **AN** | v4.10 Key files 改为 `builtin_presets.py` + **新** alembic，不依赖过时 v2 rebuild 文件名。 |
| **AO** | Namespace **跨 org 迁移** = v4 非目标。 |
| **L1** | 保持 INFO；v4.10 处理。 |
| **L2** | Vault MVP：list + key 搜索 + restore（解档）；细节进 v4.5。 |
| **L3** | 学习侧注入事件与 harness 成对：`learning.capability_injected` / `learning.gene_injected` 等与 `harness.inject_*` 同波对齐（v4.6/v4.7）。 |

### B.3 已拍板 / 仍交互中（2026-08-02 续）

| # | 议题 | 决议 |
|---|---|---|
| 1 | 基因组是否落 DB | **先不做 DB 表**。仅 **Portal form 多选辅助**：前端静态/配置化编组，勾选后展开为多个原子 `can_*` 写入 OrganizationContract。真·角色分档需求出现后再开切片。 |
| 2 | 自建 Org「全部 can_*」范围 | **锁定顾问默认**：只授予 `effect_scope∈{org,namespace,workspace}` 的原子；创建时展开写入 Contract（产品叙事可称 `org-owner` 编组，但是**前端编组名**，非 DB Pack 行）。**不含** `effect_scope=platform`。 |
| 3 | v4.7 open questions | **已锁定**：V47-1…V47-11 全部接受顾问建议（2026-08-02）。详见 `v4-7-harness-collab.md`。 |


---

## 附录 A：智能体交叉评审结果（2026-08-02）

以下由 **Metis（预规划顾问）**、**Momus（计划审查）**、**Oracle（深度推理）** 三方独立交叉审查后合并。每项标注来源（M=Metis, Mo=Momus, O=Oracle），共识项标注为「M+Mo+O 一致」。

### A.1 审计文档修正

| 原始项 | 修正意见 | 来源 |
|--------|----------|------|
| **H2**（"v4.1 plan完全没有 scope 过滤"） | 部分过述。v4.1 后端 scope 行确实提到了 `(+ list filters by scope)`，应修正为「scope 过滤被提及但无 acceptance 验证、无默认行为定义」。 | M, Mo |
| **B2**（User↔Org 关系缺失） | 严重性应从 BLOCKER 下调至 HIGH。`default` org + `is_super_admin` 提供可工作的兼容路径。该 gap 在 v4.3 才真正卡住，非 v4.0。 | Mo, O |
| **B3**（无成员加入机制） | 严重性应从 BLOCKER 下调至 HIGH。D5 明确排除邀请/SMS；Contract write UI 已是最简路径。但需补充：Contract UI 必须含 user search + gene select，否则仍不可用。还应标注注册后无 org 的「空 Dashboard」问题（见 A.2 O-DG6）。 | Mo, O |
| **M5**（v4.7 依赖 v4.6） | 严重性应从 MEDIUM 上调至 **HIGH**。v4.6 改 Memory schema → v4.7 工具输出需对齐。当前解耦方案（v4.6 先出目标 schema，v4.7 对照实现，v4.6 再执行合并）不在任何 plan 中。 | O |
| **L1**（Prompt 旧术语） | 可降为 INFO。v4.10 plan 已明确覆盖此项，inventory 快照是 review 基线而非最终产物。 | M |

### A.2 三方补充发现（原文未覆盖）

#### AA. [BLOCKER] v4-roadmap 依赖图有三处错误

**来源**: M, Mo（独立发现，一致）

`v4-roadmap.md` 的 ASCII 依赖图与各 plan 的 `**Depends on**` 头不一致：

| Plan 声明依赖 | 图显示 | 错误 |
|---------------|--------|------|
| v4.5: v4.2 + v4.3 | v4.3 → v4.5，无 v4.2 → v4.5 | **缺边**（v4.2 被画成死端） |
| v4.7: v4.5 +「v4.6 should be settled」 | v4.5 → v4.7，无 v4.6 → v4.7 | **缺边** |
| v4.8: v4.3 +「prefer after / reuse v4.7 delivery_mode」 | v4.3 → v4.8，与 v4.5→v4.7 并行 | **缺边 + 排序冲突** |

**影响**: 按图实施的开发者会在 v4.2 缺失时做 v4.5，或在 v4.7 之前做 v4.8（v4.8 需复用 v4.7 的 `delivery_mode`）。

---

#### AB. [BLOCKER] v4.7 有 11 项未解决设计决策，阻塞整个闭链

**来源**: M

`v4-7-harness-collab.md` 声明 `Status: Design draft for human review (implementation gated on review sign-off)`，包含 7 项 review checklist + 4 项 open questions，**全部未解决**。v4.9（闭环闸）依赖 v4.7 完成，因此整个 v4 闭链被未决设计阻塞。

---

#### AC. [BLOCKER] v4.0 无数据迁移策略 — 现有预设会被静默破坏

**来源**: M

v4.0 将 skills/tools/commands 从 manifest JSON 移到 gene/capability FK junction，但 plan 未提现有数据迁移：

- 6 个内置预设（`builtin_presets.py`）的 manifest 含 `skills`/`tools`/`commands` 数组，需分解为 gene/capability 行
- 现有 Entity 的 `config_override` 含技能覆盖，无迁移路径
- Alembic `autogenerate` 只处理 schema 不处理数据

---

#### AD. [BLOCKER] v4.0 与 v4.3 之间存在鉴权真空期

**来源**: O (DG1)

v4.0 移除 `require_workspace_role()`（55 个调用点跨 9 个文件），改为 gene-based auth。但 gene CRUD UI（v4.1）和 multi-org isolation（v4.3）在后续 slice。如果 v4.0 独立部署：

- 所有 role-gated 端点需迁移到新 gene 鉴权
- 但无基因分配 UI、无 org 隔离过滤
- orbstack 部署后的集群处于不可用状态，直到 v4.3 部署

**建议**: v4.0 + v4.1 + v4.3 应视为一个逻辑事务——v4.0 可先做 schema + 核心 auth 重写，但不改变鉴权行为（保留 role fallback），到 v4.3 再切到 pure gene auth。

---

#### AE. [BLOCKER] 注册后无 org 归口 → 非超管用户看到空白 Dashboard

**来源**: O (EC4)

`POST /auth/register` 创建 User 但不创建任何 Org/Namespace/Contract 关联。非首个用户注册后登录 → Dashboard 空白。在单租户 world 这 OK（默认 default org），多租户 world 下这是产品死胡同。

**建议**: 注册时自动挂到 `default` org 并创建最简 Contract，直到 v4.3 完善多 org 管理。

---

#### AF. [HIGH] 全局基因 = 跨 org 权限提升

**来源**: O (DG2)

UserGene 无 `org_id` scope。如果用户 Alice 在 Org A 持有 "admin" 基因，她可以用该基因的 `can_manage_contracts` 为 Org B 创建 Contract——即使 Org B 从未授权她。基因是全局的，Contract 是唯一的 scope 机制，但「创建 Contract」本身也被基因控制 → 自授权循环。

**建议**: 要么基因加 `org_id` scope，要么 Contract 写入需额外检查「调用者是否已有该 org 内任意 namespace 的 Contract」。

---

#### AG. [HIGH] 小脑 Entity 基数缺少 DB 级约束 → 竞态可破坏

**来源**: O (DG4, I1)

v4.3 的 Workspace 创建 hook 使用"检查 → 创建"模式，无双重检查：
```
SELECT ... no cerebellum entity → INSERT entity + INSERT instance
```
两个并发 Workspace 创建请求可创建两个小脑 Entity。无 partial unique index（如 `uq_namespace_cerebellum`），无 `SELECT FOR UPDATE`。

---

#### AH. [HIGH] v4.6↔v4.7 存在隐藏的相互依赖

**来源**: O (O2), Mo

v4.6 合并 Memory + Notepad（改 schema），v4.7 的 `report_event` 工具写到 Memory 系统。如果 v4.7 先做，写到旧 Memory 模型；v4.6 再改 schema → v4.7 工具损坏。v4-roadmap 图完全未捕捉此依赖。

---

#### AI. [HIGH] Org clone 会静默泄露跨 org 的 Contract 访问权

**来源**: O (EC2)

Clone Org A → Org B 复制所有 Contract。Contract C1（ns=NS-A, user=Alice）被复制为 C1'（ns=NS-B-clone, user=Alice）。Alice 从未同意加入 Org B，也不知情。这是一个设计层面的跨 org 数据泄露。

**建议**: v4.4 clone spec 应明确：Contract 不随 Org clone 复制（或仅复制指向当前 org 超管的 Contract）。

---

#### AJ. [HIGH] Clone 的迷失者节点使 Passage 图非同构

**来源**: O (DG3, EC1)

Membership 支持 `user_id` XOR `instance_id`。当 instance_id 端（迷失者）被 clone 时，目标 Instance 不存在（D10 禁止 clone Instance）。v4.4 声称"isomorphic passage graph"——但若迷失者节点是 Passage 的端点，跳过它们会破坏图的同构性。

---

#### AK. [HIGH] Knowledge override 语义在多层绑定下完全未定义

**来源**: O (DG5)

Knowledge 按 system→org→namespace→workspace 分层绑定。若 system 设 `coding_style: functional`，namespace 设 `coding_style: oop`——注入时取哪个？plan 只说「按绑定链动态合成」，无合并/覆盖策略。两个实现者会做不同行为。

---

#### AL. [MEDIUM] migration_hash 被定义但从未被消费

**来源**: M

v4.0 + v4.6 都提 `migration_hash`，但无 plan 定义何时比较哈希、不匹配时触发什么操作、校验逻辑落在哪。这是一个悬空功能。

---

#### AM. [MEDIUM] Knowledge 注入时机模糊

**来源**: M, Mo

v4.2 说「Change binding → next inject reflects」。「next inject」是下次部署？下次 turn？按需？plan 未定。

---

#### AN. [MEDIUM] v4.10 引用的迁移文件可能已过时

**来源**: Mo

v4.10 Key files 列 `b1c2d3e4f5a6_prd_v2_schema_rebuild.py`（v2 schema 重建迁移）。v4.0 加 scope 列和 gene junction 表后，此迁移可能无法运行。需验证迁移链完整性。

---

#### AO. [LOW] Organization ↔ Namespace 无迁移语义

**来源**: M

有 clone 无 move。能否把 Namespace 从 Org A 移到 Org B？Contract 怎么处理？小脑 Entity 怎么处理？

---

### A.3 计划完备性评分（Momus）

| Plan | 评分 | 理由 |
|------|------|------|
| **v4.0** | 不完备 | 低估了鉴权重写范围（55 调用点 vs plan 只列 1 文件），"aggregate properties"未定义 |
| **v4.1** | 不完备 | 缺 scope 过滤默认行为、新基因默认 scope、系统预设可见性规则 |
| **v4.2** | **高风险** | 最骨感，缺 schema 设计、合并策略、注入机制、多租户隔离 |
| **v4.3** | 不完备 | 隔离机制（最大工作项）仅一句话、无 org 解析机制 |
| **v4.4** | 不完备 | 缺权限模型、深拷贝语义、事务边界 |
| **v4.5** | 不完备 | 缺 ContentRef 迁移路径、Vault UI 最低要求 |
| **v4.6** | **高风险** | 第二骨感，Memory∪Notepad 合并无策略、无 Entity backfill |
| **v4.7** | **完备** | 最佳 plan：10 项验收、投递合约表、排除范围明确、事件命名已定；但 11 项未决设计阻塞开工 |
| **v4.8** | **高风险** | 近乎占位符：无 Meeting/ScheduledTask 模型、无 brainstem 桥接机制 |
| **v4.9** | 完备 | 检查表形式的闸门，功能合适 |
| **v4.10** | 不完备 | 诚实标注为骨架，inventory 良好但缺迁移链验证 |

**关键路径风险**: v4.2、v4.6、v4.8 三个高风险 plan 都在 v4.3→v4.9 的依赖脊柱上——关键路径上的三分之二 slice 规格不足。

#### A.3 补完记录（2026-08-02）

Momus 表为**初评快照**，保留不改写。回应动作：全部 `v4-0`…`v4-10` plan 已按「可直接执行」标准扩写（Status / Normative / todos / Acceptance / Test / Deploy）；`v4-7` V47 签核 + Ready；`INDEX.md` / `v4-roadmap.md` slice 状态同步。实现开工以各 plan 正文为准，不以本表「不完备」字样为阻塞。

---

### A.4 汇总：跨审后问题清单

| 编号 | 级别 | 简述 | 来源 |
|------|------|------|------|
| AA | **BLOCKER** | v4-roadmap 依赖图有 3 处错误 | M, Mo |
| AB | **BLOCKER** | v4.7 有 11 项未决设计 → 闭链阻塞 | M |
| AC | **BLOCKER** | v4.0 无数据迁移策略 | M |
| AD | **BLOCKER** | v4.0–v4.3 之间鉴权真空期 | O |
| AE | **BLOCKER** | 注册后无 org 归口 → 空白 Dashboard | O |
| AF | **HIGH** | 全局基因 = 跨 org 权限提升 | O |
| AG | **HIGH** | 小脑 Entity 无 DB 级基数约束 → 竞态 | O |
| AH | **HIGH** | v4.6↔v4.7 相互依赖 | O, Mo |
| AI | **HIGH** | Org clone 泄露跨 org Contract | O |
| AJ | **HIGH** | Clone 迷失者节点破坏 Passage 图同构 | O |
| AK | **HIGH** | Knowledge override 语义未定义 | O |
| AL | MEDIUM | migration_hash 从未被消费 | M |
| AM | MEDIUM | Knowledge 注入时机模糊 | M, Mo |
| AN | MEDIUM | v4.10 引用迁移可能已过时 | Mo |
| AO | LOW | Org↔Namespace 无迁移语义 | M |

**总计**: 5 BLOCKER + 6 HIGH + 3 MEDIUM + 1 LOW（仅跨审补充，不含原文 18 项）。

### A.5 严重性校准（全文合并视角）

| 原文编号 | 原文级别 | 跨审后级别 | 变化原因 |
|----------|----------|------------|----------|
| B1 | BLOCKER | **BLOCKER** | 无变化。O 补充了 AF（全局基因=跨 org 权限提升）作为其深层表现 |
| B2 | BLOCKER | **HIGH** | Mo, O 一致认为 `default` org 提供兼容路径，非 v4.0 blocker |
| B3 | BLOCKER | **HIGH** | Mo, O 一致认为 Contract write UI 已是最简路径；但 O 补充了 AE（注册死胡同）作为独立 blocker |
| H1 | HIGH | **HIGH** | 无变化。O 补充了 AG（DB 级约束缺失 + 竞态） |
| H2 | HIGH | **HIGH** | 无变化。M 修正了过述措辞 |
| H3 | HIGH | **HIGH** | 无变化。O 补充了 AK（override 语义未定义） |
| H4 | HIGH | **HIGH** | 无变化。O 补充了 AI（Org clone 泄露）+ AJ（迷失者节点） |
| H5 | HIGH | **HIGH** | 无变化。Mo 确认 55 调用点 9 文件，plan 低估约 10x |
| M5 | MEDIUM | **HIGH** | O 上调：v4.6↔v4.7 相互依赖实为 HIGH |
| M1–M4, M6–M7 | MEDIUM | MEDIUM | 无变化 |
| L1 | LOW | **INFO** | M 下调：v4.10 已显式覆盖 |
| L2–L3 | LOW | LOW | 无变化 |

---

## 附录 C — 执行层交叉验证回应（2026-08-03）

> Oracle / Momus / Metis 二次交叉验证：附录 B 设计决议正确，但存在 **faithful implementer 仍会做错** 的执行层缺口。本附录记录锁定回应；细节以各 `v4-*.md` + `v4-0-migration-spec.md` 为准。

### BLOCKER

| ID | 锁定 |
|---|---|
| **B1** | `v4-0-migration-spec.md` §1：21× `cmd-*` Capability（`type=command`）+ BaseClass junction；**不**从 builtin 造 AiGene |
| **B2** | 同文件 §2：role→atom + `require_workspace_permission` 祖先解析 + per-file 映射表 |
| **B3** | v4.0/v4.3：已登录可 `POST /organizations`（绕过 can_manage）；创建后授 owner 原子 |
| **B4** | v4.0 Portal 清单（CommandAutocomplete / Distill / Onboarding / types）；后端聚合镜像兼容 |

### HIGH

| ID | 锁定 |
|---|---|
| **H1** | v4.2：entity/instance 绑定为过滤器；同 scope tie → updated_at 再 uuid |
| **H2** | v4.4：Org clone **零**复制 OrgContract **与** NamespaceContract；仅调用者新 Contract |
| **H3** | v4.5：**DB-primary + dual-write** 到 `shared/`；禁止 FS-only 真源重写 |
| **H4** | v4.6：`Memory.entity_id = Instance.entity_id` |
| **H5** | v4.4：**觉醒者诱导子图**；A→迷→C 不保留 A—C |
| **H6** | v4.7：表 `instance_inject_queue` + FIFO + poll/ACK + expiry |
| **H7** | v4.5：代码 + **JSONB** ContentRef remap（fornix/vault/workspace→hub；memory→instance） |
| **H8** | migration-spec §3：Membership 持有者 ∪ super_admin；非全表 users |
| **H9** | roadmap / v4.7：主路径 **v4.5→v4.7**；Memory 写入才软依赖 v4.6 |

### MEDIUM（摘要）

M1 brainstem lifespan 60s runner；M2 `/api/v1/meetings`；M3 表名锁定；M4 删 default-org 临时逻辑；M5 org 级联 soft-delete Instance + best-effort 删 pod；M6 meeting wake 覆盖 failed/interrupted；M7 conftest org bundle；M8 indexes 在 migration-spec；M9 knowledge → `build_prompt_scaffold`；M10 GENE_PACKS ⊆ seed CI。

### 状态

执行层缺口 **已写入 plan/evidence**；开工前无需再开设计会，除非实现中发现与 SoT 冲突。

### 附录 C 补记（2026-08-03）— §四 四必须 + Portal IA

| 项 | 落点 |
|---|---|
| Entity.capabilities JSONB→junction | `v4-0-migration-spec.md` §6.1 + v4.0 todos |
| `namespace_contract_genes` | §6.2 + v4.0 schema |
| cerebellum_agents 数据迁移 | §6.3 + **v4.3** todo #5 |
| Promote 写 junction 非 JSONB | §6.4 + v4.6 |
| Portal 契印/导航分层 | `v4-3`「Portal 导航 IA」+ SoT §十 |

### 附录 C 补记（2026-08-03）— Portal IA 二次交叉验证

7 BLOCKING 已锁进 `v4-3-tenant-dashboard-ia.md`：

| ID | 锁定 |
|---|---|
| B1 | 路径式 `/orgs/:orgId/...`；Header 仅 API |
| B2 | Dashboard = 名+统计+快捷+空态 CTA |
| B3 | `GET .../contracts?include_inherited=true` 单响应含 namespace_atoms + inherited_org_atoms |
| B4 | `GET /auth/me` + header → `org_identity` |
| B5 | Org 切换 → 新 Org Dashboard |
| B6 | 拓扑仅 Workspace IDE；侧栏无拓扑 |
| B7 | 页面迁移表（当前→新路由/数据源） |

HIGH：自建自动选中、NS 下拉、`GET /users?q=`、members JOIN user、防自锁、继承只读、② 条件渲染、extra_genes 非授权真源、Debug=世界级、Clone 入口表。
