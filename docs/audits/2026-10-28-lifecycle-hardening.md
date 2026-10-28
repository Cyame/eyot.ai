# 0.5.9.dev1 工序 E 验收记录

状态：执行中。范围以[工序 E 契约](../lifecycle-delivery-hardening.md)及[执行计划](../plans/0-5-9-lifecycle-delivery-hardening.md)为准；不维护 CI/CD，不做历史数据兼容。

## E1：逻辑删除与清理意图

在新建 `eyot-lifecycle-test-059` 的初始化数据库验证。迁移 `14617ece75c2` 由 Alembic autogenerate 生成，只增加清理与孤儿记录的 schema。

统一 Organization、Namespace、Workspace、Instance 及无活跃 Instance 的 Entity 删除，按归属软删除业务子树；撤销 Instance 凭据、调度及部署，保留审计和持久清理记录。业务写请求先取得大陆事务锁并重新核验祖先；创生服务同样复核。Workspace 删除保留其它 Workspace 共用的 Entity，公共系统资产及其它大陆保持原归属。

验证：层级级联、跨大陆保留、身份撤销、保留文件、清理幂等、并发创生/删除共6项通过；Instance 端点3项通过。配套 Organization 与边界回归共57项通过。首次65通过/1失败为旧测试仍要求删除整个 namespace，已更新为持久 pending 且保留 PVC；随后端点与级联9项通过。所改文件 Ruff 通过。

本单元只确认删除已受理与身份撤销，不声称 Pod 已停止。实际资源回收、失败与重启验收由 E2 完成。

## E2：协调器与部署互斥

已实现持久回收、重启续办、显式重试和平台孤儿预览；回执仅原请求人及平台管理员可访问，删除原大陆后仍可查询。清理冻结 namespace/资源 UID，保留 namespace/PVC/共享及私有目录，出现归属冲突、UID 改变或查询失败分别阻断/失败，只有实际资源消失才确认停止。

各 K8s 部署写操作持有 Instance 行锁，删除等待已在途创建完成并阻止后续创建；失败及取消部署也进入持久清理。拓扑席位删除统一经过同一入口。升级协调器复查消费者，迁移资源及普通部署均使用真实 Instance ID 标签。本地 K8s 客户端拒绝非 orbstack context。

验证：清理故障/重启、UID变化、不明工作负载、GC后继、删除后回执权限及在途部署互斥9项，联合级联/部署/升级共35项通过；另已执行部署服务/边界15项通过，K8s客户端3项通过。后端应用 Ruff、diff检查通过。首次失败为旧 namespace 删除断言和非数据库升级假对象；已更新测试以检查持久清理，并使用真实数据库升级记录检验复查。

本节尚未完成隔离真实 K8s/文件读回验收，不关闭 G17。
