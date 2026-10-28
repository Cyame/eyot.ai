# 0.5.x — 既有功能固化（post-0.5.3）

> 持久主本：2026-10-28 按用户要求从 `.omo/plans/0-5-x-hardening.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> **Status**: Active program（**不是**一张已编号切片）
> **Depends on**: 0.5.3 G7 已完成（2026-08-25 视觉审阅关闭）
> **产品版本**: `0.5.9.dev1`（工序 E 已验收部署，G17/G20/G21按修订范围关闭，后续版本仍按proposal打开）
> **执行总图**: `docs/plans/0x-roadmap.md`
> **设计对照**: `docs/specs/audit-product-design.md`（功能面）+ `docs/specs/v5-rename-decisions.md`（命名）

---

## Goal

v5 四切片（命名 / 定义 / UIUX / 视觉）已交付。0.5.x 后续**不再开新视觉世代**，而是把已经落地的功能对照设计跑通、修偏、补测试——确保按预期工作。

用户将以 **临时变更 + proposal** 自行打开版本号（`0.5.N` 与 `0.5.N.devM`）。本文件是程序框，不预开空切片。

2026-10-25：0.5.5.dev1 已关闭审计 G01–G04。执行契约 `docs/boundary-hardening.md`；验收 `docs/audits/2026-10-25-boundary-hardening.md`。后台 1156 通过/1 既有跳过、Portal 307、Host 26；真实双大陆/实例链路与迁移、部署通过。G05–G21 不随本轮关闭。

2026-10-26：用户确认 G06 及关联补足遵守 `docs/runtime-integration.md`。先锁符合 Eyot 消息规则的统一接入契约，再做当前定制 pi Host 适配；后续 harness/engine、最小 ReAct 自研 agent 共用语义。验收增加真实执行回执、唯一执行者和独立于 pi 的最小契约测试；公共接口不依赖 pi RPC/事件/session。多 runtime 产品接入与通用插件平台仍非自动开工项，“多 runtime 暂缓”不阻止现在定义公共接口。设计约束已确认，G06 仍开放，版本保持 `0.5.5.dev1`。

---

## 版本怎么开

| 动作 | 版本 | 谁开 |
|---|---|---|
| 一份已签名的 proposal / 临时变更开始落地 | 打开 `0.5.N.devM`（或该 proposal 指定的号） | 用户 |
| 该变更验收关闭 | 去掉 `.devM` 或 PATCH +1，写入 `RELEASE_NOTES.md` 所在 `0.5.N` 章节 | 随交付 |
| 尚未有新 proposal | 保持最近已打开版本，**禁止**执行者自行升 MINOR | — |

`.devN` 开发版仍折叠进将要成为的 `x.x` 章节，不单开 RELEASE_NOTES 节。

---

## 优先顺序（硬门禁）

```
中枢 ──► gene ──► 协作 ──►（稳定后）Composer 多模态 + 富文本渲染
```

| 层 | 已交付对照（固化对象） | 不是自动开工 |
|---|---|---|
| **中枢** | CentralHub 四区、Fornix `shared/`/`work`、Vault MVP、小脑 `is_cerebellum` / restart、星球中枢 / 信号塔绑定 | 未连线 `@` 的**真实小脑业务**（现为模板）须另开 proposal |
| **gene** | UserGene 原子、AiGene manifest 内联、CapabilityMarket CRUD、attach/detach、clone `can_*` | Capability hub **协助撰写**、Gene LLM real 蒸馏 |
| **协作** | `delivery_mode`（notify / soft_inject / wake）、inject 队列、hub/topology 工具、Passage 邻接门 | 可插拔 Transport、Workspace 广播总线（已拒） |

**固化 = 对照 SoT 把已交付行为跑通。** 不是把 3.5 remainder / PRD-v3.4.2 整包吞进来。那些仍要单独 proposal。

---

## Composer 多模态 + 富文本（近期，有门禁）

- **会做**，且相对 Session engine v2 整包更近。
- **硬门禁**：中枢 / gene / 协作先稳定。未过门禁不得开工、不得把多模态塞进固化 proposal。
- **不要混**：Session engine v2（`docs/drafts/session-engine-v2.md`）仍是远期整包重建；Composer 多模态 + 富文本是更窄的近期切片。草稿：`docs/drafts/composer-multimodal.md`。

---

## 非目标（本程序默认不做）

- 新视觉世代 / 主题大改（0.5.3 已关）
- Session engine v2 整包、Voice / 频道 / 多 runtime / DLP / OTel / 备份 / S3
- 邮件/SMS 邀请、配额、Namespace 跨 Org 迁移、Instance clone
- 后端代码名 / DB / API 重命名

---

## 执行约定

1. 没有用户 proposal / 临时变更，不改运行时行为、不升版本号。
2. 每张打开的 `0.5.N` 仍须可执行 plan（Status / Scope / Acceptance / Test / Deploy）。
3. 对照以 `audit-product-design.md` + `audit-cross-reference.md` 为准；归档 3.5 remainder 只读对照，不当开工事由。
4. 每张落地波次仍走 orbstack deploy（Rule 3）。

---

## 当前闸门

- [x] 0.5.3 G7 视觉审阅关闭（2026-08-25）
- [x] 用户已打开并交付 A–D；本轮继续 E，按修订范围实施0.5.9.dev1
- [ ] 中枢 / gene / 协作稳定（Composer 多模态的放行条件）

---

*Created: 2026-08-25（G7 关闭后的 0.5.x 程序框）。*

2026-10-26：0.5.6.dev1 工序 B 已实现、验收并部署，关闭 G05–G11、G19。公共接入契约独立于 pi，非 pi fixture 与真实 pi 均验证；新默认执行路径已启用。验收：docs/audits/2026-10-26-execution-hardening.md。G12–G18、G20–G21 保持后续工序。

2026-10-27：0.5.7.dev1 工序 C 已实现、验收并部署；按确认范围关闭 G12–G16。五类资产真实执行、共享迁移、学习双链、凭据重绑后独立克隆均通过；业务验收库完成转换并启用。证据与真实/受控测试边界：`docs/audits/2026-10-27-gene-hardening.md`。

2026-10-27：0.5.8.dev1 工序 D 已实现、验收并部署，关闭 G18。真实双后裔会议/兽道交接/独立调度及后端重启通过；42 秒主线程停顿触发租约过期，停止凭据确认后 epoch 2→3、同一 execution 恢复完成，Host 未重启。证据：`docs/audits/2026-10-27-collaboration-hardening.md` / `.json`。G17、G20、G21 保留工序 E；不自动打开 Composer 多模态门禁。

2026-10-28：用户修订 E：`.omo/`、`.github/`继续不追踪，CI/CD本轮不维护；持久设计/计划移到docs；所有测试namespace可擦除，用初始化后的空库验证，不做历史数据兼容。执行计划为[0.5.9.dev1](0-5-9-lifecycle-delivery-hardening.md)。G20按该修订范围验收，不将忽略设计或未维护CI视为待修缺陷。

2026-10-28 交付：0.5.9.dev1 工序 E 已完成，关闭G17/G20/G21（G20按用户修订不含CI/CD）。统一删除与持久清理、真实pi停止及文件保留、路由拆分和失败回显均已核验；文档主本及能力映射可随Git交付。见[E验收](../audits/2026-10-28-lifecycle-hardening.md)和[部署证据](../audits/2026-10-28-deployment.json)。显式延期不自动开工。
