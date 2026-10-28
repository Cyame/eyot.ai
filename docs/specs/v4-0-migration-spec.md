# v4.0 Migration Spec — Seed Taxonomy + Auth Call-site Map

> 持久主本：2026-10-28 按用户要求从 `.omo/evidence/v4-0-migration-spec.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> **Status**: Normative for implementers (responds to cross-validation B1/B2/H8/M8)  
> **Date**: 2026-08-02  
> **Consumers**: `v4-0-schema-auth-scope.md`, pytest fixture rewrite (M7)

---

## 1. Builtin → Capability / AiGene taxonomy (B1)

### Facts at HEAD

- `BUILTIN_PRESETS` / `INTERNAL_PRESETS` set `manifest.skills=[]`, `manifest.tools=[]`, `manifest.commands=[…]` only.
- Unique command verbs (21):  
  `analyze, approve, build, clarify, decompose, delegate, describe, execute, look, monitor, plan, predict, prioritize, propose, reference, reject, report, review, search, survey, test`

### Locked mapping

| Source | Target row | Rules |
|---|---|---|
| Each unique `commands[]` verb | `CapabilityMarketEntry` | `name` = `cmd-{verb}` (kebab), `type` = **`command`**（v4.0 扩展 `CapabilityType` 增加 `command`）, `scope=system`, `created_via=manual`, `tags=["builtin","command"]`, `description` 可空 |
| `skills[]` non-empty (未来) | `CapabilityMarketEntry` | `name` = skill slug as-is, `type=skill`, `scope=system` |
| `tools[]` non-empty (未来) | `CapabilityMarketEntry` | `name` = tool slug, `type=tool`, `scope=system` |
| Per BaseClass | Junction `base_class_capabilities`（若尚无则建） | 仅挂该 preset 的 command capabilities；**不**为空 skills/tools 造行 |
| AiGene | **本迁移不从 builtin 造 AiGene** | skills 为空；包装型 gene 留给运营 CRUD（v4.1）。禁止两个实现者各自发明 `gene-mi-shi` 等不一致 slug |

### Aggregate read path（B4 后端契约）

```python
# BaseClass / Entity — 运行时真源
@property
def commands(self) -> list[str]:
    return [cap.name.removeprefix("cmd-") for cap in self.capabilities if cap.type == "command"]

@property
def skills(self) -> list[str]: ...
@property
def tools(self) -> list[str]: ...
```

API 响应兼容：继续在 `manifest` 镜像里填 `skills/tools/commands`（只读聚合），**写**路径忽略/拒绝把这三数组当真源 upsert（422 或 strip）。

Portal 在 v4.0 内须改读：优先 `manifest.commands`（仍由后端填充）或显式 `commands` 字段；见 v4.0 Portal 清单。

### Seed idempotency

Upsert key = `CapabilityMarketEntry.name` where `deleted_at IS NULL`. Re-run safe.

---

## 2. Role → gene + ancestor resolution (B2)

### Role enum → atoms

| Old `Membership.role` / check | Required atom(s) | Notes |
|---|---|---|
| `viewer` | `can_view_workspace` | |
| `editor` | `can_edit_workspace` | 隐含可读；实现上 `can_edit` **不自动蕴含** `can_view`——调用点若只需读用 view；写用 edit。迁移给 editor 角色用户**同时**授 view+edit |
| `operator` | `can_operate_workspace` + `can_edit_workspace` + `can_view_workspace` | **新增** seed 原子 `can_operate_workspace`（effect_scope=workspace） |

### Ancestor resolution（所有 workspace 作用域调用）

```
workspace_id → Workspace.namespace_id → Namespace.organization_id
organization_id 参数：
  - 优先 X-Organization-Id（或 session current_org），必须 == 解析出的 org，否则 403
  - 若 header 缺失：用解析出的 org（v4.0 过渡）；v4.3 起 CurrentOrg 强制 header
namespace_id：从 workspace 解析传入 require_permission
```

### Per-file call-site map（`await require_workspace_role` ≈ 45 业务调用 + 定义）

统一替换模板：

```python
await require_permission(
    db, current_user.user_id, "<atom>",
    workspace_id=workspace_id,  # or instance.workspace_id
    # organization_id / namespace_id 由 helper 从 workspace 解析，或显式传入
)
```

推荐 helper：`require_workspace_permission(db, user_id, workspace_id, "can_edit_workspace")` 内部 resolve 祖先再调 `require_permission`。

| File | Approx calls | Old role → atom |
|---|---|---|
| `central_hubs.py` | ~22 | viewer→`can_view_workspace`；editor→`can_edit_workspace`；cerebellum restart operator→`can_operate_workspace` |
| `instances.py` | ~12 | list/get/tunnel viewer→view；CRUD/update/delete/deploy editor→edit；restart/batch_restart operator→operate |
| `learning.py` | 5 | summary/get viewer→view；distill/promote/mutate editor→edit |
| `harness.py` | 5 | 全部 editor→edit（interrupt/pause/resume/status/snapshot） |
| `workspace_live_status.py` | 1 | viewer→view |
| `workspaces.py` | 1 | editor→edit（具体 endpoint：membership/corridor 相关写） |
| `permissions.py` | def only | 删除 `require_workspace_role` 导出 |

实现时以 `rg 'require_workspace_role\\(' eyot-backend/app` 清零为准；上表防止「一律 can_edit」偷懒。

---

## 3. OrgContract seed users (H8)

| Who | Action |
|---|---|
| 每个在 **default org**（或唯一现存 org）下仍有**活跃 Membership** 的 user | 创建 `OrganizationContract` + 按该用户在任一 WS 的 **最高 role** 映射原子（operator⊃editor⊃viewer） |
| `is_super_admin=True` 且尚无 Contract | 同上 org + **全量** `effect_scope∈{org,namespace,workspace}` 种子原子 |
| 无 Membership 且非超管 | **不**自动发 Contract（登录后走 OrgPicker 空态 / 自建 org） |
| 历史 `user_user_genes` 全局行 | **不**自动复制进 OrgContract（防 AF 跨 org 提升）；超管手工重赋 |

「种子用户」= 上表 Membership 持有者 ∪ super_admin，**不是**「库内全部 users」。

---

## 4. Indexing minimum (M8) — v4.0 必须带

| Index | Purpose |
|---|---|
| `organization_contracts (org_id, user_id) WHERE deleted_at IS NULL` | partial unique + lookup |
| `organization_contract_genes (contract_id, user_gene_id) WHERE deleted_at IS NULL` | partial unique |
| `organization_contract_genes (user_gene_id)` | reverse |
| `entities (namespace_id) WHERE is_cerebellum AND deleted_at IS NULL` | partial unique cerebellum |
| `base_class_capabilities (base_class_id, capability_id) WHERE deleted_at IS NULL` | junction |
| `entity_capabilities` / `entity_ai_genes` 同上模式 | |
| list isolation: `namespaces(organization_id)`, `workspaces(namespace_id)` | 已有则复用 |

---

## 5. Test fixture strategy (M7)

- conftest 增加 `create_org_bundle(user)`：Org + Contract + owner atoms + optional NS/WS/Membership（**无 role 列**）
- 旧「插 editor Membership」改为授 `can_view`+`can_edit` Contract atoms + Membership 无 role
- 全量 pytest 在 v4.0 merge 前必须绿；禁止 skip 鉴权测试冒充通过

---

## 6. 开工前必须修复（§四）— JSONB / Junction / Cerebellum / Promote

> 回应二次审查：不是设计错，是「说了要做但没说怎么做」。实现者必须按下列算法，禁止另发明路径。

### 6.1 CRITICAL — `entities.capabilities` JSONB → `entity_capabilities` junction

**现状**：`Entity.capabilities` 为 JSONB 数组，元素形如 `{ "name": "...", ... }`（promote/reap 写入）。

**目标真源**：`entity_capabilities(entity_id, capability_id)` → `capability_market`。

**迁移算法（单 Alembic data step，幂等）**：

```
for each Entity where deleted_at IS NULL and capabilities is non-empty array:
  for each item in capabilities:
    name = item["name"]  # skip if missing/blank
    cap = upsert CapabilityMarketEntry(
      name=name,
      type=item.get("type") or "skill",
      scope="org" if entity.namespace.organization_id else "system",
      # org_id 从 entity→namespace 解析；system 仅当无法解析（不应发生）
      created_via="promote" if item looks promoted else "manual",
      description=item.get("description"),
      config_template=item.get("config") or item 中非 name 字段子集,
    )
    upsert entity_capabilities(entity_id, capability_id=cap.id) WHERE deleted_at IS NULL
```

**列处置（锁定）**：

| 阶段 | `entities.capabilities` JSONB |
|---|---|
| v4.0 migration 后 | **停止写入**；读 API 由 junction **聚合填充**镜像数组（兼容 Portal） |
| 同 slice 末或紧随 revision | **DROP COLUMN**（推荐同波完成，避免双真源）；若担心回滚可先留列但应用层永不读 |

**Instance 侧**：`runtime_config.reaped_capabilities`（JSONB 名列表/对象）**暂留**为 Instance 本地草稿；promote（v4.6）负责将其 resolve→market→**只写 junction**（见 6.4）。v4.0 不强制迁 Instance JSON。

**验收**：`SELECT count(*) FROM entities WHERE capabilities IS NOT NULL AND capabilities != '[]'::jsonb` 在 drop 后为 0；抽查原有 name 均在 `entity_capabilities`⋈`capability_market`。

---

### 6.2 HIGH — `namespace_contract_genes` junction（schema 必建）

**现状**：`namespace_contracts` 有 `role` + `permissions` JSONB；**无** gene junction。设计 SoT §13.2 要求「列原子 UserGene FK」。

**Schema（v4.0 与 Org 对称）**：

```
namespace_contract_genes:
  id, contract_id → namespace_contracts, user_gene_id → user_genes,
  soft-delete,
  partial unique (contract_id, user_gene_id) WHERE deleted_at IS NULL
```

**数据迁移**：

```
for each NamespaceContract active:
  atoms = role_to_atoms(contract.role)  # 同 §2 viewer/editor/operator 映射
  # permissions JSONB：若含 permission_key / gene slug 列表，并入 atoms（能解析到 user_genes.slug 的才保留；未知 key 记事件后丢弃）
  ensure user has OrganizationContract on parent org (else create view-only org contract with can_view_workspace only — 或 skip NS genes 并 warn；锁定：先 ensure OrgContract with can_view_workspace)
  insert namespace_contract_genes for each atom
drop namespace_contracts.role
drop namespace_contracts.permissions
```

**API**：读写契印原子只经由 junction；响应可聚合 `genes: [{slug,id}]`。

---

### 6.3 HIGH — `cerebellum_agents` → Entity(`is_cerebellum`) + Instance

**归属 slice**：算法规范写在此；**执行 todo 在 v4.3**（依赖 `is_cerebellum` 列已由 v4.0 建好）。

**算法（每个活跃 `cerebellum_agents` 行）**：

```
hub = CentralHub(agent.central_hub_id)
ws = Workspace(hub.workspace_id)
ns = Namespace(ws.namespace_id)

entity = existing Entity in ns where is_cerebellum=True
if none:
  entity = create Entity(
    namespace_id=ns.id,
    slug="cerebellum" or unique,
    name=agent.name or "cerebellum",
    preset_slug=agent.base_slug or "cerebellum-baseclass",
    system_prompt=agent.system_prompt,
    is_cerebellum=True,
    rank=researcher,
  )
else:
  # 不覆盖已有 system_prompt 若非空；空则回填 agent.system_prompt
  pass

instance = existing Instance(entity_id=entity.id, workspace_id=ws.id, deleted_at IS NULL)
if none:
  instance = create Instance(... status from agent.loop_status mapping idle→created/running 按现枚举)

# provider/model：写入 instance.runtime_config 或 InstanceProviderConfig（选现有惯例，禁止丢字段）
soft_delete(agent)  # 或 migration 末 DROP 读写路径后保留表只读一波
```

**基数**：同一 NS 多 hub/多 agent 历史脏数据 → **只保留一个** `is_cerebellum` Entity（partial unique）；其余 agent 合并到该 Entity 的多 Instance（每 WS 一个），冲突时 emit `cerebellum.migration_merged`。

**代码**：删除/停用 `central_hubs` cerebellum CRUD 对旧表的写；改读 Entity+Instance。允许 break 旧 API 形状（v4.3 Acceptance）。

---

### 6.4 HIGH — Promote writeback 目标表（消歧义）

| 操作 | **禁止** | **必须写入** |
|---|---|---|
| Promote | `entity.capabilities = merged` JSONB | 对每个新 cap：`upsert capability_market` + **`INSERT entity_capabilities`**；bump `migration_hash`；可选写 `system_prompt` |
| Reap | 把最终共享态写进 Entity JSONB | Instance `runtime_config.reaped_capabilities` **或** 未来 `instance_capabilities` 表（MVP 可留 JSON 草稿）；**市场行** `created_via=reap` 可继续 |
| Transmute | 把 cap 只塞进 BaseClass.manifest JSON | **`base_class_capabilities` junction** + org `scope=org` BaseClass 行 |
| Combine | 仅改 manifest 数组 | 创建 `AiGene` + **`entity_ai_genes` / `base_class_ai_genes`** 按产品选择绑定层 |

**读路径**：Entity detail / promote 预览 / Distill UI 一律 `JOIN entity_capabilities`；响应里的 `capabilities: []` 为聚合 DTO，**不是** DB 列真源。

**v4.0 vs v4.6**：v4.0 完成 JSONB→junction **存量迁移** + 停写；v4.6 改 promote/transmute/reap **代码路径**（若 v4.0 已停写 JSONB，promote 在 v4.0 临时也可先改，但计划默认 **v4.6 改写路径**，v4.0 只迁数据）。

---

## 7. Indexing addendum（配合 §6）

| Index | Purpose |
|---|---|
| `namespace_contract_genes (contract_id, user_gene_id) WHERE deleted_at IS NULL` | partial unique |
| `entity_capabilities (entity_id, capability_id) WHERE deleted_at IS NULL` | partial unique |
| `entity_ai_genes` 同上 | |
| `capability_market (organization_id) WHERE deleted_at IS NULL` | org isolation |
| `ai_genes` / `base_classes` 同上 org/ns FK indexes | |

---

## 8. 审计补钉（audit-v4-0-schema-auth）— 迁移边界锁定

### 8.1 UserGene pack → 原子（审计 B3）

| 步骤 | 行为 |
|---|---|
| 1 | Seed 全部 `can_*` 原子行（§2 表 + `can_operate_workspace` + v4.1 的 `can_manage_ai_genes`） |
| 2 | 旧行：`permission_keys` 非空 **或** slug 非 `can_*` → 视为 pack；**不**挂到 `organization_contract_genes` |
| 3 | 将旧 pack 的 `permission_keys` 中能匹配原子 slug 的，在迁 Contract 时展开为原子 FK（若该 user 已有 Contract） |
| 4 | soft-delete 全部旧 pack 行 |
| 5 | **DROP COLUMN** `user_genes.permission_keys`（及任何 pack-only 列） |

### 8.2 Upsert 幂等（M1）

Capability / UserGene / junction upsert **必须**使用 partial unique（`WHERE deleted_at IS NULL`），禁止对软删行 `ON CONFLICT` 误复活；冲突时更新活跃行或 no-op。

### 8.3 Membership.role 字符串（M2）

按 **字符串** 映射：`viewer|editor|operator`；未知值（含历史 `"owner"` / `"admin"`）→ **fallback `can_view_workspace` only**（M7），并记 migration log；**不**当 enum。

### 8.4 多 WS 角色（M3）— intentional

用户在多 WS 取 **最高** role（operator>editor>viewer）写入 **该 org 一张** OrgContract 的原子集。结果：对低权限 WS 可能「特权提升」。**接受**：v4 OrgContract 无 per-WS 粒度；精细化留给日后 NamespaceContract。文档/注释标明 intentional。

### 8.5 super_admin + 已有 Membership（M4）

顺序：**先**跑 Membership→Contract；**再**对每个 `is_super_admin`：**upsert** Contract 并将原子集 **并集升级为全量** org\|ns\|ws 种子（禁止因「已有 Contract」跳过而只留 role-derived）。

### 8.6 ORM（M5）

迁移与运行时用 **显式 JOIN**（`Entity`→`Namespace`→`Organization`）；可选后续加 `relationship()`，**不**依赖尚未存在的 relationship 写迁移。

### 8.7 NS contract 脏 FK（M6）

user 软删或 org/ns 软删 → **跳过**该行并 log；不创建空 Contract。

### 8.8 cerebellum 多行 tiebreak（M8）

同 NS 多个 `cerebellum_agents`：保留 **`heartbeat_at` 最新，其次 `created_at` 最新，再比 id** 的那条对应 Entity；其余只补 Instance 到各自 WS。

### 8.9 Alembic 事务（M9）

同一 revision 的 `upgrade()` 内完成 DDL + data；失败整事务回滚。禁止「先 upgrade schema 再手工 SQL」。

### 8.10 JSONB capabilities 形态（§6.1 补）

| 形态 | 处理 |
|---|---|
| `list` of dict | 按 name 迭代 |
| `dict` | 若有 `"items"`/`"capabilities"` 列表则展开；否则当单元素 `{**dict}` 若含 name |
| `null` / `[]` | skip |
| `created_via` | 一律 `manual`（取消 「looks promoted」启发式） |
| `config_template` | 仅复制已知键 `config` / `config_template`；其余丢弃 |

### 8.11 overlay.py（Oracle 跨 plan）

v4.0 **必须**改 `app/core/overlay.py`：

- `_entity_capabilities` / `_entity_gene_refs` 改为 **JOIN junction**（或接受预加载列表参数）  
- `build_prompt_scaffold` / deploy agent config 路径在 DROP JSONB 后仍绿  

列入 v4.0 Acceptance。
