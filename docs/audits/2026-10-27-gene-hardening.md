# 工序 C：基因、有效配置与学习闭环验收

2026-10-27，版本 `0.5.7.dev1`。C0–C5 已实现、验收并部署到 orbstack；按本次已确认范围关闭 G12–G16。G17–G18、G20–G21 不在本次关闭范围。设计决策见 [原审计 §8](2026-10-24-design-spec-implementation.md#8-工序-c-用户决策2026-10-26)，实现说明见 [gene-hardening](../gene-hardening.md)。

## 交付与验证

| 缺口 | 已交付行为 | 验证依据 |
|---|---|---|
| G12 | skill 正文/资源、command 模板、本地结构化 tool、MCP stdio/HTTP、LSP 诊断/定义/引用；打包保留执行配置 | 两只真实 pi 完成直接绑定与基因打包任务；模型请求中有实际工具结果和资源内容。Host 协议进程测试覆盖 HTTP MCP、取消、资源越界、校验和、缺依赖、名称冲突、坏输出 |
| G13 | 创建时复制默认绑定；删除后不回流；不可变版本、八位显示 hash、手动升级；实际回执才 applied | `test_effective_configuration.py`、版本与回执测试；真实升级的旧/新指纹、排空、停机、迁移、启动与回执；旧 owner/错误 hash 拒绝 |
| G14 | Knowledge 三态与统一启动快照；凭据密文保存、API/SYSTEM 不暴露、克隆后待绑定 | 快照/解析/接口测试；真实工具仅收到声明的凭据环境变量，受控模型请求无凭据明文；内置公开约定由种子明确为 content，用户未分类知识不被自动推断 |
| G15 | 经验→能力→基因；后裔→血脉→始祖→新血脉；预览、源校验、幂等重放与重启应用 | 真实 pi 写入经验后完成两条链；学习回归 103 项。LLM 使用 15 分钟有效的签名预览，提交复用确认的候选内容，配置/记忆改变或签名被改拒绝，升级预留期间禁止写回 |
| G16 | 私有能力/基因版本/知识独立复制；system 保留共享；namespace 不扩大为 org；凭据重绑 | 实际克隆重绑合成凭据，软删除源基因和能力后仍能部署并执行任务；大陆克隆测试验证命名空间重映射、零后裔复制、只有调用者的新合同 |

Portal 包含版本发布/选择、影响预览、保存目标与显式应用、阶段与失败/重试、实际/目标指纹、知识分类与三态。浏览器验证了失败升级在后端重启后仍保留；失败前未启动时使用升级冻结目标显示，不能把旧启动目标误当本次目标。

## 真实闭环

工具：`scripts/verify-genes-orbstack.py`。隔离 namespace 为 `eyot-gene-test-057`，数据库为注册的 `eyot_test_*`，模型、MCP/LSP 和凭据均为合成验收数据。pi 真实运行并执行工具；模型是受控协议服务，不调用付费供应商。

最后完整复跑源码基线：`db13c6eda4b642f04174a24f24e16cfd0ab4fa18`；此后仅补内置知识分类及部署开关接线，分别补回归和真实部署核对。

- 后裔：`586f603a-dfed-486d-ac5a-0f46289359a0`、`8ede7f92-0394-4d16-b74b-a1044ea718c2`。
- 打包后显式应用：`1b302212-7326-4104-ae43-df8aef72d653`。
- 共享格式迁移：`dc226171-b858-4f2d-9357-d1cc4ae9f047`。
- 原格式 `{old: 1}`，新格式 `{value: 1, migrations: 1}`。两个生境各自的共享目录均迁移一次；同一生境的消费者统一排空与停机。
- 长任务 held 时维持 draining，新增输入没有绕过门禁；任务完成后 prepare/verify/commit，再启动并收到实际应用回执。
- 随后完成记忆蒸馏/重放、能力打包、promote、transmute、新始祖创建血脉及独立克隆执行。

运行记录：`/tmp/eyot-057-live-08.log`、`/tmp/eyot-057-live-08.evidence.json`。原始 state 含合成测试令牌相关配置，仅保留在本机，不提交入库。

## 失败与恢复

真实迁移 Job 使用无 ServiceAccount 凭据、禁网络策略、Node 文件权限和 Linux seccomp 网络禁用。生产镜像中实测网络 socket 返回 EPERM。迁移只操作声明目录的副本；原目录/旧备份和 Job 证据保留，重试使用持久记录。

`verify-gene-failure-orbstack.py` 在私有 work 副本写入标记后注入 ENOSPC 错误。升级 `60efd9dc-39bf-4feb-bd59-869b564ff9cf` 连续两次失败，错误为 `upgrade.migration_failed`。独立只读 Job 确认标记没有进入原 work；active_hash 未变，Deployment 维持零副本，新增消费者被门禁拒绝。后端更新重启后，失败记录与重试入口仍可见。

这是受控 ENOSPC 错误注入，不是耗尽宿主物理磁盘。暂停/未结束执行等待、停止证明缺失、部分消费者未 ready、错误应用回执、超时 blocked 由数据库/独立执行者契约测试覆盖；不将这些测试描述为破坏真实集群的故障演练。超时不自动中断，失败不宣称已回滚。修复原因后显式重试；不提供未经迁移声明保证的自动降级。

公共执行契约由 `runtime-contract.test.ts` 中非 pi 执行者验证输入接受/应用、租约、暂停回执、断线持久重放与 fencing。当前生产适配仍是定制 pi，不代表已经交付第二种生产 runtime。

## 回归记录

| 验证 | 结果 | 本机日志 |
|---|---|---|
| 后端全量基线（`9fdd6e3`） | 1236 通过、1 跳过 | `/tmp/eyot-057-backend-all2.log` |
| 最终学习/蒸馏兼容回归 | 103 通过 | `/tmp/eyot-057-learning-final-all.log` |
| 克隆回归 | 36 通过；后续新模式大陆克隆并入学习测试 | `/tmp/eyot-057-clone-scopes.log` |
| 最终配置/回执/升级 | 14 通过 | `/tmp/eyot-057-target-backend.log` |
| 最终知识/种子/解析 | 14 通过 | `/tmp/eyot-057-knowledge-final.log` |
| Host 全量（含非 pi fixture、真实 pi 和迁移） | 37 通过 | `/tmp/eyot-057-host-final.log` |
| Portal 全量 | 52 文件、321 通过 | `/tmp/eyot-057-portal-final-all.log` |
| 类型检查、生产构建与变更文件 lint | 通过 | `/tmp/eyot-057-final-ui-build.log`、构建日志 |

全量后端数字属于标明的基线；收尾改动通过相关回归，不把旧全量数字冒充最终提交重新全跑。Vite 仍提示大 chunk 和已有模块静态/动态混合导入，不影响构建。

## 部署与存量转换

业务验收库经应用转换服务执行：3 条血脉、0 条基因、issues 为空；重复检查为 already_converted。未手工 SQL 修补，未改动 local-pgvector 的 eyot_dev。两条系统知识的分类由启动种子更新；没有批量推断用户知识。

最终部署 `scripts/deploy-to-orbstack.sh` 成功。后端容器实际读取 `EYOT_GENE_VERSIONS_ENABLED=True`；backend/portal/postgres 均 Ready。开关通过 Secret 引用传入，部署脚本保留已经启用的值。新安装仍默认 false，先预览并执行转换再显式启用。

镜像摘要：

- backend：`sha256:7aaa99156e13ea322fd625af934edc8de92c9723dcf1cdc5cb6c84dbdeac818d`
- portal：`sha256:a4f2764e7d8fd44716021e3e3dcfcb5e13833283234722b06911716a52cb2f5c`
- instance-base：`sha256:939993b7b826b775414c82db6dcfbfc97f651c835251d422c0b52ead40a80b6a`，pi `0.83.0`，Host 和五个始祖镜像已重建推送。

部署日志：`/tmp/eyot-057-verified-deploy.log`。没有删除 eyot namespace，也没有自动升级或重启业务后裔。运行配置仍须显式应用并收到实际回执。所有实现提交合入本地 main，不 push；隔离验收资源和故障证据保留。
