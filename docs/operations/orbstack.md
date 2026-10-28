# Orbstack 验证与部署

Eyot 的实际 K8s 操作只在 orbstack。控制面 namespace `eyot` 持续运行，禁止通过删除 namespace 重装。公司或其它 context 不用于 Eyot；可为本次流程使用仅包含 orbstack 的临时 kubeconfig，每次变更前核对 `kubectl config current-context`。

## 测试

`scripts/test-backend-orbstack.sh` 支持隔离测试 namespace，通过动态本机端口转发 PostgreSQL，设置显式 `EYOT_TEST_ADMIN_DSN`。pytest 使用本次运行的独立模板/克隆库，不能操作共享 local-pgvector 的 `eyot_dev`。

本轮 namespace 为 `eyot-lifecycle-test-059`，清单为 `eyot-artifacts/k8s/lifecycle-test-postgresql.yaml`。该环境于2026-10-28擦除旧测试资源后新建，使用空库初始化 schema 和种子。测试会话库的删除必须在授权范围内，用 `--allow-owned-db-drop` 仅回收本次登记的库。

用户已于2026-10-28授权擦除当时全部测试 namespace及内部资源，已执行546个；完整名称、UID、归属和结果见[清单](../audits/2026-10-28-test-reset.json)。`scripts/reset-orbstack-test-namespaces.py` 默认只生成清单，`--apply` 按冻结 UID 执行；它是明确授权下的运维工具，不是产品正常删除入口，也不构成未来通用擦除授权。

## 部署

代码提交并合入 main 后运行 `bash scripts/deploy-to-orbstack.sh`，核验 backend/portal/postgres Ready、HTTP和浏览器，并记录实际镜像/源码指纹。后端镜像构建上下文是 `eyot-backend/`；Portal 和 1+5 Host 构建按相应 Dockerfile/脚本。镜像 registry 为本机 `localhost:5001`，部署凭据从现有 Secret 读取，文档与日志不保存凭据值。

持久验收证据放在 `docs/audits/`；临时日志或本地规划可放 `.omo/`，长期需要的结论和计划应移入受追踪文档。当前不维护 `.github/` CI/CD。

本地文档/版本检查：`eyot-backend/.venv/bin/python scripts/check-project-contract.py --tracked`。它核验主本可随代码交付、当前版本同步、链接和忽略目录约定，不依赖远端流水线。
