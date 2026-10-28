# Session Engine v2 — Design Draft

> 持久主本：2026-10-28 按用户要求从 `.omo/drafts/session-engine-v2.md` 移出；原路径仅保留本地跳转。
> 本文保留相应世代的设计/执行记录。当前版本与交付状态见 [`../roadmap.md`](../roadmap.md)，当前实现契约和验收见 [`../README.md`](../README.md)；历史结论不替代当前源码与现场事实。


> **Status**: Open draft. Do NOT start implementation. User has expressed intent (2026-07-27) to rebuild the session engine; this file captures that intent + the design decisions that still need to be made.
> **When to advance**: Once user opens a session explicitly about session engine, this draft becomes the basis for a `phase-XX-session-engine-v2.md` plan file.
> **Not this slice**: Composer 多模态 + 富文本是更窄的近期项（`docs/drafts/composer-multimodal.md`），且须等中枢 / gene / 协作稳定。不要把本草稿当那张切片的开工依据。
> **Cross-references**: `docs/roadmap.md` §7 · archived `.omo/plans/archive/eyot-v2-roadmap.md` §5.1 · `nodeskclaw-capability-map.md` §9 (Voice) + §10 (Tunnel) · `eyot-capability-map.md`

---

## 1. User statement (verbatim, 2026-07-27)

> "对会话引擎这一块需要做一些底层架构的调整 变得更易用更轻 但是后续功能也要都有 比如说会话tunnel 我记得走的bus是只支持文字 后面嵌入式地支持了图片 这些我还是想利用llm原生能力给image甚至audio video一个协议 这个要在搭建的时候就确认好"

**Translation**:
- Current session engine (`eyot-portal/src/stores/session.ts` + `composer` + `debug` + `learning` pages) is text-only
- User wants a **lightweight rebuild** of the session engine
- **Multimodal protocol from day 1** — image / audio / video as first-class, using LLM native multimodal capabilities
- **All features must eventually be supported** — equivalent to nodeskclaw's Tunnel + Voice + Channel surface
- **Architectural decisions must be locked in at build time** — not bolted on later

### 1.1 New long-term runtime intent (2026-08-27)

The `BaseClass（始祖）→ Entity（血脉）→ Instance（后裔）` path must eventually support two runtime placement modes:

- **Spawn / managed**: Eyot provisions the sandboxed runtime for the Instance. This is the current online pi path.
- **Attach / external**: Eyot connects an already-running local or remote runtime, initially another pi process, and binds it to the Instance without owning its process lifecycle. The binding is selected at creation/attachment time and is not hot-switched during that Instance's run.

An attached local runtime may use an explicitly approved local directory. A managed sandbox may instead receive an explicit host-directory mount. A remote runtime needs a remote-side path, sync, or file bridge; it must never imply access to the operator's local filesystem. The future protocol should preserve this distinction without adding a generic adapter/plugin platform before a real second runtime proves the abstraction.

---

## 2. Current state (what exists today)

### 2.1 Portal session surface
- `eyot-portal/src/stores/session.ts` — Zustand store, JWT + localStorage persistence (35 LOC)
- `eyot-portal/src/pages/ComposerPage.tsx` — multi-`@` segmenter + slash parser mirror (298 LOC)
- `eyot-portal/src/pages/DebugPage.tsx` — raw event stream + filters + JSON export (395 LOC)
- `eyot-portal/src/pages/EmployeeLearningPage.tsx` — memory summary + distill form (491 LOC)
- `eyot-portal/src/components/CommandAutocomplete.tsx` — slash command autocomplete (3 tests)
- `eyot-portal/src/lib/slash-parser.ts` — TypeScript mirror of P4 parser (5 tests)
- `eyot-portal/src/components/TopologyGlow.tsx` + `TopologyPage.tsx` — SVG canvas with message flow animation (1,179 LOC total for Topology)

### 2.2 Backend session surface
- `app/core/events.py` — in-process event dispatcher (139 LOC) — **NOT a session engine, just an event bus**
- `app/core/preset_registry.py` — 4 command families (GLOBAL/CONTROL/LEARNING/PER-PRESET) (210 LOC)
- `app/core/slash_parser.py` — Python `parse_turn()` (126 LOC) with parity test to TypeScript mirror
- `app/agent_runtime.py` — Boulder loop + emit HARNESS_CHECKPOINT (191 LOC) — **will be replaced in P14a**
- `app/api/v1/learning.py` — 3 learning endpoints (summary / distill / preset fetch)
- 14 event types across 6 domains (system / harness / messaging / blackboard / memory / instance / learning) per `app/core/event_types.py`

### 2.3 What is missing
- **Multimodal content** — zero image / audio / video in any message
- **Real-time streaming** — Composer sends full text and waits; no token-level streaming
- **External access / attachment** — the managed Instance host already has Tunnel/WebSocket access; there is still no attach-to-existing local/remote runtime path or generic Ingress
- **Voice** — no WebRTC, no ASR, no TTS
- **Channel adapters** — no Feishu / Lark / Discord / Slack

### 2.4 Runtime placement extension (future)

The session/runtime design must not assume that every Instance runtime is a pod created by Eyot. It must be able to represent a managed runtime and an attached runtime while keeping the logical Instance, Tunnel envelope, control semantics, and observability runtime-neutral. Filesystem exposure is a separate, explicit policy surface rather than a consequence of the connection mode.

---

## 3. nodeskclaw reference (for parity)

From `.omo/evidence/nodeskclaw-capability-map.md` §9 (Voice) + §10 (Tunnel):

### 3.1 Tunnel (outbound WebSocket)
- 1,602 LOC `TunnelAdapter` — `app/services/tunnel/adapter.py`
- `TunnelMessageType` enum (13 message types) — bidirectional protocol
- Backend→Instance: `auth.ok`, `auth.error`, `chat.request`, `chat.cancel`, `learning.task`, `ping`, `config.push`
- Instance→Backend: `auth`, `chat.response.chunk/done/error`, `collaboration.message`, `pong`, `status.report`
- **Outbound-only WebSocket** — Pod dials out to backend, no inbound firewall
- Auth via `proxy_token` (per-instance), keepalive via ping/pong (30s/45s)
- Constants: `NO_REPLY_BUFFER_SIZE=30`, `AUTH_TIMEOUT_S=10`, `PING_INTERVAL_S=30`, `PING_TIMEOUT_S=45`

### 3.2 Voice gateway
- 17 KB `aiortc_peer.py` — server-side WebRTC media plane
- 227 LOC `funasr_asr.py` — production ASR adapter (Mode 2pass, PCM chunks, partial + final events)
- ASR/TTS Protocol base + Noop fallbacks for dev
- Browser-side TypeScript voice client (`portal/src/audio/`) pairs with gateway

### 3.3 Channel adapters
- 8 KB `feishu.py` — Feishu (Lark) bot adapter
- Channel registry: `feishu` (rich content, bidirectional), `sse` (browser push)

---

## 4. Design goals (locked by user)

| # | Goal | Justification |
|---|---|---|
| G1 | **Lightweight core** | User explicit "变得更易用更轻"; current `session.ts` is 35 LOC but lacks structure |
| G2 | **Multimodal protocol from day 1** | User explicit "搭建的时候就确认好"; must not bolt on later |
| G3 | **LLM-native content types** | image / audio / video sent as native content parts (OpenAI / Anthropic multimodal format) — not as base64-in-string hacks |
| G4 | **All future features supported** | User explicit "后续功能也要都有"; equivalent to nodeskclaw Tunnel + Voice + Channel |
| G5 | **v2-of-nodeskclaw positioning** | Reuse nodeskclaw design patterns where they fit; lighter everywhere else |
| G6 | **Backward compat with P14a** | Must coexist with P14a's `agent_runtime` HARNESS_CHECKPOINT emit path | 
| G7 | **Append-only audit trail** | Already a Eyot ironclad (`MemoryEntry` no `updated_at`); session events follow same rule |
| G8 | **Frontend bundle stays small** | Current 410 KB; new session engine must not push past 600 KB |
| G9 | **Managed + attached runtime placement** | Support both Eyot-provisioned sandbox runtimes and explicitly attached local/remote runtimes without making filesystem access implicit |

---

## 5. Open design decisions (TO BE DECIDED)

These are the questions a future planning session needs to answer. Each is a fork; default answer is recorded for the executor but the user is the owner.

### 5.1 Wire format for multimodal content

| Option | Format | Pro | Con |
|---|---|---|---|
| **A. OpenAI / Anthropic native** | `{role, content: [{type: "text", text}, {type: "image_url", image_url: {url}}, {type: "input_audio", audio: ...}, ...]}` | Standard; matches what `openai>=1.50.0` + `anthropic>=0.40.0` already support; minimal translation layer | Need to map to each provider's quirks (Anthropic uses base64 image blocks; OpenAI uses URL) |
| **B. Custom protocol** | `{role, content: [{type, mime, data: base64|url|hash}]}` + content refs | Eyot-controlled; easy to extend with custom types | Translation layer to provider APIs; non-standard |
| **C. Hybrid** | Eyot envelope + provider-specific adapter | Best of both | Most code; risk of inconsistent behavior |

**Default to A** (OpenAI/Anthropic native). It's what P14a's `LLMClient` already speaks.

### 5.2 Transport for chat streaming

| Option | Transport | Pro | Con |
|---|---|---|---|
| **A. HTTP polling (current Composer)** | Client polls every 2-5s | Simplest; works with any HTTP client | High latency (2-5s); wasteful bandwidth; not "real-time" |
| **B. SSE (one-way server→client)** | `text/event-stream` | Token-level streaming; built-in browser EventSource; works through HTTP/2 | One-way; client→server needs separate POST; reconnection logic |
| **C. Outbound WebSocket (TunnelAdapter style)** | `ws://.../chat?token=...` | Bidirectional; reuses nodeskclaw's proven pattern; can carry binary frames | More complex; needs proxy_token auth; harder to debug |
| **D. WebRTC** | Datachannel + media tracks | Lowest latency; supports audio/video natively | Massive complexity; not needed for chat |

**Default to C** (WebSocket) for chat — this is the nodeskclaw Tunnel pattern. SSE (B) is the fallback for environments that block WebSocket.

### 5.3 Content storage strategy

| Option | Storage | Pro | Con |
|---|---|---|---|
| **A. Inline base64 in DB** | `content: list[ContentPart]` JSONB | Simple; no S3 dependency | Bloats DB rows; >5MB images break Postgres TOAST |
| **B. Blob in local PVC** | `content_ref: str` pointing to `/var/lib/eyot/attachments/<uuid>` | Cheap; works offline | Single-host only; no scaling |
| **C. S3 / MinIO** | `content_ref: str` pointing to `s3://bucket/uuid` | Production-grade; scales | Adds S3 dependency (P14l backlog) |
| **D. Hybrid** | Inline if <100KB; else blob | Pragmatic | Most code |

**Default to D** (hybrid with B as blob backend) until P14l S3 lands. Inline limit = 100 KB.

### 5.4 Backend session store schema

| Option | Storage | Pro | Con |
|---|---|---|---|
| **A. Extend existing `Event` model** | Add `session_id` column + content_type / content_data | Minimal new model; reuses audit trail | Event table gets large; query perf degrades |
| **B. New `Session` + `SessionMessage` models** | `sessions(id, employee_id, type, metadata)` + `session_messages(id, session_id, role, content_jsonb, token_count, created_at)` | Clean separation; queryable | 2 new tables; new alembic migration |
| **C. Outsource to nodeskclaw Tunnel service** | Use TunnelAdapter's session abstraction | Don't reinvent | Coupling to nodeskclaw API surface |

**Default to B** (new `Session` + `SessionMessage` models). Reasons: events are for audit; sessions are for chat; different access patterns. Eyot will own its session schema.

### 5.5 Frontend state management

| Option | State | Pro | Con |
|---|---|---|---|
| **A. Keep Zustand (current)** | `useSessionStore` + per-page component state | Already there; tiny bundle | Mixed concerns (auth + session + UI) |
| **B. Per-feature stores** | `useSessionStore` + `useMessageStreamStore` + `useAttachmentStore` | Cleaner separation; better devtools | More boilerplate |
| **C. Custom thin reactive layer** | Plain `useState` + Context + custom event emitter | No library; full control | Reinvents Zustand poorly |

**Default to A** (keep Zustand) but split into per-feature stores (B's separation, A's library).

### 5.6 Backward compat with current Composer

| Option | Strategy | Pro | Con |
|---|---|---|---|
| **A. Replace Composer entirely** | Migrate ComposerPage to new session engine | Cleanest | Breaks P9; big PR |
| **B. Side-by-side migration** | Old Composer + new SessionPage, both work | Safe; can A/B test | UI inconsistency |
| **C. Composer as alias for SessionPage** | ComposerPage imports new session engine | Minimal disruption | Hides new engine |

**Default to A** (replace Composer in same PR) since user wants "底层架构调整" — clean cut.

### 5.7 Runtime selection, attachment, and filesystem boundary

This is a future design decision, not an implementation commitment. The eventual session/runtime plan must answer:

- How `spawn` and `attach` are selected and represented without creating a second domain execution entity.
- How the runtime binding stays immutable during one Instance lifetime, while restart reuses the binding and using another runtime requires a separately defined re-materialization flow rather than in-place rebinding.
- How a local pi process authenticates, reconnects, reports liveness, and detaches.
- How a remote runtime is reached without weakening the outbound Tunnel security model.
- Whether local filesystem access uses a read-only directory bridge, a read/write bridge, a sandbox mount, or sync; each must be explicit, revocable, and auditable.
- Which lifecycle operations Eyot may control for an attached process, since Eyot does not own its start/stop lifecycle.

---

## 6. Candidate scope (not yet committed)

If a future session opens with "let's design the session engine", the planning should cover at minimum:

| Subsystem | Component | Complexity | nodeskclaw parity |
|---|---|---|---|
| Backend protocol | `app/services/session/protocol.py` (ContentPart types) | M | `TunnelMessage` |
| Backend session store | `app/models/session.py` + `app/models/session_message.py` + alembic | M | new (nodeskclaw has conversation_service, not session per se) |
| Backend session API | `app/api/v1/session.py` (CRUD + append + read stream) | M | partial parity with `chat.request` / `chat.response.chunk` |
| Backend Tunnel (outbound WS) | `app/services/session/tunnel.py` (Pydantic WebSocket) | L | `TunnelAdapter` 1,602 LOC |
| Runtime placement | managed `spawn` + attached local/remote `attach` (initial target: pi) | M | external runtime direction |
| Filesystem bridge / mount policy | explicit local path access or mount/sync policy | M | security boundary; no implicit host access |
| Frontend session core | `src/lib/session/` (store + transport + protocol) | M | new |
| Frontend Composer rewrite | `src/pages/ComposerPage.tsx` → `src/pages/SessionPage.tsx` | M | partial |
| Frontend attachment upload | `src/components/AttachmentUpload.tsx` | S | new |
| Frontend multimodal renderer | `src/components/content/{Text,Image,Audio,Video}.tsx` | M | partial |
| Tests | backend (~20) + frontend (~15) | M | |

**Original multimodal scope estimate**: 4-6 sessions / 2-3 months. External runtime attachment is an additional future slice and is not estimated here.

---

## 7. What this draft is NOT

- Not a plan. No todos, no commit strategy, no verification gate. (Those go in a separate `phase-XX-session-engine-v2.md` file when the user opens a session about it.)
- Not a decision. All 5.1–5.7 questions are open. User is the owner of each fork.
- Not a spec for implementation. The wire format choices in §5 are defaults; the future session will pick one with the user's input.

---

## 8. Open question log (delete as answered)

- (2026-07-27) User: "对会话引擎这一块需要做一些底层架构的调整 变得更易用更轻 但是后续功能也要都有" → recorded as G1, G4
- (2026-07-27) User: "我还是想利用llm原生能力给image甚至audio video一个协议" → recorded as G3, §5.1 default A
- (2026-07-27) User: "这个要在搭建的时候就确认好" → recorded as G2, G4 (lock in early)
- (2026-08-27) User: "始祖→血脉除了支持拉起线上的沙箱个体运行时以外，也能接入本机/远程的离体个体运行时" → recorded as G9, §5.7; initial attachment target is an already-running local or remote pi process

---

*Draft opened: 2026-07-27. Source session: 2026-07-27 planner session that wrote P11a-P14a plans and identified this as the long-term architecture direction.*
