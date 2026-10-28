# 删除、运行回收与保留存储

当前实现为 `0.5.9.dev1`，依据为[工序 E 契约](lifecycle-delivery-hardening.md)。普通产品删除与用户明确授权的测试环境擦除分别处理。

## 删除事务

Organization、Namespace、Workspace、Instance 及拓扑后裔席位删除使用统一服务。Entity 仍要求先删除活跃 Instance。事务按大陆串行业务写入，再锁定实际 Instance；并发创生或写入等待后重新核验祖先。按归属软删除子树，撤销凭据、未来调度、待办输入和未完成部署，然后提交清理意图并断开连接。

Workspace 删除保留其它 Workspace 共用的 Entity；Namespace/Organization 删除级联各自私有资产；其它大陆及系统公共资产保持原归属。删除退出活跃业务，并不宣称进程已停止。历史执行在现场停止确认后记录 interrupted，不伪造控制 applied。

## 清理记录

`RuntimeCleanup` 在原业务软删除后仍保留，冻结祖先、操作键、首次人类请求人、资源 UID 与存储保留策略。无人认领的系统清理可记录首次人类请求人，后续幂等请求不改变原回执归属。同一 Instance 同时最多一条未完成清理。

| 状态 | 事实 |
|---|---|
| pending | 意图已持久化，尚未尝试 |
| running | 本次尝试进行中，仍需现场确认 |
| failed | Kubernetes 查询或操作失败，可显式重试 |
| blocked | UID变化、归属冲突、未知资源或停止超时，需要核查后重试 |
| completed | 现场资源已消失，`stopped_confirmed=true` |

协调器用数据库行锁互斥，尝试前持久化次数及截止时间，删除前持久化资源清单。进程重启后继续同一清单；失败不会丢失或采用替换资源。K8s 删除使用 UID precondition，受控后继由前台 GC 停止；正在终止的 Pod 不能作为已停止证据。新部署在未完成清理时被拒绝。

部署写操作持有 Instance 锁并复核凭据及 DeployRecord，删除等待在途操作结束，禁止旧流程后续创建运行体。普通部署失败及取消使用持久清理；协调升级保留既有迁移失败证据。

## 存储与巡检

普通回收保留 namespace、PVC、共享文件、私有工作文件及审计。不通过 namespace 删除间接擦除 PVC，不提供自动恢复或跨大陆读取入口。

平台巡检保存 namespace 名称/UID、数据库身份、分类和观测时间：无身份、归属冲突、已删除但没有清理、保留存储或回收后出现运行资源。它只读发现，不接管或删除未知 namespace。实际处理须检查当时 UID 并遵守明确授权。本次已执行的546个测试 namespace 擦除见[重置记录](audits/2026-10-28-test-reset.json)，不是普通产品删除策略。

## API 和 Portal

| API | 权限/含义 |
|---|---|
| `GET /api/v1/runtime-cleanups` | 当前用户自己的回执；平台管理员可读全部 |
| `GET /api/v1/runtime-cleanups/{cleanup_id}` | 同上；不依赖原大陆的活跃合同 |
| `POST /api/v1/runtime-cleanups/{cleanup_id}/retry` | 原请求人或平台管理员；failed/blocked重新入队，沿用冻结清单；completed幂等返回 |
| `GET /api/v1/runtime-orphans` | 平台管理员，未处理观测清单 |
| `POST /api/v1/runtime-orphans/scan` | 平台管理员，只读扫描；失败明确503 |

各级 DELETE 仍返回204，表示删除事务受理。账户页展示状态、停止事实、资源 UID 和重试；平台账户另有巡检预览。回执权限不重新开放已删除大陆的业务数据。

## 验证与边界

源码、测试和现场对应见[能力矩阵](capabilities.md)，真实 pi/K8s 验收和文件读回见[证据](audits/2026-10-28-lifecycle-k8s.json)。空库由 Alembic 初始化，种子由应用注入；不包含历史数据转换或旧资源格式接管。

当前不维护 CI/CD，不提供数据永久擦除，不自动清理孤儿，不改变在途工具未知副作用的既有执行约定。
