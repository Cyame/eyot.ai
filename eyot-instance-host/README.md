# Eyot Instance Host — Tunnel WS client + pi RPC bridge (PRD-v3.5)

Outbound WebSocket client that authenticates to Eyot Backend
`/api/v1/tunnel/connect`, receives `chat.request`, drives
`pi --mode rpc`, and streams `chat.response.chunk|done|error`.

Runtime: **Node >= 24** (Docker base `node:24-bookworm-slim`).

## Env

| Variable | Required | Description |
|---|---|---|
| `EYOT_API_URL` | yes (default localhost) | Backend HTTP base (converted to ws) |
| `EYOT_TUNNEL_URL` | no | Full WS URL override |
| `EYOT_INSTANCE_ID` | yes | Instance UUID |
| `EYOT_PROXY_TOKEN` | yes | Matches `Instance.proxy_token` |
| `EYOT_WORKSPACE_PATH` | no | pi cwd (default `/data`; layout: `.pi/` `work/` `memory/` `shared/`) |
| `EYOT_AGENT_CONFIG_DIR` | no | ConfigMap mount with SYSTEM.md (default `/etc/config`) |
| `PI_MODEL` / `PI_PROVIDER` | yes | Selected model and dedicated organization provider ID |
| `EYOT_PI_MODELS_JSON` | yes | Native pi models.json using `$EYOT_PROVIDER_API_KEY` |
| `EYOT_PROVIDER_API_KEY` | yes | Resolved organization credential, delivered by Secret |
| `EYOT_PI_PROXY_JSON` | no | Explicit HTTP_PROXY / HTTPS_PROXY / ALL_PROXY / NO_PROXY for the pi child |
| `EYOT_PI_VERIFY_SSL` | no | Explicit provider TLS setting (defaults true) |
| `EYOT_HOST_PORT` | no | healthz port (default 8080) |

## Dev

```bash
cd eyot-instance-host
npm install
npm run build
EYOT_INSTANCE_ID=... EYOT_PROXY_TOKEN=... npm start
npm test
```

The pi child removes ambient model credentials and proxy settings before
applying its effective organization configuration. `models.json` contains an
environment reference rather than the credential value. The Host's Tunnel
uses a direct HTTP(S) agent independently of pi egress. Diagnostics and outgoing
pi events redact managed credentials. pi remains pinned to **0.83.0**.

`npm test` includes the real pinned pi RPC against controlled local upstreams
and authenticated proxies: four model protocols, HTTP/HTTPS, ALL_PROXY,
NO_PROXY, disabled ambient proxy, TLS errors, and proxy errors without direct
fallback. These tests do not call external paid models.

## Execution contract v2

The Host implements Eyot's runtime-neutral `ExecutorAdapter` contract. pi 0.83.0 is the first adapter; an independent executor tests the same delivery, lease, receipt and output contract. Native RPC and extension hooks stay inside the adapter.

Inputs are fsync-journaled on the Instance PVC. Acceptance and native context application have distinct receipts. Shared execution IDs keep concurrent input receipts separate while producing one response. Native context/provider and complete tool-batch boundaries provide pause barriers and immutable checkpoints. Interruption aborts, then terminates the owned process group with a bounded kill fallback. Unknown tool effects are never automatically replayed.

Managed tools expose authenticated hub reads/writes, topology, reports, paginated Entity Memory and Boulder todos. `/healthz` measures process liveness; `/readyz` requires a loaded native model, managed extension and current authenticated execution lease. Paused instances remain ready. No readiness check calls a paid provider.

The platform commits events before acknowledging them. The Host replays its outbox until acknowledged; stable IDs deduplicate output. A lease watchdog fences its executor when ownership cannot be renewed. Recovery references are private to the adapter and checksum-verified.
