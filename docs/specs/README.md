# 设计主本

2026-10-28 用户确认：`.omo/` 与 `.github/` 继续不追踪，需要持久化的设计与计划从 `.omo/` 移出。此目录保存设计正文，`../plans/` 保存可交付执行计划；原本地路径只留跳转，不维持第二份正文。迁移来源与原文指纹见 [moved-documents.json](moved-documents.json)。

| 文档 | 角色 |
|---|---|
| [产品设计](audit-product-design.md) | D1–D16 功能与领域约束 |
| [设计结论](audit-conclusions.md) | 已锁定决策及原世代判断 |
| [歧义澄清](audit-ambiguity-clarifications.md) | 已签核语义 |
| [设计评审](audit-v4-design-review.md) | 附录 B 人工决议、附录 C 补充约束 |
| [命名与抽象](v5-rename-decisions.md) | v5 命名及 runtime 分层，后续更名按现行术语解释 |
| [v4 迁移规格](v4-0-migration-spec.md) | 原世代 schema/权限转换约束的历史记录，不是本轮历史数据兼容任务 |
| [原审阅](audit-review.md) | 原始设计反馈 |
| [原差距对照](audit-cross-reference.md) | 原世代差距快照 |
| [原实现审计](audit-implementation.md) | 原世代实现快照 |

原文中的旧名称、实现阶段、旧 Stub 和“无功能洞”判断保留其日期背景，不等同于当前实现事实。[路线图](../roadmap.md)、[能力矩阵](../capabilities.md)及 A–E 的契约/验收记录说明当前状态。运行协议以[统一接入契约](../runtime-integration.md)为准，命名以[现行术语](../terminology.md)为准。

当前删除及回收行为见[生命周期规范](../lifecycle.md)；[核验映射](../capability-verification.json)逐项关联规范、源码、自动测试及现场证据，由本地检查验证引用存在且受追踪。

未来需要修订时，更新受 Git 追踪的主本及来源；历史评审不覆盖写为新的验收结果。当前不维护 CI/CD，忽略规则保持原设计。
