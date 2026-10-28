# Release Notes

All notable changes to **Eyot** are documented here.

**Convention.** Tags are cut per `x.x` (major.minor). Development builds such
as `0.5.2.dev1` do **not** get their own sections — they fold into the section
for the version they will become. The first tagged release is **1.0**.

---

## 0.5.9

开发版本：`0.5.9.dev1`，工序 E 已实现、验收并部署；G17、G20、G21按用户修订范围关闭。

- 按2026-10-28用户修订，设计 SoT 与执行计划迁入受追踪文档目录；`.omo/`、`.github/`、`.gitignore` 保持原设计，本轮不维护 CI/CD。
- 已按名称、归属与 UID 核验并擦除546个测试 namespace，保留控制面和无关项目；使用新建空库初始化后验证当前机制，不做历史数据兼容。
- 各级删除统一撤销身份并持久追踪回收，支持重启续办、UID核验、失败重试和只读孤儿预览；真实pi/K8s验收及保留文件重新挂载读回通过。
- Portal按路由加载并明确请求失败；账户可在原大陆删除后查询和重试回收。冷启动登录实际JS减少63%。
- 验证、首次失败与复测、迁移及部署指纹见[工序E验收](docs/audits/2026-10-28-lifecycle-hardening.md)；本轮不提供数据永久擦除、历史资源接管或远端CI保障。

## 0.5.8

开发版本：`0.5.8.dev1`，工序 D 已实现、验收并部署，关闭 G18。

- 会议呈现真实逐人结果；生命周期、执行状态和人工验收分开，保留显式结束、失败重跑和幂等去重。
- 定时任务绑定血脉并保存时区；等待空闲、合并漏跑、禁止重叠，持久记录实际输入与执行。停用不隐式终止当前工作。
- 后裔通过 `collab_send` 按当前身份和兽道交接摘要与 ContentRef，复用三态投递；Portal 提供调度表单、历史和验收回显。
- 修复原生连接关闭导致 Host 退出的问题；真实双 pi、后端重启及超过租约时长的原执行恢复均通过。
- 证据、测试层级和部署摘要见[工序 D 验收](docs/audits/2026-10-27-collaboration-hardening.md)。G17、G20、G21 保持工序 E。

## 0.5.7

开发版本：`0.5.7.dev1`，工序 C（G12–G16）已完成实现、验收和 orbstack 部署。

- 基因不可变版本和八位 hash；血脉创建时复制默认绑定，升级须显式应用并收到真实回执。
- skill、command、tool、MCP、LSP 完整执行与打包；共享消费者统一排空、隔离副本迁移、幂等重试和失败保留。
- Knowledge 三态与统一快照、凭据加密和克隆后重绑；学习双链、签名预览、源变化校验和独立私有资产克隆。
- Portal 提供版本/目标、阶段、失败重试、实际回显和知识分类。业务存量转换完成，配置开关启用；现有后裔不会自动切换。
- 测试层级、故障注入范围和部署记录见 [工序 C 验收](docs/audits/2026-10-27-gene-hardening.md)。

## 0.5.6

开发版本：`0.5.6.dev1`，工序 B（G05–G11、G19）已完成实现、验收并部署，默认部署路径启用中立执行契约 v2。

- 单一权威执行者、持久队列、应用回执与 owner fencing；运行中追加输入共享执行和回复。
- 真实 pause/resume/interrupt、四种 breaker、Boulder 安全恢复；实际经验自动写回 Entity Memory。
- Composer 持久流、独立续读与历史分页；粮仓以文件系统为真源，journal 支持索引失败恢复。
- 保护系统小脑身份，保留专用主脑入口。G12 热注入及无通道真实小脑业务保持原范围。
- 验收与具体边界见 [工序 B 证据](docs/audits/2026-10-26-execution-hardening.md)。

## Unreleased — targeting 1.0

### 2026-10-25 — 0.5.5.dev1（边界固化）

- 打开独立边界固化 proposal，范围为用户 API、Agent 身份、粮仓路径、Provider 归属及标准代理。
- 测试数据库改为显式连接和随机会话登记；新增独立 orbstack PostgreSQL 测试入口。
- 用户 API 统一校验大陆准入、资源祖先与操作原子；列表先过滤再分页，长连接在发送前重查权限。成员在场不再自动扩权。
- 事件增加组织、区域和生境归属；目录继承及 Learning 产物按实际来源隔离，全局权限基因写入限制为平台超管。
- Agent 内部入口与 Tunnel 使用逐实例身份，重启及删除撤销旧凭据；poll、ACK、文件与上报均限制到认证实例，创建响应和快照隐藏凭据。
- 粮仓文件 I/O 统一采用目录句柄与禁止符号链接的打开方式，文件写入原子替换；非法路径在入口拒绝，移动与归档恢复同样校验。
- Provider 始祖绑定按大陆隔离；显式失效配置停止调用，不跨大陆或借用全局凭据。支持标准代理字段与凭据只写，后台请求即时更新，实例重启生效。
- 固定 pi 0.83.0 使用原生模型配置，真实 RPC 已通过四协议和认证代理验证；关闭审计 G01–G04。
- 修复真实 pi 文本快照与增量重复发送造成回复翻倍的问题；Host 回归同时校验流式文本和最终回复。
- 后端 1156 个测试通过（1 个既有跳过项）、Portal 307 个、Host 26 个；双大陆真实链路、既有数据迁移、部署及授权清理完成。完整执行循环和历史孤儿清理继续按原审计跟踪。

### 2026-09-05 — 0.5.4.dev1（依赖心跳与部署流故障可见性）

- 新增 `GET /api/v1/system/dependencies`：可注册的依赖检查原语（首版 database + kubernetes），JWT-only 鉴权，pg 挂时端点仍能 200 报告。
- 全局 `ServiceWatchdog` 轮询心跳，依赖异常时非阻塞 banner + 重试。
- 部署流：`ImagePullBackOff`/`ErrImagePull` 秒级失败；SSE ping + nginx `proxy_read_timeout 300s`；DeployProgressFloat 区分连接中断 / 记录消失，终态可重试部署。
- 版本同步为 **0.5.4.dev1**。


### 2026-08-17 — Cocoa → Eyot (project rebirth)

The project was **renamed from *Cocoa* to *Eyot*** and reset for a clean
pre-1.0 trajectory.

- **Rename**: product, repo namespace, packages (`eyot-backend` /
  `eyot-portal` / `eyot-instance-host`), and directories.
  The acronym **E·Y·O·T = Entity · Yoke · Organization · Topology**.
- **Version reset**: 5.2.1 → **0.5.2.dev1** (pre-1.0; tags will start at 1.0).
- **0.x generation framing**: 版本轨重置为 **0.x pre-1.0**，正式 tag 从 1.0 起；MINOR 每完成一个切片 +1。
  已交付切片等价映射：**0.4.x ≈ v4 功能收口**、**0.5.0 = v5.0 命名**、**0.5.1 = v5.1 定义**、
  **0.5.2 = v5.2 UIUX**、**0.5.3 = v5.3 视觉**（G7 2026-08-25 关闭）。**当前程序 = 0.5.x 固化**。
- **Alembic reset**: the 35 incremental migration files were squashed into a
  single **schema-only baseline** (`Base.metadata.create_all`).
- **Seeding moved to the app layer**: a fresh database is now populated at
  startup by an idempotent seeder (default 大陆 + 区域, 5 built-in 始祖,
  the internal 小脑, 16 `can_*` permission atoms, `cmd-*` capabilities),
  mirroring the previous migration-seeded data. Alembic stays schema-only.
- **Internal identifiers**: `COCOA_*` env vars → `EYOT_*`, DBs
  `cocoa_dev`/`cocoa_test_*` → `eyot_dev`/`eyot_test_*`, in-cluster DNS,
  knowledge slugs, `CocoaError` → `EyotError`.
- **Tests**: full backend suite green (**1047 passed / 1 skipped**);
  portal lint + build + **264 vitest tests** green.

### 2026-08-17 — 0.5.2.dev2（cocoa 残留对齐）

- 全量对齐文档中的 `cocoa` 残留为 `eyot`：`.omo/` 活跃 + 归档（plans / evidence /
  drafts / notepads）、`docs/archive/`（`docs/roadmap.md` 改名叙事句保留 `Cocoa → Eyot` 原意，仅修语义）。
- 重命名 8 个 `cocoa-*.md` 证据/归档文档为 `eyot-*.md` 并更新全部交叉引用
  （capability-map / capability-gap-table / vs-nodeskclaw-drift / deployment-state +
  archive 的 roadmap / v2-roadmap / v2-program / capability-map-p0-p10-snapshot）。
- `.github/workflows/ci.yml` 内 `cocoa-backend`/`cocoa-portal` → `eyot-backend`/`eyot-portal`
  （CI 路径修复，本地生效；`.github/` 仍按 `.gitignore` 不追踪）。
- 上述 `.omo/`、`AGENTS.md`、`.github/` 改动为本地态（gitignored，不入库）；
  本 commit 仅含 `docs/archive/` 12 个追踪文档。版号 0.5.2.dev1 → **0.5.2.dev2**。

### 2026-08-18 — 后端测试隔离

- pytest 启动时清除宿主机的 HTTP/HTTPS/SOCKS 代理变量，避免 mock 的
  LLM 测试因本地代理缺少 `socksio` 而在客户端构造阶段失败。
- 新增测试环境回归覆盖；后端全量测试为 **1051 passed / 1 skipped**。
- Portal、Backend、Instance Host 的版本号统一到 `0.5.2.dev3`。
- OrbStack 中旧 Cocoa Portal 占用 `30173` 时，Eyot Portal 改用空闲 NodePort `30174`。

### 2026-08-21 — 0.5.3（视觉波）

- Portal 视觉 SoT（`.omo/evidence/v5-visual-spec.md`）+ Tailwind `@theme` 语义 token + dark/light 双主题（跟随系统 / 持久化偏好）。
- 壳层现代化：AppShell / IdeShell / Header 去僵硬（苔藓品牌色、pill 导航、玻璃顶栏）。
- 5 始祖圆形头像 SVG + `ProgenitorAvatar` / `InitialAvatar` 挂始祖卡片、血脉列表、拓扑节点。
- 公共 `EmptyState`、密度统一为 `p-6`、修复缺失的 `topology-pop` 动画；补 favicon。
- 版本三处同步为 **0.5.3**（portal / backend / instance-host）。

### 2026-08-21 — 0.5.3.dev1（视觉审阅后续）

- 大陆选择空态改为土黄底 + 框线 + 墨色文字，避免灰底灰字。
- 设置页「大陆智能 / 星球中枢 / 信号塔」卡片宽度与出口代理对齐（`max-w-xl`）。
- 始祖 / 血脉 / 后裔卡：主标签与「子代理」在右上，slug 与头像拉开；底部左右铺满「创生 / 克隆」。
- 修复 `Preset 'coyote' not found`：系统种子在 registry 加载之前执行，并兼容 15d `zhu-jin` 别名。
- 单元权限显示中文名（叫「权限」）；权限包叫「智人基因」。大陆切换器旁的拥有者可展开查看全部权限。
- 定义 `eyot.collab.passage` / `eyot.hub.shared_work` 为静态公约，不随拓扑或粮仓变化。
- 调试入口移到账户分组，超管可隐藏；主题开关只留侧栏左下。
- 顶栏去掉重复的「Eyot / 控制台」；大陆选择器与权限监视左对齐。
- 大陆选择卡片不再用 modal overlay 灰底，改为土黄框底 + 墨色字。
- 版本同步为 **0.5.3.dev1**。

### 2026-08-25 — 0.5.3 G7 视觉验收关闭

- 用户确认视觉无大问题，G7 关闭。0.5.3 切片 Done。
- 后续 0.5.x 转为既有功能固化（中枢 → gene → 协作）；`0.5.N` / `0.5.N.devM` 由临时变更 + proposal 打开，不预开空号。
- Composer 多模态 + 富文本渲染为近期项，硬门禁是上述三层稳定；Session engine v2 仍远期。
- 产品版本仍为 **0.5.3.dev1**，直到下一张 proposal 指定新号。

### 2026-08-19 — 0.5.2.dev4（Composer 命令历史）

- Composer 主输入框支持 CLI 式上/下方向键翻阅已发送命令（按工作区写入 localStorage，最多 50 条）。
- 与 `/` 命令补全、`@` 提及补全互斥；多行文本仅在首行/末行拦截方向键。
- Portal、Backend、Instance Host 的版本号统一到 `0.5.2.dev4`。

## 1.0

_To be tagged. Sections for 1.x releases land here; `*.devN` builds above fold
into them._

## Template (new x.x release)

```markdown
## x.y — <date>

### Added
- ...

### Changed
- ...

### Fixed
- ...
```
