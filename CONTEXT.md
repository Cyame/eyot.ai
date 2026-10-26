# Eyot

Eyot 以始祖、血脉、后裔组织有身份和记忆的角色 harness。完整词表见 [docs/terminology.md](docs/terminology.md)；这里固定接入边界的用语。

## Language

**Instance（后裔）**：
血脉在一个生境里的运行个体，是 Eyot 管理的唯一领域执行体。
_Avoid_: 将所有后裔统称为 pi 实例。

**Instance integration contract（后裔接入契约）**：
后裔与 Eyot 之间统一的消息、投递、控制、回执和执行上报约定；不依赖特定 harness 或 engine。
_Avoid_: 将公共接入契约称为 pi 协议。

**Instance Host adapter（后裔接入适配）**：
公共接入契约与后裔所绑定 harness/engine 之间的适配边界；该实现负责回报执行事实。
_Avoid_: 将适配实现等同于公共契约。
