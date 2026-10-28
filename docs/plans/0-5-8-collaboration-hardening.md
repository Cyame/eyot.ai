# 0.5.8.dev1 工序 D

> 持久主本：2026-10-28 按用户要求从 `.omo/plans/0-5-8-collaboration-hardening.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


Status: Complete。2026-10-27 用户确认六项建议并授权执行；D0–D3、真实双 pi、浏览器、部署及 42 秒租约中断恢复均验收通过，G18 关闭。

Scope / Acceptance / Test / Deploy: `docs/collaboration-hardening.md` 为可随代码交付的执行契约。D0–D3 → QA；G18 与真实双后裔协作，其他缺口不随本轮关闭。

证据：`docs/audits/2026-10-27-collaboration-hardening.md` / `.json`。产品源码 342ffe3；所有实现原子提交并 FF main，不 push。主环境保持运行；G17/G20/G21 保留 E，Composer 门禁未打开。
