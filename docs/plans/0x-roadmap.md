# 0.x Roadmap — Eyot 完整世代（v5 四切片已关；当前程序 = 0.5.x 固化）

> 持久主本：2026-10-28 按用户要求从 `.omo/plans/0x-roadmap.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> **Status**: Active（2026-08-07 立项；**2026-08-17 重置为 0.x**；**2026-08-25 0.5.3 G7 关闭**）
> **Design SoT**: `docs/specs/v5-rename-decisions.md`（命名）+ `docs/specs/audit-product-design.md`（功能面）
> **版本轨**: **0.x pre-1.0**（正式 tag 从 1.0 起）。已交付：**0.4.x ≈ v4 功能收口 / 0.5.0–0.5.3 = v5 四切片**（视觉 G7 2026-08-25 关闭）。**当前程序 = 0.5.x 既有功能固化**（`docs/plans/0-5-x-hardening.md`）；下一号 `0.5.N` / `0.5.N.devM` 由用户以临时变更 + proposal 打开。
> **前身轨**: 3.5.x / 3.6 已被 v4/v5 取代并归档

---

## Goal

Eyot 0.x：v5 四切片（①更名 ②定义 ③UIUX ④视觉）**已全部交付并验收**。此后 0.5.x 做既有功能固化（中枢 → gene → 协作），不预开空切片号。Composer 多模态 + 富文本为近期项，硬门禁是上述三层稳定。

---

## 切片总图

```
v4.9.5 closeout（0.4.x 收口）
  ├─► 0.5.0 = v5.0 命名波（已交付）
  ├─► 0.5.1 = v5.1 定义波（已交付）
  ├─► 0.5.2 = v5.2 UIUX 波（已交付）
  ├─► 0.5.3 = v5.3 视觉波（**Done · G7 2026-08-25 关闭**）
  └─► 0.5.x 固化程序（active；版本号随 proposal 打开）
        中枢 → gene → 协作 →（稳定后）Composer 多模态 + 富文本
```

| 0.x | v5 切片 | Status | 交付内容 |
|---|---|---|---|
| 0.5.0 | v5.0 命名 | **Done** | 5 动物 slug + rank 退役 + 6 降级移除 + i18n 新词（`archive/0x-gen/v5-0-naming.md`） |
| 0.5.1 | v5.1 定义 | **Done** | 6 subagent + 镜像 1+5 + Tunnel 协议清理（`archive/0x-gen/v5-1-definition.md`） |
| 0.5.2 | v5.2 UIUX | **Done** | Composer 分段 + 活动回显 + 拓扑始祖图标 + chips（`archive/0x-gen/v5-2-uiux.md`） |
| 0.5.3 | v5.3 视觉 | **Done**（G7 2026-08-25） | 视觉 SoT + `@theme` + dark/light + 壳层 + 5 头像 + Avatar + 空态（`archive/0x-gen/0-5-3-visual.md`） |
| 0.5.5.dev1 | 边界固化 | **Done**（2026-10-25，版本按 proposal 保留） | A–F 完成，G01–G04 关闭；`docs/boundary-hardening.md` 与 `docs/audits/2026-10-25-boundary-hardening.md` |
| 0.5.6.dev1 | 执行固化 | Done | G05–G11、G19；[验收](../audits/2026-10-26-execution-hardening.md) |
| 0.5.7.dev1 | 基因与学习 | Done | G12–G16；[验收](../audits/2026-10-27-gene-hardening.md) |
| 0.5.8.dev1 | 协作与调度 | Done | G18；[验收](../audits/2026-10-27-collaboration-hardening.md) |
| 0.5.9.dev1 | 生命周期与交付 | Complete | [E计划](0-5-9-lifecycle-delivery-hardening.md)，按用户修订不维护CI/CD，空库验收 |
| 0.5.x | 固化程序 | **Active** | 对照 SoT 跑通已交付功能；不预开切片号 → `0-5-x-hardening.md` |

---

## 非目标（→ later / 须另开 proposal）

- Session-engine-v2 整包重建（`docs/roadmap.md` §7）
- 邮件/SMS 邀请、配额 ops
- Voice / channels / 运行期模型发现（nodeskclaw parity 候选）
- 后端代码名 / DB 表名 / API 路径重命名
- 旧 slug 别名兼容
- **不在 v5 范围**：`zong-jian` 与 `cerebellum-baseclass`（防止执行者顺手改）
- Composer 多模态 + 富文本：**近期会做，但未过中枢/gene/协作门禁不得开工**（`docs/drafts/composer-multimodal.md`）

---

## 硬规则

1. 只改 UI 显示名（i18n）与 5 个动物 slug；代码名/DB 表名/API 路径不动（v5 已关的规则，固化波仍遵守）
2. Soft delete only；Alembic autogenerate for schema
3. i18n for user-visible strings（zh-CN / en 双语）
4. 固化波：没有用户 proposal / 临时变更，不改运行时、不升 MINOR
5. Orbstack context only for kubectl；不删 `eyot` namespace；落地仍 `scripts/deploy-to-orbstack.sh`
6. 版本三处同步（`version.ts` / `package.json` / `pyproject.toml` + uv.lock）——**仅在用户打开的 `0.5.N` 上 bump**
7. 6 subagent 能力不建 pod 层瞬态调度
8. 归档 3.5 remainder / PRD-v3.4.2 **不当自动开工事由**；要做须单独 proposal

（v5.0 slug/rank 迁移规则 7–10 已随 0.5.0 落地，不再作为开工清单。）

---

## 审查闭环（2026-08-07 三堂会审：momums/metis/oracle）

三堂会审发现全部处理状态：已随 v5.0–v5.3 关闭。原文表保留在本文件 git 历史与立项时副本；执行固化时不必再扫 B1–H5。

---

## 验收与退出标准

- [x] **v5.0** … **v5.2**：见各归档 plan
- [x] **v5.3**：视觉 SoT + token/dark-light + 壳层 + 5 头像 + Avatar + 空态；**G7 用户视觉审阅 2026-08-25 关闭**
- [ ] `docs/terminology.md` + `docs/metaphor-name-table.md` 与实现同步（文档债，可并入固化 proposal）
- [ ] 版本轨文档同步（随本次 2026-08-25 修订推进）
- [ ] 中枢 / gene / 协作稳定（Composer 多模态放行）

---

## Companion evidence

- `docs/plans/0-5-x-hardening.md`（当前程序框）
- `docs/drafts/composer-multimodal.md`（门禁草稿，未开工）
- `docs/specs/v5-rename-decisions.md`
- `docs/archive/terminology-15d.md` + `docs/archive/metaphor-name-table-15d.md`
- `.omo/plans/archive/0x-gen/0-5-3-visual.md`

---

*Last updated: 2026-08-25（0.5.3 G7 关闭；当前程序 = 0.5.x 固化）。*
