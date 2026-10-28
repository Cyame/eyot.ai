# Eyot 设计↔实现交叉审计（Design Correction 后）

> 持久主本：2026-10-28 按用户要求从 `.omo/evidence/audit-cross-reference.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> **审计修订**: 2026-08-01  
> **Last refreshed**: 2026-08-07 — reason: v4.9.5 closeout（v4.9.2–v4.9.4 实现对齐 + 注意/ 行复查）  
> **设计 SoT**: `audit-product-design.md`（review + D1–D11）  
> **实现 SoT**: `audit-implementation.md`（**本波不改**）  
> **结论**: `audit-conclusions.md`  
> 图例：已完成 对齐新设计 · 注意 部分 · 不采用 缺失/冲突 ·  设计已变待 v4 ·  后端有前端无

---

## 一、概念对照（新设计 vs 当前实现）

| # | 概念 | 新设计 | 实现现状 | 状态 | v4 切片 |
|---|---|---|---|---|---|
| 1 | Organization | 真多 org + clone | `GET/POST /organizations` + `{org_id}` CRUD 面 + OrgPicker；clone.py 4 路由已做（v4.4） | 已完成 | v4.3 / v4.4 |
| 2 | Namespace | 场景分区；页非 hub | schema已完成；路径 `/orgs/:orgId/namespaces/*`，不再顶替 Dashboard | 已完成 | v4.3 |
| 3 | Workspace | CRUD + clone 拓扑 | CRUD已完成；clone.py 4 路由已做（v4.4） | 已完成 | v4.4 |
| 4 | BaseClass | scope + gene/cap FK-only；org 可建 | scope 三元组 + `base_class_*` junction attach/detach；manifest 兼容镜像已判定保留为兼容层（v4.9.1 config_override 迁移清理镜像数组） | 已完成 | v4.0 / v4.1 |
| 5 | Entity | 自有 gene/cap FK | `entity_capabilities` / `entity_ai_genes` junction + attach/detach API + Portal 页签；junction 主路径；config_override 残留镜像已迁移清理（v4.9.1） | 已完成 | v4.0 / v4.6 |
| 6 | Instance | 动态注入 knowledge；**不可 clone** | `knowledge_entries` + `resolve_knowledge_for_instance` 注入；无 clone API（符合禁令） | 已完成 / 已完成禁令 | v4.2 |
| 7 | User / 觉醒者 | nickname + **OrgContract** 可见性 | nickname已完成；可见性/授权走 OrganizationContract + UserGene 原子（`require_permission`） | 已完成 | v4.0 / v4.3 |
| 8 | Membership | 在场；**无 role 列** | `memberships.role` 已物理删除；在场 = posx/posy + user/instance | 已完成 | v4.0 |
| 9 | Passage | M↔M；可删边 | CRUD + 画布删边/删点交互完整（v4.9.1） | 已完成 | v4.3/v4.5 |
| 10 | CorridorNode | 已移除 | 已移除 | 已完成 | — |
| 11 | CentralHub 四区 | 穹窿/额叶/脑干/小脑 | 模型+API 较全 | 注意 | v4.5 |
| 12 | Fornix | `shared/` 挂载；人机 CRUD | dual-write Fornix 文件 + 人机 CRUD 已落地 | 已完成 | v4.5 |
| 13 | Vault | 冷归档 + list/search/restore | Vault MVP + Portal（WorkspaceIdePage）已落地 | 已完成 | v4.5 |
| 14 | Cerebellum | NS Entity + `is_cerebellum`；非一般眷族 | `Entity.is_cerebellum` + workspace 物化；restart 真实现（v4.9.1：restart_instance_runtime 复用） | 已完成 | v4.0/v4.3 |
| 15 | NamespaceContract | 继承 Org；gene FK；无 role | 无 role；`namespace_contract_genes`；API CUD + Portal 原子编组 | 已完成 | v4.0 / v4.3 |
| 16 | Memory ∪ Notepad | 合成一系统；炼化三环节 | promote（Instance→Entity）+ transmute（Entity→BaseClass）写回 + notepad→Memory 合并已落地；**distill/promote/transmute 三环节分工定稿（v4.9.3）** | 已完成 | v4.6 / v4.7 / v4.9.3 |
| 17 | UserGene | **原子目录**；赋权 UI 前端编组；授权在 Contract | CRUD API已完成；`effect_scope`；Contract junction 驱动 `require_permission`；Portal 世界成员/契印编组 | 已完成 | v4.0 / v4.1 |
| 18 | AiGene | 能力包；capability 内联 | **gene_refs/skills/tools/commands manifest 内联唯一载体（不建 ai_gene_capabilities junction）**；AiGeneOut 含派生 capabilities（manifest 只读展开）；运行时并入实体能力集合按 slug/name 去重（基因内含 + 单独 apply 只注入一次）；combine 与表单多选共用同一序列化 schema（v4.9.2）；Portal DeepSeaGenesPanel + Entity AiGenesTab | 已完成 | v4.1 / v4.9.2 |
| 19 | CapabilityMarket | 完整 CRUD + UI；炼化落点 | Backend GET/POST/PATCH/DELETE + scope；Portal CapabilityMarketTab 全 CRUD（非空壳）；**distill 产出落点 = org 级 capability_market（created_via=distill）+ required_knowledge 声明（v4.9.3）** | 已完成 | v4.1 / v4.9.3 |
| 20 | Knowledge | scope+ids；**require / has 双维度** | `knowledge_entries` 表 + 全 CRUD + resolve 注入；**双维度（v4.9.3）**：require 绑 gene/capability（键值=slug=env key）/ has 绑 BaseClass/Entity/Instance（DB 存，spawn 注入 runtime_config）；自洽检查点 = spawn Instance（has ⊇ required 并集不满足 → 提示缺哪些，非阻断）；Portal KnowledgePage | 已完成 | v4.2 / v4.9.3 |
| 21 | Provider + proxy | 注册表 + use_proxy + 世界 proxy | 注册已完成；`Organization.use_proxy` + host/port/凭证；WorldSettings 可配 | 已完成 | v4.0/v4.3 |
| 22 | Clone ops | can_* + actor；Contract 不随 Org clone；**改名规则** | clone.py 4 路由（base-classes/entities/organizations/workspaces）+ can_* 鉴权 + actor user_id；Instance 永久关闭；**条件化改名（v4.9.4）**：name 全可改；slug 无下游可改（BaseClass 含软删 preset_slug 引用 409 / Entity 含软删 workspace_path + target_entity 下游 409）、org "default" 403 + 重名 409、全入口 kebab-case 校验；**clone system 神职 → 副本 scope=org**（目标 org 管道 + can_manage_organization）（v4.9.4；v5.0 将按 grill-me 授权例外改 5 系统始祖 slug） | 已完成 | v4.4 / v4.9.4 |
| 23 | Meetings / Schedules | 真实现 | meetings.py + meetings_actions.py 6 端点 + brainstem runner | 已完成 | v4.8 |
| 24 | Harness 协作 | CLI/tool↔Hub/拓扑；`delivery_mode`… | delivery_mode notify/soft_inject/wake + inject 队列 + hub/topology/report 工具 | 已完成 | v4.7 |
| 25 | Dashboard IA | **Org 选择页** + index | `/orgs/picker` + `/orgs/:orgId` Dashboard；Namespace 降为场景列表 | 已完成 | v4.3 |
| 26 | ContentRef 名 | hub / instance | hub/instance 命名已统一 | 已完成 | v4.5 |
| 27 | 事件审计 | 学习操作审计；注入入口 | 事件有；学习操作 + 注入入口事件成对（v4.9.1）；炼化三环节（distill/promote/transmute）与 knowledge 双维度事件（v4.9.3） | 已完成 | v4.6 / v4.7 / v4.9.3 |
| 28 | OrganizationContract | 世界契印；可见性/授权真源 | 表 + `organization_contract_genes`；`/organizations/{id}/members` CUD；Portal WorldMembersPage | 已完成 | v4.0 / v4.3 |

---

## 二、后端 vs Portal 缺口（实现已有能力面）

| 能力 | Backend | Portal | 备注 |
|---|---|---|---|
| CapabilityMarket | 全 CRUD + scope | CapabilitiesPage + CapabilityMarketTab CRUD | v4.1 已闭 |
| AiGene CRUD + Entity attach | 全 CUD + attach/detach | GenesPage DeepSea + Entity AiGenesTab | v4.1 已闭 |
| UserGene CRUD + 授权 | 全 CUD；Contract 驱动鉴权 | GenesPage Human + WorldMembers 原子编组 | v4.0/v4.1 已闭 |
| NamespaceContract mutate | API 全（含 gene atoms） | NamespaceContractsPage 原子 patch | v4.0/v4.3 已闭 |
| OrganizationContract / 世界成员 | members CUD + gene atoms | WorldMembersPage | v4.0/v4.3 已闭 |
| Knowledge mgmt | entries/dimensions CRUD + resolve | KnowledgePage | v4.2 已闭 |
| Multi-org | list/create/`{org_id}` + contract 可见性 | OrgPicker + path-based `/orgs/:orgId/*` | v4.3 已闭；clone 仍无 |
| Provider + 世界 proxy | use_proxy 字段 + settings API | WorldSettingsPage | v4.3 已闭 |
| Dashboard IA | — | Org picker + org Dashboard | v4.3 已闭 |
| Fornix files | dual-write FornixFile + mirror | 人机 CRUD | v4.5 已闭 |
| Vault | get/entries/archive | WorkspaceIdePage | v4.5 已闭 |
| Brain 区写 | 有 | 多只读 | v4.5 已闭 |
| Harness REST | 全 | 仅 Composer slash | v4.7 已闭 |
| Clone | 4 路由（base-classes/entities/organizations/workspaces）+ can_* 鉴权 + actor user_id | 无 | v4.4 已闭 |
| Meetings / scheduled-tasks | meetings.py + meetings_actions.py 6 端点 + brainstem runner（60s + SKIP LOCKED + croniter） | 无 | v4.8 已闭 |
| Topology delete edge/node | Passage DELETE 或有 | 工具不全 | v4.5 已闭 |

---

## 三、多租户诚实状态

| 层 | 状态 |
|---|---|
| Schema（Org / NS / Entity.namespace_id） | 已完成 已有 |
| 运行隔离 / 多 org 路由 | 已完成 list/create by contract；`X-Organization-Id` + path `/orgs/:orgId`（非仅 `/default`） |
| Contract + gene 授权闭环 | 已完成 OrganizationContract / NamespaceContract + UserGene 原子 → `require_permission` |
| 邀请 / SMS / 配额 | 非 v4 必闭（D5=A 不含邀请也可闭环） |
| Org / Workspace clone | 已完成 v4.4 已做（can_* + actor；Contract 不随 Org clone） |

---

## 四、Stub 清单（对照新设计仍为洞）

| 位置 | 内容 | 归入 |
|---|---|---|
| `messaging.py` meetings | 已闭合（v4.8：meetings.py + meetings_actions.py 6 端点） | v4.8 |
| `messaging.py` scheduled-tasks | 已闭合（v4.8：brainstem runner 60s + SKIP LOCKED + croniter） | v4.8 |
| Cerebellum restart | 已闭合（v4.9.1：restart_instance_runtime 真重启） | v4.9.1 |
| Composer cerebellum | 已闭合（v4.7：message_router._route_to_cerebellum 模板回复非 placeholder） | v4.7 |
| Clone routes | 已闭合（v4.4：clone.py 4 路由 + can_* 鉴权） | v4.4 |

---

## 五、设计已变、实现尚未跟（高优先级）

1. ~~**FK-only BaseClass/Entity 去双真源**~~ — junction 已主路径；manifest / `config_override` 仍作兼容镜像（写回/promote 见 v4.6） — 已完成 v4.6 已闭合  
2. ~~**gene-only 鉴权**~~ — 已完成 Contract + UserGene 原子已替 role ordinal  
3. ~~**Knowledge 表**~~ — 已完成 entries/dimensions + resolve  
4. ~~**Fornix 挂载语义**~~ — 当前 DB-VFS 叙事 — 已完成 v4.5 已闭合  
5. ~~**Promote 写回 override**~~ — 学习写回切片 — 已完成 v4.6 已闭合  
6. ~~**Org 级神职 / scope**~~ — 已完成 BaseClass/AiGene/Capability `scope` 三元组 + org 可建  
7. ~~**Dashboard 拆分**~~ — 已完成 Org picker + org Dashboard；Namespace 非 hub  
8. ~~**Clone ops**~~ — 已完成 v4.4 已闭合（can_* + actor；Instance 永久关闭）；**v4.9.4 完成改名闭环**（slug 条件化可改 + 下游保护（含软删）+ system 副本降级 scope=org + kebab 校验）  
9. ~~**Harness 协作 / delivery_mode**~~ — 已完成 v4.7 已闭合（notify/soft_inject/wake + inject 队列）  
10. ~~**Meetings / Schedules**~~ — 已完成 v4.8 已闭合（meetings.py + brainstem runner）  

---

## 六、统计（相对新设计）

| 维度 | 粗估 |
|---|---|
| 概念对齐新设计 | ~98% 完全/基本对齐（v4.9.1 注意 行清零 + v4.9.2–v4.9.4 对齐后保持） |
| API 相对旧设计 | 仍高；相对新设计写路径：gene/cap/knowledge/contract/multi-org/clone/meetings/harness-collab 已补 |
| Portal 相对新设计 | Org IA + 知识/契印/基因/能力商店 + Fornix/Vault（WorkspaceIdePage）主路径有；拓扑工具/Harness 协作 UI 仍弱 |
| v4 关闭后目标 | 功能闭环（视觉除外）零洞 — 2026-08-05 v4.9 closure gate 达成 |

---

## 七、权威阅读顺序（纠偏后）

1. `audit-product-design.md`  
2. `audit-ambiguity-clarifications.md`  
3. 本文件  
4. `audit-conclusions.md`  
5. `audit-implementation.md`（实现基线）  
6. `.omo/plans/v4-roadmap.md`  
7. `docs/roadmap.md`（指针已改）  
8. `docs/archive/` 下旧 PRD（只读）
