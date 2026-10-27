# 工序 D：协作与调度验收

2026-10-27，版本 `0.5.8.dev1`。D0–D3 已实现、验收并部署到 orbstack，关闭 G18。G17、G20、G21 保持工序 E；本次不打开 Composer 多模态门禁。六项已确认决策见[协作与调度契约](../collaboration-hardening.md)。机器可读记录见[验收数据](2026-10-27-collaboration-hardening.json)。

## 交付行为

| 范围 | 已交付结果 | 验证 |
|---|---|---|
| 会议 | 逐位 AI 参与者的实际输入、执行和结构化结果；生命周期、执行结果、人工验收分开；部分失败不算成功 | 两只真实 pi 中一只受控失败，拒绝整场验收；显式恢复和幂等重跑后再接受人工验收。会议仍须手动开始、结束，不增加自动主持 |
| 定时任务 | 绑定生境内 Entity，触发时找活跃 Instance；保存 IANA 时区；漏跑合并到最近一次，同一调度不重叠 | 独立任务在真实忙碌 pi 上保持 due、尚无 input_id；后端重启后保留记录，恢复后使用不同 execution_id 执行 |
| 持久记录 | 实际后裔、输入、执行、配置指纹、结果、错误和重跑来源；取消仅撤销未来派发 | 调度/会议协调器和队列回归；显式重跑同一幂等键返回同一业务记录。共享执行按真实应用输入计算，不把入队当作执行成功 |
| 后裔交接 | `collab_send` 经过当前执行身份、同生境目标和兽道门，复用三态投递与 ContentRef | fox 向 beaver 交接共享文件，接收方实际读取并写出产物；notify 不唤醒空闲模型；删除兽道后目标没有执行 |
| Portal | 目标血脉、时区、任务正文和投递方式表单；逐人结果、执行历史、失败、显式重跑与人工验收 | 浏览器实际核对会议、调度历史和表单，截图见下方。保留原有界面体系 |

所有公共规则沿用[统一运行时契约](../runtime-integration.md)；pi RPC、session 和扩展细节保留在适配层。人工暂停和 breaker 不会被定时唤醒绕过。通知只记录为 recorded，不声称完成了模型工作。配置指纹在实际执行创建时冻结。

## 真实双后裔

入口：`scripts/verify-collaboration-orbstack.py`。产品源码基线 `342ffe37a0ecb67456337524c852209b29464601`；其后仅调整验收脚本与文档。

- namespace：`eyot-gene-test-057`；登记库：`eyot_test_689643b7f91a_f25ac8b66c23`。
- 真实 fox / beaver 后裔：`9ed0e69b-c443-4587-8183-e2701f986ac5`、`047287b2-484d-4597-b7a0-29aa51933a28`。
- 会议：`88cfbab9-8bfd-48b1-a89a-adf8735e6c87`，受控部分失败、显式结束、重跑去重和人工接受均通过。
- 调度：`0d06118d-7fea-490c-b5d8-03f355b3dc1c`；等待记录 `9911e6fb-02f2-4703-af9b-c6ce096e00cc` 在重启后仍保留。
- 独立执行：`0247a217-78b8-49d7-aea4-d87d5f8e565c`，与原忙碌任务分开；报告包含实际共享文件写入和读回验证。随后通过公开 API 停用调度并人工接受结果。

pi 和工具真实运行；模型是受控协议服务，不调用付费供应商。失败由受控模型报告注入，不是供应商事故。本轮隔离环境关闭基因版本开关，专测协作传输；非空配置指纹和配置门由相关回归覆盖，五类资产真实执行仍引用工序 C 验收。本轮未把第二种生产 runtime、自动多轮会议或跨生境广播记为已交付。

日志和原始结果：`/tmp/eyot-058-live5.log`、`/tmp/eyot-058-live5.evidence.json`。原始 state 含合成验收凭据相关配置，只留本机，不入库。

## 故障与安全恢复

真实重启验证发现，原生连接重置可使 Host 在提交停止凭据前退出，继任者因此被 `runtime.recovery_unconfirmed` 拒绝。修复本地钩子 Socket 和原生 stdio 的错误处理；原生传输故障先停止并确认进程，再提交停止凭据。接管条件未放宽，没有增加 Python 执行旁路。

补充入口：`scripts/verify-collaboration-lease-orbstack.py`。在真实 pi 到达安全 checkpoint 并暂停后，通过容器回环 Node inspector 阻塞 Host 主线程 42 秒，超过 30 秒租约。恢复线程后旧 pi 确认停止，持久停止凭据交付，再建立新租约；显式 resume 恢复同一个 execution。

- owner epoch：2 → 3。
- 原执行及完成执行均为 `1dece198-eab7-4f43-a669-bf0df5994e16`，最终 completed，报告 outcome=ok。
- Host Pod UID 保持 `807d5093-731c-45c5-b13a-7b212057cf4a`，重启次数保持 0。
- 日志：`/tmp/eyot-058-lease2.log`；结果：`/tmp/eyot-058-live5.lease.evidence.json`。测试结束关闭回环调试接口。

这是受控线程停顿及租约过期验证，不是节点故障演练。初次尝试在容器内向 PID 1 发送 SIGSTOP，没有实际造成预期停顿；不将该尝试算作通过证据。独立于 pi 的执行者另以公共契约测试验证持久重放、应用回执及 fencing。

## 回归与浏览器

| 验证 | 结果 | 本机日志 |
|---|---|---|
| 后端全量（D0–D3 基线） | 1265 通过、1 跳过 | `/tmp/eyot-058-backend-all.log` |
| 后续配置与执行事实 | 43 通过 | `/tmp/eyot-058-config-facts.log` |
| 后续批量锁、会议与交接 | 31 通过 | `/tmp/eyot-058-final-batch-locks.log` |
| 后续独立/共享结果归属 | 11 通过 | `/tmp/eyot-058-result-facts.log` |
| 最终动作 schema、交接与业务记录 | 15 通过 | `/tmp/eyot-058-schema-final.log` |
| Host 全量，含真实 pi 与非 pi 执行者 | 39 通过；TypeScript 构建通过 | `/tmp/eyot-058-host-tests-final.log` |
| Portal 全量 | 54 文件、324 通过；lint、类型检查与构建通过 | `/tmp/eyot-058-portal-all.log`、构建日志 |

后续回归有重叠，不相加；旧全量数字不冒充最终提交重新全跑。Vite 既有 chunk 警告继续跟踪工序 E。

浏览器通过实际隔离 Portal 核对了会议逐人结果与人工验收、停用后的调度成功记录和执行编号，以及目标/时区/正文/投递方式表单。截图：`/tmp/eyot-058-browser-meeting.png`、`/tmp/eyot-058-browser-history.png`、`/tmp/eyot-058-browser-form.png`。隔离后端禁止 K8s 访问，其 watchdog 横幅符合该配置；主环境另行核验健康，不据此关闭 G21。

## 部署与保留资源

最终 `scripts/deploy-to-orbstack.sh` 成功，日志 `/tmp/eyot-058-deploy-final.log`。backend、portal、postgres 均 Ready；实际迁移头 `40fb47bd5a27`。主环境 runtime v2 和 gene versions 保持启用，六个关键协作模块的 Pod 源码 SHA-256 与本地一致。主 Portal 登录页浏览器渲染通过，API 代理对未登录的 `/api/v1/workspaces` 返回预期 401。

| 镜像 | 实际本机镜像 ID |
|---|---|
| backend | `sha256:7f56dd7dc488cd4f8e63daf18f79f981aafa8e153c5837e2632fad24680c709e` |
| portal | `sha256:5b66479ac23d62aa7d4a21ba91beb3dcb1fa7cdf05e47498289a4b5ddccab1b8` |
| instance-base | `sha256:2aa2525cc1fa19955c17885880e31a0b1b2fd3e4bb189ce08b9a9768ddec307f` |

Host 1+5 镜像已重建推送本机 registry；base manifest 摘要 `sha256:62886c696653c2c2d473bf67c765225eb42681979165ef829710e61dc8b4589f`，pi 固定 `0.83.0`。存量业务后裔没有自动重启；获得新交接工具仍须走显式重启/应用流程。

验收期间触及节点 Pod 上限。经用户明确确认，保存日志后将 `collab-qa-4f52dcea509b` 和 `collab-qa-fdafc01cd24c` 的 backend/upstream/portal/host-a/host-b 共 10 个 Deployment 缩容到 0；保留定义、Secret 和测试数据库。日志快照在 `/tmp/eyot-058-retained-qa-logs/`。本次最终验收环境继续运行；没有删除 namespace 或数据库，没有修改 local-pgvector 的业务库。所有实现按 Cyame 身份原子提交并合入本地 main，不 push。
