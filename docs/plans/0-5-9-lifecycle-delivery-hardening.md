# 0.5.9.dev1：工序 E

Status: Complete，2026-10-28。基线 `a3f5281`。用户在工序 D 后要求继续，并确认文档移出 `.omo/`、不维护 CI/CD、擦除全部测试 namespace、使用初始化后空库验收、不做历史数据兼容。

## 依赖与前置

- A–D 已验收，G17、G20、G21 是本轮范围。
- 工具、依赖及本地配置可用；只使用 orbstack。原公司 context 保留，操作流程使用独立 kubeconfig。
- 546 个测试 namespace 已按用户授权及冻结 UID 擦除；清单和结果见[环境重置](../audits/2026-10-28-test-reset.json)。
- 新的 `eyot-lifecycle-test-059` 使用全新 PostgreSQL/PVC；schema 由 Alembic 初始化，种子由应用注入，不依赖旧业务数据。

## 规范与范围

[执行契约](../lifecycle-delivery-hardening.md)、[运行时契约](../runtime-integration.md)、[产品设计](../specs/audit-product-design.md)、[术语](../terminology.md)。保留逻辑删除、身份撤销、持久回收/重试和正常产品存储保留；测试擦除为本次明确授权的操作。

`.omo/`、`.github/`、`.gitignore` 继续按原设计；CI/CD 不在范围内。G20 按修订后的持久规范、能力矩阵和本地验证验收。无历史数据转换、旧状态修补、旧资源格式接管，不打开 Composer 或其它远期产品面。

## 单元

- [x] 冻结测试资源清单、保护控制面、完成已授权擦除。
- [x] E0：移出17份持久设计/计划、修正引用、版本同步及本地校验；新空库初始化8项验证通过。
- [x] E1：统一层级删除与持久回收记录、撤销与并发保护、自动迁移；6项新回归、3项端点及57项既有边界回归通过。
- [x] E2：实际资源回收、失败重试与孤儿预览；初始化隔离库真实 pi/K8s 的7项验收通过，保留文件经新Pod挂载读回。
- [x] E3：当前能力矩阵、6条规范/源码/测试/现场映射及可重复本地检查；20份主本可随代码交付。
- [x] E4：路由拆分与失败回显；Portal329项及浏览器9项通过，登录实际JS加载减少63%。
- [x] E5：已合入main并部署；3组件Ready，248个Python文件和88个静态文件核对通过，迁移头14617ece75c2。

## 验收和测试

按执行契约覆盖权限、完整级联、保留边界、立即撤销、幂等、并发、回收失败/重启/UID改变；真实隔离 K8s 资源验证停止与保留文件。后端使用显式隔离 DSN、独立模板/克隆库，本次测试库按授权回收；Portal/Host 运行相应完整校验及真实 pi/浏览器验证。

## 部署与关键文件

每个单元以 Cyame 身份原子提交并 FF main，不 push。实现波最后必须执行 `scripts/deploy-to-orbstack.sh`，业务控制面 `eyot` 持续运行。

关键入口：`app/api/v1/{organizations,namespaces,workspaces,instances}.py`、`app/services/deploy_service.py`、新增生命周期协调器、`app/models/`、`eyot-portal/src/router/index.tsx`、文档主本和测试脚本。实际新文件以单元提交记录为准，不用计划中的名字假称已交付。
