# Eyot 审计结论（Design Correction · 2026-08-01）

> 持久主本：2026-10-28 按用户要求从 `.omo/evidence/audit-conclusions.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> 对照：`audit-cross-reference.md` · 设计：`audit-product-design.md` · 实现基线：`audit-implementation.md`（不动）  
> Review 原文：`audit-review.md` · 歧义锁定：`audit-ambiguity-clarifications.md`  
> **设计缺陷评审**：`audit-v4-design-review.md`（附录 B = 2026-08-02 人工决议）

---

## 一、决策日志（已锁定 → 进入 v4）

| ID | 选择 | 含义 | 实现切片 |
|---|---|---|---|
| D1 | A+修订 | 原子 UserGene + **Org/NS Contract** 授权；废除静态 role（物理删列） | v4.0 |
| D2 | A | BaseClass/Entity FK-only 完整 schema 重构 | v4.0 |
| D3 | A+D16 | Knowledge 表 + scope/id + 小范围优先 override | v4.2 |
| D4 | A | Fornix=`shared/`；work=tmp→shared；人机 CRUD | v4.5 |
| D5 | A+澄清 | 真多 org + 隔离 + Contract；**Org 选择页 + 成员赋基因**（无邮件邀请） | v4.3 |
| D6 | B | 独立 Dashboard；Namespace 页瘦身 | v4.3 |
| D7 | A+补强 | 小脑 NS 基数；`is_cerebellum`；不进一般眷族管理；实现可 break | v4.0 / v4.3 |
| D8 | A | Meetings + scheduled-tasks 真做 | v4.8 |
| D9 | A | delivery_mode + soft inject + hub/topology；jcode 对照 | v4.7 |
| D10 | A+澄清 | 深拷贝；禁 Instance；clone **can_*** + actor user_id；Contract 不随 Org clone | v4.4 |
| D11 | B | 文档纠偏=v3.5.x；实现=v4；视觉=v5/3.6 | Phase 0 / roadmap |
| D12 | 新 | UserGene 目录中性；OrganizationContract；原子 gene；**前端编组**（无 Pack 表） | v4.0 / v4.1 |
| D13 | 新 | 登录 Org 选择页；可自建 Org+owner 包；default_org 可选 | v4.3 |
| D14 | 新 | Org 管理员/超管：user search + 赋基因 + org 内 gene CRUD | v4.1 / v4.3 |
| D15 | 新 | list 默认 ns∪org∪system；新建默认 org；system 仅预置只读 | v4.0 / v4.1 |
| D16 | 新 | Knowledge scope+可空 id；override WS>NS>org>system | v4.2 |

**开放产品决策：无**（B.3 #1/#2 与 V47-* 均已锁定）。实现排队按 v4-roadmap 依赖图。

---

## 二、仍正确的实现资产（保留）

1. 15d 命名迁移彻底（Workspace/Entity/BaseClass/Passage；CorridorNode 已移除）  
2. 软删 + partial unique index 惯例  
3. Deploy 9-step + SSE + DeployRecord  
4. Harness control 五命令 + 四熔断器骨架  
5. Provider 注册 / ModelCatalog / Router  
6. Composer 主路径、拓扑画布骨架、Tunnel/pi 基线（需在 v4.9 做 E2E 闸门）  
7. 学习动作 API 骨架（promote/reap/…）——**语义将按新表重做写回**

---

## 三、相对新设计的缺口（按 v4 关闭）

| 优先级 | 缺口 | 切片 |
|---|---|---|
| P0 | Schema：scope、FK-only、OrgContract、原子 gene、删 role | v4.0 |
| P0 | Capability/Gene/Pack CRUD + scope 默认行为 | v4.1 |
| P0 | Knowledge + override | v4.2 |
| P0 | Org 选择页、隔离、成员赋基因、小脑 flag | v4.3 |
| P1 | Clone + can_* + 审计 user_id | v4.4 |
| P1 | Fornix 挂载 + Vault MVP | v4.5 |
| P1 | Promote 写回 + Memory∪Notepad + 事件对齐 | v4.6 |
| P1 | Harness collab（v4.7 签核后） | v4.7 |
| P1 | Meetings + scheduled-tasks | v4.8 |
| P2 | 闭环闸门 | v4.9 |
| P2 | 默认提示词 | v4.10 |

---

## 四、Stub 现实（未改代码前）

| Stub | 归入 |
|---|---|
| meetings / scheduled-tasks 501 | v4.8 |
| Cerebellum restart / composer cerebellum | v4.3 / v4.7 |
| AiGenes add modal | v4.1 |
| CapabilityMarketTab 空壳 | v4.1 |

---

## 五、文档权威

| 活跃 | 角色 |
|---|---|
| `audit-product-design.md` | 设计 SoT |
| `audit-v4-design-review.md` | 缺陷评审 + **附录 B 决议** |
| `audit-implementation.md` | 实现快照（历史） |
| `audit-cross-reference.md` | 差距 |
| `docs/roadmap.md` | 方向 + v4 指针 |
| `.omo/plans/v4-*.md` | 可执行计划 |
| `docs/archive/` | v3 及更早 PRD |
| 外部参考 | `AGENTS.md` §0.1 |

子系统 `docs/*-system.md`：pre-v4 参考，**冲突以 audit-product-design 为准**。

---

## 六、总体判断

- 相对纠偏设计 + **附录 B 权限模型**，实现缺口集中在 OrgContract / 原子 gene / 多租户入口。  
- v4.0+v4.1+v4.3 视为鉴权切流**逻辑事务**（AD）。  
- v4.9 后无功能洞；v4.10 为提示词内容抛光。  
