# Composer 多模态 + 富文本渲染

> 持久主本：2026-10-28 按用户要求从 `.omo/drafts/composer-multimodal.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> **Status**: Gated draft. **Do NOT start implementation.**
> **When to advance**: 仅当 0.5.x 固化程序判定 **中枢 / gene / 协作已稳定**，且用户打开对应 `0.5.N` proposal。
> **不要混**: 本切片 ≠ Session engine v2 整包（`docs/drafts/session-engine-v2.md` 仍是远期重建）。

---

## Intent（2026-08-25）

Composer 支持多模态输入/传输，以及富文本渲染。会近期做，但必须排在既有中枢、gene、协作行为稳定之后。

## 与 Session engine v2 的边界

| | Composer 多模态 + 富文本 | Session engine v2 |
|---|---|---|
| 范围 | 现有 Composer / Tunnel 面上补模态与渲染 | 会话引擎整包重建（更轻 store、协议 day-1、Voice/Channel 覆盖） |
| 时机 | 0.5.x 固化门禁通过后的近期切片 | 仍远期（`docs/roadmap.md` §7） |
| 协议 | 尽量挂现有 Tunnel / SSE；新协议须在本切片 proposal 里锁 | 搭建时锁定，不能后补 |

未过门禁时：不要把 image/audio/video 或富文本编辑器塞进中枢/gene/协作的固化变更。

## 门禁（来自 `0-5-x-hardening.md`）

```
中枢 ──► gene ──► 协作 ──► 本切片可排队
```

## 仍待 proposal 锁定（开工前）

- 模态集合：image 是否 day-1；audio / video 是否同切片
- 富文本：Markdown 渲染 vs 可编辑；thinking/tool 卡片是否一并改
- 传输：Composer 端 + Host 端；是否持久化到 transcript
- 与 models.dev 模态能力落库（旧 MM-02）是否同切片

---

*Created: 2026-08-25。*
