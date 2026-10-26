"""Controlled dual-organization QA using only the isolated orbstack namespace.

Run with eyot-backend/.venv/bin/python. Creates a registered, synthetic DB and
new, uniquely labelled K8s resources. Retains them for inspection. Cleanup is
a separate command requiring explicit approval of the recorded resource list.
No shared/business databases, existing instances or paid upstreams are used.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import textwrap
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eyot-backend"))
NAMESPACE = "eyot-boundary-test-055"
LABEL = "eyot.ai/boundary-qa-run"
INSTANCE_IMAGE = os.environ.get("EYOT_INSTANCE_REGISTRY", "localhost:5000") + "/eyot-instance-base:0.83.0"


def command(args, **kwargs):
    result = subprocess.run(args, text=True, capture_output=True, **kwargs)
    if result.returncode:
        # Command arguments may contain identifiers, never credentials.
        raise RuntimeError(f"Command failed: {' '.join(args[:6])}: {result.stderr[-1500:]}")
    return result.stdout


def kubectl(*args, **kwargs):
    return command(["kubectl", "--context=orbstack", "-n", NAMESPACE, *args], **kwargs)


def preflight():
    if command(["kubectl", "config", "current-context"]).strip() != "orbstack":
        raise RuntimeError("Only the orbstack context is allowed")
    kubectl("get", "deployment/postgres")
    for image in ("eyot-backend:latest", INSTANCE_IMAGE):
        command(["docker", "image", "inspect", image])


@contextmanager
def forward(service, port):
    with tempfile.TemporaryFile(mode="w+") as log:
        child = subprocess.Popen(
            [
                "kubectl",
                "--context=orbstack",
                "-n",
                NAMESPACE,
                "port-forward",
                f"svc/{service}",
                f":{port}",
                "--address=127.0.0.1",
            ],
            stdout=log,
            stderr=log,
            text=True,
        )
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                log.seek(0)
                match = re.search(r"Forwarding from 127\.0\.0\.1:(\d+)", log.read())
                if match:
                    yield int(match.group(1))
                    return
                if child.poll() is not None:
                    raise RuntimeError("Isolated service port-forward failed")
                time.sleep(0.1)
            raise RuntimeError("Isolated service port-forward timed out")
        finally:
            child.terminate()
            child.wait(timeout=10)


def admin_dsn(port):
    return f"postgresql://eyot_test_admin:isolated-test-only@127.0.0.1:{port}/postgres"


def save(state, path):
    path.write_text(json.dumps(state, indent=2) + "\n")


async def seed_database(dsn, database, service, *, runtime_v2=False):
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    import app.models  # noqa: F401
    from app.core.seeds import ensure_system_seeds
    from app.models.base_class import BaseClass
    from app.models.base_class_provider_default import BaseClassProviderDefault
    from app.models.entity import Entity
    from app.models.inject_queue import InstanceInjectQueue
    from app.models.instance import Instance
    from app.models.organization import Namespace, Organization
    from app.models.organization_contract import OrganizationContract, OrganizationContractGene
    from app.models.organization_provider import OrganizationProvider
    from app.models.user import User
    from app.models.user_gene import UserGene
    from app.models.workspace import Membership, Passage, Workspace

    engine = create_async_engine(dsn)
    rows = []
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        await ensure_system_seeds(db)
        base_class = await db.scalar(select(BaseClass).where(BaseClass.slug == "fox", BaseClass.deleted_at.is_(None)))
        genes = (await db.scalars(select(UserGene).where(UserGene.deleted_at.is_(None)))).all()
        for index, label in enumerate(("a", "b")):
            org = Organization(
                slug=f"qa-{label}",
                name=f"Synthetic QA {label}",
                use_proxy=True,
                http_proxy=f"http://proxy-{label}:password-{label}@{service}:{8081 + index}",
            )
            user = User(
                username=f"qa-{label}", email=f"qa-{label}@invalid.example", password_hash="unused-qa-login-disabled"
            )
            db.add_all([org, user])
            await db.flush()
            ns = Namespace(org_id=org.id, slug="qa", name="QA")
            provider = OrganizationProvider(
                organization_id=org.id,
                origin="custom",
                name="Controlled",
                slug="controlled",
                request_format="completion",
                base_url=f"http://{service}:8080/v1",
                api_key_ref=f"synthetic-key-{label}",
                default_model=f"boundary/model-{label}",
                models_allowlist=[f"boundary/model-{label}"],
                enabled=True,
            )
            contract = OrganizationContract(organization_id=org.id, user_id=user.id)
            db.add_all([ns, provider, contract])
            await db.flush()
            org.system_hub_provider_id, org.system_hub_model = provider.id, provider.default_model
            db.add_all([OrganizationContractGene(contract_id=contract.id, user_gene_id=gene.id) for gene in genes])
            db.add(
                BaseClassProviderDefault(
                    organization_id=org.id,
                    base_class_id=base_class.id,
                    provider_id=provider.id,
                    model=provider.default_model,
                )
            )
            ws = Workspace(namespace_id=ns.id, slug="qa", name="QA")
            entity = Entity(namespace_id=ns.id, name="Controlled agent", slug="qa-agent", preset_slug="fox")
            db.add_all([ws, entity])
            await db.flush()
            inst = Instance(
                workspace_id=ws.id,
                entity_id=entity.id,
                status="pending" if runtime_v2 else "running",
                proxy_token=secrets.token_urlsafe(32),
            )
            db.add(inst)
            await db.flush()
            human = Membership(workspace_id=ws.id, user_id=user.id, posx=0, posy=0)
            agent = Membership(workspace_id=ws.id, instance_id=inst.id, posx=100, posy=0)
            queue = InstanceInjectQueue(
                instance_id=inst.id,
                kind="collab_inject",
                delivery_mode="wake",
                payload={},
                status="acked" if runtime_v2 else "delivered",
                expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            )
            db.add_all([human, agent, queue])
            await db.flush()
            first, second = sorted((human.id, agent.id))
            db.add(Passage(workspace_id=ws.id, from_membership_id=first, to_membership_id=second, is_active=True))
            rows.append(
                {
                    "label": label,
                    "org": org.id,
                    "user": user.id,
                    "workspace": ws.id,
                    "instance": inst.id,
                    "entity": entity.id,
                    "provider": provider.id,
                    "base_class": base_class.id,
                    "queue": queue.id,
                }
            )
        await db.commit()
    await engine.dispose()
    return rows


def create_resource(kind, name, state, state_path, **fields):
    metadata = {"name": name, "namespace": NAMESPACE, "labels": {LABEL: state["run_id"]}}
    obj = {"apiVersion": "apps/v1" if kind == "Deployment" else "v1", "kind": kind, "metadata": metadata, **fields}
    kubectl("create", "-f", "-", input=json.dumps(obj))
    state["resources"].append(f"{kind.lower()}/{name}")
    save(state, state_path)


def deployment(name, image, state, state_path, *, env=None, secret=None, command_line=None, config_map=None):
    container = {
        "name": "main",
        "image": image,
        "imagePullPolicy": "Always" if image == INSTANCE_IMAGE else "IfNotPresent",
        "env": [{"name": key, "value": value} for key, value in (env or {}).items()],
        "resources": {"requests": {"cpu": "50m", "memory": "128Mi"}, "limits": {"memory": "1Gi"}},
    }
    if secret:
        container["envFrom"] = [{"secretRef": {"name": secret}}]
    if command_line:
        container["command"] = command_line
    spec = {"automountServiceAccountToken": False, "containers": [container]}
    if config_map:
        container["volumeMounts"] = [{"name": "fixture", "mountPath": "/fixture", "readOnly": True}]
        spec["volumes"] = [{"name": "fixture", "configMap": {"name": config_map}}]
    create_resource(
        "Deployment",
        name,
        state,
        state_path,
        spec={
            "replicas": 1,
            "selector": {"matchLabels": {"app": name}},
            "template": {"metadata": {"labels": {"app": name, LABEL: state["run_id"]}}, "spec": spec},
        },
    )


def service(name, ports, state, state_path):
    create_resource(
        "Service",
        name,
        state,
        state_path,
        spec={
            "selector": {"app": name},
            "ports": [{"name": f"port-{port}", "port": port, "targetPort": port} for port in ports],
        },
    )


def backend_exec(name, source):
    return kubectl("exec", f"deployment/{name}", "--", "python", "-c", source)


def backend_value(name, body):
    source = "\n".join(
        [
            "import asyncio,json",
            "from app.core.db import get_session_factory",
            "from app.models.instance import Instance",
            "from app.models.inject_queue import InstanceInjectQueue",
            "from app.services.llm.instance_pi_env import resolve_pi_env_for_instance",
            "async def main():",
            "    async with get_session_factory()() as s:",
            textwrap.indent(textwrap.dedent(body), "        "),
            "        print(json.dumps(result))",
            "asyncio.run(main())",
        ]
    )
    return json.loads(backend_exec(name, source))


def verify(state):
    import httpx

    from app.core.security import create_access_token

    backend, upstream = state["backend"], state["upstream"]
    secret = json.loads(kubectl("get", f"secret/{backend}", "-o", "json"))
    import base64

    jwt_secret = base64.b64decode(secret["data"]["JWT_SECRET"]).decode()
    checks = []
    with (
        forward(backend, 4510) as port,
        forward(upstream, 8080) as upstream_port,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1",
            trust_env=False,
            timeout=60,
        ) as client,
    ):

        def request(method, path, row, expected=200, **kwargs):
            headers = {
                "Authorization": "Bearer " + create_access_token(row["user"], False, jwt_secret),
                "X-Organization-Id": row["org"],
            }
            response = client.request(method, path, headers=headers, **kwargs)
            assert response.status_code == expected, f"{path}: {response.status_code} {response.text[:500]}"
            return response

        for row in state["rows"]:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                if request("GET", f"/instances/{row['instance']}/tunnel-status", row).json()["connected"]:
                    break
                time.sleep(0.5)
            else:
                raise AssertionError("Real Host did not connect to Tunnel")
            checks.append(f"{row['label']}:native_host_tunnel_authenticated")
            binding = request("GET", f"/base-classes/by-id/{row['base_class']}/provider-default", row).json()
            assert binding["organization_id"] == row["org"] and binding["provider_id"] == row["provider"]
            generated = request(
                "POST",
                "/system-hub/generate-description",
                row,
                json={"name": "Synthetic controlled object", "kind": "entity"},
            ).json()
            assert generated["description"] == f"controlled reply {row['label']}"
            checks.append(f"{row['label']}:backend_uses_own_key_model_proxy")
            response = request(
                "POST",
                "/messaging/messages",
                row,
                json={"workspace_id": row["workspace"], "turn_text": "@qa-agent Give the controlled reply."},
            ).json()
            delivered = response["results"][0]["delivery"][0]
            assert delivered["delivered"] and delivered["instance_id"] == row["instance"]
            turn_id = delivered["turn_id"]
            stream = request("GET", f"/workspaces/{row['workspace']}/composer/stream?turn_id={turn_id}", row).text
            assert "chat.response.done" in stream and f"controlled reply {row['label']}" in stream
            assert "[stub]" not in stream and "chat.response.error" not in stream
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                transcript = request("GET", f"/workspaces/{row['workspace']}/composer/messages", row).json()
                final = [
                    item
                    for item in transcript["items"]
                    if item["turn_id"] == turn_id and item["role"] == "assistant" and item["status"] == "completed"
                ]
                if final:
                    assert final[0]["content"] == f"controlled reply {row['label']}", final[0]["content"]
                    break
                time.sleep(0.1)
            else:
                raise AssertionError("Completed reply was not persisted")
            checks.append(f"{row['label']}:api_tunnel_real_pi_proxy_upstream_sse_transcript")
            result = request("GET", f"/instances/{row['instance']}", row).text
            assert "proxy_token" not in result and "synthetic-key" not in result
            other = next(item for item in state["rows"] if item is not row)
            for path in (f"/instances/{other['instance']}", f"/workspaces/{other['workspace']}/composer/messages"):
                request("GET", path, row, expected=403)
            listed = request("GET", "/instances?limit=100", row).json()
            assert {item["id"] for item in listed["items"]} == {row["instance"]}
            request(
                "POST",
                f"/central-hubs/{row['workspace']}/files",
                row,
                expected=422,
                json={"workspace_id": row["workspace"], "name": "../outside", "content": "synthetic"},
            )
            good = request(
                "POST",
                f"/central-hubs/{row['workspace']}/files",
                row,
                expected=201,
                json={
                    "workspace_id": row["workspace"],
                    "name": f"safe-{secrets.token_hex(3)}.txt",
                    "content": "synthetic",
                },
            )
            assert good.json()["content"] == "synthetic"
            checks.append(f"{row['label']}:tenant_lists_transcripts_files_and_secret_boundaries")
            # Obtain only this synthetic identity inside the isolated backend.
            token = backend_value(backend, f"result = (await s.get(Instance, {row['instance']!r})).proxy_token")
            internal = {"Authorization": f"Bearer {token}", "X-Eyot-Instance-Id": row["instance"]}
            assert (
                client.get(f"/internal/control/poll?instance_id={row['instance']}", headers=internal).status_code == 200
            )
            assert (
                client.get(f"/internal/control/poll?instance_id={other['instance']}", headers=internal).status_code
                == 403
            )
            assert (
                client.post(
                    "/internal/control/ack", headers=internal, json={"queue_ids": [row["queue"], other["queue"]]}
                ).status_code
                == 403
            )
            statuses = backend_value(
                backend,
                f"""
                first = await s.get(InstanceInjectQueue, {row["queue"]!r})
                second = await s.get(InstanceInjectQueue, {other["queue"]!r})
                result = [first.status, second.status]
            """,
            )
            assert statuses == ["delivered", "delivered"]
            checks.append(f"{row['label']}:instance_identity_and_mixed_ack")
        stats = httpx.get(f"http://127.0.0.1:{upstream_port}/stats", trust_env=False).json()
        assert not stats["failures"], stats["failures"]
        for label in ("a", "b"):
            assert any(item["label"] == label and not item["stream"] for item in stats["requests"])
            assert any(item["label"] == label and item["stream"] for item in stats["requests"])
            assert any(item == {"label": label, "mode": "http"} for item in stats["proxies"])
            assert any(item == {"label": label, "mode": "connect"} for item in stats["proxies"])
        checks.append("independent_backend_and_native_pi_proxy_paths_observed_for_both_organizations")
    pods = json.loads(kubectl("get", "pods", "-l", f"{LABEL}={state['run_id']}", "-o", "json"))
    images = {
        pod["metadata"]["name"]: [item["imageID"] for item in pod["status"].get("containerStatuses", [])]
        for pod in pods["items"]
    }
    return {
        "namespace": NAMESPACE,
        "run_id": state["run_id"],
        "source_commit": state["source_commit"],
        "verification_commit": command(["git", "rev-parse", "HEAD"]).strip(),
        "runtime_images": images,
        "checks": checks,
        "controlled_upstream": stats,
        "external_paid_calls": 0,
    }


async def create_database(registry, state, state_path):
    import asyncpg

    db = registry.mint()
    registry.validate_name(db)
    admin = await asyncpg.connect(registry.admin_dsn)
    try:
        await admin.execute(f'CREATE DATABASE "{db}"')
        registry.register(db)
        state["database"] = db
        save(state, state_path)
    finally:
        await admin.close()
    return db


def run(state_path, *, runtime_v2=False, verifier=None):
    from app.core.test_database import TestDatabaseRegistry

    run_id = secrets.token_hex(6)
    prefix = "boundary-qa-" + run_id
    state = {
        "run_id": run_id,
        "namespace": NAMESPACE,
        "resources": [],
        "source_commit": command(["git", "rev-parse", "HEAD"]).strip(),
        "state_path": str(state_path),
        "backend": prefix + "-backend",
        "upstream": prefix + "-upstream",
    }
    save(state, state_path)
    with forward("postgres", 5432) as port:
        registry = TestDatabaseRegistry(admin_dsn(port), run_id=run_id)
        database = asyncio.run(create_database(registry, state, state_path))
        env = {**os.environ, "DATABASE_URL": registry.url(database), "ENV": "test"}
        command([str(ROOT / "eyot-backend/.venv/bin/alembic"), "upgrade", "head"], cwd=ROOT / "eyot-backend", env=env)
        state["rows"] = asyncio.run(
            seed_database(registry.url(database), database, state["upstream"], runtime_v2=runtime_v2)
        )
        save(state, state_path)
    upstream, backend = state["upstream"], state["backend"]
    create_resource(
        "ConfigMap",
        upstream,
        state,
        state_path,
        data={
            "fixture.mjs": (
                ROOT / "scripts/fixtures" / ("runtime-upstream.mjs" if runtime_v2 else "boundary-upstream.mjs")
            ).read_text()
        },
    )
    deployment(
        upstream,
        INSTANCE_IMAGE,
        state,
        state_path,
        env={"QA_SERVICE_HOST": upstream},
        command_line=["node", "/fixture/fixture.mjs"],
        config_map=upstream,
    )
    service(upstream, [8080, 8081, 8082], state, state_path)
    backend_env = {
        "DATABASE_URL": f"postgresql+asyncpg://eyot_test_admin:isolated-test-only@postgres:5432/{database}",
        "JWT_SECRET": secrets.token_urlsafe(48),
        "ENCRYPTION_KEY": secrets.token_urlsafe(32),
        "ENV": "test",
        "EYOT_K8S_DISABLED": "true",
        "EYOT_RUNTIME_V2_ENABLED": str(runtime_v2).lower(),
        "PROVIDER_CREDENTIAL_REFS": "{}",
        "FORNIX_ROOT": "/tmp/fornix-qa",
    }
    create_resource("Secret", backend, state, state_path, stringData=backend_env)
    deployment(backend, "eyot-backend:latest", state, state_path, secret=backend)
    service(backend, [4510], state, state_path)
    for name in (upstream, backend):
        kubectl("rollout", "status", f"deployment/{name}", "--timeout=120s")
    for row in state["rows"]:
        # Resolve with the code inside the built backend image and the actual QA DB.
        effective = backend_value(
            backend,
            f"""
            result = await resolve_pi_env_for_instance(s, {row["instance"]!r})
            result['EYOT_PROXY_TOKEN'] = (await s.get(Instance, {row["instance"]!r})).proxy_token
        """,
        )
        effective.update(
            EYOT_INSTANCE_ID=row["instance"], EYOT_API_URL=f"http://{backend}:4510", PI_SKIP_VERSION_CHECK="1"
        )
        name = prefix + "-host-" + row["label"]
        create_resource("Secret", name, state, state_path, stringData=effective)
        deployment(name, INSTANCE_IMAGE, state, state_path, secret=name)
        kubectl("rollout", "status", f"deployment/{name}", "--timeout=120s")
    evidence = (verifier or verify)(state)
    state["verified"] = True
    save(state, state_path)
    output = state_path.with_suffix(".evidence.json")
    output.write_text(json.dumps(evidence, indent=2) + "\n")
    print(
        json.dumps(
            {
                "status": "passed",
                "evidence": str(output),
                "state": str(state_path),
                "resources_retained": state["resources"],
            },
            indent=2,
        )
    )


def cleanup(state_path):
    import asyncpg

    from app.core.test_database import TestDatabaseRegistry

    state = json.loads(state_path.read_text())
    if state["namespace"] != NAMESPACE:
        raise RuntimeError("Refusing another namespace")
    if not re.fullmatch(r"[a-f0-9]{12}", state["run_id"]):
        raise RuntimeError("Invalid QA run identifier")
    registry = TestDatabaseRegistry(admin_dsn(5432), run_id=state["run_id"])
    registry.validate_name(state["database"])
    # Check every resource before the first mutation; no selector-wide deletion.
    resources = []
    for resource in state["resources"]:
        if not re.fullmatch(
            r"(?:deployment|service|secret|configmap)/boundary-qa-" + state["run_id"] + r"-[a-z-]+", resource
        ):
            raise RuntimeError("Refusing an unregistered resource name")
        result = kubectl("get", resource, "--ignore-not-found", "-o", "json")
        if result.strip():
            if json.loads(result)["metadata"]["labels"].get(LABEL) != state["run_id"]:
                raise RuntimeError("Resource ownership changed")
            resources.append(resource)
    for resource in sorted(resources, key=lambda item: not item.startswith("deployment/")):
        kubectl("delete", resource, "--cascade=foreground", "--wait=true", "--timeout=60s")
    with forward("postgres", 5432) as port:
        registry = TestDatabaseRegistry(admin_dsn(port), run_id=state["run_id"])
        registry.register(state["database"])
        registry.require_owned(state["database"])

        async def drop():
            admin = await asyncpg.connect(registry.admin_dsn)
            try:
                await admin.execute(f'DROP DATABASE "{state["database"]}"')
            finally:
                await admin.close()

        asyncio.run(drop())
    state["cleaned"] = True
    save(state, state_path)
    print("Only the recorded QA resources and registered QA database were removed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["run", "verify", "cleanup"])
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--confirmed-k8s-cleanup", action="store_true")
    args = parser.parse_args()
    preflight()
    if args.action == "run":
        if args.state.exists():
            parser.error("State file already exists; use a fresh path")
        run(args.state)
    elif args.action == "verify":
        state = json.loads(args.state.read_text())
        result = verify(state)
        state["verified"] = True
        save(state, args.state)
        args.state.with_suffix(".evidence.json").write_text(json.dumps(result, indent=2) + "\n")
        print(f"Verified {len(result['checks'])} controlled checks")
    elif not args.confirmed_k8s_cleanup:
        parser.error("Cleanup requires separate user approval of the exact recorded K8s resources")
    else:
        cleanup(args.state)
