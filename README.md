<div align="center">
  <h1>Eyot</h1>
  <p><strong>Eyot is no longer maintained.</strong></p>
  <p>
    A Kubernetes control plane for teams of agents with persistent identities,
    shared workspaces, and explicit connections.
  </p>
  <p>
    <a href="https://github.com/Cyame/eyot.ai"><img src="https://img.shields.io/badge/version-0.5.9.dev1-64748b?style=flat-square" alt="Eyot version 0.5.9.dev1"></a>
    <a href="https://github.com/Cyame/eyot.ai/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-1f2937?style=flat-square" alt="Apache 2.0 license"></a>
    <img src="https://img.shields.io/badge/python-3.12-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.12">
    <img src="https://img.shields.io/badge/react-19-149eca?style=flat-square&logo=react&logoColor=white" alt="React 19">
    <img src="https://img.shields.io/badge/runtime-Kubernetes-326ce5?style=flat-square&logo=kubernetes&logoColor=white" alt="Kubernetes runtime">
  </p>
</div>

## A note from the maintainer

I stopped maintaining Eyot on December 18, 2026. I’m keeping the code and
documentation here for reference under the [Apache 2.0 license](LICENSE).
I no longer plan to publish releases, bug fixes, or security updates.

I started Eyot to explore how people could organize a team of agents, see
who was working with whom, and step in when a decision needed a person.
Later, I became especially interested in what happens when teammates bring
the agents they already use, each with their own tools, memory, and permissions.

Other projects have since brought much of that vision to life. As a solo
maintainer, I’ve decided to leave Eyot here instead of duplicating their work.

## Acknowledgments

My thanks to the teams behind these projects. If you came to Eyot looking
for a particular way to work with agents, here’s where I’d start.

| Goal | Projects |
|---|---|
| Organizing a team of agents and keeping people involved in decisions | [AgentScope AgentTeams](https://github.com/agentscope-ai/AgentTeams) and [Paperclip](https://docs.paperclip.ing/guides/welcome/key-concepts/) |
| Bringing independently owned agents into a shared workspace | [S.space](https://s.space/docs/rooms), [OpenAgents](https://openagents.org/workspace), and [Commonly](https://github.com/Team-Commonly/commonly) |
| Passing tasks between teammates and their local coding agents | [Multica](https://multica.ai/docs/workflows) |
| Giving owners control over when others can call their agents | [Agent Room](https://docs.tryagentroom.com/concepts/cross-owner/) |
| Connecting agents across devices and limiting which services they can use | [Google Agent Mesh](https://github.com/google/agentmesh) |
| Managing agent policies on developer machines and tracking agents across an organization | [Even](https://even.dev/enterprise) and [Microsoft Agent 365](https://learn.microsoft.com/en-us/microsoft-agent-365/admin/agent-registry-overview) |

The [DotSpace paper](https://arxiv.org/abs/2610.40674) describes how people
and their personal agents worked together in a real deployment.

## About Eyot

The rest of this README describes the last development version, `0.5.9.dev1`.
The setup instructions and linked plans are preserved as historical documentation.

The name comes from an eyot, a small island in a river. E·Y·O·T stands for
Entity, Yoke, Organization, and Topology.

Eyot modeled the lifecycle of an agent in four steps.

```text
choose a role  ->  shape an identity  ->  run an instance  ->  keep the lesson
    BaseClass          Entity                 Instance             Memory
```

## Features

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>Persistent agent identity</h3>
      <p>A <code>BaseClass</code> defines a reusable role. An <code>Entity</code> gives that role a scenario-specific identity and shared memory. An <code>Instance</code> materializes it in one workspace.</p>
    </td>
    <td width="50%" valign="top">
      <h3>Explicit collaboration</h3>
      <p>Agents do not disappear into a broadcast bus. <code>Passage</code> edges define who can reach whom, while Composer turns, slash directives, and streamed responses make the exchange inspectable.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Runtime controls</h3>
      <p>Each Instance can run in its own pod through <code>eyot-instance-host</code>, a Tunnel WebSocket, and a pi RPC bridge. Pause, resume, interrupt, restart, and snapshot are control-plane operations.</p>
    </td>
    <td width="50%" valign="top">
      <h3>Memory that can become capability</h3>
      <p>Learning actions turn runtime experience into reusable capability and new roles: reap, promote, transmute, combine, and distill. The system keeps the identity chain and the capability chain separate.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>One workspace for the whole operation</h3>
      <p>The portal brings together topology, Composer, events, CentralHub, Fornix, Vault, knowledge, providers, and instance lifecycle controls instead of scattering them across tools.</p>
    </td>
    <td width="50%" valign="top">
      <h3>Deploy and observe the same object</h3>
      <p>The backend records a nine-step Kubernetes deployment, streams progress over SSE, emits audit events, and exposes harness state and circuit-breaker snapshots for inspection.</p>
    </td>
  </tr>
</table>

## Implementation status at the end of maintenance

The [capability matrix](docs/capabilities.md) records what shipped and how it
was tested. The [collaboration tests](docs/audits/2026-10-27-collaboration-hardening.md)
covered participant outcomes, scheduling, handoffs, and recovery.

Eyot ran agents through its own pi-based Instance Host. Connecting an existing
personal agent was a [design proposal](docs/design.zh.md#104-远期外接后裔)
that never shipped.

## How it fits together

### The product model

The backend keeps stable technical names. The portal uses a geography and
animal vocabulary for the same objects:

| Backend term | Portal term | Meaning |
|---|---|---|
| `Organization` | Continent (大陆) | Top-level tenant boundary |
| `Namespace` | Region (区域) | Scenario partition |
| `Workspace` | Habitat (生境) | Concrete workstream |
| `BaseClass` | Ancestor (始祖) | Reusable role template |
| `Entity` | Bloodline (血脉) | Persistent scenario identity |
| `Instance` | Descendant (后裔) | Running materialization in a workspace |
| `Passage` | Wild path (兽道) | Explicit neighbor edge |
| `Topology` | Territory map (领地地图) | Live spatial view of a workspace |

### The runtime boundary

```mermaid
flowchart LR
  operator[Human operator] --> portal[Eyot Portal]
  portal --> api[FastAPI control plane]
  api --> db[(PostgreSQL)]
  api --> harness[Harness Supervisor]
  api --> deploy[Deploy service]
  deploy --> k8s[Kubernetes]
  k8s --> host[Instance Host]
  host --> pi[pi RPC runtime]
  api <--> tunnel[Tunnel WebSocket]
  tunnel <--> host
```

The Portal, API, Harness Supervisor, deployment service, events, and topology
form the Workspace control plane. Each Instance is a separate runtime boundary
and communicates with the backend through the host bridge and Tunnel protocol.

## Get started

### Prerequisites

- Python 3.12 or newer
- [`uv`](https://docs.astral.sh/uv/)
- [Bun](https://bun.sh/) 1.2 or newer
- PostgreSQL 16 or newer
- Docker only if you want the disposable PostgreSQL fallback or a K8s deploy

### Local development

From the repository root:

```bash
# Create the development database once.
psql -U postgres -h 127.0.0.1 -c "CREATE DATABASE eyot_dev;"

# Configure the backend.
cd eyot-backend
cp .env.example .env
# Set DATABASE_URL, JWT_SECRET, and ENCRYPTION_KEY in .env.
uv sync
uv run alembic upgrade head
cd ..

# Start the backend on :4510 and the portal on :5173.
./dev.sh
```

Open the Portal at [`http://localhost:5173`](http://localhost:5173). The API
docs are at [`http://localhost:4510/docs`](http://localhost:4510/docs).

`./dev.sh` installs missing backend and Portal dependencies automatically. Use
`./dev.sh --fresh` when you intentionally need to rebuild `.venv` and
`node_modules`.

On startup, the backend idempotently seeds the default Organization, Namespace,
built-in Ancestors, permission atoms, and command capabilities. Tests use
separate `eyot_test_*` databases and never touch `eyot_dev`.

## Deploy to OrbStack

Eyot used an OrbStack Kubernetes cluster for testing. The deploy
script updates the existing `eyot` namespace in place, runs Alembic against the
cluster database, performs a health check, and leaves the namespace running.

Check the context before changing anything:

```bash
kubectl config current-context
kubectl config use-context orbstack
```

Build the backend and Portal images from the repository root. Then build and
push the Instance image family used by the deploy service:

```bash
docker build \
  -t eyot-backend:latest \
  -f eyot-artifacts/docker/Dockerfile.backend .

docker build \
  -t eyot-portal:latest \
  -f eyot-artifacts/docker/Dockerfile.portal .

./scripts/build-instance-images.sh --push
./scripts/deploy-to-orbstack.sh
```

The Instance build produces one base image and five Ancestor layers:
`fox`, `beaver`, `sparrow`, `coyote`, and `lion`. The deploy script does not
build these images for you; it checks that they already exist before applying
the manifests.

Useful inspection commands:

```bash
./scripts/deploy-to-orbstack.sh --status
./scripts/deploy-to-orbstack.sh --logs
```

Do not delete the `eyot` namespace. It is the persistent environment used for
human inspection.

## Development

### Backend

```bash
cd eyot-backend
uv run pytest -q
uv run ruff check .
uv run alembic revision --autogenerate -m "describe the schema change"
uv run alembic upgrade head
```

The test suite creates a session template and clones a private database for
each test. Never put an `eyot_dev` connection string in test code.

### Portal

```bash
cd eyot-portal
bun install
bun run type-check
bun run lint
bun run test
bun run build
```

### Instance Host

The Host is the outbound WebSocket client and pi RPC bridge used inside an
Instance pod.

```bash
cd eyot-instance-host
npm install
npm test
npm run build

EYOT_API_URL=http://localhost:4510 \
EYOT_INSTANCE_ID=<instance-uuid> \
EYOT_PROXY_TOKEN=<instance-proxy-token> \
npm start
```

See [`eyot-instance-host/README.md`](eyot-instance-host/README.md) for the
complete environment variable reference.

## Repository map

```text
eyot/
├── eyot-backend/        FastAPI API, domain models, harness, learning, deploy
├── eyot-portal/         React operator console and topology UI
├── eyot-instance-host/  Per-instance Tunnel client and pi RPC bridge
├── eyot-artifacts/      Dockerfiles and Kubernetes manifests
├── assets/              Preset and visual source assets
├── docs/                Product roadmap, terminology, API, and observability
├── scripts/             OrbStack deploy and Instance image tooling
├── dev.sh               One-command local development launcher
├── RELEASE_NOTES.md     Versioned release notes
└── AGENTS.md            Local contributor and agent rules
```

## Read next

- [Docs index](docs/README.md)
- [中文术语](docs/terminology.zh.md)
- [中文产品设计](docs/design.zh.md)
- [中文架构](docs/architecture.zh.md)
- [Historical roadmap](docs/roadmap.md)
- [API architecture](docs/api-architecture.md)
- [Backend development notes](eyot-backend/README.md)
- [Instance Host environment and protocol](eyot-instance-host/README.md)
- [Release notes](RELEASE_NOTES.md)

## License

[Apache License 2.0](LICENSE)
