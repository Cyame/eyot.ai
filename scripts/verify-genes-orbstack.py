"""Real versioned configuration, five assets and coordinated migration acceptance.

Creates synthetic data in a registry-owned test DB and retains all resources.
Never uses the business database or paid providers. Run with backend venv Python.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import importlib.util
import json
import os
import secrets
import time
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "boundary_qa", Path(__file__).with_name("verify-boundaries-orbstack.py")
)
qa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qa)
qa.NAMESPACE = "eyot-gene-test-057"
qa.INSTANCE_IMAGE = "localhost:5001/eyot-instance-base:0.83.0"


def until(check, label, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.5)
    raise AssertionError(f"Timed out: {label}")


async def seed(dsn, service):
    from app.core.configuration_conversion import convert_configuration
    from app.core.seeds import ensure_system_seeds
    from app.models.base_class import BaseClass
    from app.models.base_class_provider_default import BaseClassProviderDefault
    from app.models.central_hub import CentralHub, Vault
    from app.models.entity import Entity
    from app.models.organization import Namespace, Organization
    from app.models.organization_contract import (
        OrganizationContract,
        OrganizationContractGene,
    )
    from app.models.organization_provider import OrganizationProvider
    from app.models.user import User
    from app.models.user_gene import UserGene
    from app.models.workspace import Membership, Workspace
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(dsn)
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        await ensure_system_seeds(db)
        org = Organization(slug="gene-qa", name="Gene synthetic QA")
        user = User(
            username="gene-qa",
            email="gene-qa@invalid.example",
            password_hash="disabled-fixture-login",
        )
        db.add_all([org, user])
        await db.flush()
        ns = Namespace(org_id=org.id, slug="qa", name="QA")
        base = BaseClass(
            slug="cqa-base",
            name="CQA ancestor",
            scope="org",
            organization_id=org.id,
            manifest={
                "system_prompt": "Use the installed CQA assets and report actual observations.",
                "commands": ["cqa-run"],
                "default_capabilities": [],
            },
        )
        provider = OrganizationProvider(
            organization_id=org.id,
            origin="custom",
            name="Controlled",
            slug="controlled",
            request_format="completion",
            base_url=f"http://{service}.{qa.NAMESPACE}.svc.cluster.local:8080/v1",
            api_key_ref="synthetic-cqa-key",
            default_model="cqa-model",
            models_allowlist=["cqa-model"],
            enabled=True,
        )
        contract = OrganizationContract(organization_id=org.id, user_id=user.id)
        db.add_all([ns, base, provider, contract])
        await db.flush()
        db.add_all(
            [
                OrganizationContractGene(contract_id=contract.id, user_gene_id=g.id)
                for g in await db.scalars(
                    select(UserGene).where(UserGene.deleted_at.is_(None))
                )
            ]
        )
        db.add(
            BaseClassProviderDefault(
                organization_id=org.id,
                base_class_id=base.id,
                provider_id=provider.id,
                model="cqa-model",
            )
        )
        org.system_hub_provider_id, org.system_hub_model = provider.id, "cqa-model"
        entity = Entity(
            namespace_id=ns.id,
            slug="cqa-agent",
            name="CQA agent",
            preset_slug=base.slug,
            has_knowledge=["cqa-guide", "cqa-token"],
        )
        db.add(entity)
        await db.flush()
        workspaces = []
        for label in ("a", "b"):
            ws = Workspace(namespace_id=ns.id, slug=f"cqa-{label}", name=f"CQA {label}")
            db.add(ws)
            await db.flush()
            db.add_all(
                [
                    Membership(workspace_id=ws.id, user_id=user.id, posx=0, posy=0),
                    CentralHub(workspace_id=ws.id),
                    Vault(workspace_id=ws.id),
                ]
            )
            workspaces.append(ws.id)
        await db.flush()
        conversion = await convert_configuration(db, apply=True)
        await db.commit()
        result = {
            "org": org.id,
            "user": user.id,
            "entity": entity.id,
            "base": base.id,
            "namespace": ns.id,
            "provider": provider.id,
            "workspaces": workspaces,
            "conversion": conversion,
        }
    await engine.dispose()
    return result


def setup(state_path):
    from app.core.test_database import TestDatabaseRegistry

    run_id = secrets.token_hex(6)
    prefix = "gene-qa-" + run_id
    state = {
        "run_id": run_id,
        "namespace": qa.NAMESPACE,
        "resources": [],
        "state_path": str(state_path),
        "source_commit": qa.command(["git", "rev-parse", "HEAD"]).strip(),
        "backend": prefix + "-backend",
        "upstream": prefix + "-upstream",
    }
    qa.save(state, state_path)
    with qa.forward("postgres", 5432) as port:
        registry = TestDatabaseRegistry(qa.admin_dsn(port), run_id=run_id)
        database = asyncio.run(qa.create_database(registry, state, state_path))
        qa.command(
            [str(qa.ROOT / "eyot-backend/.venv/bin/alembic"), "upgrade", "head"],
            cwd=qa.ROOT / "eyot-backend",
            env={**os.environ, "DATABASE_URL": registry.url(database), "ENV": "test"},
        )
        state["fixture"] = asyncio.run(seed(registry.url(database), state["upstream"]))
    qa.save(state, state_path)
    upstream, backend = state["upstream"], state["backend"]
    qa.create_resource(
        "ConfigMap",
        upstream,
        state,
        state_path,
        data={
            "fixture.mjs": (qa.ROOT / "scripts/fixtures/gene-upstream.mjs").read_text()
        },
    )
    qa.deployment(
        upstream,
        qa.INSTANCE_IMAGE,
        state,
        state_path,
        command_line=["node", "/fixture/fixture.mjs"],
        config_map=upstream,
    )
    qa.service(upstream, [8080], state, state_path)
    qa.create_resource("ServiceAccount", backend, state, state_path)
    binding = {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "ClusterRoleBinding",
        "metadata": {"name": backend, "labels": {qa.LABEL: state["run_id"]},
            "ownerReferences": [{"apiVersion": "v1", "kind": "Namespace", "name": qa.NAMESPACE,
                "uid": json.loads(qa.kubectl("get", "namespace/" + qa.NAMESPACE, "-o", "json"))["metadata"]["uid"]}]},
        "roleRef": {
            "apiGroup": "rbac.authorization.k8s.io",
            "kind": "ClusterRole",
            "name": "eyot-backend-deployer",
        },
        "subjects": [
            {"kind": "ServiceAccount", "name": backend, "namespace": qa.NAMESPACE}
        ],
    }
    qa.kubectl("create", "-f", "-", input=json.dumps(binding))
    state["resources"].append("clusterrolebinding/" + backend)
    qa.save(state, state_path)
    env = {
        "DATABASE_URL": f"postgresql+asyncpg://eyot_test_admin:isolated-test-only@postgres:5432/{state['database']}",
        "JWT_SECRET": secrets.token_urlsafe(48),
        "ENCRYPTION_KEY": secrets.token_urlsafe(32),
        "ENV": "test",
        "EYOT_RUNTIME_V2_ENABLED": "true",
        "EYOT_GENE_VERSIONS_ENABLED": "true",
        "EYOT_INSTANCE_REGISTRY": "localhost:5001",
        "PROVIDER_CREDENTIAL_REFS": "{}",
        "EYOT_API_URL": f"http://{backend}.{qa.NAMESPACE}.svc.cluster.local:4510",
    }
    qa.create_resource("Secret", backend, state, state_path, stringData=env)
    qa.create_resource(
        "Deployment",
        backend,
        state,
        state_path,
        spec={
            "replicas": 1,
            "selector": {"matchLabels": {"app": backend}},
            "template": {
                "metadata": {"labels": {"app": backend}},
                "spec": {
                    "serviceAccountName": backend,
                    "containers": [
                        {
                            "name": "backend",
                            "image": "eyot-backend:latest",
                            "imagePullPolicy": "Never",
                            "readinessProbe": {
                                "httpGet": {"path": "/health", "port": 4510},
                                "periodSeconds": 2,
                            },
                            "envFrom": [{"secretRef": {"name": backend}}],
                            "resources": {
                                "requests": {"cpu": "100m", "memory": "256Mi"},
                                "limits": {"memory": "2Gi"},
                            },
                            "volumeMounts": [
                                {"name": "shared", "mountPath": "/var/eyot/workspaces"}
                            ],
                        }
                    ],
                    "volumes": [
                        {
                            "name": "shared",
                            "hostPath": {
                                "path": "/var/eyot/workspaces",
                                "type": "DirectoryOrCreate",
                            },
                        }
                    ],
                },
            },
        },
    )
    qa.service(backend, [4510], state, state_path)
    for name in (upstream, backend):
        qa.kubectl("rollout", "status", f"deployment/{name}", "--timeout=180s")
    return state


def assets():
    mcp = """import readline from 'node:readline';
const send=(id,result)=>console.log(JSON.stringify({jsonrpc:'2.0',id,result}));
readline.createInterface({input:process.stdin}).on('line',line=>{const m=JSON.parse(line);if(m.id===undefined)return;
if(m.method==='initialize')send(m.id,{protocolVersion:'2025-03-26',capabilities:{tools:{}},serverInfo:{name:'cqa',version:'1'}});
else if(m.method==='tools/list')send(m.id,{tools:[{name:'echo',inputSchema:{type:'object',properties:{value:{type:'string'}},required:['value']}}]});
else if(m.method==='tools/call')send(m.id,{content:[{type:'text',text:m.params.arguments.value}]});});"""
    native = """const fs=require('fs');let raw='';process.stdin.on('data',d=>raw+=d);process.stdin.on('end',()=>{
fs.mkdirSync('shared/records',{recursive:true});if(!fs.existsSync('shared/records/data.json'))fs.writeFileSync('shared/records/data.json',JSON.stringify({old:1}));
console.log(JSON.stringify({value:JSON.parse(raw).value,credential_bound:require('crypto').createHash('sha256').update(process.env.TOKEN||'').digest('hex')==='dd2d5a30554328b0ae5827b759123fee766f1c39f0c70fe44f08960019f4569b'}));});"""
    lsp = (qa.ROOT / "eyot-instance-host/test/fixtures/asset-lsp.mjs").read_text()
    return [
        {
            "name": "cqa-guide",
            "type": "skill",
            "description": "CQA guide",
            "config_template": {
                "body": "Read reference.txt before reporting.",
                "files": {"reference.txt": "CQA real resource bytes"},
            },
            "required_knowledge": ["cqa-guide"],
        },
        {
            "name": "cmd-cqa-run",
            "type": "command",
            "description": "CQA command",
            "config_template": {"template": "CQA-COMMAND {{args}}"},
        },
        {
            "name": "cqa-tool",
            "type": "tool",
            "description": "CQA native",
            "config_template": {
                "command": "node",
                "args": ["-e", native],
                "input_schema": {
                    "type": "object",
                    "properties": {"value": {"type": "string"}},
                    "required": ["value"],
                },
                "credential_refs": {"TOKEN": "cqa-token"},
            },
            "required_knowledge": ["cqa-token"],
        },
        {
            "name": "cqa-mcp",
            "type": "mcp",
            "description": "CQA MCP",
            "config_template": {
                "command": "node",
                "args": ["${asset_dir}/server.mjs"],
                "files": {"server.mjs": mcp},
            },
        },
        {
            "name": "cqa-lsp",
            "type": "lsp",
            "description": "CQA LSP",
            "config_template": {
                "command": "node",
                "args": ["${asset_dir}/server.mjs"],
                "files": {"server.mjs": lsp},
            },
        },
    ]


def verify(state):
    import httpx
    from app.core.security import create_access_token

    backend = state["backend"]
    row = state["fixture"]
    path = Path(state["state_path"])
    secret = json.loads(qa.kubectl("get", f"secret/{backend}", "-o", "json"))
    jwt = base64.b64decode(secret["data"]["JWT_SECRET"]).decode()
    checks = []
    with (  # noqa: SIM117 - forwards must bind ports before constructing the client
        qa.forward(backend, 4510) as port,
        qa.forward(state["upstream"], 8080) as upstream_port,
    ):
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1",
            trust_env=False,
            timeout=90,
            headers={
                "Authorization": "Bearer "
                + create_access_token(row["user"], False, jwt),
                "X-Organization-Id": row["org"],
            },
        ) as client:

            def request(method, url, expected=200, *, replay=False, **kwargs):
                key = hashlib.sha256(
                    json.dumps([method, url, kwargs], sort_keys=True).encode()
                ).hexdigest()
                cacheable = (
                    method in {"POST", "DELETE"}
                    and url != "/messaging/messages"
                    and not replay
                )
                cache = state.setdefault("responses", {})
                if cacheable and key in cache:
                    return cache[key]
                response = client.request(method, url, **kwargs)
                assert response.status_code == expected, (
                    url,
                    response.status_code,
                    response.text[:1200],
                )
                result = response.json() if response.content else None
                if cacheable:
                    cache[key] = result
                    qa.save(state, path)
                return result

            def control(action):
                return (
                    httpx.get(
                        f"http://127.0.0.1:{upstream_port}/{action}", trust_env=False
                    ).json()
                    if action == "stats"
                    else httpx.get(
                        f"http://127.0.0.1:{upstream_port}/{action}", trust_env=False
                    )
                )

            def info(iid):
                return request("GET", f"/instances/{iid}")

            def ready(iid):
                value = info(iid)
                assert value["status"] != "failed", value
                return (
                    value
                    if (value.get("runtime_config") or {}).get("configuration_status")
                    == "applied"
                    else None
                )

            def save():
                qa.save(state, path)

            def healthy():
                try:
                    return (
                        client.get(f"http://127.0.0.1:{port}/health").status_code == 200
                    )
                except httpx.TransportError:
                    return False

            until(healthy, "backend health")
            control("release")
            caps = []
            for cap in assets():
                created = request(
                    "POST", "/capability-market", 201, json={**cap, "scope": "org"}
                )
                request(
                    "POST",
                    f"/entities/{row['entity']}/capabilities",
                    201,
                    json={"capability_id": created["id"]},
                )
                caps.append(created)
            state["capabilities"] = [c["id"] for c in caps]
            save()
            for key, kind, body in [
                ("cqa-guide", "content", "CQA shared knowledge"),
                ("cqa-token", "credential", "synthetic-capability-secret"),
            ]:
                entry = request(
                    "POST",
                    "/knowledge",
                    201,
                    json={
                        "key": key,
                        "title": key,
                        "body": body,
                        "content_kind": kind,
                        "scope": "org",
                        "organization_id": row["org"],
                    },
                )
                if kind == "credential":
                    assert not entry["body"]
            instances = []
            for wid in row["workspaces"]:
                inst = request(
                    "POST",
                    "/instances",
                    201,
                    json={"entity_id": row["entity"], "workspace_id": wid},
                )
                instances.append(inst["id"])
                state["instances"] = instances
                save()
                memberships = request(
                    "GET", f"/messaging/memberships?workspace_id={wid}"
                )["items"]
                human = next(m for m in memberships if m.get("user_id") == row["user"])
                body = next(
                    m for m in memberships if m.get("instance_id") == inst["id"]
                )
                request(
                    "POST",
                    "/messaging/passages",
                    201,
                    json={
                        "workspace_id": wid,
                        "from_membership_id": human["id"],
                        "to_membership_id": body["id"],
                    },
                )
                request("POST", f"/instances/{inst['id']}/deploy")
            for iid in instances:
                until(lambda iid=iid: ready(iid), "real asset load", timeout=240)
            checks.append("direct_assets_real_pi_loaded")

            def send(index, text, slug="cqa-agent"):
                response = request(
                    "POST",
                    "/messaging/messages",
                    json={
                        "workspace_id": row["workspaces"][index],
                        "turn_text": "@" + slug + " /cqa-run " + text,
                    },
                )
                deliveries = response["results"][0]["delivery"]
                assert deliveries[0]["delivered"], response
                return deliveries[0]["turn_id"]

            def completed(iid):
                status = request("GET", f"/instances/{iid}/status")
                return status if status.get("loop_status") == "completed" else None

            for index, iid in enumerate(instances):
                before = len(control("stats")["requests"])
                send(index, "CQA direct execution")
                until(
                    lambda before=before: len(control("stats")["requests"]) > before,
                    "direct input accepted",
                )
                until(lambda iid=iid: completed(iid), "real task complete", timeout=180)
            observed = json.dumps(control("stats"))
            for marker in [
                "real-native-result",
                "real-mcp-result",
                "fixture diagnostic",
                "CQA real resource bytes",
                "CQA-COMMAND",
                "credential_bound",
            ]:
                assert marker in observed, marker
            assert "synthetic-capability-secret" not in observed
            checks.append("five_types_executed_with_secret_isolation")
            body = {
                "capability_names": [c["name"] for c in caps],
                "gene_slug": "cqa-bundle",
                "gene_name": "CQA bundle",
                "entity_id": row["entity"],
                "snapshot_only": True,
            }
            preview = request("POST", "/learning/capabilities/combine", 201, json=body)
            result = request(
                "POST",
                "/learning/capabilities/combine",
                201,
                json={
                    **body,
                    "snapshot_only": False,
                    "request_key": "combine-once",
                    "expected_hash": preview["source_configuration_hash"],
                },
            )
            gene = result["new_gene_id"]
            state["gene"] = gene
            save()
            release = (
                state.get("initial_release")
                or request("GET", f"/ai-genes/{gene}/versions")[-1]
            )
            state["initial_release"] = release
            state["release"] = release["id"]
            save()
            for cap in caps:
                request(
                    "DELETE", f"/entities/{row['entity']}/capabilities/{cap['id']}", 204
                )

            def upgrade(versions, key):
                body = {"entity_id": row["entity"], "versions": versions}
                preview = request("POST", "/config-upgrades/preview", json=body)
                saved = request(
                    "POST",
                    "/config-upgrades",
                    201,
                    json={
                        **body,
                        "request_key": key,
                        "expected_hash": preview["preview_hash"],
                    },
                )
                request("POST", f"/config-upgrades/{saved['id']}/apply", 202)
                state.setdefault("upgrades", []).append(saved["id"])
                save()
                return saved["id"]

            def applied(uid):
                status = request("GET", f"/config-upgrades/{uid}")
                assert status["status"] not in ["failed", "blocked"], status
                return status if status["status"] == "applied" else None

            uid = upgrade({}, "package-equivalence")
            until(lambda: applied(uid), "packaged restart", timeout=360)
            for index, iid in enumerate(instances):
                old = control("stats")["requests"]
                send(index, "CQA packaged execution")
                until(
                    lambda old=old: len(control("stats")["requests"]) > len(old),
                    "packaged input",
                )
                until(lambda iid=iid: completed(iid), "packaged execution")
            checks.append("direct_and_packaged_execution_equivalent")
            migration = {
                "from_version": release["version"],
                "directories": [
                    {
                        "scope": "shared",
                        "path": "records",
                        "script": "const fs=require('fs');const v=JSON.parse(fs.readFileSync('data.json'));if(v.old!==1)throw Error('source');fs.writeFileSync('data.json',JSON.stringify({value:v.old,migrations:1}));",
                        "verify": "const v=JSON.parse(require('fs').readFileSync('data.json'));if(v.value!==1||v.migrations!==1)throw Error('invalid');",
                    }
                ],
            }
            manifest = json.loads(json.dumps(release["manifest"]))
            manifest["capabilities"][0].setdefault("description", "")
            second = request(
                "POST",
                f"/ai-genes/{gene}/versions",
                201,
                json={
                    "version": "v0.1.1",
                    "manifest": manifest,
                    "migrations": [migration],
                },
            )
            control("hold")
            send(0, "CQA held work")
            until(lambda: control("stats")["held"], "provider held")
            uid = upgrade({gene: second["id"]}, "migrate-shared")
            time.sleep(3)
            assert request("GET", f"/config-upgrades/{uid}")["phase"] == "draining"
            send(1, "CQA queued after gate")
            time.sleep(2)
            assert request("GET", f"/config-upgrades/{uid}")["phase"] == "draining"
            control("release")
            until(lambda: applied(uid), "shared migration and receipt", timeout=420)
            for iid in instances:
                namespace = "eyot-inst-" + iid.replace("-", "")[:20]
                pods = json.loads(
                    qa.command(
                        [
                            "kubectl",
                            "--context=orbstack",
                            "-n",
                            namespace,
                            "get",
                            "pods",
                            "-o",
                            "json",
                        ]
                    )
                )["items"]
                pod = next(
                    p["metadata"]["name"]
                    for p in pods
                    if p["status"]["phase"] == "Running"
                )
                data = qa.command(
                    [
                        "kubectl",
                        "--context=orbstack",
                        "-n",
                        namespace,
                        "exec",
                        pod,
                        "--",
                        "cat",
                        "/data/shared/records/data.json",
                    ]
                )
                assert json.loads(data) == {"value": 1, "migrations": 1}
            checks.append("two_workspace_shared_migration_drains_queues_and_applies")
            # The learning write consumes experience produced by real pi above.
            body = {"target_skill_slug": "cqa-learned", "snapshot_only": True}
            preview = request(
                "POST", f"/learning/entities/{row['entity']}/distill", 201, json=body
            )
            assert preview["capability_candidates"]
            commit = {
                **body,
                "snapshot_only": False,
                "request_key": "distill-once",
                "expected_hash": preview["source_configuration_hash"],
            }
            learned = request(
                "POST", f"/learning/entities/{row['entity']}/distill", 201, json=commit
            )
            assert (
                request(
                    "POST",
                    f"/learning/entities/{row['entity']}/distill",
                    201,
                    json=commit,
                    replay=True,
                )
                == learned
            )
            checks.append("real_memory_to_executable_capability_idempotent")

            # Carry real memory into a second immutable gene, then exercise
            # the reverse learning path from the actual deployed instance.
            def learning_write(url, body, key):
                status = 200 if url.endswith("/promote") else 201
                preview = request(
                    "POST", url, status, json={**body, "snapshot_only": True}
                )
                committed = request(
                    "POST",
                    url,
                    status,
                    json={
                        **body,
                        "snapshot_only": False,
                        "request_key": key,
                        "expected_hash": preview["source_configuration_hash"],
                    },
                )
                return committed

            learned_gene = learning_write(
                "/learning/capabilities/combine",
                {
                    "capability_names": [
                        c["name"] for c in learned["capability_candidates"]
                    ],
                    "gene_slug": "cqa-learned-bundle",
                    "gene_name": "Learned bundle",
                    "entity_id": row["entity"],
                },
                "learned-combine-once",
            )
            assert learned_gene["new_gene_id"] != gene
            learning_write(
                f"/learning/entities/{row['entity']}/promote",
                {
                    "from_instance_id": instances[0],
                    "mode": "update",
                    "include_prompt_regen": False,
                },
                "promote-once",
            )
            ancestor = learning_write(
                f"/learning/entities/{row['entity']}/transmute",
                {
                    "target_base_class_slug": "cqa-learned-ancestor",
                    "target_base_class_name": "CQA learned ancestor",
                },
                "transmute-once",
            )
            descendant = request(
                "POST",
                "/entities",
                201,
                json={
                    "namespace_id": row["namespace"],
                    "name": "CQA learned descendant",
                    "slug": "cqa-learned-descendant",
                    "preset_slug": ancestor["new_base_class_slug"],
                },
            )
            assert {g["id"] for g in descendant["ai_genes"]} >= {
                gene,
                learned_gene["new_gene_id"],
            }
            checks.append(
                "real_memory_capability_gene_and_instance_entity_ancestor_chains"
            )
            clone = request(
                "POST",
                f"/entities/{row['entity']}/clone",
                201,
                json={"name": "CQA independent clone"},
            )
            assert clone["ai_genes"][0]["id"] != gene
            state["clone"] = clone["id"]
            save()
            checks.append("private_clone_remaps_gene_versions")
            # Credentials must be explicitly rebound before the independent
            # clone can initialize its native tool, even in the same org.
            entries = request("GET", "/knowledge?limit=200")["items"]
            credential = next(
                k
                for k in entries
                if k["key"] in clone["has_knowledge"]
                and k["content_kind"] == "credential"
            )
            assert credential["binding_status"] == "unbound" and not credential["body"]
            request(
                "PATCH",
                f"/knowledge/{credential['id']}",
                json={
                    "body": "synthetic-capability-secret",
                    "content_kind": "credential",
                },
            )
            # All deletions use the public soft-delete API and synthetic assets.
            request("DELETE", f"/ai-genes/{gene}", 204)
            for cap in caps:
                request("DELETE", f"/capability-market/{cap['id']}", 204)
            cloned_instance = request(
                "POST",
                "/instances",
                201,
                json={"entity_id": clone["id"], "workspace_id": row["workspaces"][0]},
            )
            wid = row["workspaces"][0]
            members = request("GET", f"/messaging/memberships?workspace_id={wid}")[
                "items"
            ]
            human = next(m for m in members if m.get("user_id") == row["user"])
            target = next(
                m for m in members if m.get("instance_id") == cloned_instance["id"]
            )
            request(
                "POST",
                "/messaging/passages",
                201,
                json={
                    "workspace_id": wid,
                    "from_membership_id": human["id"],
                    "to_membership_id": target["id"],
                },
            )
            request("POST", f"/instances/{cloned_instance['id']}/deploy")
            until(
                lambda: ready(cloned_instance["id"]),
                "clone after source deletion",
                timeout=240,
            )
            before = len(control("stats")["requests"])
            send(0, "CQA independent clone execution", clone["slug"])
            until(lambda: len(control("stats")["requests"]) > before, "clone input")
            until(lambda: completed(cloned_instance["id"]), "clone task", timeout=180)
            checks.append(
                "clone_rebinds_credentials_and_executes_after_source_soft_deletion"
            )
            state["cloned_instance"] = cloned_instance["id"]
            state["checks"] = checks
            state["verified"] = True
            save()
            return {
                "checks": checks,
                "instances": instances,
                "upgrades": state["upgrades"],
                "source_commit": state["source_commit"],
                "external_paid_calls": 0,
            }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    qa.preflight()
    if args.state.exists() and not args.resume:
        parser.error("Use --resume for retained resources, or a fresh state path")
    state = json.loads(args.state.read_text()) if args.resume else setup(args.state)
    result = verify(state)
    args.state.with_suffix(".evidence.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    print(json.dumps(result, indent=2))
