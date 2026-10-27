"""Retained, isolated two-pi collaboration acceptance; never drops a database."""

from __future__ import annotations

import argparse
import asyncio
import base64
import importlib.util
import json
import os
import secrets
import time
from pathlib import Path

spec = importlib.util.spec_from_file_location("boundary_qa", Path(__file__).with_name("verify-boundaries-orbstack.py"))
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
        time.sleep(0.3)
    raise AssertionError(f"Timed out: {label}")


async def seed(dsn, service):
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    import app.models  # noqa: F401
    from app.core.seeds import ensure_system_seeds
    from app.models.base_class import BaseClass
    from app.models.base_class_provider_default import BaseClassProviderDefault
    from app.models.entity import Entity
    from app.models.instance import Instance
    from app.models.organization import Namespace, Organization
    from app.models.organization_contract import OrganizationContract, OrganizationContractGene
    from app.models.organization_provider import OrganizationProvider
    from app.models.user import User
    from app.models.user_gene import UserGene
    from app.models.workspace import Membership, Passage, Workspace

    engine = create_async_engine(dsn)
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        await ensure_system_seeds(db)
        org = Organization(slug="dqa", name="Synthetic collaboration QA")
        user = User(username="dqa", email="dqa@invalid.example", password_hash="synthetic-login-disabled")
        db.add_all([org, user])
        await db.flush()
        ns = Namespace(org_id=org.id, slug="dqa", name="DQA")
        contract = OrganizationContract(organization_id=org.id, user_id=user.id)
        provider = OrganizationProvider(organization_id=org.id, origin="custom", name="Controlled", slug="controlled",
            request_format="completion", base_url=f"http://{service}:8080/v1", api_key_ref="synthetic-dqa-key",
            default_model="dqa-model-a", models_allowlist=["dqa-model-a", "dqa-model-b"], enabled=True)
        db.add_all([ns, contract, provider])
        await db.flush()
        org.system_hub_provider_id, org.system_hub_model = provider.id, provider.default_model
        genes = list(await db.scalars(select(UserGene).where(UserGene.deleted_at.is_(None))))
        db.add_all([OrganizationContractGene(contract_id=contract.id, user_gene_id=g.id) for g in genes])
        workspace = Workspace(namespace_id=ns.id, slug="dqa", name="DQA live results")
        db.add(workspace)
        await db.flush()
        human = Membership(workspace_id=workspace.id, user_id=user.id, posx=0, posy=0)
        db.add(human)
        await db.flush()
        rows, seats = [], [human]
        for index, (label, slug) in enumerate((("a", "fox"), ("b", "beaver"))):
            base = await db.scalar(select(BaseClass).where(BaseClass.slug == slug, BaseClass.deleted_at.is_(None)))
            db.add(BaseClassProviderDefault(organization_id=org.id, base_class_id=base.id,
                                           provider_id=provider.id, model=f"dqa-model-{label}"))
            entity = Entity(namespace_id=ns.id, slug=f"qa-{label}", name=f"DQA {label}", preset_slug=slug)
            db.add(entity)
            await db.flush()
            instance = Instance(workspace_id=workspace.id, entity_id=entity.id, status="pending",
                                proxy_token=secrets.token_urlsafe(32))
            db.add(instance)
            await db.flush()
            seat = Membership(workspace_id=workspace.id, instance_id=instance.id, posx=(index + 1) * 100, posy=0)
            db.add(seat)
            await db.flush()
            seats.append(seat)
            rows.append(dict(label=label, ancestor=slug, instance=instance.id, entity=entity.id, membership=seat.id))
        edges = []
        for left, right in ((seats[0], seats[1]), (seats[0], seats[2]), (seats[1], seats[2])):
            a, b = sorted([left.id, right.id])
            edge = Passage(workspace_id=workspace.id, from_membership_id=a, to_membership_id=b)
            db.add(edge)
            await db.flush()
            edges.append(edge.id)
        await db.commit()
        result = dict(org=org.id, namespace=ns.id, workspace=workspace.id, user=user.id,
                      human_membership=human.id, peer_passage=edges[-1], rows=rows)
    await engine.dispose()
    return result


def setup(state_path):
    from app.core.test_database import TestDatabaseRegistry

    qa.preflight()
    run_id = secrets.token_hex(6)
    prefix = "collab-qa-" + run_id
    state = dict(run_id=run_id, namespace=qa.NAMESPACE, resources=[], state_path=str(state_path),
                 source_commit=qa.command(["git", "rev-parse", "HEAD"]).strip(),
                 backend=prefix + "-backend", upstream=prefix + "-upstream", portal=prefix + "-portal")
    qa.save(state, state_path)
    with qa.forward("postgres", 5432) as port:
        registry = TestDatabaseRegistry(qa.admin_dsn(port), run_id=run_id)
        database = asyncio.run(qa.create_database(registry, state, state_path))
        qa.command([str(qa.ROOT / "eyot-backend/.venv/bin/alembic"), "upgrade", "head"],
                   cwd=qa.ROOT / "eyot-backend", env={**os.environ, "DATABASE_URL": registry.url(database)})
        state["fixture"] = asyncio.run(seed(registry.url(database), state["upstream"]))
    upstream, backend = state["upstream"], state["backend"]
    qa.create_resource("ConfigMap", upstream, state, state_path,
                       data={"fixture.mjs": (qa.ROOT / "scripts/fixtures/collaboration-upstream.mjs").read_text()})
    qa.deployment(upstream, qa.INSTANCE_IMAGE, state, state_path, config_map=upstream,
                  command_line=["node", "/fixture/fixture.mjs"])
    qa.service(upstream, [8080], state, state_path)
    qa.create_resource("Secret", backend, state, state_path, stringData={
        "DATABASE_URL": f"postgresql+asyncpg://eyot_test_admin:isolated-test-only@postgres:5432/{database}",
        "JWT_SECRET": secrets.token_urlsafe(48), "ENCRYPTION_KEY": secrets.token_urlsafe(32),
        "ENV": "test", "EYOT_K8S_DISABLED": "true", "EYOT_RUNTIME_V2_ENABLED": "true",
        "EYOT_GENE_VERSIONS_ENABLED": "false", "PROVIDER_CREDENTIAL_REFS": "{}", "FORNIX_ROOT": "/tmp/fornix-dqa",
    })
    qa.deployment(backend, "eyot-backend:latest", state, state_path, secret=backend)
    qa.kubectl("patch", "deployment", backend, "--type=strategic", "-p", json.dumps({
        "spec": {"template": {"spec": {"containers": [{"name": "main", "image": "eyot-backend:latest",
            "readinessProbe": {"httpGet": {"path": "/health", "port": 4510}, "periodSeconds": 1}}]}}}}))
    qa.service(backend, [4510], state, state_path)
    return finish_setup(state, state_path)


def finish_setup(state, state_path):
    """Resume after a scheduler-capacity delay without creating another DB."""
    qa.preflight()
    upstream, backend = state["upstream"], state["backend"]
    prefix = "collab-qa-" + state["run_id"]
    assert backend == prefix + "-backend" and state["namespace"] == qa.NAMESPACE
    for name in (upstream, backend):
        qa.kubectl("rollout", "status", f"deployment/{name}", "--timeout=180s")
    portal = state["portal"]
    qa.create_resource("ConfigMap", portal, state, state_path, data={"default.conf": f"""
server {{
    listen 5173;
    root /usr/share/nginx/html;
    location / {{ try_files $uri $uri/ /index.html; }}
    location /api/ {{
        proxy_pass http://{backend}:4510;
        proxy_buffering off;
        proxy_http_version 1.1;
        proxy_read_timeout 300s;
    }}
}}
"""})
    qa.create_resource("Deployment", portal, state, state_path, spec={
        "replicas": 1, "selector": {"matchLabels": {"app": portal}},
        "template": {"metadata": {"labels": {"app": portal}}, "spec": {
            "automountServiceAccountToken": False,
            "containers": [{"name": "portal", "image": "eyot-portal:latest", "imagePullPolicy": "Never",
                            "volumeMounts": [{"name": "config", "mountPath": "/etc/nginx/conf.d/default.conf",
                                              "subPath": "default.conf", "readOnly": True}]}],
            "volumes": [{"name": "config", "configMap": {"name": portal}}],
        }},
    })
    qa.service(portal, [5173], state, state_path)
    qa.kubectl("rollout", "status", f"deployment/{portal}", "--timeout=180s")
    for row in state["fixture"]["rows"]:
        effective = qa.backend_value(backend, f"""
            result = await resolve_pi_env_for_instance(s, {row['instance']!r})
            result['EYOT_PROXY_TOKEN'] = (await s.get(Instance, {row['instance']!r})).proxy_token
        """)
        effective.update(EYOT_INSTANCE_ID=row["instance"], EYOT_API_URL=f"http://{backend}:4510",
                         PI_SKIP_VERSION_CHECK="1")
        name = prefix + "-host-" + row["label"]
        qa.create_resource("Secret", name, state, state_path, stringData=effective)
        qa.INSTANCE_IMAGE = f"localhost:5001/eyot-instance-{row['ancestor']}:0.83.0"
        qa.deployment(name, qa.INSTANCE_IMAGE, state, state_path, secret=name)
        qa.kubectl("rollout", "status", f"deployment/{name}", "--timeout=180s")
    qa.save(state, state_path)
    return state


def verify(state):
    import httpx

    from app.core.security import create_access_token

    backend, upstream, fixture = state["backend"], state["upstream"], state["fixture"]
    secret = json.loads(qa.kubectl("get", f"secret/{backend}", "-o", "json"))
    token = create_access_token(fixture["user"], False, base64.b64decode(secret["data"]["JWT_SECRET"]).decode())
    checks, results = [], {}
    with qa.forward(backend, 4510) as port, qa.forward(upstream, 8080) as model_port:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}/api/v1", trust_env=False, timeout=30,
                          headers={"Authorization": "Bearer " + token, "X-Organization-Id": fixture["org"]}) as client:
            def request(method, path, expected=200, **kwargs):
                response = client.request(method, path, **kwargs)
                assert response.status_code == expected, (path, response.status_code, response.text[:1200])
                return response.json() if response.content else None

            def stats():
                return httpx.get(f"http://127.0.0.1:{model_port}/stats", trust_env=False).json()["requests"]

            def status(row):
                return request("GET", f"/instances/{row['instance']}/status")

            def send(row, text):
                value = request("POST", "/messaging/messages", json={
                    "workspace_id": fixture["workspace"], "turn_text": f"@qa-{row['label']} {text}"})
                assert value["results"][0]["delivery"][0]["delivered"], value
                return value["results"][0]["delivery"][0]["turn_id"]

            def send_and_finish(row, text):
                turn = send(row, text)
                stream = client.get(f"/workspaces/{fixture['workspace']}/composer/stream?turn_id={turn}")
                stream.raise_for_status()
                assert "chat.response.done" in stream.text or "chat.response.error" in stream.text, stream.text[-1200:]
                return stream.text

            a, b = fixture["rows"]
            for row in (a, b):
                until(lambda row=row: status(row).get("runtime_ready"), "real pi readiness")
            checks.append("two_real_pi_role_images_ready")
            body = dict(workspace_id=fixture["workspace"], title="DQA-MEETING-FAIL", agenda="Write and verify a result",
                        scheduled_at="2026-10-27T00:00:00Z",
                        participant_membership_ids=[r["membership"] for r in (a, b)])
            meeting = request("POST", "/meetings", expected=201, json=body)
            mid = meeting["id"]
            request("POST", f"/meetings/{mid}/start")
            def participants_finished():
                value = request("GET", f"/meetings/{mid}")
                finished = all(p["run"]["status"] in {"completed", "failed"} for p in value["participants"])
                return value if value["execution_status"] == "partial_failure" and finished else None

            meeting = until(participants_finished, "real participant outcomes")
            request("POST", f"/meetings/{mid}/end")
            request("POST", f"/meetings/{mid}/review", expected=409, json={"status": "accepted"})
            failed = next(p["run"] for p in meeting["participants"] if p["run"]["status"] == "failed")
            resumed = request("POST", f"/instances/{b['instance']}/resume", expected=202)
            until(lambda: request("GET", f"/instances/{b['instance']}/control-requests/"
                                  f"{resumed['control_request_id']}")["control_status"] == "applied",
                  "explicit failed-host resume")
            retry_key = secrets.token_hex(16)
            rerun = request("POST", f"/collaboration-runs/{failed['id']}/retry", expected=201,
                            json={"idempotency_key": retry_key})
            replay = request("POST", f"/collaboration-runs/{failed['id']}/retry", expected=201,
                             json={"idempotency_key": retry_key})
            assert rerun["id"] == replay["id"]
            until(lambda: request("GET", f"/meetings/{mid}")["execution_status"] == "completed",
                  "explicit participant rerun")
            accepted = request("POST", f"/meetings/{mid}/review", json={"status": "accepted"})
            assert accepted["status"] == "ended" and accepted["review_status"] == "accepted"
            results["meeting"] = mid
            checks.append("meeting_partial_failure_explicit_end_rerun_dedup_and_human_acceptance")
            before = len(stats())
            send_and_finish(a, "DQA-SEND")
            until(lambda: any(r["label"] == "b" and "DQA-RECEIVE" in json.dumps(r["body"]) for r in stats()[before:]),
                  "receiver saw the handoff")
            until(lambda: "dqa-seed-received" in json.dumps(request(
                "GET", f"/central-hubs/{fixture['workspace']}/files")), "peer shared bytes readback")
            until(lambda: status(b).get("active_execution_id") is None, "receiver completed")
            checks.append("real_peer_wake_contentref_and_shared_artifact_readback")
            before_b = len([r for r in stats() if r["label"] == "b"])
            send_and_finish(a, "DQA-NOTIFY")
            time.sleep(2)
            assert len([r for r in stats() if r["label"] == "b"]) == before_b
            checks.append("peer_notify_does_not_wake_idle_model")
            request("DELETE", f"/messaging/passages/{fixture['peer_passage']}", expected=204)
            denied = send_and_finish(a, "DQA-SEND-NO-PASSAGE")
            assert '"blocked"' in denied, denied[-1200:]
            assert len([r for r in stats() if r["label"] == "b"]) == before_b
            checks.append("peer_passage_denial_does_not_execute_target")
            send(a, "DQA-HOLD")
            until(lambda: any("DQA-HOLD" in json.dumps(r["body"]) for r in stats()), "held execution started")
            held_execution = until(lambda: status(a).get("active_execution_id"), "held execution identity")
            schedule = request("POST", f"/central-hubs/{fixture['workspace']}/brainstem/schedules", expected=201,
                json={"name": "DQA independent", "cron_expr": "* * * * *", "timezone": "Asia/Shanghai",
                      "target_entity_id": a["entity"],
                      "action_payload": {"text": "DQA-SCHEDULE", "delivery_mode": "wake"}})
            sid = schedule["id"]

            def runs():
                path = f"/collaboration-runs?workspace_id={fixture['workspace']}&schedule_id={sid}"
                return request("GET", path)["items"]

            waiting = until(lambda: (items[0] if (items := runs()) and items[0]["status"] == "due" else None),
                            "scheduled task waits for busy pi", timeout=150)
            assert waiting["input_id"] is None
            results["waiting_run"] = waiting["id"]
            pause = request("POST", f"/instances/{a['instance']}/pause", expected=202)
            control_path = f"/instances/{a['instance']}/control-requests/{pause['control_request_id']}"
            until(lambda: request("GET", control_path)["control_status"] == "accepted", "pause accepted")
            httpx.get(f"http://127.0.0.1:{model_port}/release", trust_env=False).raise_for_status()
            until(lambda: request("GET", control_path)["control_status"] == "applied", "safe checkpoint before restart")
            assert status(a)["loop_status"] == "paused"
            qa.kubectl("rollout", "restart", f"deployment/{backend}")
            qa.kubectl("rollout", "status", f"deployment/{backend}", "--timeout=180s")
            until(lambda: len(json.loads(qa.kubectl("get", "pods", "-l", f"app={backend}", "-o", "json"))[
                "items"]) == 1, "old backend pod finishes graceful shutdown")
        # Recreate forwards after the backend Pod has been replaced.
    with qa.forward(backend, 4510) as port, qa.forward(upstream, 8080) as model_port:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}/api/v1", trust_env=False, timeout=30,
                          headers={"Authorization": "Bearer " + token, "X-Organization-Id": fixture["org"]}) as client:
            persisted = client.get(f"/collaboration-runs/{waiting['id']}").json()
            assert persisted["id"] == waiting["id"] and (persisted["status"] == "due" or
                persisted["status"] == "cancelled" and persisted["error_code"] == "collaboration.superseded")
            until(lambda: status(a).get("runtime_ready"), "real pi ready after backend restart")
            resume = request("POST", f"/instances/{a['instance']}/resume", expected=202)
            until(lambda: request("GET", f"/instances/{a['instance']}/control-requests/"
                                  f"{resume['control_request_id']}")["control_status"] == "applied",
                  "resume original execution")
            completed = until(lambda: next((run for run in runs() if run["status"] == "completed"), None),
                              "independent task completes after restart")
            assert completed["execution_id"] != held_execution and not completed["result"]["shared_execution"]
            response = client.patch(f"/central-hubs/{fixture['workspace']}/brainstem/schedules/{sid}",
                                    json={"enabled": False})
            assert response.status_code == 200 and not response.json()["enabled"]
            reviewed = client.post(f"/collaboration-runs/{completed['id']}/review", json={"status": "accepted"})
            assert reviewed.status_code == 200 and reviewed.json()["review_status"] == "accepted"
            checks.append("independent_schedule_busy_wait_backend_restart_distinct_execution_and_cancel")
            results["schedule"], results["execution"] = sid, completed["execution_id"]
    return dict(checks=checks, results=results, fixture=fixture, source_commit=state["source_commit"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("state", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--resume", action="store_true")
    mode.add_argument("--finish-setup", action="store_true")
    args = parser.parse_args()
    state = json.loads(args.state.read_text()) if args.resume or args.finish_setup else setup(args.state)
    if args.finish_setup:
        state = finish_setup(state, args.state)
    try:
        evidence = verify(state)
    finally:
        import httpx

        with qa.forward(state["upstream"], 8080) as port:
            httpx.get(f"http://127.0.0.1:{port}/release", trust_env=False, timeout=10).raise_for_status()
    state["verified"] = True
    qa.save(state, args.state)
    output = args.state.with_suffix(".evidence.json")
    output.write_text(json.dumps(evidence, indent=2) + "\n")
    print(json.dumps({"status": "passed", "evidence": str(output), "resources_retained": True}))
