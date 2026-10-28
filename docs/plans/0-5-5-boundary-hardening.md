# 0.5.5.dev1 边界固化执行契约

> 持久主本：2026-10-28 按用户要求从 `.omo/plans/0-5-5-boundary-hardening.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


状态：A–F 已完成。用户于 2026-10-25 批准执行；审计基线为 `50b0ac1`。G01–G04 已按[验收记录](../audits/2026-10-25-boundary-hardening.md)关闭。

## 批次与完成条件

| 批次 | 内容 | 状态 |
|---|---|---|
| A | 独立 orbstack PostgreSQL、会话数据库登记与回收、授权矩阵 | 已交付，测试库与业务库隔离 |
| B | 用户 API 大陆准入、资源祖先、原子授权、列表与流过滤 | 已交付与部署，全量回归通过 |
| C | 内部 API 与 Tunnel 的逐实例身份、撤销和凭据保护 | 已提交与部署 |
| D | 粮仓文件组件校验、目录句柄与符号链接防护 | 已提交与部署 |
| E | 大陆级 Provider 默认绑定、有效配置、标准代理与真实 pi | 已交付、迁移及部署，真实链路通过 |
| F | 全量回归、迁移、部署、双大陆与实例验证 | 已完成，测试资源按授权清理 |

本 proposal 关闭审计 G01–G04。任务注入、记忆回流、双写补偿、历史孤儿清理保留在原审计条目。

## 授权矩阵

所有租户入口先认证，再从最深资源解析真实祖先，验证大陆准入，然后检查操作原子。大陆准入要求有效 OrganizationContract 和至少一个有效 UserGene；NamespaceContract 不能单独授予大陆准入。平台超管可跨大陆运维，但不能绕过 system 目录只读或资源祖先一致性。

| 操作 | 原子 / 门禁 |
|---|---|
| 大陆元数据、区域与 Entity 目录、可见 scoped 目录读取 | 有效大陆准入；system 预置目录只读可见 |
| 大陆配置、Provider、代理、始祖默认配置 | can_manage_organization |
| 大陆成员和大陆合同授权 | can_manage_org_members |
| 区域、Entity、人工 Memory 追加 | can_manage_namespace |
| 生境创建、修改、删除，成员增删 | can_manage_workspace |
| 生境内容、Memory、转录、文件、运行状态读取 | can_view_workspace |
| 文件、拓扑与 Passage 编辑 | can_edit_workspace |
| 消息、Composer 运行、实例与 Harness 控制 | can_operate_workspace |
| Knowledge / AiGene / Capability / 会议 / clone | 各自既有专用原子，同时验证全部关联对象的归属 |
| 全局 UserGene 目录写入 | 平台超管；builtin slug / effect_scope 不可通过业务 API 修改 |

权限不包含其他原子；Org 与 Namespace 授权为并集。Membership 只表达在场，不改变合同。Namespace 授权不能提升为 Org 授权。新增对象的外键、目标用户、定时 payload 和 junction 必须验证归属。

列表在 SQL 中先授权、后分页和计数。X-Organization-Id 必须与资源一致；旧 org_id 参数不能覆盖它。401 表示未认证，403 表示无准入 / 无原子 / 归属冲突，404 用于边界检查后不存在的资源，422 表示非法输入；没有明确大陆上下文为 400。

Events 新增服务端解析的归属列和查询索引；历史事件不改写，可解析的按祖先过滤，不可解析的仅超管可见。流在每次事件或心跳前重新检查权限，撤权后停止发送。

## 实例、文件与模型契约

- 内部 API 使用 X-Eyot-Instance-Id 和 Bearer proxy_token，推导实例的大陆和生境；不接受共享 EYOT_API_TOKEN。poll / ACK / Hub / actor 均限制到认证实例；批量 ACK 混入其他实例时整批失败。
- 删除或换代撤销旧身份和 Tunnel；凭据只交付 K8s Secret，不出现在用户 API、日志、快照或事件中。
- 文件 name 为非空单组件，拒绝绝对路径、分隔符、点目录和 NUL；逻辑 parent_path 保留 /docs 表示。所有文件入口共用目录句柄操作，逐级禁止符号链接；移动同时检查源与目标。
- 始祖 Provider 默认绑定使用 organization_id + base_class_id 活跃唯一索引。旧绑定归属其 Provider 的大陆，不复制给其他大陆。
- 选择顺序：本大陆始祖绑定、System Hub 默认、小脑默认、最早创建的启用 Provider（同时间按 ID）。只有未配置才进入下一层；已配置但禁用、删除、归属错误、凭据或模型无效时明确失败。
- 标准 http_proxy / https_proxy / all_proxy / no_proxy，保留 use_proxy；HTTP/HTTPS URL 支持认证，SOCKS 返回 422。旧单地址映射 HTTP/HTTPS，新旧输入冲突返回 422。
- 后台和真实 pi 使用同一有效配置，关闭进程环境代理继承；内部 Backend/Tunnel 直连，代理失败不退回直连。后台新请求立即更新；已有实例重启后生效。
- Key、密码和 URL 中认证信息只写；未提交保留，代理显式 null 清空。环境引用只接受平台按大陆登记的引用，租户不得任意读取进程环境变量。
- pi 固定 0.83.0；自定义 Provider 转为原生配置，并使用真实 RPC 与受控上游验证。

## 验证与发布

测试 PostgreSQL 独占 eyot-boundary-test-055 namespace。EYOT_TEST_ADMIN_DSN 必须显式指定 postgres 管理库；模板和克隆数据库均带随机会话 ID，只回收本次成功创建且登记的名称。用户已授权本轮该环境的会话库回收，使用 EYOT_TEST_ALLOW_DROP=1。

逐批运行权限负例、正常 API 与 Portal 回归；最终运行后端全量测试 / lint、Portal 类型 / lint / 测试 / 构建、Host 测试 / 构建及真实 pi 的 Provider / 代理测试。不得禁用测试或以模拟执行宣称 Agent 业务通过。

每个独立改动在分支提交并合并本地 main，不 push。运行时改动必须构建镜像、执行 scripts/deploy-to-orbstack.sh、验证 Ready 与现场行为。只使用 orbstack，保留 eyot namespace、业务数据和历史孤儿。版本维持 0.5.5.dev1，关闭需所有 G01–G04 标准具备证据。

## 已交付的边界实现

A 的会话登记测试与部署前置检查已通过。数据库测试默认禁止真实 Kubernetes 客户端，部署相关用例必须显式提供替身；测试不会因读取宿主 kubeconfig 而创建实例资源。

B 在 `app/core/route_permissions.json` 登记业务入口策略，并由认证依赖统一执行。资源祖先从数据库解析，所有关联对象同时校验；列表通过 SQL 授权子查询过滤，流在事件和心跳前重新校验。Membership 不再自动创建合同或扩大权限。事件新增归属列，迁移为 `8c3f73feaac4`；既有初始迁移已冻结为原始 schema，避免 fresh install 提前引入未来模型字段。

目录继承和 Learning 产物同样遵守归属：外大陆私有能力、基因和始祖不能进入有效配置；产出能力记录来源 Entity 的大陆。系统预置目录只读；全局 UserGene 写入仅平台超管可用，Portal 同步呈现只读状态。

C 的 HTTP 与 Tunnel 共用实例认证器，校验实例、Entity、生境、区域及大陆均未删除且祖先一致。共享 API token 停止生成、注入与接受；Agent 事件限定为自身生命周期、检查点和心跳。ACK 混入其他实例时整批拒绝，Hub 与 report 以认证实例的生境为边界。

每次重新部署生成新的凭据；重启、停止、失败及删除撤销旧身份并关闭 Tunnel。Tunnel 在入站、出站和心跳时重查凭据，响应 turn 必须属于该实例。创建响应不再包含 proxy_token；运行配置、部署快照和审计事件隐藏凭据，验证错误不回显原始输入。已有运行实例需要通过重新部署取得新调用协议。

C 定向后端回归 106 个用例通过；补充的 Python 内部代理隔离与文本 token 保留用例单独验证。Portal 类型检查和 lint 通过。最终 F 后端全量结果为 1156 通过、0 失败、1 个既有跳过项。

D 的文件名与逻辑父目录由共用解析器验证。所有磁盘 I/O 从可信根目录开始使用 `dir_fd` 与 `O_NOFOLLOW`，文件写入采用临时文件加原子替换；读取、移动两端、递归删除和内部 Hub 读取均不跟随符号链接。归档恢复使用同一层，并将原文件查找限制到当前生境。

D 定向回归 57 个用例通过，包含正常创建/移动/删除/归档恢复、非法文件名、父目录和叶子符号链接，以及目录打开和叶子替换时的竞争场景；额外验证根目录符号链接与共享路径构造。数据库/磁盘双写补偿仍按原审计 G11 跟踪，本批不宣称解决跨介质事务问题。


E 的迁移为 `392fb7d5ac44`，从 `8c3f73feaac4` 升级；始祖绑定增加组织归属及活跃唯一索引，原记录按 Provider 的组织回填，旧代理保留认证转换为标准 URL。已有数据升级与 Alembic check 用例通过，未向其他组织复制绑定。

Provider 选择与所有后台模型调用使用真实组织上下文，包括 Composer 的后台路径、Python loop、System Hub、提示词生成、Learning 和模型列表获取。没有组织 Provider 时不会使用进程级 OPENAI key；已有 demo stub 仍明确标记为 stub，本批不关闭业务执行循环缺口 G09。部署需要有效组织 Provider。

HTTPX 按目标 URL 使用本组织代理，关闭环境代理继承。pi 使用专属 Provider ID、明确协议及模型 ID，`models.json` 仅保存 `$EYOT_PROVIDER_API_KEY`；Host/Tunnel 直连，pi 子进程独立注入代理及 TLS 设置。环境引用仅接受平台按组织登记的 `env:<reference>`。克隆只复制源组织自有 Provider，不能借错误绑定转移外组织凭据。

E 新增组织/凭据/克隆/迁移验证 15 个用例、后台真实 HTTP/TLS 出口验证 12 个用例通过。固定 pi 0.83.0 的 Host 测试 26 个通过，覆盖四协议、认证代理、HTTPS、ALL/NO_PROXY、故障不直连、含斜杠模型 ID，以及凭据值不执行命令/不递归展开。Portal 全量 307 个测试、类型检查、lint 和构建通过。

F 后端全量 1156 通过、1 个既有跳过项，lint 通过；既有数据升级及 Alembic check 通过。独立 orbstack 环境中，两组织共用 system 始祖，各自的后台与真实 pi 请求使用独立凭据、模型和认证代理；11 项完整链路与越权检查通过。现场发现并修复 pi 文本快照重复发送，转录复验通过。

代码已合并本地 main 并部署，六个实例镜像发布到 localhost:5001；backend、portal、postgres 均 Ready，schema 为 392fb7d5ac44。匿名 API 与浏览器登录页验证通过。10 个 QA 资源及其会话数据库按用户授权清理，保留 namespace 和 PostgreSQL；历史实例 namespace 数量未变。详细证据与剩余范围见[验收记录](../audits/2026-10-25-boundary-hardening.md)。
