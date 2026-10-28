# Audit 歧义澄清（Ambiguity Clarifications）

> 持久主本：2026-10-28 按用户要求从 `.omo/evidence/audit-ambiguity-clarifications.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> **日期**: 2026-08-01  
> **目的**: 把 review / 决策对话中易歧义的表述梳成锁定语义，避免 v4 实现分叉。  
> **权威设计**: `audit-product-design.md` · **决策**: `audit-conclusions.md` D1–D11

---

## 1. 「小脑 / 第一个 workspace / 不展开」

| 易读成 | 锁定语义 |
|---|---|
| 每个 workspace 一个独立小脑 Entity | **否**。每个 **Namespace** 一个小脑 Entity |
| 第一个 workspace 只建 Instance | **否**。第一个 workspace：**Entity + Instance** |
| 后续 workspace 再建 Entity | **否**。后续只建同一 Entity 的 **新 Instance** |
| 「不展开」= 不做小脑 | **否**。不展开 = Entity **按系统预设、不可动态变**；不做运行时改造小脑眷族 |
| 世界中枢 = workspace 小脑 | **否**。世界中枢短会话 model；workspace 小脑是真 agent |

→ Plan: `v4-0-schema-auth-scope.md` / `v4-3-tenant-dashboard-ia.md`

---

## 2. 「化身不可拷贝」vs「复制 workspace 含 membership 拓扑」

| 易读成 | 锁定语义 |
|---|---|
| Workspace 副本会带上运行中的 Instance/pod | **否**。只复制 Membership + Passage **拓扑骨架** |
| Membership 上的迷失者节点仍指向旧 Instance | 副本须 **新 ID**；迷失者位为空或待 introduce，**不**克隆化身 |
| 神职/眷族副本「关联原件」 | **否**。深拷贝且 **不关联** |
| 任何资源都能 clone | **Instance 永远不能 clone** |

→ Plan: `v4-4-clone-ops.md`

---

## 3. D11 命名轨

| 易读成 | 锁定语义 |
|---|---|
| 本波文档也叫 PRD-v4 | **否**。文档纠偏 = **v3.5.x design correction** |
| 实现仍叫 3.5.x | **否**。功能实现波 = **v4** |
| 3.6 = 继续主流程 | **否**。**3.6 / v5 = 纯视觉** |

→ `docs/roadmap.md` + `v4-roadmap.md`

---

## 4. Org 级神职 vs System 预设

| 易读成 | 锁定语义 |
|---|---|
| 所有神职都在 system | 预设 = `scope=system`；炼化/新建 = **organization** |
| 预设可改 scope | **禁止** |
| 预设出现在能力/基因商店可卖流 | **不出现**；可被引用 |

→ `v4-0` / `v4-1`

---

## 5. Knowledge「维度 / 绑定」

| 易读成 | 锁定语义 |
|---|---|
| Knowledge 只是 Instance JSON 字段 | **否**。独立 **Knowledge 表** |
| 只在 Instance 层管理预设 | 预设按 **system/org/namespace/workspace** 分层；ns/ws 可绑 entity/instance |
| 改知识改 runtime_config 死副本即可 | **必须动态注入**，不能只存死 |

→ `v4-2-knowledge-system.md`

---

## 6. gene-only 与「右上角显示超管/角色」

| 易读成 | 锁定语义 |
|---|---|
| UI 不再显示任何角色感 | 仍可显示，但是 **当前 org 下原子 gene 计算结果**，不落静态 role |
| 保留 Membership.role 作授权 | **否**。物理删除；授权只认 Org/NS Contract 展开原子 + is_super_admin |
| 全局 User↔UserGene = 已加入某 org | **否**。UserGene 是目录；加入世界靠 **OrganizationContract** |

→ `v4-0-schema-auth-scope.md`

---

## 7. Fornix「库表可当缓存」

| 易读成 | 锁定语义 |
|---|---|
| 删掉 FornixFile 表 | **非必须**。表可作索引/缓存 |
| 人类只走后台塞 DB | **否**。必须 Portal **CRUD** 共享目录 |
| work 与 shared 同义 | **否**。work=tmp；commit 后进 shared |

→ `v4-5-fornix-hub.md`

---

## 8. 「多租户闭环」不含邀请

| 易读成 | 锁定语义 |
|---|---|
| D5=A 必须含邀请/SMS/配额 | **否**。真多 org + 隔离 + Contract/gene 即可算闭环 |
| 可继续永久单 org=default 当正式产品 | **否**（D5=A） |
| 没有邮件邀请就无法加人 | **否**。Org 管理员/超管对**已注册用户** search + 赋基因（D14）即正式路径 |
| 注册后自动进某个他人 org | **否**。进 Org 选择页；可自建世界（D13） |

→ `v4-3` / `v4-9`

---

## 9. Capability 市场 CRUD vs 蒸馏写入

| 易读成 | 锁定语义 |
|---|---|
| 有 reap/combine 就不需要人工 CRUD | **否**。v4 要 **人工增删改查** + 蒸馏路径 |
| list-only GET 算具备 | **不算**（cross-ref 已标 不采用） |

→ `v4-1`

---

## 10. ContentRef：blackboard→hub，workspace→instance

| 易读成 | 锁定语义 |
|---|---|
| 改名 Workspace 资源为 Instance | **否**。仅 ContentRef **scope 名**；业务资源仍叫 Workspace |
| hub 要实时推送 | 选中时 **异步刷新** 即可 |

→ `v4-5`

---

## 11. Meetings vs Brainstem schedules

| 易读成 | 锁定语义 |
|---|---|
| 有 Brainstem 就可删 meetings 需求 | **否**。D8=A：meetings **与** scheduled-tasks 都要真做 |
| 501 可留到 v5 | **否** |

→ `v4-8`

---

## 12. D9 投递三态 vs「消息到了就跑」

| 易读成 | 锁定语义 |
|---|---|
| Passage 投递成功 = 一定立刻开新 turn | **否**。须带 `delivery_mode`；默认对 running 用 soft_inject，对闲置用 wake；file-touch / hub FYI 用 **notify**（不单独唤醒） |
| soft_inject = `/interrupt` 硬取消 | **否**。soft_inject 在安全点插入；硬中断仍是 control 族 |
| 无 Passage 时静默打到目标 Host | **否**。人类无通道 → 小脑路径；非用户无通道 → 仍 `not_neighbor` 阻断 |
| 对照 jcode = 引入 swarm channel / 全场广播 | **否**。只借投递/handoff/file-touch；产品面仍是 Passage + Hub |

→ Plan: `v4-7-harness-collab.md` · 外部：https://github.com/1jehuang/jcode

---

## 13. 归档范围

| 易读成 | 锁定语义 |
|---|---|
| 删掉 audit-implementation | **否**。保留作实现基线 |
| 子系统 docs 全部物理删除 | **否**。PRD-v1…v3.4.1 归档；`*-system.md` 标 pre-v4，冲突以 audit-product-design 为准 |
| 保留活跃 | 修订后 audit 全套、ambiguity、v4 plans、roadmap、terminology |

→ Phase 0 archive 动作

---

## 14. OrganizationContract vs 全局基因（B1 / D12）

| 易读成 | 锁定语义 |
|---|---|
| 给用户一个 admin gene = 全平台 admin | **否**。目录中性；授权在 OrgContract |
| 无 Contract 仍能看见 org 名 | **否**。不可见 |
| Contract 存在但 0 原子 gene 仍可进 | **否**。视为无权（与未加入同等拒绝业务访问） |
| 后端存基因组、前端存原子 | **否**。后端鉴权与 Contract **只存原子**；编组仅为 **Portal form 多选辅助**（v4 无 Pack 表） |
| org-owner 含 platform 级 can_* | **否**。仅 `effect_scope∈{org,namespace,workspace}` |

→ `v4-0` / `v4-3` · `audit-v4-design-review.md` 附录 B

---

## 15. Knowledge override（H3 / D16）

| 易读成 | 锁定语义 |
|---|---|
| system 永远覆盖租户 | **否**。workspace > namespace > org > system |
| 只靠 binding 推断、无 scope 列 | **否**。要有 scope 列；归属 id 可 null 可后补 |

→ `v4-2`

---

## 16. 小脑一般眷族管理（H1）

| 易读成 | 锁定语义 |
|---|---|
| 小脑 Entity 出现在普通眷族列表 | **否**。`is_cerebellum` 默认过滤 |
| 必须保留 cerebellum_agents 表并行 | **否**。按新模型改，允许 break |

→ `v4-0` / `v4-3`
