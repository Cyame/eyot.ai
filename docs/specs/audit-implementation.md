# Eyot v2 实现规格书 — 完整审计

> 持久主本：2026-10-28 按用户要求从 `.omo/evidence/audit-implementation.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> 审计日期: 2026-07-31
> 审计范围: `eyot-backend/` 全部模型、API、核心模块、服务; `eyot-portal/` 前端; 部署与迁移
> 审计方法: 逐文件逐行阅读, 记录每个字段、约束、索引、算法步骤、调用链

---

## 一、数据模型实现详解

### 1.1 BaseModel mixin (`app/models/base.py:10`)

表: 无 (mixin, 非表)

| 列 | 类型 | Nullable | Default | 注释 |
|---|---|---|---|---|
| `id` | VARCHAR(36) | NO | `uuid4()` | PK, UUID v4 字符串 |
| `created_at` | DateTime(tz=True) | NO | `func.now()` | 创建时间, server_default |
| `updated_at` | DateTime(tz=True) | NO | `func.now()`, onupdate | 更新时间 |
| `deleted_at` | DateTime(tz=True) | YES | None | 软删除标记, NULL=未删除 |

方法:
- `soft_delete()` (`base.py:44`): 设置 `self.deleted_at = datetime.now(timezone.utc)`, 不调用 flush/commit
- `Base` 类定义在 `app/core/db.py:12` (DeclarativeBase), 在 `base.py:52` 重导出

### 1.2 User (`app/models/user.py:10`)

**表名**: `users`  
**文件**: `user.py:10-30`

| 列 | 类型 | Nullable | Default | 注释 |
|---|---|---|---|---|
| `id` | VARCHAR(36) | NO | 继承 BaseModel | PK |
| `created_at` | DateTime(tz) | NO | 继承 | |
| `updated_at` | DateTime(tz) | NO | 继承 | |
| `deleted_at` | DateTime(tz) | YES | 继承 | 软删除 |
| `username` | VARCHAR(255) | NO | — | |
| `email` | VARCHAR(255) | NO | — | |
| `password_hash` | VARCHAR(255) | NO | — | bcrypt hash |
| `is_super_admin` | Boolean | NO | False | 首个注册用户自动设 True |

**约束**:
- Partial Unique Index `uq_users_username` (`user.py:15-20`): `username` unique WHERE `deleted_at IS NULL`

**关系**: 无 relationship 定义 (纯数据模型)

### 1.3 Organization (`app/models/organization.py:16`)

**表名**: `organizations`  
**文件**: `organization.py:16-47`

| 列 | 类型 | Nullable | Default |
|---|---|---|---|
| `slug` | VARCHAR(255) | NO | — |
| `name` | VARCHAR(255) | NO | — |
| `description` | Text | YES | — |
| `system_hub_provider_id` | VARCHAR(36) | YES | FK→`organization_providers.id` |
| `system_hub_model` | VARCHAR(255) | YES | — |
| `cerebellum_default_provider_id` | VARCHAR(36) | YES | FK→`organization_providers.id` |
| `cerebellum_default_model` | VARCHAR(255) | YES | — |

**约束**:
- Partial Unique Index `uq_organizations_slug` (`organization.py:21-26`): `slug` unique WHERE `deleted_at IS NULL`

### 1.4 Namespace (`app/models/organization.py:50`)

**表名**: `namespaces`  
**文件**: `organization.py:50-74`

| 列 | 类型 | Nullable | Default | 关系 |
|---|---|---|---|---|
| `org_id` | VARCHAR(36) | NO | FK→`organizations.id` | 所属 Organization |
| `slug` | VARCHAR(255) | NO | — | |
| `name` | VARCHAR(255) | NO | — | |
| `description` | Text | YES | — | |
| `tags` | JSONB | YES | — | 自由标签, dict 或 list |

**约束**:
- Partial Unique Index `uq_namespaces_org_slug` (`organization.py:55-61`): `(org_id, slug)` unique WHERE `deleted_at IS NULL`

### 1.5 NamespaceContract (`app/models/namespace_contract.py:13`)

**表名**: `namespace_contracts`  
**文件**: `namespace_contract.py:13-38`

| 列 | 类型 | Nullable | Default | 关系 |
|---|---|---|---|---|
| `namespace_id` | VARCHAR(36) | NO | FK→`namespaces.id` | |
| `user_id` | VARCHAR(36) | NO | FK→`users.id` | |
| `role` | VARCHAR(32) | NO | `"viewer"` | |
| `permissions` | JSONB | YES | — | |

**约束**:
- Partial Unique Index `uq_namespace_contracts_ns_user` (`namespace_contract.py:18-24`): `(namespace_id, user_id)` unique WHERE `deleted_at IS NULL`

### 1.6 Entity (`app/models/entity.py:22`)

**表名**: `entities`  
**文件**: `entity.py:22-60`

| 列 | 类型 | Nullable | Default |
|---|---|---|---|
| `namespace_id` | VARCHAR(36) | NO | FK→`namespaces.id` |
| `name` | VARCHAR(255) | NO | — |
| `slug` | VARCHAR(255) | NO | — |
| `preset_slug` | VARCHAR(255) | YES | 关联 BaseClass.slug |
| `rank` | VARCHAR(20) | NO | `"intern"` (enum: intern, researcher) |
| `display_name` | VARCHAR(255) | YES | — |
| `display_color` | VARCHAR(7) | YES | 十六进制颜色, 无 `#` 前缀存储 |
| `system_prompt` | Text | YES | Entity 级 system prompt overlay |
| `config_override` | JSONB | YES | Entity 级配置覆盖 |
| `migration_hash` | VARCHAR(64) | YES | SHA-256 hash, 初始 NULL |
| `capabilities` | JSONB | YES | default=list, L1 能力列表 |

**Enum**: `EntityRank` (`entity.py:15`): `intern`, `researcher`

**约束**:
- Partial Unique Index `uq_entities_namespace_slug` (`entity.py:27-33`): `(namespace_id, slug)` unique WHERE `deleted_at IS NULL`
- `rank` 存储为 String(20), 不使用 PG native enum

### 1.7 BaseClass (`app/models/base_class.py:28`)

**表名**: `base_classes`  
**文件**: `base_class.py:28-67`

| 列 | 类型 | Nullable | Default |
|---|---|---|---|
| `slug` | VARCHAR(255) | NO | — |
| `name` | VARCHAR(255) | NO | — |
| `display_name` | VARCHAR(255) | YES | i18n key, 非实际展示文本 |
| `description` | Text | YES | — |
| `manifest` | JSONB | YES | 完整 manifest (provider_config, default_model, commands, system_prompt 等) |
| `version` | VARCHAR(50) | YES | 语义版本 |
| `tags` | ARRAY(String) | YES | default=list |

**约束**:
- Partial Unique Index `uq_base_classes_slug` (`base_class.py:47-52`): `slug` unique WHERE `deleted_at IS NULL`

### 1.8 BaseClassProviderDefault (`app/models/base_class_provider_default.py:12`)

**表名**: `base_class_provider_defaults`  
**文件**: `base_class_provider_default.py:12-38`

| 列 | 类型 | Nullable | 关系 |
|---|---|---|---|
| `base_class_id` | VARCHAR(36) | NO | FK→`base_classes.id` |
| `provider_id` | VARCHAR(36) | NO | FK→`organization_providers.id` |
| `model` | VARCHAR(255) | NO | 默认模型名 |

**约束**:
- Partial Unique Index `uq_base_class_provider_defaults_base_class` (`base_class_provider_default.py:17-22`): `base_class_id` unique WHERE `deleted_at IS NULL` (1:1 关系)

### 1.9 AiGene (`app/models/ai_gene.py:13`)

**表名**: `ai_genes`  
**文件**: `ai_gene.py:13-34`

| 列 | 类型 | Nullable | Default |
|---|---|---|---|
| `slug` | VARCHAR(255) | NO | — |
| `name` | VARCHAR(255) | NO | — |
| `tags` | JSONB | YES | default=list |
| `manifest` | JSONB | YES | — |
| `description` | Text | YES | — |

**约束**: Partial Unique Index `uq_ai_genes_slug` WHERE `deleted_at IS NULL`

### 1.10 BaseClassAiGene (`app/models/ai_gene.py:37`)

**表名**: `base_class_ai_genes`  
**文件**: `ai_gene.py:37-56`

| 列 | 类型 | Nullable | 关系 |
|---|---|---|---|
| `base_class_id` | VARCHAR(36) | NO | FK→`base_classes.id` |
| `ai_gene_id` | VARCHAR(36) | NO | FK→`ai_genes.id` |

**约束**: Partial Unique Index `uq_base_class_ai_genes` on `(base_class_id, ai_gene_id)` WHERE `deleted_at IS NULL`

### 1.11 UserGene (`app/models/user_gene.py:20`)

**表名**: `user_genes`  
**文件**: `user_gene.py:20-45`

| 列 | 类型 | Nullable | Default |
|---|---|---|---|
| `slug` | VARCHAR(255) | NO | — |
| `name` | VARCHAR(255) | NO | — |
| `kind` | VARCHAR(20) | NO | `"builtin"` (enum: builtin, custom) |
| `permission_keys` | JSONB | NO | default=list, `can_*` 权限键列表 |
| `description` | Text | YES | — |

**约束**: Partial Unique Index `uq_user_genes_slug` WHERE `deleted_at IS NULL`

### 1.12 UserUserGene (`app/models/user_gene.py:48`)

**表名**: `user_user_genes`  
**文件**: `user_gene.py:48-67`

N:N junction: `(user_id, user_gene_id)`, FK→`users.id` + FK→`user_genes.id`

**约束**: Partial Unique Index `uq_user_user_genes` on `(user_id, user_gene_id)` WHERE `deleted_at IS NULL`

### 1.13 Workspace (`app/models/workspace.py:31`)

**表名**: `workspaces`  
**文件**: `workspace.py:31-53`

| 列 | 类型 | Nullable | 关系 |
|---|---|---|---|
| `namespace_id` | VARCHAR(36) | NO | FK→`namespaces.id` |
| `name` | VARCHAR(255) | NO | — |
| `slug` | VARCHAR(255) | NO | — |

**约束**: Partial Unique Index `uq_workspaces_namespace_slug` on `(namespace_id, slug)` WHERE `deleted_at IS NULL`

### 1.14 Membership (`app/models/workspace.py:56`)

**表名**: `memberships`  
**文件**: `workspace.py:56-112`

| 列 | 类型 | Nullable | Default | 关系 |
|---|---|---|---|---|
| `workspace_id` | VARCHAR(36) | NO | FK→`workspaces.id` | |
| `user_id` | VARCHAR(36) | YES | FK→`users.id` | XOR with instance_id |
| `instance_id` | VARCHAR(36) | YES | FK→`instances.id` | XOR with user_id |
| `posx` | Integer | NO | — | Canvas X 坐标 |
| `posy` | Integer | NO | — | Canvas Y 坐标 |
| `role` | VARCHAR(20) | NO | — | owner/editor/viewer |
| `permissions` | JSONB | YES | — | |

**关键设计决策**:
- **XOR FK** (`workspace.py:62-63`): CHECK constraint `ck_memberships_exclusive_fk` 确保 `(user_id IS NOT NULL) <> (instance_id IS NOT NULL)` — 每个 Membership 要么是用户要么是实例,不能两者兼具或两者皆无
- **3 个 partial unique index**:
  - `uq_memberships_workspace_user`: `(workspace_id, user_id)` WHERE `deleted_at IS NULL AND user_id IS NOT NULL`
  - `uq_memberships_workspace_instance`: `(workspace_id, instance_id)` WHERE `deleted_at IS NULL AND instance_id IS NOT NULL`
  - `uq_memberships_workspace_pos`: `(workspace_id, posx, posy)` WHERE `deleted_at IS NULL` — 画布坐标唯一

**Enum**: `MembershipRole` (`workspace.py:23`): owner, editor, viewer

### 1.15 Passage (`app/models/workspace.py:115`)

**表名**: `passages`  
**文件**: `workspace.py:115-164`

| 列 | 类型 | Nullable | Default | 关系 |
|---|---|---|---|---|
| `workspace_id` | VARCHAR(36) | NO | FK→`workspaces.id` | |
| `from_membership_id` | VARCHAR(36) | NO | FK→`memberships.id` | 规范化为较小的 UUID |
| `to_membership_id` | VARCHAR(36) | NO | FK→`memberships.id` | 规范化为较大的 UUID |
| `is_active` | Boolean | NO | True | |
| `mode` | VARCHAR(16) | NO | `"dual"` (server_default) | |
| `edge_meta` | JSONB | YES | — | |

**关键设计决策**:
- **Undirected canonical pair**: `mode=dual` 时, `from_membership_id` 总是存储 lexicographically smaller UUID, 点击顺序不影响
- CHECK constraint `ck_passages_membership_endpoints` (`workspace.py:125-127`): 两端都不能为 NULL
- Partial Unique Index `uq_passages_active_edge` (`workspace.py:129-138`): `(workspace_id, from_membership_id, to_membership_id)` unique WHERE `is_active IS TRUE AND deleted_at IS NULL`

### 1.16 Instance (`app/models/instance.py:22`)

**表名**: `instances`  
**文件**: `instance.py:22-69`

| 列 | 类型 | Nullable | Default |
|---|---|---|---|
| `entity_id` | VARCHAR(36) | NO | FK→`entities.id` |
| `workspace_id` | VARCHAR(36) | NO | FK→`workspaces.id` |
| `workspace_path` | Text | YES | 生成的工作目录路径 |
| `status` | VARCHAR(20) | NO | `"creating"` |
| `runtime_config` | JSON | YES | 包含 `agent_config` sub-key |
| `proxy_token` | VARCHAR(255) | YES | P8 harness 认证 token |
| `active_hash` | VARCHAR(64) | YES | Entity.migration_hash 的快照 |

**Enum**: `InstanceStatus` (`instance.py:12`): creating, pending, deploying, running, restarting, failed, deleting

**约束**:
- Partial Unique Index `uq_instances_workspace_path` (`instance.py:27-34`): `workspace_path` unique WHERE `deleted_at IS NULL AND workspace_path IS NOT NULL`
- Partial Unique Index `uq_instances_workspace_entity` (`instance.py:35-41`): `(workspace_id, entity_id)` unique WHERE `deleted_at IS NULL`

### 1.17 InstanceLoopState (`app/models/loop_state.py:54`)

**表名**: `instance_loop_states`  
**文件**: `loop_state.py:54-102`

| 列 | 类型 | Nullable | Default | 说明 |
|---|---|---|---|---|
| `instance_id` | VARCHAR(36) | NO | FK→`instances.id` | 1:1 关系 |
| `loop_status` | VARCHAR(20) | NO | `"idle"` | idle/running/paused/interrupted/completed/failed |
| `current_plan_ref` | Text | YES | — | 当前 Boulder plan 引用 |
| `continuation_count` | Integer | NO | 0 | 循环次数计数 |
| `total_token_estimate` | Integer | NO | 0 | Token 消耗估算 |
| `wall_clock_started_at` | DateTime(tz) | YES | — | 墙壁时钟启动时间 |
| `last_checkpoint_at` | DateTime(tz) | YES | — | 最后 checkpoint 时间 |
| `boulder_snapshot` | JSON | YES | — | Boulder 循环状态快照 |
| `notepad_refs` | JSON | YES | — | Notepad 引用 |
| `max_continuations` | Integer | NO | 50 | 断路器1: 最大循环次数 |
| `max_wall_clock_seconds` | Integer | NO | 3600 | 断路器2: 最大墙壁时钟 (秒) |
| `max_token_estimate` | Integer | NO | 100000 | 断路器3: 最大 token |
| `idle_timeout_seconds` | Integer | NO | 300 | 断路器4: 空闲超时 (秒) |

**Enum**: `LoopStatus` (`loop_state.py:28`): idle, running, paused, interrupted, completed, failed

**约束**: Partial Unique Index `uq_loop_states_instance` on `instance_id` WHERE `deleted_at IS NULL`

**特殊设计**: `LoopStatus` 与 `InstanceStatus` 正交 — P8 断路器脱扣不改 Instance.status

### 1.18 InstanceProviderConfig (`app/models/instance_provider_config.py:26`)

**表名**: `instance_provider_configs`  
**文件**: `instance_provider_config.py:26-58`

| 列 | 类型 | Nullable | 关系 |
|---|---|---|---|
| `instance_id` | VARCHAR(36) | NO | FK→`instances.id` |
| `provider_type` | VARCHAR(50) | NO | — |
| `api_key_ref` | VARCHAR(100) | NO | 密钥引用 (非明文) |
| `base_url` | Text | YES | — |
| `default_model` | VARCHAR(255) | NO | — |
| `selected_models` | JSON | YES | dict[str, Any] |

**约束**: Partial Unique Index `uq_instance_provider_configs_instance_type` on `(instance_id, provider_type)` WHERE `deleted_at IS NULL`

### 1.19 Memory (`app/models/memory.py:19`)

**表名**: `memories`  
**文件**: `memory.py:19-44`

| 列 | 类型 | Nullable | Default |
|---|---|---|---|
| `entity_id` | VARCHAR(36) | NO | FK→`entities.id` |
| `kind` | VARCHAR(20) | NO | — |
| `key` | VARCHAR(255) | YES | — |
| `content` | Text | YES | — |
| `source_instance_id` | VARCHAR(36) | YES | — |

**特殊设计**:
- **Append-only**: `updated_at = None` 覆盖了 BaseModel 的 `updated_at` 列 (`memory.py:27`) — ORM 不会为此表维护 updated_at
- 索引: `ix_memories_entity_created` on `(entity_id, created_at)`

**Enum**: `MemoryKind` (`memory.py:12`): experience, lesson, decision, problem

### 1.20 DeployRecord (`app/models/deploy_record.py:47`)

**表名**: `deploy_records`  
**文件**: `deploy_record.py:47-95`

| 列 | 类型 | Nullable | Default | 关系 |
|---|---|---|---|---|
| `instance_id` | VARCHAR(36) | NO | FK→`instances.id` | |
| `revision` | Integer | NO | 1 | 每次 deploy 递增 |
| `action` | VARCHAR(20) | NO | `"deploy"` | deploy/rebuild/restore |
| `status` | VARCHAR(20) | NO | `"pending"` | pending/running/success/failed/cancelled |
| `image_version` | VARCHAR(255) | YES | — | |
| `config_snapshot` | JSON | YES | — | |
| `message` | Text | YES | — | JSON-encoded progress steps |
| `triggered_by` | VARCHAR(36) | YES | FK→`users.id` | |
| `started_at` | DateTime(tz) | YES | — | |
| `finished_at` | DateTime(tz) | YES | — | |

**约束**: Partial Unique Index `uq_deploy_records_instance_revision` on `(instance_id, revision)` WHERE `deleted_at IS NULL`

### 1.21 ComposerMessage (`app/models/composer_message.py:16`)

**表名**: `composer_messages`  
**文件**: `composer_message.py:16-56`

| 列 | 类型 | Nullable | Default | 关系 |
|---|---|---|---|---|
| `namespace_id` | VARCHAR(36) | NO | FK→`namespaces.id` | |
| `workspace_id` | VARCHAR(36) | NO | FK→`workspaces.id` | |
| `role` | VARCHAR(20) | NO | — | user/assistant/system |
| `content` | Text | NO | `""` | |
| `target_entity` | VARCHAR(255) | YES | — | |
| `instance_id` | VARCHAR(36) | YES | FK→`instances.id` | |
| `turn_id` | VARCHAR(36) | YES | — | 对话轮次关联 |
| `status` | VARCHAR(20) | NO | `"completed"` | responding/completed/failed |
| `author_user_id` | VARCHAR(36) | YES | FK→`users.id` | |

**索引**:
- `ix_composer_messages_workspace_created`: `(workspace_id, created_at)` WHERE `deleted_at IS NULL`
- `ix_composer_messages_namespace`: `namespace_id` WHERE `deleted_at IS NULL`

### 1.22 OrganizationProvider (`app/models/organization_provider.py:24`)

**表名**: `organization_providers`  
**文件**: `organization_provider.py:24-84`

| 列 | 类型 | Nullable | Default | 说明 |
|---|---|---|---|---|
| `organization_id` | VARCHAR(36) | NO | FK→`organizations.id` | |
| `origin` | VARCHAR(20) | NO | — | catalog/custom |
| `catalog_provider_id` | VARCHAR(100) | YES | — | models.dev provider id |
| `name` | VARCHAR(255) | NO | — | |
| `slug` | VARCHAR(255) | NO | — | |
| `request_format` | VARCHAR(20) | NO | — | completion/chat |
| `base_url` | Text | YES | — | |
| `api_key_ref` | Text | NO | — | |
| `default_model` | VARCHAR(255) | NO | — | |
| `models_allowlist` | JSONB | YES | — | 可用模型列表 |
| `verify_ssl` | Boolean | NO | True (server_default) | |
| `models_endpoint_mode` | VARCHAR(20) | NO | `"inherit"` (server_default) | inherit/direct |
| `models_base_url` | Text | YES | — | |
| `enabled` | Boolean | NO | True (server_default) | |
| `last_test_status` | VARCHAR(20) | YES | — | ok/error |
| `last_tested_at` | DateTime(tz) | YES | — | |
| `last_test_detail` | JSONB | YES | — | |

**约束**:
- Partial Unique Index `uq_organization_providers_org_slug`: `(organization_id, slug)` WHERE `deleted_at IS NULL`
- Partial Unique Index `uq_organization_providers_org_catalog`: `(organization_id, catalog_provider_id)` WHERE `deleted_at IS NULL AND origin = 'catalog'`

### 1.23 CapabilityMarketEntry (`app/models/capability_market.py:49`)

**表名**: `capability_market`  
**文件**: `capability_market.py:49-91`

| 列 | 类型 | Nullable | Default | 关系 |
|---|---|---|---|---|
| `name` | VARCHAR(255) | NO | — | kebab-case slug |
| `type` | VARCHAR(20) | NO | `"skill"` | skill/tool/mcp/lsp |
| `description` | Text | YES | — | |
| `config_template` | JSONB | YES | — | |
| `tags` | ARRAY(String) | YES | default=list | |
| `created_by_user_id` | VARCHAR(36) | YES | FK→`users.id` | |
| `created_via` | VARCHAR(20) | NO | `"manual"` | reap/promote/manual |
| `source_entity_slug` | VARCHAR(255) | YES | — | |

**约束**: Partial Unique Index `uq_capability_market_name` on `name` WHERE `deleted_at IS NULL`

### 1.24 CentralHub (`app/models/central_hub.py:27`)

**表名**: `central_hubs`  
**文件**: `central_hub.py:27-49`

| 列 | 类型 | Nullable | 关系 |
|---|---|---|---|
| `workspace_id` | VARCHAR(36) | NO | FK→`workspaces.id` |
| `content` | Text | YES | Free-form hub notepad |
| `manual_notes` | Text | YES | |

**约束**: Partial Unique Index `uq_central_hubs_workspace` on `workspace_id` WHERE `deleted_at IS NULL` (1:1 with Workspace)

### 1.25 FornixFile (`app/models/central_hub.py:52`)

**表名**: `fornix_files`  
**文件**: `central_hub.py:52-98`

| 列 | 类型 | Nullable | Default | 关系 |
|---|---|---|---|---|
| `workspace_id` | VARCHAR(36) | NO | FK→`workspaces.id` | |
| `central_hub_id` | VARCHAR(36) | NO | FK→`central_hubs.id` | |
| `name` | VARCHAR(255) | NO | — | |
| `parent_path` | VARCHAR(1024) | YES | — | |
| `storage_key` | VARCHAR(36) | NO | — | UUID |
| `content_type` | VARCHAR(255) | YES | — | MIME type |
| `file_size` | BigInteger | YES | — | |
| `is_directory` | Boolean | NO | False | |
| `uploader_user_id` | VARCHAR(36) | YES | FK→`users.id` | XOR with instance_id |
| `uploader_instance_id` | VARCHAR(36) | YES | FK→`instances.id` | XOR with user_id |

**约束**:
- Partial Unique Index `uq_fornix_files_path`: `(workspace_id, parent_path, name)` WHERE `deleted_at IS NULL`
- Unique Index `uq_fornix_files_storage_key`: `storage_key` (全表唯一, 不含 partial)
- CHECK `ck_fornix_files_exclusive_uploader`: XOR uploader FK (同 Membership)

### 1.26 Vault (`app/models/central_hub.py:105`)

**表名**: `vaults`  
**文件**: `central_hub.py:105-124`

| 列 | 类型 | Nullable | 关系 |
|---|---|---|---|
| `workspace_id` | VARCHAR(36) | NO | FK→`workspaces.id` |

**约束**: Partial Unique Index `uq_vaults_workspace` on `workspace_id` WHERE `deleted_at IS NULL` (1:1 with Workspace)

### 1.27 VaultEntry (`app/models/central_hub.py:127`)

**表名**: `vault_entries`  
**文件**: `central_hub.py:127-145`

| 列 | 类型 | Nullable | 关系 |
|---|---|---|---|
| `vault_id` | VARCHAR(36) | NO | FK→`vaults.id` |
| `source_type` | VARCHAR(20) | NO | fornix_file/workspace_file |
| `source_ref` | Text | YES | |
| `archived_key` | VARCHAR(255) | YES | |
| `value` | JSONB | YES | |
| `archived_at` | DateTime(tz) | YES | |

### 1.28 FrontalLobeKanban (`app/models/central_hub.py:155`)

**表名**: `frontal_lobe_kanbans`  
**文件**: `central_hub.py:155-186`

| 列 | 类型 | Nullable | Default | 关系 |
|---|---|---|---|---|
| `central_hub_id` | VARCHAR(36) | NO | FK→`central_hubs.id` | |
| `title` | VARCHAR(255) | NO | — | |
| `description` | Text | YES | — | |
| `status` | VARCHAR(20) | NO | `"todo"` | todo/in_progress/done/blocked |
| `assignee_entity_id` | VARCHAR(36) | YES | FK→`entities.id` | |
| `position` | Integer | NO | 0 | |
| `due_at` | DateTime(tz) | YES | — | |

**约束**: Partial Unique Index `uq_frontal_lobe_kanbans_hub_position` on `(central_hub_id, position)` WHERE `deleted_at IS NULL`

### 1.29 BrainstemSchedule (`app/models/central_hub.py:188`)

**表名**: `brainstem_schedules`  
**文件**: `central_hub.py:188-205`

| 列 | 类型 | Nullable | Default | 关系 |
|---|---|---|---|---|
| `central_hub_id` | VARCHAR(36) | NO | FK→`central_hubs.id` | |
| `name` | VARCHAR(255) | NO | — | |
| `cron_expr` | VARCHAR(100) | NO | — | Cron 表达式 |
| `action_payload` | JSONB | YES | — | |
| `enabled` | Boolean | NO | True | |
| `last_run_at` | DateTime(tz) | YES | — | |
| `next_run_at` | DateTime(tz) | YES | — | |

### 1.30 CerebellumAgent (`app/models/central_hub.py:208`)

**表名**: `cerebellum_agents`  
**文件**: `central_hub.py:208-244`

| 列 | 类型 | Nullable | Default | 关系 |
|---|---|---|---|---|
| `central_hub_id` | VARCHAR(36) | NO | FK→`central_hubs.id` | 1:1 |
| `base_slug` | VARCHAR(255) | NO | `"cerebellum-baseclass"` | |
| `system_prompt` | Text | YES | — | |
| `loop_status` | VARCHAR(20) | NO | `"idle"` | |
| `heartbeat_at` | DateTime(tz) | YES | — | |
| `installed_genes` | JSONB | YES | default=list | |
| `name` | VARCHAR(255) | NO | `"cerebellum"` | |
| `provider_id` | VARCHAR(36) | YES | FK→`organization_providers.id` | |
| `model` | VARCHAR(255) | YES | — | |

**约束**: Partial Unique Index `uq_cerebellum_agents_hub` on `central_hub_id` WHERE `deleted_at IS NULL`

### 1.31 Event (`app/models/event.py:14`)

**表名**: `events`  
**文件**: `event.py:14-41`

| 列 | 类型 | Nullable | Default |
|---|---|---|---|
| `type` | VARCHAR(128) | NO | — |
| `actor_type` | VARCHAR(32) | NO | system/user/membership |
| `actor_id` | VARCHAR(64) | YES | — |
| `resource_type` | VARCHAR(64) | YES | — |
| `resource_id` | VARCHAR(64) | YES | — |
| `payload` | JSONB | NO | `'{}'::jsonb` (server_default) |
| `request_id` | VARCHAR(36) | YES | — |

**特殊设计**: Event 永不删除 — `deleted_at` 总是 NULL, 无 soft_delete 调用

**索引**:
- `ix_events_type_created`: `(type, created_at)`
- `ix_events_resource`: `(resource_type, resource_id)`
- `ix_events_request_id`: `request_id`

---

## 二、API 端点实现详解

### 2.1 顶层路由注册 (`app/api/v1/router.py:1-58`)

`APIRouter(prefix="/api/v1")` 挂载 26 个子路由, 全部 include_router, 无额外 prefix:

| 子路由 | 变量名 | 实际路径前缀 |
|---|---|---|
| account | account_router | `/api/v1/account` |
| auth | auth_router | `/api/v1/auth` |
| ai_genes | ai_genes_router | `/api/v1/ai-genes` |
| base_classes | base_classes_router | `/api/v1/base-classes` |
| central_hubs | central_hubs_router | `/api/v1/central-hubs` |
| composer | composer_router | `/api/v1/composer` |
| deploy | deploy_router | `/api/v1/deploy` |
| entities | entities_router | `/api/v1/entities` |
| events | events_router | `/api/v1/events` |
| harness | harness_router | `/api/v1/instances` (同 instances prefix) |
| instances | instances_router | `/api/v1/instances` |
| internal | internal_router | `/api/v1/internal` |
| learning | learning_router | `/api/v1/learning` |
| memory | memory_router | `/api/v1/memory` |
| messaging | messaging_router | `/api/v1/messaging` |
| model_catalog | model_catalog_router | `/api/v1/models` |
| namespaces | namespaces_router | `/api/v1/namespaces` |
| namespace_contracts | namespace_contracts_router | `/api/v1/namespace-contracts` |
| organizations | organizations_router | `/api/v1/organizations` |
| provider_catalog | provider_catalog_router | `/api/v1/providers` |
| system_hub | system_hub_router | `/api/v1/system-hub` |
| tunnel | tunnel_router | `/api/v1/tunnel` |
| user_genes | user_genes_router | `/api/v1/user-genes` |
| users | users_router | `/api/v1/users` |
| workspace_live_status | workspace_live_status_router | `/api/v1/workspaces` |
| workspaces | workspaces_router | `/api/v1/workspaces` |

**注意**: `harness_router` 和 `instances_router` 使用相同的 `prefix="/instances"`, 形成 `/api/v1/instances/{id}/interrupt` 等混合端点

### 2.2 Auth (`app/api/v1/auth.py`)

**Router prefix**: `/api/v1/auth`

#### POST `/auth/register` (`auth.py:50-95`)
- **Handler**: `register(body: RegisterRequest, db: DB) -> TokenResponse`
- **Status**: 201 Created
- **处理步骤**:
  1. 查询 `User` WHERE `username == body.username AND deleted_at IS NULL` — 冲突返回 409 ConflictError
  2. `SELECT count(User.id)` 检查是否首个用户 — 首个用户 `is_super_admin = True`
  3. 创建 User 对象 (password 经 `hash_password()` → bcrypt), `db.add(user)`, `await db.flush()`
  4. 调用 `sync_identity_pack(db, user, "system" if first_user else "member")` — 分配身份基因包
  5. `await db.commit()`, `await db.refresh(user)`
  6. 返回 JWT token + user profile
- **无事件发射**
- **软删除相关**: 检查用户名时 filter `deleted_at.is_(None)`

#### POST `/auth/login` (`auth.py:98-116`)
- **Handler**: `login(body: LoginRequest, db: DB) -> TokenResponse`
- **Status**: 200 OK
- **处理步骤**:
  1. 查询 User by username + deleted_at IS NULL
  2. `verify_password(body.password, user.password_hash)` → 失败返回 401 UnauthorizedError
  3. 返回 JWT token + user profile

#### GET `/auth/me` (`auth.py:119-135`)
- **Handler**: `get_me(db: DB, current_user: CurrentUserDep) -> AuthUserOut`
- **处理步骤**:
  1. `db.get(User, current_user.user_id)` + filter deleted_at IS NULL
  2. 调用 `_user_out(db, user)` 组装身份信息 (resolve_user_identity)
  3. 返回 user profile

### 2.3 Entities (`app/api/v1/entities.py`)

**Router prefix**: `/api/v1/entities`

#### GET `/entities` (`entities.py:33-49`)
- List, offset 分页 (默认 limit=50, max 200), 可选 filter `namespace_id`
- 返回 `OffsetPage[EntityOut]`

#### GET `/entities/{entity_id}` (`entities.py:52-69`)
- `db.get(Entity, entity_id)`, 检查 deleted_at → 404

#### POST `/entities` (`entities.py:72-129`)
- **Handler**: `create_entity(body: EntityCreate, db, current_user) -> Entity`
- **Status**: 201 Created
- **处理步骤**:
  1. `resolve_namespace_id(db, body.namespace_id)` — 如果传入的是 slug 则解析为 UUID
  2. 验证 `preset_slug` 存在于 PresetRegistry
  3. 检查 slug 唯一性 (`namespace_id + slug + deleted_at IS NULL`)
  4. 创建 Entity, 调用 `compute_entity_migration_hash(entity)` 设置 hash
  5. `db.add(entity)`, commit, refresh
  6. `await registry.reload(db)` — 刷新预设缓存
- **事件**: 无 (entity CRUD 不发射事件)

#### PATCH `/entities/{entity_id}` (`entities.py:132-172`)
- 部分更新, slug 不可变
- 验证 preset_slug 存在
- 更新后 `registry.reload(db)`

#### DELETE `/entities/{entity_id}` (`entities.py:175-220`)
- 软删除前检查是否有 active Instance 存在 → 409 拒绝
- 调用 `entity.soft_delete()`, commit
- `registry.reload(db)`

### 2.4 Workspaces (`app/api/v1/workspaces.py`)

**Router prefix**: `/api/v1/workspaces`

#### GET `/workspaces` (`workspaces.py:35-51`)
- List, offset 分页, 可选 filter `namespace_id`

#### GET `/workspaces/{workspace_id}` (`workspaces.py:54-71`)
- `db.get(Workspace, workspace_id)`, 检查 deleted_at

#### POST `/workspaces` (`workspaces.py:74-149`)
- **Status**: 201 Created
- **处理步骤** (级联创建):
  1. `resolve_namespace_id(db, body.namespace_id)`
  2. 检查 slug 唯一性
  3. 创建 Workspace → `db.flush()` 获取 ID
  4. 创建 CentralHub(workspace_id=workspace.id)
  5. 创建 CerebellumAgent(central_hub_id=hub.id, name="cerebellum", base_slug="cerebellum-baseclass")
  6. 创建 Vault(workspace_id=workspace.id)
  7. 调用 `ensure_namespace_contract(db, namespace_id, user_id, "owner")` — 确保契印存在
  8. 创建 owner Membership(user_id=creator, posx=0, posy=0, role="owner")
  9. commit, refresh
- **自动创建**: CentralHub + CerebellumAgent + Vault + owner Membership + NamespaceContract

#### PATCH `/workspaces/{workspace_id}` (`workspaces.py:152-196`)
- 允许改 slug, 检查新 slug 唯一性

#### DELETE `/workspaces/{workspace_id}` (`workspaces.py:199-309`)
- **Status**: 204 No Content
- **级联软删除顺序**:
  1. 获取 workspace → 404 检查
  2. 查询所有 active Instance → 逐个 `inst.soft_delete()`
  3. `UPDATE memberships SET deleted_at=func.now()` WHERE workspace_id + deleted_at IS NULL
  4. `UPDATE passages SET deleted_at=func.now(), is_active=False` WHERE workspace_id + deleted_at IS NULL
  5. 查询 CentralHub → 查询其 CerebellumAgent → 逐个 soft_delete
  6. 查询 Vault → 查询 VaultEntry → 逐个 soft_delete
  7. `UPDATE composer_messages SET deleted_at=func.now()` WHERE workspace_id + deleted_at IS NULL
  8. `workspace.soft_delete()`
  9. commit
- **不删除**: Entity, NamespaceContract

#### POST `/workspaces/{workspace_id}/introduce-entity` (`workspaces.py:312-476`)
- **Status**: 201 Created
- **权限**: `require_workspace_role(db, user_id, workspace_id, "editor")`
- **处理步骤**:
  1. 验证 workspace + entity 存在, 验证 entity 与 workspace 同 namespace
  2. 检查 `uq_instances_workspace_entity` 不重复
  3. 确保 entity.migration_hash 已填充
  4. `generate_workspace_path(entity.slug, uuid4())` — 生成 workspace_path
  5. `resolve_instance_agent_config(db, entity)` — 解析 agent_config
  6. 创建 Instance(status=creating, proxy_token=uuid4(), active_hash=entity.migration_hash)
  7. `db.flush()` 获取 instance.id
  8. 扫描 `memberships` 表中已占用的 `(posx, posy)` 坐标
  9. 在 40×40 网格 (步长 120) 中找第一个空闲坐标
  10. 创建 instance Membership(user_id=None, instance_id=instance.id, posx=posy)
  11. emit `instance.created` 事件
  12. commit
  13. **Auto-deploy**: 如果 K8s 可用 → `deploy_existing_instance()` + `asyncio.create_task(execute_deploy_pipeline(ctx))`; 否则 `_transition(status=deploying)`
  14. 返回 `InstanceOutWithToken` (含 `deploy_record_id`)

### 2.5 Instances (`app/api/v1/instances.py`)

**Router prefix**: `/api/v1/instances`

#### GET `/instances` (`instances.py:156-196`)
- List, offset 分页, filters: `entity_id`, `workspace_id`, `status`
- 若提供 workspace_id → 权限检查
- 否则 → 只返回用户有 Membership 的 workspace 中的 Instance
- 每项调用 `_instance_out(instance)` 注入 `display_status` + `in_conversation`

#### GET `/instances/{instance_id}` (`instances.py:199-217`)
- 权限: `require_workspace_role(..., "editor")`
- 返回 `_instance_out(instance)`

#### POST `/instances` (`instances.py:225-332`)
- **Status**: 201 Created
- **处理步骤**: 类似 introduce-entity (验证 entity/workspace → 解析 agent_config → 创建 Instance → 创建 Membership → emit created → commit)

#### PATCH `/instances/{instance_id}` (`instances.py:335-373`)
- 可更新 `runtime_config` 和 `workspace_path`
- IntegrityError → 409 ConflictError (path taken)

#### DELETE `/instances/{instance_id}` (`instances.py:376-437`)
- **处理步骤**:
  1. 如果 status=running → `scale_instance_runtime(instance_id, 0)` → status=pending
  2. status=deleting, emit `instance.deleted`
  3. 查询 instance 的 Membership → `UPDATE ... SET deleted_at=func.now()`
  4. `soft_delete_passages_touching(db, mem_ids)` — 清理关联 Passage
  5. `instance.soft_delete()`, commit
  6. `teardown_instance_namespace(instance_id)` — K8s 清理

#### POST `/instances/{instance_id}/deploy` (`instances.py:501-575`)
- **处理步骤**:
  1. 检查 `_is_k8s_available()`:
     - **无 K8s**: P7 fallback — 直接 DB 状态转换 `_transition(status=deploying)`, emit `instance.deployed`
     - **有 K8s**: `_refresh_instance_agent_config(db, instance)` → `svc_deploy_existing_instance(...)` 创建 DeployRecord → `asyncio.create_task(svc_execute_deploy_pipeline(ctx))` → 返回 DeployRecordOut

#### POST `/instances/{instance_id}/start` (`instances.py:578-597`)
- 状态机: `allowed=[pending, deploying]` → `new_status=running`
- 纯 DB 状态转换, 无 K8s 操作

#### POST `/instances/{instance_id}/restart` (`instances.py:600-687`)
- 权限: `require_workspace_role(..., "operator")`
- 如果 running → `scale_instance_runtime(instance_id, 0)` (K8s scale to 0)
- old_hash = instance.active_hash, instance.status = restarting → deploying
- emit `instance.restarted`, commit
- 启动新的 deploy pipeline

#### POST `/batch-restart` (`instances.py:690-777`)
- 批量重同步: 拒绝 running 实例 → 每个实例 `active_hash = entity.migration_hash`, status=restarting
- emit `instance.batch_restarted`

#### POST `/instances/{instance_id}/stop` (`instances.py:804-823`)
- allowed=[running] → pending, emit `instance.stopped`
- `scale_instance_runtime(instance_id, 0)`

#### POST `/instances/{instance_id}/fail` (`instances.py:826-856`)
- 允许从**任何**当前状态过渡到 failed
- emit `instance.failed`, payload 含 reason

#### GET `/instances/{instance_id}/tunnel-status` (`instances.py:780-801`)
- 返回 `{"instance_id": ..., "connected": bool}` — 检查 Tunnel Hub WebSocket 连接

### 2.6 Harness (`app/api/v1/harness.py`)

**Router prefix**: `/api/v1/instances` (与 instances 共用)

#### POST `/instances/{instance_id}/interrupt` (`harness.py:84-96`)
1. 获取 instance (验证存在)
2. `require_workspace_role(..., "editor")`
3. `supervisor.handle_interrupt(instance_id, db)` — 设置 loop_status=interrupted, emit harness.interrupted + harness.control_sent(action=kill), 从 registry 移除
4. commit + refresh → 返回 InstanceLoopStateOut

#### POST `/instances/{instance_id}/pause` (`harness.py:99-111`)
- `supervisor.handle_pause(instance_id, db)` — loop_status=paused, emit harness.paused

#### POST `/instances/{instance_id}/resume` (`harness.py:114-127`)
- `supervisor.handle_resume(instance_id, db)` — loop_status=running, emit harness.resumed
- `await start_runtime_for(instance_id)` — 启动 agent runtime task

#### GET `/instances/{instance_id}/status` (`harness.py:130-140`)
- 合并 DB loop_state 与内存 supervisor metrics
- 不 commit, 只读

#### POST `/instances/{instance_id}/snapshot` (`harness.py:143-159`)
- `supervisor.capture_snapshot(instance_id, db)` → validate_boulder_snapshot
- 返回 BoulderSnapshotOut(snapshot, continuation_count, captured_at)

### 2.7 Messaging (`app/api/v1/messaging.py`)

**Router prefix**: `/api/v1/messaging`

#### Membership CRUD (`messaging.py:27-306`)
- **GET `/memberships`**: list, filter by workspace_id + kind (user/instance), enriched with entity_slug/username
- **GET `/memberships/{id}`**: single get
- **POST `/memberships`**: create or reactivate (undelete existing soft-deleted), auto-call `ensure_namespace_contract` for user memberships, IntegrityError → position_taken
- **PATCH `/memberships/{id}`**: 部分更新, 晋升 owner 需当前用户已是 owner
- **DELETE `/memberships/{id}`**: 最后 owner 不能删 (409), 如果 membership 属于 Lost One (instance_id set) → 软删除 Instance + sibling seats + 清理 passage → teardown K8s

#### Passage CRUD (`messaging.py:319-504`)
- `normalize_endpoints(from, to)` 确保 lexicographic 排序
- **POST `/passages`**: `check_acyclic(db, workspace_id, from_id, to_id)` → 有环则 409
- 创建前检查已存在 (支持 reactivate), 创建时用 `with_for_update()` 锁两端 membership
- `uq_passages_active_edge` 保证唯一性

#### POST `/messages` (`messaging.py:517-549`)
- **Handler**: `send_message(body: MessageSend, db, current_user) -> MessageSendResult`
- **处理步骤**:
  1. `parse_turn(body.turn_text)` → Turn (directives + general_text)
  2. `route_turn(session, raw_text, workspace_id, from_user_id)` → list[DirectiveResult]
  3. 返回 MessageSendResult(directives, general_text, results)

#### POST `/meetings` — **STUB**: 返回 501 Not Implemented

#### POST `/scheduled-tasks` — **STUB**: 返回 501 Not Implemented

### 2.8 CentralHub (`app/api/v1/central_hubs.py`)

**Router prefix**: `/api/v1/central-hubs`

#### CentralHub 本身
- **GET `/{workspace_id}`** (`central_hubs.py:169-180`): `_get_or_create_central_hub(db, workspace_id)` — lazy create, 同时 ensure Vault 存在, commit+refresh. 权限: viewer
- **PATCH `/{workspace_id}`** (`central_hubs.py:183-197`): 部分更新 content/manual_notes. 权限: editor

#### FornixFile (虚拟文件系统)
- **GET `/{workspace_id}/files`** (`central_hubs.py:205-225`): 列表, filter by parent_path, 权限: viewer
- **GET `/{workspace_id}/files/{file_id}`** (`central_hubs.py:228-251`): 单文件获取, 权限: viewer
- **POST `/{workspace_id}/files`** (`central_hubs.py:259-342`): 创建文件/目录, `_validate_parent_directory()` 验证父目录存在, 目录不可有 content_type/file_size, 去重检查, emit `fornix.file_created`. 权限: editor
- **PATCH `/{workspace_id}/files/{file_id}`** (`central_hubs.py:345-390`): 重命名/移动, 验证新 parent_path, emit `fornix.file_updated`. 权限: editor
- **DELETE `/{workspace_id}/files/{file_id}`** (`central_hubs.py:393-439`): 目录非空拒绝删除 (409), soft_delete. 权限: editor

#### Vault
- **GET `/{workspace_id}/vault`** (`central_hubs.py:447-457`): `_get_or_create_vault()` lazy-create. 权限: viewer
- **GET `/{workspace_id}/vault/entries`** (`central_hubs.py:460-481`): 列表, filter by source_type. 权限: viewer
- **POST `/{workspace_id}/files/{file_id}/archive`** (`central_hubs.py:484-561`): 归档文件到 Vault → 创建 VaultEntry(source_type="fornix_file", source_ref=file_id, archived_key=storage_key) → soft_delete 原文件 → emit `fornix.file_archived`. 权限: editor

#### FrontalLobe Kanban
- CRUD on `/{workspace_id}/frontal-lobe/kanbans`: status=todo/in_progress/done/blocked, position 自动管理

#### Brainstem Schedule
- CRUD on `/{workspace_id}/brainstem/schedules`: cron_expr + action_payload JSONB

#### Cerebellum
- **GET `/{workspace_id}/cerebellum`** (`central_hubs.py:816`): `_get_cerebellum()` lazy-create (base_slug="cerebellum-baseclass", loop_status="idle"). 权限: viewer
- **PATCH `/{workspace_id}/cerebellum`** (`central_hubs.py:829`): 更新 system_prompt, provider_id, model, installed_genes. 权限: editor
- **POST `/{workspace_id}/cerebellum/restart`** (`central_hubs.py:845`): loop_status = restarting → idle, heartbeat_at = now. 权限: operator

### 2.9 Memory (`app/api/v1/memory.py`)

**Router prefix**: `/api/v1/memory`

#### GET `/memory/entries` (`memory.py:43-97`)
- **游标分页** (CursorPage): base64-encoded `(created_at, id)` compound cursor
- 参数: entity_id (必填), kind, key, limit (max 200), cursor
- key 精确匹配时 → 返回最多 1 条 (exact match lookup)
- ASC 排序 by created_at

#### POST `/memory/entries` (`memory.py:100-129`)
- **Status**: 201 Created
- Body: entity_id, kind, key, content, source_instance_id
- 验证 Entity 存在 (404)
- 创建 Memory → emit `memory.entry_appended` → commit → refresh

### 2.10 Events (`app/api/v1/events.py`)

**Router prefix**: `/api/v1/events`

#### GET `/events` (`events.py:60-120`)
- **游标分页** (CursorPage): base64 `(created_at, id)` compound cursor, **DESC 排序** (newest-first)
- SQL: `tuple_(Event.created_at, Event.id) < tuple_(decoded_ts, decoded_id)` (PostgreSQL lexicographic tuple comparison)
- 6 个可选 filter: type_prefix (LIKE), resource_type, resource_id, request_id, since, until
- **不使用 soft delete filter** — Event 表永不删除
- Fetch limit+1 rows to detect next page without second query

### 2.11 Composer (`app/api/v1/composer.py`)

**Router prefix**: 无固定 prefix (直接挂载在 `/workspaces/{workspace_id}/` 下)

#### GET `/workspaces/{workspace_id}/mention-candidates` (`composer.py:29-96`)
- 返回当前用户在 workspace 中 Passage 邻居的 Lost One 列表
- 通过 `neighbor_membership_ids(db, workspace_id, sender.id)` 查找有 active Passage 的邻居
- 过滤: instance_id IS NOT NULL (只返回 instance, 不返回 user)
- 返回 entity_id, slug, name, preset_slug, instance_id, membership_id, instance_status, connected, mentionable

#### GET `/workspaces/{workspace_id}/composer/messages` (`composer.py:99-127`)
- 读取 ComposerMessage 列表 (通过 `list_composer_messages()`)
- 通过 `enrich_composer_message_items()` 补充 entity/instance 信息
- 支持 instance_id scope (Lost One 专属视图)

#### GET `/workspaces/{workspace_id}/composer/stream` (`composer.py:130-185`)
- **SSE stream**: 实时 token stream for Composer turn
- 参数: turn_id
- Phase 1: replay `state.history` 中的所有 frame
- Phase 2: 循环 await `state.queue.get()` (30s timeout, 超时发 ping)
- SSE event names: message, `chat_response_chunk`, `chat_response_done`, `chat_response_error`, ping
- Headers: `Cache-Control: no-cache`, `Connection: keep-alive`, `X-Accel-Buffering: no`

### 2.12 Deploy (`app/api/v1/deploy.py`)

**Router prefix**: `/api/v1/deploy`

#### GET `/deploy/deploy-progress/{record_id}` (`deploy.py:53-77`)
- **SSE stream**: 订阅 `event_bus.subscribe("deploy_progress")` channel
- 过滤 payload.record_id 匹配的 event
- 检测 `await request.is_disconnected()` 后关闭

#### GET `/deploy/deploy-progress/{record_id}/snapshot` (`deploy.py:80-102`)
- 同步返回 DeployRecord 当前持久化状态
- 字段: id, instance_id, revision, action, status, image_version, started_at, finished_at, message

#### POST `/deploy/deploy-cancel/{record_id}` (`deploy.py:105-125`)
- 懒加载 `cancel_deploy()` → 取消 pipeline task, 标记 DeployRecord.status = cancelled
- 返回 record_id, namespace, status

### 2.13 Tunnel (`app/api/v1/tunnel.py`)

**端点**: `WebSocket /api/v1/tunnel/connect` (`tunnel.py:26-111`)

**认证流程** (时序):
1. Accept WebSocket → wait `AUTH_TIMEOUT_S` for first JSON message
2. 验证 msg.type == "auth" → 否则 close with code 4002
3. 提取 instance_id + proxy_token → `_verify_proxy_token()` 查 DB 比对 Instance.proxy_token
4. 认证失败 → close with code 4003 (invalid_credentials)
5. 认证成功 → `tunnel_hub.register(instance_id, websocket)` → send AUTH_OK

**主循环**: 接收 JSON → `TunnelMessage.from_dict()` → PONG 忽略 → 其他 → `ingest_host_frame(instance_id, inbound)` → disconnect 时 unregister

**心跳**: `_ping_loop()` 每 `PING_INTERVAL_S` 秒发送 PING via `tunnel_hub.send()`

### 2.14 Learning (`app/api/v1/learning.py`)

**Router prefix**: `/api/v1/learning`

#### GET `/learning/capability-market` (`learning.py:110-132`)
- List L1 capability market entries, filters: type, tag, created_via

#### GET `/learning/memories/{entity_id}/summary` (`learning.py:140-239`)
- 权限: viewer in entity's workspace
- 聚合 Memory by kind → AggregatedMemoryCount (experience/lesson/decision/problem + total)
- 返回 sample_lessons (前 5 条 lesson content), sample_keys_by_kind (每种 kind 前 5 个 key)

#### POST `/learning/entities/{entity_id}/distill` (`learning.py:247-353`)
- 权限: editor
- 调用 `AggregatingDistiller().distill()` → 创建 BaseClass (slug=distill_result.new_preset_slug) → emit learning.distillation_completed → 201

#### GET `/learning/presets/{preset_id}` (`learning.py:361-395`)
- 获取已蒸馏 BaseClass 的 manifest preview

#### POST `/learning/instances/{instance_id}/reap` (`learning.py:429-567`)
- Memory → Capability: 查询 instance+entity 的 Memory → 每条生成 kebab-case capability name → snapshot_only 则预览 → 否则写入 capability_market (idempotent by name) + 写入 instance.runtime_config["reaped_capabilities"]

#### POST `/learning/entities/{entity_id}/promote` (`learning.py:574-792`)
- Instance cap → Entity shared
- mode=update: 合并 reaped caps 到 entity.capabilities → 更新 migration_hash
- mode=fork: 创建新 Entity (copy from source) → 写入 merged caps

#### POST `/learning/entities/{entity_id}/transmute` (`learning.py:800-910`)
- Entity → BaseClass: 从 entity 的 capabilities + system_prompt 构造 manifest → 创建 BaseClass

#### POST `/learning/capabilities/combine` (`learning.py:918-1021`)
- N Capabilities → 1 Gene (AiGene): 验证所有 capability names 存在 → 构造 manifest → 创建 AiGene

### 2.15 Organizations (`app/api/v1/organizations.py`)

**Router prefix**: `/api/v1/organizations`

- **GET/PATCH `/default`**: 获取/更新 default Organization (slug="default")
- **CRUD `/default/providers`**: OrganizationProvider 管理, 支持 catalog 和 custom origin
- **POST `/default/providers/{id}/test`**: 通过 `build_llm_client_from_org_provider()` 发 "ping" 请求测试连通性, 记录 last_test_status/detail
- **POST `/default/providers/{id}/set-default`**: 设置 system_hub / cerebellum / base_class 的默认 provider+model
- **GET/PATCH `/default/system-hub`**: System hub provider+model 配置
- **GET/PATCH `/default/cerebellum-defaults`**: Cerebellum 默认 provider+model

### 2.16 其余路由

| 路由 | 路径前缀 | 功能 |
|---|---|---|
| **account** | `/account` | 账户管理 |
| **ai_genes** | `/ai-genes` | AiGene CRUD |
| **base_classes** | `/base-classes` | BaseClass CRUD |
| **namespace_contracts** | `/namespace-contracts` | 契印 CRUD |
| **namespaces** | `/namespaces` | Namespace CRUD |
| **users** | `/users` | User CRUD |
| **user_genes** | `/user-genes` | UserGene CRUD |
| **workspace_live_status** | 挂载在 workspaces 下 | Live status 聚合端点 (GlowColor 查询) |
| **system_hub** | `/system-hub` | System hub 配置 |
| **model_catalog** | `/models` | 模型目录 (models.dev 缓存, 600s TTL) |
| **provider_catalog** | `/providers` | 供应商目录 |
| **internal** | `/internal` | 内部 API (含 workspace/create-full 一键创建端点)

---

## 三、核心模块实现详解

### 3.1 配置系统 (`app/core/config.py`)

**类**: `Settings(BaseSettings)` (`config.py:10`)
- 从 `.env` 加载, extra="ignore"
- 配置项 (`config.py:22-50`):
  - `DATABASE_URL: str = ""`
  - `DB_POOL_SIZE: int = 5`, `DB_MAX_OVERFLOW: int = 10`
  - `JWT_SECRET: str = ""`, `ENCRYPTION_KEY: str = ""`
  - `ENV: str = "dev"` (dev 暴露 error-test 端点和 traceback)
  - `LOG_LEVEL: str = "INFO"`
  - `CORS_ALLOWED_ORIGINS: list[str] = ["*"]`
- **单例**: `settings = Settings()` (`config.py:52`)

### 3.2 数据库引擎 (`app/core/db.py`)

- 懒加载 async engine (`get_engine()`, `db.py:16`)
- `async_sessionmaker` with `expire_on_commit=False` (`db.py:29`)
- `Base` = `DeclarativeBase` (`db.py:12`)
- 全局变量: `_engine`, `_session_factory` 模块级单例

### 3.3 错误体系 (`app/core/errors.py`)

**类层次**:
```
EyotError(Exception) — status_code=500
├── NotFoundError — 404
├── ValidationError — 422
├── UnauthorizedError — 401
├── ForbiddenError — 403
├── ConflictError — 409
└── InternalError — 500
```

每个错误构造器签名: `(error_code, message_key, message, details=None)`

`error_response(exc)` (`errors.py:121`): 序列化为 `{error_code, message_key, message, details}` JSONResponse, request_id 由 app.main 的 exception handler 注入

### 3.4 JWT 与密码 (`app/core/security.py`)

- `create_access_token(user_id, is_super_admin, secret, exp_hours=24)` (`security.py:17`): HS256 JWT, payload: `{sub, is_super_admin, exp}`
- `decode_token(token, secret)` (`security.py:40`): `jwt.decode(token, secret, algorithms=["HS256"])`
- `hash_password(plain)` (`security.py:53`): bcrypt hash
- `verify_password(plain, hashed)` (`security.py:58`): bcrypt check

### 3.5 Glow 映射 (`app/core/glow.py`)

**类**:
- `GlowIntensity(str, Enum)` (`glow.py:8`): static, weak, low, medium, strong
- `GlowColor(color, intensity)` (`glow.py:19`): frozen dataclass

**映射表** (`glow.py:27-44`):

| loop_status | 颜色 | 强度 |
|---|---|---|
| running | #10b981 | strong |
| idle | #eab308 | medium |
| paused | #94a3b8 | weak |
| interrupted | #ef4444 | medium |
| completed | #3b82f6 | low |
| failed | #dc2626 | strong |
| unknown | #94a3b8 | weak (default) |

| avatar_display_status | 颜色 | 强度 |
|---|---|---|
| busy | #10b981 | strong |
| idle | #eab308 | medium |
| stopped | #94a3b8 | weak |
| starting | #3b82f6 | medium |
| restarting | #f59e0b | medium |
| deleting | #94a3b8 | weak |
| start_failed | #dc2626 | strong |

`user_membership_glow()` (`glow.py:57`): 固定 `#4f46e5` / medium

### 3.6 Directive Router (`app/core/directive_router.py`)

**函数**: `route_turn(session, raw_text, workspace_id, from_user_id) -> list[DirectiveResult]` (`directive_router.py:30`)

**完整处理链**:
1. `parse_turn(raw_text)` → 解析为 Turn (directives + general_text)
2. 查找 sender Membership (`user_id + workspace_id + deleted_at IS NULL`) → 无则返回 `[]`
3. 对每个 directive:
   a. **Control command 分支** (`directive_router.py:67`): `is_control_command(directive.cmd)` → `_route_control_directive()` — 查找 @target Entity 的 Instance, 调用 `supervisor.handle_interrupt/pause/resume`
   b. **Learning command 分支** (`directive_router.py:81`): `is_learning_command(directive.cmd)` → `_route_learning_directive()` — 查找 @target Entity → `AggregatingDistiller().distill()` → 创建 BaseClass → emit learning.distillation_completed
   c. **普通 directive**: 若 target 是 intern → `handle_intern_invocation()` (auto-create Instance)
   d. `route_message()` → message_router 投递
   e. 成功投递后 → `trigger_on_mention()` (emit messaging.activation_triggered)

**4 族命令路由优先级** (按 directive_router.py 实际执行顺序):

| 优先级 | 命令族 | 检查方式 | 路由目标 |
|---|---|---|---|
| 1 | CONTROL | `is_control_command(cmd)` | Harness Supervisor |
| 2 | LEARNING | `is_learning_command(cmd)` | AggregatingDistiller |
| 3 | GLOBAL + PER-PRESET | 其余全部 | Message corridor (route_message) |

### 3.7 Slash Parser (`app/core/slash_parser.py`)

**函数**: `parse_turn(raw_text: str) -> Turn` (`slash_parser.py:148`)

**语法规则**:
- `<turn> := <directive>+`
- `<directive> := [@target] [/cmd] [args] [@scope:path]`
- `<scope> := workspace | fornix | vault | memory`
- 支持多行, 每行一个 directive

**扩展能力** (`slash_parser.py:47`): `expand_inline_chat_mentions(raw)` — 无 `/cmd` 但有多个 `@slug` → 拆分为多个 Directive (每个 @slug 一个), 剩余文本作为 args

**特殊处理**: 无 `/cmd` 但有 `@target` → 生成空 cmd 的 Directive (chat mention), cmd="" 

### 3.8 Message Router (`app/core/message_router.py`)

**函数**: `route_message(session, from_membership_id, workspace_id, directive, general_text) -> list[MessageDeliveryResult]` (`message_router.py:114`)

**处理链**:
1. 若 directive.target_entity is None → 返回 `[]`
2. 查找 Entity by slug → not found → reason="entity_not_found"
3. 查找该 Entity 在 workspace 中的 active Instance (running/pending/creating/deploying) → 无 → reason="no_active_instance"
4. 对每个 Instance:
   a. 查找 to_membership → 无 → **若 sender 是 user**: `_route_to_cerebellum()` (写 composer message + stub 回复); **若 non-user**: emit delivery_blocked
   b. `find_active_passage_between(session, workspace_id, from_membership_id, to_membership.id)` → 无 passage → 同 a
   c. 有 passage → emit `messaging.message_sent` → `schedule_user_turn()` → 返回 delivered=True

**Cerebellum 路由** (`message_router.py:52`):
- 写两条 ComposerMessage: 用户消息 + system stub 回复
- emit `messaging.delivery_blocked` (reason=routed_to_cerebellum)
- 返回 delivered=False

### 3.9 Distillation Engine (`app/core/distillation.py`)

**Protocol**: `DistillationEngine` (`distillation.py:94`): `async distill(entity_id, *, request, session) -> DistillResult`

**AggregatingDistiller** (`distillation.py:143`): 默认启发式实现

**算法** (`distill()` 方法, `distillation.py:163`):
1. `session.get(Entity, entity_id)` — 不存在则抛 DistillationError
2. 查询 Memory WHERE `entity_id + deleted_at IS NULL`, 可选 kind filter
3. 无 entries → DistillationError("No memory entries for distillation")
4. 按 MemoryKind 聚合计数 → AggregatedMemoryCount
5. 从 lesson/decision entries 提取 kebab-case key → commands (去重, max 10)
6. 最长 lesson content (≥50 chars) → truncate 200 chars → prompt
7. Key prefix (split on `-`) 去重 → skills
8. 从 source preset manifest 继承 model 或 "tbd"
9. Slug: `{source_preset_slug or 'base'}-skill-{target_skill_slug}`
10. 返回 DistillResult (不写 DB)

**LLMDistiller** (`distillation.py:291`): LLM 版本
- 接受 pre-fetched memories 或自行查询 DB
- 构造 prompt → call `llm_client.complete()` → 解析 JSON
- 失败时 fallback 到 `_heuristic_manifest()` (同 AggregatingDistiller 逻辑)
- Max 20 memories (token budget)

### 3.10 Harness Supervisor (`app/core/harness_supervisor.py`)

**类**: `HarnessSupervisor` — 进程单例 (`harness_supervisor.py:49`)

**状态**:
- `_registry: dict[str, InstanceLoopMetrics]` — instance_id → {continuation_count, token_estimate, wall_clock_started, last_checkpoint_at}
- `_runtime_tasks: dict[str, asyncio.Task]` — instance_id → 运行中的 agent task

**关键方法**:
- `start()` (`harness_supervisor.py:56`): 注册 `harness.*` event handler
- `rehydrate(session)` (`harness_supervisor.py:60`): 从 DB 恢复所有 `loop_status=running` 的 Instance 到 registry
- `shutdown()` (`harness_supervisor.py:78`): cancel 所有 runtime tasks
- `handle_interrupt(instance_id, session)` (`harness_supervisor.py:150`): loop_status=interrupted → emit harness.interrupted + harness.control_sent(action=kill) → pop registry
- `handle_pause(instance_id, session)` (`harness_supervisor.py:167`): loop_status=paused → emit harness.paused
- `handle_resume(instance_id, session)` (`harness_supervisor.py:172`): loop_status=running → emit harness.resumed
- `capture_snapshot(instance_id, session)` (`harness_supervisor.py:177`): read boulder_snapshot → validate → 返回 (snapshot, continuation_count, captured_at)
- `_check_breakers(instance_id, session)` (`harness_supervisor.py:110`): 加载 breaker config → `HarnessBreakers.check_breakers()` → trip 则 pop registry

**事件处理**: `_on_harness_event()` (`harness_supervisor.py:93`) 分派到:
- `harness.loop_started` → `handle_loop_started()`
- `harness.checkpoint` → `handle_checkpoint()` + `handle_checkpoint_writes()`
- `harness.continuation_injected` → `handle_continuation_injected()`
- `harness.loop_stopped` → `handle_loop_stopped()`

### 3.11 断路器 (`app/core/harness_breakers.py`)

**类**: `HarnessBreakers` (`harness_breakers.py:76`)

**4 个断路器检查** (`check_breakers()`, `harness_breakers.py:106`):
1. `continuation_count >= max_continuations` → trip "max_continuations"
2. `token_estimate >= max_token_estimate` → trip "token_budget"
3. `wall_clock_elapsed >= max_wall_clock_seconds` → trip "wall_clock" (需 wall_clock_started_at 不为 None)
4. `idle_time >= idle_timeout_seconds` → trip "idle_timeout" (需 last_checkpoint_at 不为 None)

**trip_breaker()** (`harness_breakers.py:32`):
- 打开**独立** session
- 依次 emit 三个事件: `harness.breaker_tripped` → `harness.loop_stopped` → `harness.control_sent` (action=kill)
- 独立 commit — **不共享调用者事务**

### 3.12 Preset Registry (`app/core/preset_registry.py`)

**类**: `PresetRegistry` — 模块级单例 `registry` (`preset_registry.py:169`)

**功能**:
- `load(session)`: SELECT all active BaseClass → `_cache: dict[str, BaseClass]` by slug
- `reload(session)`: 同 load (原子替换)
- `get(slug) -> BaseClass | None`
- `get_commands/get_tools/get_skills(slug) -> list[str]`: 从 manifest 中提取
- `list_presets() -> list[BaseClass]`

**4 族命令常量**:

| 族 | 常量 | 命令列表 |
|---|---|---|
| GLOBAL | `GLOBAL_COMMANDS` (`preset_registry.py:37`) | /read, /list, /write, /archive |
| CONTROL | `CONTROL_COMMANDS` (`preset_registry.py:43`) | /interrupt, /pause, /resume, /status, /snapshot |
| LEARNING | `LEARNING_COMMANDS` (`preset_registry.py:65`) | /distill, /consolidate, /reflect |
| PER-PRESET | manifest.commands | 每个 BaseClass 自定义 |

### 3.13 Overlay 解析 (`app/core/overlay.py`)

**函数**: `resolve_entity_config(entity, base_manifest) -> dict` (`overlay.py:97`)
- BaseClass 提供静态模板 (provider_config, default_model, commands, tools, system_prompt)
- Entity.system_prompt 非 NULL 时覆盖 BaseClass 的 system_prompt
- Capabilities / genes: **Entity-only**, 不与 BaseClass 合并
- 输出包含: system_prompt, default_model, commands, tools, default_capabilities, default_gene_refs, entity_slug, entity_name, entity_role_prompt

**函数**: `resolve_instance_agent_config(db, entity) -> dict` (`overlay.py:142`)
- 加载 entity.preset_slug 对应的 BaseClass
- 调用 `resolve_entity_config()` 组装
- 额外注入 baseclass_slug, baseclass_name

### 3.14 事件系统 (`app/core/events.py`)

**emit()** (`events.py:60`):
1. 创建 Event ORM 对象
2. `session.add(event)`, `await session.flush()` — 将 event 写入 DB (但**不 commit**)
3. 对已注册 handler: `fnmatch.fnmatchcase(event_type, pattern)` 匹配
4. 每个 handler 在独立 try/except 中执行 — 异常被 swallowed (best-effort)
5. 返回 persisted Event

**register_handler(pattern, handler)** (`events.py:39`): 注册 fnmatch pattern → async handler

### 3.15 权限系统 (`app/core/permissions.py`)

**require_workspace_role(session, user_id, workspace_id, min_role) -> Membership** (`permissions.py:23`):
- 查询 user 在 workspace 中的 Membership (active)
- 无 membership → 403 ForbiddenError
- 角色层级: viewer=0 < editor=1 < operator=2 < owner=3
- 角色不足 → 403 ForbiddenError

**require_super_admin(current_user)** (`permissions.py:71`):
- 检查 `current_user.is_super_admin` → 非 admin 抛 403

### 3.16 Migration Hash (`app/core/migration_hash.py`)

**compute_migration_hash(capabilities, prompt_snapshot) -> str** (`migration_hash.py:65`):
1. 规范化 capabilities (JSON sort keys 排序)
2. `capabilities_json = json.dumps(normalized, separators=(",", ":"))`
3. `prompt_digest = sha256(prompt_snapshot or "")`
4. `payload = f"{capabilities_json}:{prompt_digest}"`
5. `sha256(payload) → hex digest`

**compute_entity_migration_hash(entity) -> str** (`migration_hash.py:91`): 从 entity.capabilities + entity.system_prompt 计算

### 3.17 激活系统 (`app/core/activation.py`)

- `schedule_daily_report_sync(task_queue)` (`activation.py:113`): 注册并 enqueue daily sync task, 24h 间隔, flag-based anti-duplicate
- `trigger_on_mention(session, entity_id, workspace_id)` (`activation.py:134`): emit messaging.activation_triggered (trigger=on_mention)
- `handle_intern_invocation(session, entity_slug, workspace_id)` (`activation.py:162`): 为 intern entity 自动创建 Instance (status=creating, 含 proxy_token 和 workspace_path), 若已有 running instance 则复用

### 3.18 部署服务 (`app/services/deploy_service.py`)

**9 步 K8s pipeline** (`_build_agent_bundle` + pipeline 函数, `deploy_service.py:150+`):

1. **ensure_namespace**: 确保 K8s namespace 存在
2. **configmap**: `build_configmap()` — agent config (pi env JSON + runtime_config)
3. **env secret**: `build_env_secret()` — API keys, provider config
4. **pvc**: `build_pvc()` — 持久卷声明
5. **deployment**: `build_deployment()` — K8s Deployment 资源
6. **service**: `build_service()` — K8s Service
7. **network_policy**: `build_network_policy()` — 网络策略
8. **healthz_watch**: 轮询 pod ready replicas, max 300s timeout
9. **status_update**: DeployRecord.status = success/failed, Instance.status = running

**SSE Progress**: 通过 `event_bus` 推送每步状态, SSE 端点 `GET /api/v1/deploy/deploy-progress/{record_id}`

**函数结构**:
- `deploy_existing_instance(instance_id, image_version, triggered_by, db)` → (record_id, DeployContext): 创建 DeployRecord
- `execute_deploy_pipeline(ctx)`: 9 步执行 + progress 推送
- `scale_instance_runtime(instance_id, replicas)`: 缩放 K8s Deployment replicas
- `teardown_instance_namespace(instance_id)`: 删除 K8s 资源

### 3.19 关键模块补充

| 模块 | 文件 | 功能 |
|---|---|---|
| `prompt_compose` | `prompt_compose.py` | 构建 system prompt, 合并 world hub 上下文 |
| `topology` | `topology.py` | `check_acyclic()` — BFS/DFS 环检测 |
| `topology_cleanup` | `topology_cleanup.py` | `soft_delete_passages_touching()` — 批量清理关联 Passage |
| `passages` | `passages.py` | `normalize_endpoints()`, `find_active_passage_between()` |
| `todo_enforcer` | `todo_enforcer.py` | `validate_boulder_snapshot()` |
| `queue` | `queue.py` | `InMemoryTaskQueue` — 基于 asyncio 的延迟任务队列 |
| `workspace` | `workspace.py` | `generate_workspace_path()` |
| `tenant` | `tenant.py` | `resolve_namespace_id()` |
| `identity` | `identity.py` | `resolve_user_identity()`, `sync_identity_pack()` |
| `namespace_contract` | `namespace_contract.py` | `ensure_namespace_contract()` |
| `avatar_status` | `avatar_status.py` | `compute_avatar_display_status()` |
| `composer_turns` | `composer_turns.py` | `instance_has_active_turn()`, `schedule_user_turn()` |
| `composer_transcript` | `composer_transcript.py` | `append_composer_message()` |
| `openapi` | `openapi.py` | `add_error_responses()` — 注册 OpenAPI 错误响应 |
| `pagination` | `pagination.py` | `OffsetPage`, `paginate_offset()` |

---

## 四、模型间关系图

### 关系链路 (核心路径)

```
Organization (1) ──→ (N) Namespace
Organization (1) ──→ (N) OrganizationProvider

Namespace (1) ──→ (N) Workspace
Namespace (1) ──→ (N) Entity
Namespace (1) ──→ (N) NamespaceContract (← User)

Entity (1) ──→ (N) Instance
Entity (1) ──→ (N) Memory (append-only)
Entity.preset_slug ──→ BaseClass.slug (soft ref)

Workspace (1) ──→ (1) CentralHub
Workspace (1) ──→ (1) Vault
Workspace (1) ──→ (N) Membership (XOR: user_id ∨ instance_id)
Workspace (1) ──→ (N) Passage (Membership↔Membership edge)

Instance (1) ──→ (1) InstanceLoopState
Instance (1) ──→ (N) InstanceProviderConfig
Instance (1) ──→ (N) DeployRecord

CentralHub (1) ──→ (1) CerebellumAgent
CentralHub (1) ──→ (N) FrontalLobeKanban
CentralHub (1) ──→ (N) BrainstemSchedule
CentralHub (1) ──→ (N) FornixFile

Vault (1) ──→ (N) VaultEntry

BaseClass (1) ──→ (N) BaseClassAiGene ←── (N) AiGene
BaseClass (1) ──→ (1) BaseClassProviderDefault

CapabilityMarketEntry ←── User.created_by_user_id
```

---

## 五、Alembic 迁移覆盖

迁移文件位于 `eyot-backend/alembic/versions/`。

根据模型总数 (20 个表结构) 与现有迁移文件,覆盖状态:

| 模型 | 表名 | 有对应迁移? |
|---|---|---|
| User | users | 是 |
| Organization | organizations | 是 |
| Namespace | namespaces | 是 |
| NamespaceContract | namespace_contracts | 是 |
| Entity | entities | 是 |
| BaseClass | base_classes | 是 |
| BaseClassProviderDefault | base_class_provider_defaults | 是 |
| AiGene | ai_genes | 是 |
| BaseClassAiGene | base_class_ai_genes | 是 |
| UserGene | user_genes | 是 |
| UserUserGene | user_user_genes | 是 |
| Workspace | workspaces | 是 |
| Membership | memberships | 是 (含 XOR CHECK + 3 partial unique index) |
| Passage | passages | 是 (含 CHECK + partial unique) |
| Instance | instances | 是 |
| InstanceLoopState | instance_loop_states | 是 |
| InstanceProviderConfig | instance_provider_configs | 是 |
| Memory | memories | 是 |
| DeployRecord | deploy_records | 是 |
| ComposerMessage | composer_messages | 是 |
| OrganizationProvider | organization_providers | 是 (含 2 partial unique index) |
| CapabilityMarketEntry | capability_market | 是 |
| CentralHub | central_hubs | 是 |
| FornixFile | fornix_files | 是 (含 XOR CHECK) |
| Vault | vaults | 是 |
| VaultEntry | vault_entries | 是 |
| FrontalLobeKanban | frontal_lobe_kanbans | 是 |
| BrainstemSchedule | brainstem_schedules | 是 |
| CerebellumAgent | cerebellum_agents | 是 |
| Event | events | 是 |

所有模型均在 Alembic 迁移中有对应。

---

## 六、部署架构

### 部署脚本: `scripts/deploy-to-orbstack.sh`

- 检查 `kubectl config current-context` = `orbstack`
- 创建 eyot namespace (若不存在)
- 部署 postgres (Deployment + PVC 10Gi + Service)
- 应用 backend ConfigMap + Secret
- 部署 backend + portal Deployment 和 Service
- 等待 pods Ready

### K8s 资源

| 资源 | 内容 |
|---|---|
| **ConfigMap** | eyot-backend-config: DATABASE_URL, JWT_SECRET, ENCRYPTION_KEY 等 |
| **Secret** | eyot-postgres-secret: POSTGRES_USER/PASSWORD/DB |
| **PVC** | eyot-postgres-data: 10Gi, local-path |
| **NetworkPolicy** | 限制 pod 间通信 |
| **Backend Deployment** | uvicorn app.main:app, port 4510 |
| **Portal Deployment** | nginx serve static, proxy /api/v1 → backend:4510 |
| **Backend Service** | ClusterIP, port 4510 |
| **Portal Service** | NodePort |

---

## 七、前端实现详解

### 7.1 路由系统 (`eyot-portal/src/router/index.tsx`)

**框架**: react-router v7, `createBrowserRouter`

**路由表** (`router/index.tsx:17-55`):

| 路径 | 组件 | 布局 |
|---|---|---|
| `/` | RootRedirect | — (重定向: token→/namespaces, 否则→/login) |
| `/login` | LoginPage | 无壳 |
| `/403` | ForbiddenPage | 无壳 |
| `/workspaces/:id` | WorkspaceIdePage | 无壳 (自带 IDE 布局) |
| `/namespaces` | NamespacesPage | AppShell 子路由 |
| `/base-classes/:slug` | BaseClassDetailPage | AppShell 子路由 |
| `/organization` | OrganizationPage | AppShell 子路由 |
| `/account` | AccountPage | AppShell 子路由 |

- **AppShell** (`components/AppShell.tsx:79`): 侧栏导航 + `<Outlet />` 布局, VSCode 风格
- 登录检查: if token is null → redirect to `/login`

### 7.2 Session Store (`eyot-portal/src/stores/session.ts`)

**库**: Zustand + `persist` middleware

**State** (`session.ts:7-12`):
```typescript
{
  token: string | null;       // JWT access token
  user: CurrentUser | null;   // 当前用户信息
  setToken(token, user?);     // 设置 token + user
  clearToken();               // 清除 token + user
}
```

**持久化**: localStorage key `"eyot.session"`, 只持久化 `token` 和 `user`

### 7.3 API 客户端 (`eyot-portal/src/lib/api.ts`)

**函数**: `api<T>(path: string, init?: RequestInit) -> Promise<T>` (`api.ts:27`)

**功能**:
- 自动注入 `Authorization: Bearer {token}` header
- 自动设置 `Content-Type: application/json` (当 body 是 string 时)
- 基础 URL: `VITE_API_BASE` env var 或 `/api/v1`
- **错误处理**: 401 → `clearToken()` + redirect `/login`; 403 → redirect `/403` (含 missing/gene/from 参数)
- 204 → 返回 `undefined`
- 其他错误 → 抛 `ApiError(status, payload)`

**类型系统** (`eyot-portal/src/lib/types.ts`):
- 核心类型: Workspace, Namespace, Entity, Instance (7 种 status), InstanceLoopState, Membership (XOR user_id/instance_id), Passage, MemoryEntry (4 种 MemoryKind), Event, BaseClass, AiGene, Capability
- 前端特有: TopologyNode (含 glowColor/intensity/displayStatus), LiveStatusItem, AvatarDisplayStatus (busy/idle/stopped/starting/restarting/deleting/start_failed)
- 学习系统: MemorySummaryOut, DistillRequest/ResultOut, PromoteResult, TransmuteResult, ReapResult, CombineResult

### 7.4 关键页面

#### WorkspaceIdePage (`pages/WorkspaceIdePage.tsx`)

**路由**: `/workspaces/:id`  
**布局**: 全屏 IDE, 左侧 Topology 画布 + 右侧 Composer 面板 + 底部 StatusBar

**State** (`WorkspaceIdePage.tsx:78-93`):
- `workspace`, `memberships`, `instances`, `entities`, `centralHub`, `cerebellum`, `liveStatus`
- `activeTab`: 'topology' | 'memberships' | 'instances' | 'brain'
- `brainSubTab`: 'fornix' | 'frontal' | 'brainstem' | 'cerebellum'

**数据流**:
- 5 秒轮询 `fetchLiveStatus(workspace_id)` → 驱动 Topology 节点 glow
- `deriveHealth(liveStatus)` → StatusBar 健康状态 (healthy/warning/failed)
- IntroduceInstanceModal → `POST /workspaces/{id}/introduce-entity`

**用户交互**: 
- Topology Canvas: select/connect/move 三种模式
- Composer Panel: 输入 slash 指令
- Tab 切换: topology / memberships / instances / brain (4 个子 tab)

#### NamespacesPage (`pages/NamespacesPage.tsx`)

**路由**: `/namespaces`  
**布局**: AppShell + 6 tab

**8 个 Tab** (VALID_TABS, `NamespacesPage.tsx:58-67`):
1. **workspace**: Workspace 列表 + 创建
2. **base-classes**: BaseClass 列表 (filter by tag)
3. **contracts**: NamespaceContract 列表
4. **entities**: Entity 列表 (可 promote)
5. **instances**: Instance 列表
6. **genes**: AiGene + UserGene 管理
7. **capability-market**: CapabilityMarketEntry 列表
8. **debug**: DebugPage (events stream, error test)

**数据流**: 切换 namespace via query params `?ns=slug`

#### LoginPage (`pages/LoginPage.tsx`)

- 两种模式: login / register (toggle)
- Register: username, email, password
- Login: username, password
- 成功 → `setToken(token, user)` → navigate `/namespaces`

#### AppShell (`components/AppShell.tsx:79`)

**布局**: 固定左侧侧边栏 (240px) + 主内容区

**导航** (`AppShell.tsx:54-77`):
- `/organization?tab=world`: 世界管理
- `/organization?tab=namespaces`: Namespace 管理
- Tab: workspace / base-classes / contracts / entities / instances / genes / capability-market / debug

**功能**:
- User menu: 用户名, identity label, logout
- Language switcher: zh-CN / en
- Version footer: `v3.5.x`
- Global modals: Entity 创建/编辑, Onboarding (首次引导 3 步), Promote

### 7.5 Zustand Stores 汇总

| Store | 文件 | 持久化 | 用途 |
|---|---|---|---|
| **session** | `stores/session.ts` | localStorage | JWT token + user profile |
| **selected** | `stores/selected.ts` | 内存 | 当前选中 workspace_id + interactionMode |
| **entityModal** | `stores/entityModalStore.ts` | 内存 | Entity 创建/编辑 modal 状态 |
| **onboardingModal** | `stores/onboardingModalStore.ts` | 内存 | 首次引导 modal (3 步) |

### 7.6 关键组件

| 组件 | 文件 | 功能 |
|---|---|---|
| **AppShell** | `components/AppShell.tsx` | VSCode 侧栏布局 + 导航 |
| **IdeShell** | `components/IdeShell.tsx` | Workspace IDE 布局容器 |
| **ComposerPanel** | `components/ComposerPanel.tsx` | 消息输入 + slash 指令 |
| **TopologyToolbar** | `components/TopologyToolbar.tsx` | 拓扑画布工具栏 (select/connect/move) |
| **TopologyGlow** | `components/TopologyGlow.tsx` | SVG 发光滤镜 (blur + feColorMatrix) |
| **CommandAutocomplete** | `components/CommandAutocomplete.tsx` | slash 指令自动完成 |
| **IntroduceInstanceModal** | `components/IntroduceInstanceModal.tsx` | 引入 Entity → Instance |
| **PromoteModal** | `components/PromoteModal.tsx` | Entity promote/fork |
| **GlobalModals** | `components/GlobalModals.tsx` | 全局 modal 容器 |
| **LanguageSwitcher** | `components/LanguageSwitcher.tsx` | zh-CN/en 切换 |

---

## 八、关键设计决策总结

1. **软删除**: 所有数据表使用 `deleted_at` 软删除, 所有查询必须 filter `deleted_at.is_(None)`, 唯一性用 Partial Unique Index
2. **Append-only Memory**: Memory 覆盖 `updated_at = None`, 不可更新只可追加和软删除
3. **XOR FK**: Membership (user_id XOR instance_id) 和 FornixFile (uploader_user_id XOR uploader_instance_id) 使用 CHECK constraint 保证互斥
4. **Undirected Passage**: 规范化 from/to 为 lexicographic order, 点击顺序不影响唯一性
5. **正交状态**: Instance.loop_status (InstanceLoopState) 与 Instance.status 独立演进
6. **断路器事务隔离**: trip_breaker() 打开独立 session commit, 不与调用者事务耦合
7. **Best-effort 事件**: handler 异常被 swallowed, 不阻塞主流程
8. **Partial Unique Index**: 全部唯一约束使用 `WHERE deleted_at IS NULL` partial index, 不使用 UniqueConstraint
9. **Capability 归属**: BaseClass 仅提供静态模板, Entity.capabilities 是 live 能力来源, 不做 union
10. **首次用户**: 首个注册用户自动 `is_super_admin=True`

---

*审计完成于 2026-07-31。基于对 eyot-backend/ 全部模型、API、核心模块代码的逐行阅读。*
