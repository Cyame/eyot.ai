# 0.5.5.dev1 边界固化验收

本轮 A–F 已完成，关闭原审计 G01–G04。实现与验收工具已合并本地 main，代码验收点为 `a063d90`；未 push。[机器记录](2026-10-25-boundary-hardening.json) 保存测试结果、实际镜像、受控请求与清理范围。

## 关闭结果

| 条目 | 已实现行为 | 验证依据 |
|---|---|---|
| G01 租户授权 | 211 个入口登记策略；认证后解析真实祖先、验证大陆准入及独立操作原子；SQL 过滤先于分页与计数；流在发送前重查；system 目录只读 | `tests/test_boundary_authorization.py`、`test_v4_0_auth_scope.py`；真实双组织 API 负例、列表及转录隔离 |
| G02 文件路径 | 文件名单组件校验；所有文件入口统一目录句柄和禁止符号链接；移动校验两端，归档恢复限制当前生境 | 文件定向回归覆盖正常 CRUD、绝对路径、父目录、符号链接及竞争替换；现场合法创建成功、非法名称 422 |
| G03 实例身份 | 内部 HTTP 与 Tunnel 共用逐实例认证；服务端推导祖先；整批拒绝跨实例 ACK；重启、删除和失效撤销凭据；用户输出及运行快照隐藏凭据 | `tests/test_instance_identity_boundaries.py`；真实 Host 认证、跨实例 poll 和混合 ACK 负例，队列记录保持不变 |
| G04 Provider | 始祖默认绑定按组织唯一；严格校验候选归属和有效性；标准代理、凭据只写、平台登记环境引用；后台与原生 pi 使用同一配置 | 既有数据迁移；后台 HTTP/TLS 出口；固定 pi 四协议；真实双组织不同 Key、模型及认证代理，SSE 与转录一致 |

有效 Provider 选择顺序、原子矩阵、凭据及代理输入语义见[执行契约](../boundary-hardening.md)。显式失效配置报错，只有未配置的层次才继续选择。环境代理不能覆盖组织配置，代理失败不退回直连。

## 回归和迁移

| 检查 | 结果 |
|---|---|
| 后端完整 pytest | 1156 通过，0 失败，1 个既有跳过项；2135 秒 |
| 后端 ruff | 通过 |
| Portal | 307 个测试通过；类型检查、lint、生产构建通过 |
| Instance Host | 26 个测试通过；TypeScript 构建通过 |
| 实际模型协议 | pi 0.83.0：Completion、Responses、Anthropic、Gemini |
| 出口行为 | HTTP/HTTPS 认证代理、ALL_PROXY、NO_PROXY、关闭环境继承、TLS 失败及代理失败不直连 |
| 凭据行为 | 组织 Key 和模型匹配；Key 不作为命令执行、不递归展开；日志及原生模型文件不泄漏托管凭据 |

唯一跳过项是原有 `test_phase9_migration.py::test_round_trip_preserves_data_three_passes`：旧 hex_q/hex_r 迁移已在历史重建时移除。本轮没有新增 skip 或禁用测试。

迁移链为 `5f5406b9dcf8 → 8c3f73feaac4 → 392fb7d5ac44`。初始迁移冻结为原始 schema；后续迁移由 autogenerate 生成并审阅。已有数据升级用例验证：旧始祖绑定归属其 Provider 的组织、不会复制给其他组织；旧代理认证转换保留；升级后 Alembic check 无 schema 差异。

完整链路验收曾发现 pi 的文本快照与增量被重复发送，最终转录翻倍；`2b97b8f` 修复 Host 适配，并在四协议真实 RPC 中校验拼接文本与最终回复。复验按当前 turn 检查持久化结果，避免历史转录掩盖错误。

## orbstack 实际链路

隔离 namespace `eyot-boundary-test-055` 内使用会话登记的合成数据库、独立后端、两个真实 Host 及受控模型/代理服务。后端不挂载 Kubernetes 凭据，不会创建实例 namespace。两组织使用同一 system 始祖，但各自拥有 Provider、Key、模型和代理认证。

11 项受控检查通过：两侧均完成 API → Tunnel → 原生 pi → 自有认证代理 → 受控模型 → SSE → 转录；后台 System Hub 同样使用本组织的配置。跨组织读取、内部跨实例 poll 和混合 ACK 被拒绝，文件路径非法输入被拒绝。受控上游未记录认证或模型错配；未调用付费外部模型。

检查环境 `eyot` 的 backend、portal、postgres 均 Ready，schema 为 `392fb7d5ac44`。浏览器实际渲染登录页，匿名 API 返回标准 401；登录后的双组织行为由隔离环境合成账号验证。对业务库仅执行只读复核：活跃实例仍为 creating 1 条、failed 1 条，Memory 0 条，数量及状态与审计基线一致。

六个实例镜像已发布到 `localhost:5001`；macOS 占用 5000，旧 registry 容器已停止。部署脚本将仓库地址传给后端并保留配置，registry 探针有连接及总超时。新 Eyot registry 与其数据卷保留运行。

用户明确批准后，按登记名称及标签清理 10 个 QA 资源，并确认对应测试库已不存在。保留测试 namespace 和 PostgreSQL。历史 namespace 仍为 Eyot 59 个、Cocoa 466 个；未扩大历史孤儿清理范围。

## 后续范围

G05–G21 保持原审计状态。本轮真实聊天链路验证不代表 inject 已进入模型、记忆回流、完整 Harness 控制或 Boulder 恢复已完成。文件/数据库双写补偿、历史孤儿回收也继续按原条目跟踪。下一批按原固化程序推进实际 Host 的投递与上报，不能用入队或 ACK 代替模型确实收到任务的证据。

## 关键提交

- `44f3f9a`：独立数据库与会话登记；`eb9cbf7`：构建上下文及集群限制。
- `b584316`、`bc949b7`：授权、祖先及合同原子引用。
- `799ebe0`：实例身份与凭据撤销；`fec8178`：文件边界。
- `8c928ef`：Provider 与代理链路；`2b97b8f`：真实文本去重。
- `9c3d241`：模型目录代理契约测试；`b62f121`：镜像仓库一致性。
- `a063d90`：可复现双组织/实例验收及精确清理工具。
