# 当前能力与验收矩阵

当前实现波：0.5.9.dev1 工序 E 已实现、验收并部署，关闭 G17/G20/G21（G20按用户修订范围）。以下以明确源码、自动测试和现场证据描述能力，旧快照不能代替当前验收。

| 规范与能力 | 实现入口 | 自动验证 | 现场与状态 |
|---|---|---|---|
| [A：租户身份与权限](boundary-hardening.md) | `app/core/route_permissions.json`、`resource_scope.py`、`permissions.py` | `test_instance_identity_boundaries.py`、`test_provider_boundaries.py` | [边界验收](audits/2026-10-25-boundary-hardening.md)，已交付 |
| [粮仓文件边界](boundary-hardening.md) | `app/services/fornix_*`、`app/api/v1/central_hubs.py` | `test_fornix_path_boundaries.py` | A及[执行验收](audits/2026-10-26-execution-hardening.md)，已交付 |
| [统一运行时](runtime-integration.md) | `runtime_coordinator.py`、`execution_store.py`、Host `runtime-session.ts` | `test_execution_foundation.py`、`test_runtime_events.py`、非pi执行者契约 | [B验收](audits/2026-10-26-execution-hardening.md)，已交付；当前生产适配为pi |
| [队列与安全点](execution-hardening.md) | `runtime_queue.py`、Host `pi-adapter.ts` | `test_runtime_queue.py`、真实pi回归 | B及[D验收](audits/2026-10-27-collaboration-hardening.md)，已交付 |
| [持久流与恢复](execution-hardening.md) | `runtime_stream`、`runtime_coordinator.py`、Host journal | `test_runtime_stream.py`、Host `runtime-contract.test.ts` | B及D的42秒租约中断恢复，已交付 |
| [配置、资产与学习](gene-hardening.md) | `app/core/effective_config.py`、`upgrade_driver.py`、学习API | `test_effective_configuration.py`、`test_gene_versions.py`、`test_learning_clone_versions.py` | [C验收](audits/2026-10-27-gene-hardening.md)，已交付 |
| [会议、调度与交接](collaboration-hardening.md) | `collaboration_runs.py`、`peer_messages.py`、`brainstem_runner.py` | `test_collaboration_runs.py`、`test_collaboration_definitions.py`、`test_peer_messages.py` | D验收，已交付 |
| [生命周期 G17](lifecycle.md) | `lifecycle.py`、`runtime_reclaimer.py`、`lifecycle_coordinator.py` | `test_lifecycle_deletion.py`、`test_lifecycle_reclamation.py` | [E验收](audits/2026-10-28-lifecycle-hardening.md)、[真实pi/K8s](audits/2026-10-28-lifecycle-k8s.json)，已交付 |
| [持久规范 G20](specs/README.md) | `docs/specs/`、`docs/plans/`、[核验映射](capability-verification.json) | `check-project-contract.py --tracked`、干净Git导出 | E验收及[部署指纹](audits/2026-10-28-deployment.json)，按修订范围已交付；CI/CD不维护 |
| [前端工程 G21](lifecycle-delivery-hardening.md) | Portal路由、IDE、账户回执 | Portal329项、lint/类型/构建与浏览器9项 | [加载证据](audits/2026-10-28-portal-loading.json)，冷启动登录JS减少63%，已交付 |

源码入口中的 `app/` 位于 `eyot-backend/`；测试名位于其 `tests/`。Host验证位于 `eyot-instance-host/test/`。本轮空库验证不要求兼容历史业务数据；现有历史审计保留来源，不作为数据迁移任务。

明确未交付：第二种生产 runtime/attach、无兽道真实小脑业务、Composer多模态、Session engine v2、Voice/频道、工单搭网、通用广播或插件平台。它们仍须独立 proposal，不通过“清单已同步”自动放行。

本轮本地全量后端首跑1278通过、7项环境夹具失败、1项既有跳过；修正K8s模拟/本地模式后对应两组19项通过，详见[验证明细](audits/2026-10-28-validation.json)。未将首次失败写成单次全绿。
