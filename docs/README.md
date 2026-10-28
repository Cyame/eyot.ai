# Eyot docs

活文档在本目录；历史 PRD 与旧子系统说明只在 `archive/`。冲突时以设计 SoT 为准，不以 archive 为准。

产品句：**Eyot 是 harness for harness**——外层组网调度，内层每只后裔是按角色装好的 harness 入口。远期工单入口见 [`design.zh.md`](design.zh.md) §10.3。

| 读什么 | 文件 |
|---|---|
| **中文术语（给人读）** | [`terminology.zh.md`](terminology.zh.md) |
| **中文产品设计（给人读）** | [`design.zh.md`](design.zh.md) |
| **中文架构（对照实现）** | [`architecture.zh.md`](architecture.zh.md) |
| **后裔统一接入契约（G06 设计约束）** | [`runtime-integration.md`](runtime-integration.md) |
| **协作与调度契约 / G18 验收** | [`collaboration-hardening.md`](collaboration-hardening.md) · [`工序 D 验收`](audits/2026-10-27-collaboration-hardening.md) |
| **工序 E：生命周期与交付（实施中）** | [`lifecycle-delivery-hardening.md`](lifecycle-delivery-hardening.md) · [`执行计划`](plans/0-5-9-lifecycle-delivery-hardening.md) |
| **当前能力与验收矩阵** | [`capabilities.md`](capabilities.md) |
| **部署和空库验证** | [`operations/orbstack.md`](operations/orbstack.md) |
| 英文术语（代码 / agent） | [`terminology.md`](terminology.md) |
| 代码名 ↔ 界面名对照 | [`metaphor-name-table.md`](metaphor-name-table.md) |
| 系统蓝图 + 当前程序 | [`roadmap.md`](roadmap.md) |
| API 约定 | [`api-architecture.md`](api-architecture.md) |
| 日志 / 事件 / 队列 | [`observability.md`](observability.md) |
| **功能 Stub 与未闭环清单** | [`functional-stubs.md`](functional-stubs.md) |
| **设计 SPEC 与实现缺口审计 2026-10-24** | [`audits/2026-10-24-design-spec-implementation.md`](audits/2026-10-24-design-spec-implementation.md) |
| v4 功能收口索引（已完成） | [`prd-v4.md`](prd-v4.md) |
| 归档 | [`archive/README.md`](archive/README.md) |

**持久设计与计划主本**：

- 功能面及已签核补充：[`specs/README.md`](specs/README.md)。
- 命名：[`specs/v5-rename-decisions.md`](specs/v5-rename-decisions.md)。
- 当前程序和执行计划：[`plans/README.md`](plans/README.md)。
- `.omo/` 只用于本地规划过程和跳转，`.github/` 当前不维护 CI/CD；两者继续忽略。需要长期保存的正文直接放入本目录，不依赖被忽略的文件。
