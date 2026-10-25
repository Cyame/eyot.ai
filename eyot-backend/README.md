# Eyot Backend

FastAPI + SQLAlchemy async + Alembic backend service.

## Databases

Current integration tests use PostgreSQL through `kubectl --context=orbstack`.
The application database and test databases are strictly separate:

| Location | Database | Purpose |
|---|---|---|
| orbstack `eyot` / `eyot-postgres` | `eyot_dev` | Persistent inspection environment; schema managed by Alembic |
| orbstack `eyot-boundary-test-055` / `postgres` | `eyot_test_<session>_template` | Migrated, seeded pytest template |
| Same isolated PostgreSQL | `eyot_test_<session>_<random>` | A private clone for each test |

Pytest requires an explicit administrative DSN ending in `/postgres` and never
connects to the application database. Do not use the shared local-pgvector
container for this hardening wave. Local development remains optional; its
schema must also be managed through Alembic rather than `create_all`.

## Tests

```bash
bash ../scripts/test-backend-orbstack.sh --allow-owned-db-drop  # isolated cluster DB
uv run ruff check .    # lint
```

Database tests require an explicit `EYOT_TEST_ADMIN_DSN` addressing the
`postgres` administrative database. The script above provisions PostgreSQL in
the **separate** `eyot-boundary-test-055` namespace on orbstack and forwards a
random localhost port. It never connects to the application database.

Each pytest session generates its own `eyot_test_<session>_template` and
per-test clones. Only successfully created, session-registered names may be
dropped. `--allow-owned-db-drop` explicitly enables that cleanup; omit it to
retain the test databases. The namespace and PostgreSQL pod stay running.
Use the cleanup option only after approval under the repository operations rules.

## Migrations

```bash
uv run alembic upgrade head                              # apply
uv run alembic downgrade base                            # roll back all
uv run alembic revision --autogenerate -m "message"      # new migration after model changes
```

## Organization providers and egress

Provider default bindings belong to an organization, including bindings for a
system BaseClass. Only missing layers fall through the owning organization's
selection chain. An explicitly configured unavailable provider, invalid model,
or invalid credential fails without selecting another organization or a
process-level shared key.

Organizations configure `http_proxy`, `https_proxy`, `all_proxy`, `no_proxy` and
`use_proxy`. Proxy URLs accept HTTP/HTTPS, including URL-encoded authentication;
SOCKS is rejected. NO_PROXY accepts hosts, suffixes, IP addresses and optional
ports, or `*`. Legacy host/port credentials are migrated to HTTP and HTTPS URLs.
Do not mix legacy and standard fields in one request. Omitted fields are
preserved; explicit null clears a proxy field. Responses strip URL credentials
and return `has_*_credentials`; API keys are write-only with `has_api_key`.

New backend requests read the latest organization settings. Existing instances
apply new model/egress settings after restart. The Host receives a single native
pi provider using an environment reference in `models.json`; internal Backend
and Tunnel requests remain direct. Proxy or TLS failures do not retry directly.

Literal API keys are accepted as entered. Process environment references require
an explicit `env:<reference>` and a platform-owned
`PROVIDER_CREDENTIAL_REFS` mapping of organization UUID to reference names and
environment variable names. Bare uppercase strings are literal keys. The
optional `eyot-provider-credentials` Kubernetes Secret supplies the registered
variables; tenants cannot modify this registry or Secret through business APIs.
The deploy script preserves the registry when no replacement is supplied.

## Controlled boundary acceptance

From the repository root, run the two-organization/two-instance acceptance
against the dedicated test namespace:

```bash
EYOT_INSTANCE_REGISTRY=localhost:5001 eyot-backend/.venv/bin/python \
  scripts/verify-boundaries-orbstack.py run --state /tmp/eyot-boundary-qa.json
```

This creates a registered synthetic database, a backend without Kubernetes
credentials, two real pi Hosts, and controlled upstream/proxy services. It
checks independent keys/models/proxies, Tunnel and SSE replies, persisted
transcripts, tenant isolation, file validation and mixed ACK rejection. It
never calls a paid model or uses the inspection environment's business data.
The resulting `.evidence.json` contains observations without credentials.

Resources are retained for review. After explicit approval of the exact K8s
resource list recorded in the state file, use `cleanup --state <path>
--confirmed-k8s-cleanup`. Cleanup verifies names and ownership labels before
removing resources, waits for foreground deletion, then drops only the
registered synthetic database. It retains the namespace and PostgreSQL.

The current orbstack registry listens on `localhost:5001` because macOS owns
port 5000. Set `EYOT_INSTANCE_REGISTRY` when building/pushing images; deployment
stores that setting for the backend and preserves it on later invocations.
