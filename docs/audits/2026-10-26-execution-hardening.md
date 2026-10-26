# 0.5.6.dev1 工序 B 验收

范围：G05–G11、G19。已实现、验收并部署，以上缺口关闭。部署后已核实 `runtime_v2_enabled=True`，backend/portal/postgres Ready，Chromium 实际渲染登录表单。公共边界遵守 [统一接入契约](../runtime-integration.md)，pi 仅为首个生产 adapter。

## 可复验依据

- 后端全量：1202 passed、1 skipped；后续能力协商/恢复用量/迁移/经验定向 30 passed，状态首次读取与 owner 认领并发定向 14 passed；最终契约切换回归 16 passed。
- Host：30 passed，覆盖独立非 pi 执行者、四种原生 provider 协议及代理/凭据隔离、真实 pi 安全点、快照继续、所属工具中断、断线停机事实回放；TypeScript build 通过。
- Portal：315 passed；生产构建、Biome 通过。后端 app/tests 全量 Ruff 通过。
- 粮仓：66 项文件回归、后续 33 项故障/恢复/API 检查通过。真实字节、二进制归档、挂载缺失、索引失败 202、journal 重放和失败无副作用不复活均有测试。
- G19：55 项后端回归通过，含区域并发 hook、普通 API/服务入口保护、组织/生境克隆生命周期、专用主脑读写与重启。
- 隔离 K8s 真实 backend–Host–pi：16 项检查通过，详见[机器证据](2026-10-26-execution-evidence.json)。运行号 `a33410569c21`；源码 `65334b3a28e61d3ff761d7bff226c5f9c7c1896e`；零付费模型调用。
- Linux PID 1 Host 对双重 fork、脱离原进程组工具的停机验证通过，fixture 为 `scripts/fixtures/owned-processes.test.mjs`。

全量测试过程中，旧隔离 PostgreSQL 的 8Gi emptyDir 超限被 K8s 驱逐。已新增独立 `eyot-execution-test-056` 命名空间和 64Gi PVC，完整回归在新环境通过。未删除业务库、未执行手工业务数据修补。测试库和验收资源保留。

## 逐项结论

| 缺口 | 已验证的闭环 |
|---|---|
| G05 | 持久输入经过 Host，notify 只记录；soft_inject/wake 在原生上下文观察后才 applied。真实 pi 调用 hub_write/read、topology_status、checkpoint、report_event 和 Memory 工具。 |
| G06 | 请求与事实分离；pause 等在途模型与工具批次完成后 applied，resume 继续同一上下文；真实所属工具停止后才确认 interrupt。四种 breaker 均经真实控制路径取得 applied。独立非 pi 执行者验证同一协议；未声明能力返回 unsupported。 |
| G07 | 实际结构化报告及显式经验持久化、来源去重。新的 Host 在同 Entity 的另一生境实际读回既有经验和报告；未知来源用量保留 unknown。 |
| G08 | 两组织同 slug 不串身份；多条输入共享 execution 与一份回复。入队事务即绑定执行，防止暂停/恢复与收尾竞争拆成第二次执行。 |
| G09 | 双订阅得到相同有序事件；Last-Event-ID 续读无重漏；另一输入订阅同一终态。转录超过 500 条仍有稳定游标分页；断线、错误与过期快照有显式状态。 |
| G10 | Instance 行锁、owner epoch、30 秒租约、幂等、ACK 丢失与重试、TTL、清扫和旧 owner 拒绝均有 DB 测试。离线自停后先回放停机证明，再初始化替代执行者。 |
| G11 | 真实 pi 在确认安全暂停后被终止，服务端确认旧执行者停机后恢复；保持暂停直到显式 resume。工具阶段退出明确 recovery_unsafe，不重跑未知副作用。快照保留 Boulder 与累计用量；就绪来自模型配置、扩展、认证与租约。文件系统为真源，DB 索引可由 journal/扫描补偿。 |
| G19 | 公共输入不能设置系统标记，普通写接口、引入/克隆服务和 @ 消息不能改写或唤醒系统身份。系统 hook 并发幂等；专用主脑读写/重启可用。无通道文案明确通知已记录、未启动执行。 |

## 真实运行的镜像与方式

验收 Pod 全部 Ready。后端镜像 ID：`sha256:638eededecb739ec36a3c4eccf78c11d8a54c821096f3345258fd741bcbe52c6`；Host 基础镜像：`localhost:5001/eyot-instance-base@sha256:69ba60efa885e6d9a23bafb61734383eb99ae3293a61fb5869ac7c70dc429a48`。完整 base + 五种始祖镜像均已构建并推送本地 registry。

```bash
EYOT_TEST_NAMESPACE=eyot-execution-test-056 bash scripts/test-backend-orbstack.sh -q
EYOT_INSTANCE_REGISTRY=localhost:5001 eyot-backend/.venv/bin/python \
  scripts/verify-runtime-orbstack.py --state /tmp/eyot-runtime-new-run.json
```

第二条使用新 state 路径，创建独立合成身份、后端和真实 Host，保留资源供检查。默认不清理；不得以 `--allow-owned-db-drop` 代替单独授权。

## 边界

G12 资产热注入仍明确 unsupported；第二种生产 harness、跨引擎会话迁移、无通道真实小脑业务及其余 audit 缺口不随本轮关闭。租约过期本身不证明旧执行者已停止；缺停机证明或未知工具副作用时不自动重跑。中断不会撤销已经完成的外部副作用。
