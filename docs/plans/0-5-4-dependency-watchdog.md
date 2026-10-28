# 0.5.4 — 依赖心跳与部署流故障可见性（Dependency Watchdog）

> 持久主本：2026-10-28 按用户要求从 `.omo/plans/0-5-4-dependency-watchdog.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> Proposal · dev 版本 `0.5.4.dev1` · 2026-09-05
> 状态：**已实施，现场验收完成（仍为 0.5.4.dev1，未正式关闭）。**

## 0. Status

|项|值|
|---|---|
|世代|0.5.x 固化（`docs/plans/0-5-x-hardening.md` 程序内 proposal）|
|触发|用户 proposal（2026-09-05）：后台依赖服务（pg / K8s / registry）不可达时前端静默卡死，无报错无重试|
|版本|打开 `0.5.4.dev1`（用户原话授权「请你起一个新的dev版本完善这个问题」）|
|分支（获批后）|`feat/dependency-watchdog`，从 main（`b4c195a`）建支|
|交付物|后端依赖健康端点 + deploy 流快速失败/SSE ping + 全局 watchdog 组件 + DeployProgressFloat 故障态增强|

## 1. Problem（调研核实的事实）

拉起后裔（deploy pipeline）及日常使用中，依赖故障的可见性缺口按失败模式列出（均已在代码中定位核实）：

|ID|失败模式|现状代码位置|用户感知|
|---|---|---|---|
|**F1**|后端 pod 死 / pg 死 → snapshot 轮询全部失败|`DeployProgressFloat.tsx:53-78` `pollSnapshot` 的 `catch {}` 无限吞错|页面静默卡到 300s 客户端超时（`DEPLOY_UI_TIMEOUT_MS`），无连接丢失提示、无重试|
|**F2**|DeployRecord 404（软删 / 不存在）|同上 `catch {}`（`DeployProgressFloat.tsx:74-76`）|与网络错误不可区分，同样静默|
|**F3**|镜像丢失 / registry 不可用 → pod `ImagePullBackOff`|step 8 watch 循环仅轮询 `get_deployment_status` ready_replicas 300s（`deploy_service.py:693-707`），不查 pod 事件|step 5 建好 Deployment 后等满 300s 才报 failed|
|**F4**|deploy SSE 长静默期（step 8 可达 300s）无 ping|`event_bus.subscribe()` 纯 `queue.get()` 阻塞无超时（`event_bus.py:82-90`）+ portal nginx `/api/` 无 `proxy_read_timeout`（默认 60s，`Dockerfile.portal:52-63`）|SSE 连接被 nginx 静默切断；客户端降级轮询能活但体验差|
|**F5**|portal 全局性 `catch {}` 吞错（~31 处）|—|任何依赖故障期间，全局无任何提示，只能靠用户自己发现页面不对劲再刷新|

**拉起后裔链路**（改动点的锚定）：`IntroduceInstanceModal.tsx:58-78` → `introduceEntityIntoWorkspace`（返回 `deploy_record_id`）→ `useDeployProgressStore.start` → SSE `streamDeployProgress`（`lib/api/deploy.ts:39-85`）+ snapshot 轮询双通道。后端 `POST /instances/{id}/deploy`（`instances.py:573-665`）同步建 DeployRecord 后 `asyncio.create_task` fire-and-forget 跑 9 步 pipeline（`deploy_service.py:576-754`，step 名 `PROGRESS_STEP_NAMES:126-136`，事件经 `event_bus.publish("deploy_progress", …)`）。

## 2. Key Decisions（Normative 前置决策，呈用户确认）

### D1 · 心跳走 Polling，不做全局 SSE

依赖健康是低频状态查询（15–30s 一次足够）。SSE 会长期占用连接、且被 nginx 60s read timeout 切断（正是 F4 的问题本身）。用户提案中的「SSE/Polling」二选一：**全局心跳用 Polling；SSE ping 只补进已有 deploy 流**（D4）。

### D2 · 新端点 `GET /api/v1/system/dependencies`

- 新文件 `app/api/v1/system.py`，router 注册进 `app/api/v1/router.py`（`system_hub.py` 前缀是 `/system-hub`，命名空间不冲突）。
- **必须放 `/api/v1/` 下而非根路径 `/health` 旁**：portal nginx 只反代 `/api/` 前缀（`Dockerfile.portal:52-63`），根路径端点浏览器经 portal 不可达；vite dev proxy 同样只代理 `/api`（`vite.config.ts:17-22`）。
- **绝不能改 `/health`**：它同时被 readiness + liveness probe 使用（`backend-deployment.yaml:65-76`），塞依赖检查会引发 pod 重启风暴。
- **检查项原语（可注册扩展）**：不硬编码「DB+K8s」两项，而是定义检查项注册表 —— 每项 = `{name, check}`，`check` 是 `async () -> CheckResult`（`CheckResult = {ok, detail?}`，探测自带超时与异常捕获）。首版注册两项：
  - **DB**：`SELECT 1`（3s 超时）；
  - **K8s**：`k8s_manager.get_gateway_client()` → `VersionApi.get_code()`（5s 超时；照 `client_manager.py:66-78` `_health_check` / `k8s_client.py:38-40` `test_connection` 模式）。
  未来加 Redis / MQ / 对象存储等 middleware = 在注册表追加一项 + 对应 i18n 词条，**端点、缓存、banner 组件零改动**（banner 按 `dependencies[]` 动态渲染）。检查按 `asyncio.gather` 并发执行，单项失败不影响其他项。

### D3 · registry 直连探测：**剔除**

`EYOT_INSTANCE_REGISTRY` 默认 `localhost:5000`，但 orbstack 拓扑下镜像实际在节点本地镜像库（`deploy-to-orbstack.sh:102-130` 只 preflight 本地 docker images；`imagePullPolicy=IfNotPresent`，`resource_builder.py:201`）。后端 pod TCP 探测 `localhost:5000` **永远失败 = 假阳性**；经 K8s API 查 node images 需要额外 RBAC（现 `backend-rbac.yaml` 无 `nodes` 权限）。镜像可用性问题改由 D5 的 pipeline 快速失败兜住（真实信号源是 pod 状态，不是 registry 端口）。

### D4 · deploy SSE 补 ping

- 后端：`deploy.py:68-75` `event_generator` 改用 `event_bus.create_subscription("deploy_progress")`（同步返回 `(queue, cleanup)`，`event_bus.py:60-80`）+ `asyncio.wait_for(queue.get(), timeout=30)`，超时 yield `event: ping` —— 完整照抄 composer 已验证模式（`composer.py:192-199`）。
- 客户端 `streamDeployProgress` 对无 `step`/`status` 字段的 frame 天然忽略，ping 帧安全。
- nginx `/api/` location 加 `proxy_read_timeout 300s;`（与 `DEPLOY_PIPELINE_TIMEOUT_SECONDS=300` 对齐）。

### D5 · pipeline step 8 快速失败（治 F3）

- step 8 watch 循环（`deploy_service.py:693-707`）在每次轮询 ready_replicas 之外，增加 `list_pods(ns, label_selector="eyot/instance-id=<id>")`（RBAC 已有 pods list ；label 常量 `LABEL_INSTANCE_ID`，`resource_builder.py:52`；selector 语义与 `build_labels:80-87` 一致）。
- 检测任一 container waiting reason ∈ {`ImagePullBackOff`, `ErrImagePull`} → **立即**走既有 failed 兜底路径（`teardown_instance_namespace` + 标 failed + publish 明确 message，复用 `deploy_service.py:723-752` 语义），秒级反馈替代 300s 空等。
- 需扩展 `K8sClient.list_pods`（`k8s_client.py:137-164`，现只返回 name/ready/restart_count）暴露 container waiting reason。

### D6 · DeployProgressFloat 故障态增强（治 F1/F2）

- **连接丢失态**：轮询连续失败 ≥3 次 → phase 置 connection-lost，banner 显示「与后端连接中断」+「重试」按钮（重试 = 恢复轮询 + 重连 SSE）。网络错误与 404 区分：404（record 消失）显示独立提示并允许关闭浮窗。
- **终态重试按钮**：failed / timeout 终态 footer（现只有「开始使用」，`DeployProgressFloat.tsx:253-266`）加「重试部署」= re-POST `POST /instances/{id}/deploy` → `useDeployProgressStore.start`（照 `TopologyPage.tsx:513-533` `handleRestartInstance` 模式）。**已核实**：`deploy_existing_instance`（`deploy_service.py:490-556`）与 K8s deploy 端点（`instances.py:573-665`）均无状态门禁，failed Instance 直接重试可行。

### D7 · 全局 `ServiceWatchdog` 组件（治 F5）

- 新组件 `eyot-portal/src/components/ServiceWatchdog.tsx`：poll `GET /api/v1/system/dependencies`，正常 15s 间隔；失败（网络错误或 `ok:false`）指数退避（15s → 30s → 60s，封顶 60s）；恢复后回到 15s。
- 异常时**非阻塞**顶部 banner（非 modal，不打断操作）：列出不可用依赖（「数据库连接中断」「K8s 集群不可达」）+「立即重试」按钮。恢复后自动消失。
- 挂载点：`GlobalModals.tsx`（与 `DeployProgressFloat` 同级，`AppShell.tsx` + `IdeShell.tsx:133` 两壳层全覆盖）。
- 401 不触发 banner（既有 `ApiError` 401 → 清 token 跳 /login 已处理登录态；watchdog 对 401 直接静默停止轮询）。

### D8 · 范围控制

只修 **deploy 流 + 全局 watchdog**。不顺手重构 portal ~31 处 `catch {}`（watchdog 治全局可见性；个别点仅限本 plan 触及的 deploy 链路）。不动 EventBus 的持久化/跨 pub 能力（进程内语义是既有契约）。

## 3. Normative（获批后的实施规范）

1. **后端**
   - `app/api/v1/system.py` 新建：`GET /system/dependencies`（router prefix 下全路径 `/api/v1/system/dependencies`）。检查项以**注册表原语**实现（D2）：`DependencyChecker = async (…) -> CheckResult`；`DependencyCheckRegistry` 持 `[(name, checker)]`，首版注册 `database`、`kubernetes` 两项；探测 `asyncio.gather` 并发 + 逐项 `asyncio.wait_for` 超时 + 异常归一化为 `{ok: False, detail}`（新增 middleware = 注册表追加一项，端点/缓存/banner 零改动）。
     - 轻量鉴权 dependency（JWT-only，无 DB 查询），401 时标准错误体（`error_code` + `message_key` + `message`）。
     - 8s TTL 进程内缓存；并发请求共享同一次探测结果。
   - `deploy_service.py` step 8：每轮 `list_pods` 查 waiting reason，命中 `ImagePullBackOff`/`ErrImagePull` → 立即 raise 携带明确 message 的异常走 failed 兜底。
   - `k8s_client.py` `list_pods`：返回结构增加 `container_statuses`（含 `waiting.reason`），保持既有字段向后兼容。
   - `deploy.py` SSE：`create_subscription` + `asyncio.wait_for` 30s 超时 → `event: ping`（`data: {"type":"ping"}`）。
2. **portal**
   - `Dockerfile.portal` nginx `/api/` location 加 `proxy_read_timeout 300s;`。
   - `DeployProgressFloat.tsx`：连续失败计数（≥3 → connection-lost 态）；404 分支（提示 + 可关闭）；failed/timeout footer 加「重试部署」。
   - `ServiceWatchdog.tsx` 新建 + 挂 `GlobalModals.tsx`；banner 按 `dependencies[]` **动态渲染**（新增检查项 = 后端注册表加一项 + `watchdog.dependency.<name>` 词条，组件不感知具体依赖清单）。
   - 全部新文案走 i18n（zh-CN + en 双语、命名参数）；错误显示用 `resolveError(t, error, fallbackKey)`（`lib/apiError.ts`）。
3. **版本 bump `0.5.4.dev1` ×5**：`eyot-portal/src/lib/version.ts`、`eyot-portal/package.json`、`eyot-backend/pyproject.toml`、`eyot-backend/uv.lock`（`[package] name = "eyot"` 段 version，约 515 行）、`eyot-instance-host/package.json`。
4. **RELEASE_NOTES.md**：`## Unreleased — targeting 1.0` 下加日期子条目 `### 2026-09-05 — 0.5.4.dev1（依赖心跳与部署流故障可见性）`（先例：`### 2026-08-21 — 0.5.3.dev1`），不单开版本章节。

## 4. Scope

**In scope**
- 后端：新 dependencies 端点（含轻量鉴权 + TTL 缓存）、step 8 快速失败、`list_pods` 扩展、deploy SSE ping。
- portal：nginx read timeout、DeployProgressFloat 三项增强、ServiceWatchdog、i18n 词条（`deploy.*` 补充 + 新 `watchdog.*` 族）。
- 版本 bump + RELEASE_NOTES。
- 测试（见 §6）+ orbstack 部署验证。

**Out of scope**
- registry 直连探测（D3 剔除）。
- portal 其余 `catch {}` 点的重构（D8）。
- EventBus 持久化 / 跨 pod 广播。
- `eyot-instance-host` 功能改动（仅版本号同步）。

## 5. Todos（实施顺序）

1. 后端 `system.py` 端点 + 轻量鉴权 + TTL 缓存 + router 注册 + 单测。
2. `k8s_client.list_pods` 扩展 waiting reason + 单测。
3. `deploy_service.py` step 8 ImagePullBackOff 快速失败 + 单测。
4. `deploy.py` SSE ping 改造 + 单测。
5. portal `Dockerfile.portal` nginx timeout + manifests 测试更新。
6. `DeployProgressFloat` connection-lost / 404 / 重试按钮 + vitest。
7. `ServiceWatchdog` 组件 + 挂载 + vitest。
8. i18n 词条（zh-CN / en）。
9. 版本 bump ×5 + RELEASE_NOTES 子条目。
10. 全量回归（后端 pytest + 前端 tsc/lint/vitest）→ commit（原子化）→ merge main → deploy orbstack → 现场 curl/浏览器验证 → 证据入 `.omo/evidence/`。

## 6. Test

**后端（pytest，`eyot_test_*` 克隆库）**
- `test_system_dependencies.py`：① 健康全绿（DB+K8s mock ok）→ 200 `ok:true`；② K8s 挂 → 200 `ok:false` + per-dependency detail；③ TTL 缓存生效（两次请求只探测一次）；④ JWT 无效 → 401 标准错误体；⑤ **pg 不可用场景**（事务后端断连/SELECT 1 抛错）→ 端点仍 200 返回 `database: false`（本 plan 核心契约：pg-down 时端点自身必须能响应）。
- 注册表扩展性（守 D2 原语）：向 registry 注册一个假想第三项（如 mock `redis`）→ 响应 `dependencies[]` 出现第三项且其余两项不受影响；单项 checker 抛异常/超时 → 该项归一化为 `ok:false` 而非 500 —— 证明未来加 middleware 无需改端点代码。
- step 8 快速失败：mock `list_pods` 返回 waiting reason `ImagePullBackOff` → pipeline 秒级 failed，message 含明确原因，instance.status=failed（座位保留）。
- SSE ping：订阅后 30s 无事件 → 收到 ping 帧（缩短超时参数化测试）；正常事件流不受影响。
- 既有 `test_phase11c_deploy_{endpoint,service}.py` / `test_deployment_manifests.py` 零回归（nginx 配置断言在 manifests 类测试中更新）。

**portal（vitest）**
- `DeployProgressFloat`：连续 3 次轮询失败 → connection-lost banner；404 → 独立提示；failed 终态 → 重试按钮触发 re-POST 并 reset store。
- `ServiceWatchdog`：`ok:false` → banner 渲染且列出对应依赖；恢复 → banner 消失；401 → 不渲染且停止轮询（范本：`src/components/__tests__/StatusBar.test.tsx` 的 `vi.mock` 局部 mock 模式）。

## 7. Acceptance

1. 手工停止 orbstack 上 postgres pod → portal ≤30s 内出现非阻塞 banner「数据库连接中断」，带重试；恢复 pod → banner 自动消失。
2. 删除一个后裔实例镜像（或推不存在 tag）→ 拉起后裔 → **秒级**（非 300s）收到 failed + 明确「镜像拉取失败」信息 → 点「重试部署」可重新走 pipeline。
3. deploy 期间 step 8 静默 >30s → SSE 收到 ping，nginx 不切断连接（orbstack 现场验证）。
4. `GET /api/v1/system/dependencies`：健康时 `{"ok":true,…}`；pg down 时仍 200 且 `database.ok=false`；无 JWT → 401。
5. 后端全量 pytest + 前端 `tsc -b` / `bun run lint` / `bun run test` 通过（20 个存量失败与 master 基线一致除外）。
6. 版本 5 处同步 `0.5.4.dev1`；RELEASE_NOTES 有对应日期子条目。

## 8. Deploy

获批并实施完成后：
1. 分支 merge 回 main（fast-forward 优先，committer `Cyame <32809305+Cyame@users.noreply.github.com>`，先 `use-git-github`）。
2. `bash scripts/deploy-to-orbstack.sh`（kubectl context 已确认 `orbstack`；eyot namespace 三 pod 现运行中，Rule 3 强制）。
3. 现场 curl（dependencies 端点三态）+ 浏览器验证（Acceptance 1–3），证据写入 `.omo/evidence/`。

## 9. Key files

|文件|改动|
|---|---|
|`eyot-backend/app/api/v1/system.py`|新建：dependencies 端点 + 轻量鉴权 + TTL 缓存|
|`eyot-backend/app/api/v1/router.py`|注册 system router|
|`eyot-backend/app/services/deploy_service.py`|step 8 ImagePullBackOff 快速失败|
|`eyot-backend/app/services/k8s/k8s_client.py`|`list_pods` 暴露 waiting reason|
|`eyot-backend/app/api/v1/deploy.py`|SSE ping（create_subscription + wait_for）|
|`eyot-artifacts/docker/Dockerfile.portal`|nginx `proxy_read_timeout 300s`|
|`eyot-portal/src/components/DeployProgressFloat.tsx`|connection-lost / 404 / 终态重试|
|`eyot-portal/src/components/ServiceWatchdog.tsx`|新建：全局心跳 + banner|
|`eyot-portal/src/components/GlobalModals.tsx`|挂载 ServiceWatchdog|
|`eyot-portal/src/i18n/locales/{zh-CN,en}.json`|`watchdog.*` 新族 + `deploy.*` 补充|
|版本 ×5 + RELEASE_NOTES.md|见 Normative 3–4|
