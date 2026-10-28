# 0.5.9.dev1 工序 E 验收记录

状态：执行中。范围以[工序 E 契约](../lifecycle-delivery-hardening.md)及[执行计划](../plans/0-5-9-lifecycle-delivery-hardening.md)为准；不维护 CI/CD，不做历史数据兼容。

## E1：逻辑删除与清理意图

在新建 `eyot-lifecycle-test-059` 的初始化数据库验证。迁移 `14617ece75c2` 由 Alembic autogenerate 生成，只增加清理与孤儿记录的 schema。

统一 Organization、Namespace、Workspace、Instance 及无活跃 Instance 的 Entity 删除，按归属软删除业务子树；撤销 Instance 凭据、调度及部署，保留审计和持久清理记录。业务写请求先取得大陆事务锁并重新核验祖先；创生服务同样复核。Workspace 删除保留其它 Workspace 共用的 Entity，公共系统资产及其它大陆保持原归属。

验证：层级级联、跨大陆保留、身份撤销、保留文件、清理幂等、并发创生/删除共6项通过；Instance 端点3项通过。配套 Organization 与边界回归共57项通过。首次65通过/1失败为旧测试仍要求删除整个 namespace，已更新为持久 pending 且保留 PVC；随后端点与级联9项通过。所改文件 Ruff 通过。

本单元只确认删除已受理与身份撤销，不声称 Pod 已停止。实际资源回收、失败与重启验收由 E2 完成。
