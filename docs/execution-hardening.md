# 0.5.6.dev1：工序 B 真实执行闭环

状态：实施中。用户已审阅 2026-10-24 audit，并于 2026-10-26 批准本轮计划与实施。基线 `240f545`；范围 G05–G11、G19。设计以 [runtime-integration.md](runtime-integration.md) 为准。

## 已确认的行为

- 公共契约由 Eyot 定义，pi 是当前首个适配；独立于 pi 的测试执行者验证同一契约。
- 同一 Instance 同时只有一个权威执行者。输入有独立回执，多条运行中输入在安全点并入同一 execution，共享一份回复。
- 暂停等待在途模型响应与工具批次完成，保存 checkpoint 后确认 applied；resume 继续同一上下文。
- 故障只从已确认安全且无未知工具副作用的 checkpoint 自动恢复。断线与超时不伪造实际状态。
- 离线任务持久排队，输入有效期一小时；生产任务不使用 LLM/stub 兜底。
- 真实任务的结构化经验自动写回 Entity Memory；转录、checkpoint 与 Memory 分开。
- 共享文件系统是粮仓内容真源，DB 为索引。journal 支撑索引失败恢复；不直接销毁删除内容。
- B 保留与 C 的分工。未支持的资产热注入明确 unsupported，G12 不随本轮关闭。
- 无兽道仍为模板和 notify-only，不扩建真实小脑业务。系统小脑身份由系统 hook 管理。

## 交付单元

| 单元 | 内容 | 状态 |
|---|---|---|
| B0 | 契约、执行/事件/控制/checkpoint 模型、迁移、协调器 | 基础完成；新增 7 个测试及存量队列回归共 29 通过；待全链路验收 |
| B1 | 单一路由、持久排队、租约、ACK、幂等与重试 | 11 个新增测试及队列/Composer/身份回归共 58 通过；门禁关闭，待真实 Host 验收 |
| B2 | 中立 Host 边界、pi 安全点扩展、实际协作工具 | 待实施 |
| B3 | 实际控制回执、状态、用量、四类 breaker | 后端事实与请求链完成；46 项后端验证通过，待实际执行器验收 |
| B4 | 结构化报告与血脉经验读写闭环 | 后端自动回写、幂等追加及同 Entity 读回已验证；待实际模型工具验收 |
| B5 | 持久输出、独立 SSE 游标、共享回复、转录分页 | 待实施 |
| B6 | 安全恢复、Boulder、可执行就绪 | 待实施 |
| B7 | 粮仓 journal、刷新与失败补偿 | 待实施 |
| B8 | 系统小脑身份保护 | 待实施 |
| QA | 全量检查、1+5 镜像、orbstack 及逐项证据 | 待实施 |

## 公共接口与状态

输入 `input_id` 复用队列项 ID；用户 `turn_id` 独立；`execution_id` 代表共享执行。原生命令与事件由 adapter 消化。

Tunnel contract version 2 保留原信封和 chat/control 类型，增加 `runtime.event`、`runtime.ack`。输入、执行、控制、owner epoch 和来源事件可关联。HTTP 控制返回 202 与请求状态；只有真实应用回执才更新已确认 loop 状态。

执行状态：queued/running/paused/recovering/finalizing/completed/blocked/interrupted/failed。控制状态：requested/accepted/applied/failed；确认缺失单独标明。Instance 基础设施状态、Host 连接、可执行就绪、loop 和任务结果各自表达。

队列至少一次传输、应用幂等；FIFO 用实例内序号，不用 UUID 排序。租约 30 秒、每 5 秒续租；传输重试最多 5 次、指数退避上限 30 秒。每 60 秒协调过期与租约；终结队列 7 天后软删，终结内存缓存 10 分钟回收。输出先提交再发 SSE，流历史保留 7 天，转录保留原生命周期。

## 验收矩阵

| 缺口 | 必须证明 |
|---|---|
| G05 | 实际模型收到三态载荷，工具读写粮仓/拓扑/报告；不以受理或 ACK 代替应用 |
| G06 | pause/resume/interrupt 与四 breaker 影响真实模型及所属工具；没有第二执行者 |
| G07 | 真实经验写回、去重、重启及同区域另一生境读回使用 |
| G08 | 跨区域同 slug、并发输入、收尾竞争均不串 turn、不双执行 |
| G09 | 晚/双订阅与重连不重不漏，退出/失败终态准确，超过 500 条历史可分页 |
| G10 | 并发 claim、租约、丢响应/ACK、过期、重试、旧 owner 与清扫可恢复 |
| G11 | 安全 checkpoint 恢复真实任务，未知工具不重跑；就绪准确；共享文件及索引故障可恢复 |
| G19 | 普通 API 不可冒充或改写小脑；系统创建、读取、重启正常 |

测试使用隔离 orbstack PostgreSQL 和合成身份，不触碰业务数据。真实 pi 使用受控上游，不调用付费模型。保留现有凭据/代理边界测试，新增非 pi 契约与真实执行测试。

每个单元测试后原子提交、合并本地 main、不 push。运行代码交付重建镜像并执行 `scripts/deploy-to-orbstack.sh`；Host 改动重建完整 1+5 镜像。保持 eyot namespace 运行，资源清理按仓库规则单独列清单确认。

## 验收证据

实施前基线：Node 24.18.0，Python 3.13.14，orbstack 控制面 Ready；已有 Host 26 测试通过。新增功能未验收，G05–G11、G19 尚未关闭。

B0 已于 2026-10-26 合入 `0992d4d` 并部署；迁移头 `72ea0d5c5a5f`，Backend/Portal Ready。新执行路径仍关闭。

B1 已合入 `eeae7e5` 并部署，Backend/Portal Ready。B3 后端新增控制请求、已确认观测、持久事实/输出、结构化报告与恢复协调；新执行路径仍关闭。新增事实测试与基础/队列/旧 API/Tunnel 回归共 46 项通过。
