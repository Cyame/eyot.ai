"""Fresh isolated backend/real pi deletion, restart/retry and retained-byte QA.

Run with the backend venv and an orbstack-only KUBECONFIG. All fixture data is
synthetic. Uses the shared isolated-fixture helpers, never the business DB.
"""

import argparse
import base64
import importlib.util
import json
from pathlib import Path
from uuid import uuid4

spec = importlib.util.spec_from_file_location("gene_qa", Path(__file__).with_name("verify-genes-orbstack.py"))
genes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(genes)
qa, until = genes.qa, genes.until
qa.NAMESPACE = "eyot-lifecycle-test-059"

FIXTURE = """import http from 'node:http';
let hold=false, held=0, count=0;
http.createServer(async(req,res)=>{
 if(req.url==='/hold'){hold=true;res.end('ok');return}
 if(req.url==='/release'){hold=false;res.end('ok');return}
 if(req.url==='/stats'){res.setHeader('content-type','application/json');res.end(JSON.stringify({held,count}));return}
 let raw='';for await(const chunk of req)raw+=chunk;
 const body=JSON.parse(raw||'{}');
 if(req.headers.authorization!=='Bearer synthetic-cqa-key'||body.model!=='cqa-model'){res.writeHead(403).end();return}
 count++;if(hold){held++;while(hold&&!res.destroyed)await new Promise(r=>setTimeout(r,50));held--}
 if(res.destroyed)return;
 res.writeHead(200,{'content-type':'text/event-stream'});
 for(const [delta,finish_reason] of [[{role:'assistant',content:'Observed lifecycle QA'},null],[{},'stop']])
 res.write(`data: ${JSON.stringify({id:'lifecycle',object:'chat.completion.chunk',model:body.model,
 choices:[{index:0,delta,finish_reason}],usage:{prompt_tokens:5,completion_tokens:3,total_tokens:8}})}\\n\\n`);
 res.end('data: [DONE]\\n\\n');
}).listen(8080,'0.0.0.0');"""

original_seed = genes.seed


async def seed(dsn, service):
    from app.models.user import User
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    result = await original_seed(dsn, service)
    engine = create_async_engine(dsn)
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        admin = User(
            username="lifecycle-platform",
            email="platform@fixture.invalid",
            password_hash="disabled",
            is_super_admin=True,
        )
        db.add(admin)
        await db.commit()
        result["admin"] = admin.id
    await engine.dispose()
    return result


def command(ns, *args, **kwargs):
    return qa.command(["kubectl", "--context=orbstack", "-n", ns, *args], **kwargs)


def read(ns, resource):
    return json.loads(command(ns, "get", resource, "-o", "json"))


def delete_pod(ns, name, uid):
    body = {"apiVersion": "v1", "kind": "DeleteOptions", "preconditions": {"uid": uid}}
    return command(ns, "delete", "--raw", f"/api/v1/namespaces/{ns}/pods/{name}", "-f", "-", input=json.dumps(body))


def verify(state):
    import httpx
    from app.core.security import create_access_token
    from app.services.deploy_service import _k8s_resource_name, _namespace_for

    backend, row = state["backend"], state["fixture"]
    jwt = base64.b64decode(
        json.loads(qa.kubectl("get", f"secret/{backend}", "-o", "json"))["data"]["JWT_SECRET"]
    ).decode()
    headers = {
        "Authorization": "Bearer " + create_access_token(row["user"], False, jwt),
        "X-Organization-Id": row["org"],
    }
    checks = []
    with qa.forward(backend, 4510) as port, qa.forward(state["upstream"], 8080) as upstream_port:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1", headers=headers, trust_env=False, timeout=90
        ) as client:

            def request(method, url, expected=200, **kwargs):
                response = client.request(method, url, **kwargs)
                assert response.status_code == expected, (url, response.status_code, response.text[:1000])
                return response.json() if response.content else None

            wid = row["workspaces"][0]
            if state.get("instance"):
                iid = state["instance"]
                request("GET", f"/instances/{iid}")
            else:
                created = request("POST", f"/workspaces/{wid}/introduce-entity", 201,
                                  json={"entity_id": row["entity"]})
                iid = created.get("instance", created).get("id") or created["instance_id"]
            state["instance"] = iid
            qa.save(state, Path(state["state_path"]))
            seats = request("GET", f"/messaging/memberships?workspace_id={wid}")["items"]
            human = next(m for m in seats if m.get("user_id") == row["user"])
            body = next(m for m in seats if m.get("instance_id") == iid)
            passages = request("GET", f"/messaging/passages?workspace_id={wid}")["items"]
            if not passages:
                request("POST", "/messaging/passages", 201, json={"workspace_id": wid,
                    "from_membership_id": human["id"], "to_membership_id": body["id"]})

            def ready():
                status = request("GET", f"/instances/{iid}/status")
                return status if status.get("runtime_ready") else None

            until(ready, "real pi runtime ready", timeout=240)
            ns, name = _namespace_for(iid), _k8s_resource_name(iid)
            namespace_uid = read(ns, "namespace/" + ns)["metadata"]["uid"]
            pvc = read(ns, "pvc/" + name + "-data")
            pods = read(ns, "pods")["items"]
            pod = next(p for p in pods if p["status"]["phase"] == "Running")
            assert pod["metadata"]["labels"]["eyot/instance-id"] == iid
            marker = "lifecycle-bytes-" + state["run_id"]
            command(
                ns,
                "exec",
                "deployment/" + name,
                "--",
                "node",
                "-e",
                "const fs=require('fs');fs.writeFileSync('/data/retained-private',process.argv[1]);"
                "fs.mkdirSync('/data/shared/lifecycle',{recursive:true});"
                "fs.writeFileSync('/data/shared/lifecycle/retained',process.argv[1]);",
                marker,
            )
            old_token = qa.backend_value(backend, f"result=(await s.get(Instance,{iid!r})).proxy_token")
            httpx.get(f"http://127.0.0.1:{upstream_port}/hold", trust_env=False).raise_for_status()
            sent = request(
                "POST", "/messaging/messages", json={"workspace_id": wid, "turn_text": "@cqa-agent lifecycle held work"}
            )
            assert sent["results"][0]["delivery"][0]["delivered"], sent
            until(
                lambda: httpx.get(f"http://127.0.0.1:{upstream_port}/stats", trust_env=False).json()["held"],
                "real native provider request held",
            )
            command(
                ns,
                "patch",
                "deployment/" + name,
                "--type=merge",
                "-p",
                json.dumps({"metadata": {"finalizers": ["eyot.ai/qa-hold"]}}),
            )
            request("DELETE", "/workspaces/" + wid, 204)
            checks.append("workspace_deleted_during_real_pi_provider_call")
            request("GET", "/workspaces/" + wid, 404)
            request("GET", "/entities/" + row["entity"])
            request("GET", "/workspaces/" + row["workspaces"][1])
            response = client.get(
                f"/internal/control/poll?instance_id={iid}",
                headers={"Authorization": "Bearer " + old_token, "X-Eyot-Instance-Id": iid},
            )
            assert response.status_code == 401
            checks.append("identity_revoked_and_shared_entity_other_workspace_preserved")

            def receipt():
                return next(r for r in request("GET", "/runtime-cleanups")["items"] if r["instance_id"] == iid)

            saved = until(lambda: r if (r := receipt())["resources"] is not None else None, "durable inventory")
            assert not saved["stopped_confirmed"] and saved["status"] == "running"
            intruder = {
                "apiVersion": "v1",
                "kind": "Pod",
                "metadata": {"name": "qa-unplanned"},
                "spec": {
                    "automountServiceAccountToken": False,
                    "restartPolicy": "Never",
                    "containers": [
                        {
                            "name": "probe",
                            "image": "busybox:latest",
                            "imagePullPolicy": "IfNotPresent",
                            "command": ["sleep", "3600"],
                        }
                    ],
                },
            }
            command(ns, "create", "-f", "-", input=json.dumps(intruder))
            blocked = until(
                lambda: r if (r := receipt())["status"] == "blocked" else None, "ownership conflict visible"
            )
            assert blocked["error_code"] == "cleanup.ownership_conflict" and not blocked["stopped_confirmed"]
            checks.append("real_unplanned_workload_blocks_cleanup_without_false_stop")
            cleanup_id, inventory = blocked["id"], blocked["resources"]
    qa.kubectl("rollout", "restart", "deployment/" + backend)
    qa.kubectl("rollout", "status", "deployment/" + backend, "--timeout=180s")
    intruder_uid = read(ns, "pod/qa-unplanned")["metadata"]["uid"]
    delete_pod(ns, "qa-unplanned", intruder_uid)
    until(lambda: not command(ns, "get", "pod/qa-unplanned", "--ignore-not-found", "-o", "name").strip(),
          "conflicting Pod actually disappeared")
    command(ns, "patch", "deployment/" + name, "--type=merge", "-p", '{"metadata":{"finalizers":[]}}')
    with qa.forward(backend, 4510) as port:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1", headers=headers, trust_env=False, timeout=90
        ) as client:

            def request(method, url, expected=200, **kwargs):
                response = client.request(method, url, **kwargs)
                assert response.status_code == expected, (url, response.status_code, response.text[:1000])
                return response.json() if response.content else None

            assert request("GET", f"/runtime-cleanups/{cleanup_id}")["resources"] == inventory
            request("POST", f"/runtime-cleanups/{cleanup_id}/retry", 202)
            completed = until(
                lambda: (
                    r if (r := request("GET", f"/runtime-cleanups/{cleanup_id}"))["status"] == "completed" else None
                ),
                "cleanup completion after backend restart",
                timeout=180,
            )
            assert completed["stopped_confirmed"] and completed["attempt"] == 2
            assert read(ns, "namespace/" + ns)["metadata"]["uid"] == namespace_uid
            assert read(ns, "pvc/" + name + "-data")["metadata"]["uid"] == pvc["metadata"]["uid"]
            assert not read(ns, "pods")["items"] and not read(ns, "deployments")["items"]
            checks.append("restart_retry_preserves_frozen_inventory_and_confirms_actual_absence")
            probe = {
                "apiVersion": "v1",
                "kind": "Pod",
                "metadata": {"name": "qa-retained-reader"},
                "spec": {
                    "automountServiceAccountToken": False,
                    "restartPolicy": "Never",
                    "containers": [
                        {
                            "name": "reader",
                            "image": qa.INSTANCE_IMAGE,
                            "imagePullPolicy": "IfNotPresent",
                            "command": [
                                "node",
                                "-e",
                                "const fs=require('fs');for(const p of ['/data/retained-private',"
                                "'/data/shared/lifecycle/retained'])"
                                "if(fs.readFileSync(p,'utf8')!==process.argv[1])throw Error(p);"
                                "console.log('retained-bytes-verified')",
                                marker,
                            ],
                            "volumeMounts": [
                                {"name": "data", "mountPath": "/data"},
                                {"name": "shared", "mountPath": "/data/shared"},
                            ],
                        }
                    ],
                    "volumes": [
                        {"name": "data", "persistentVolumeClaim": {"claimName": name + "-data"}},
                        {"name": "shared", "hostPath": {"path": f"/var/eyot/workspaces/{wid}/shared"}},
                    ],
                },
            }
            command(ns, "create", "-f", "-", input=json.dumps(probe))
            until(
                lambda: read(ns, "pod/qa-retained-reader")["status"]["phase"] == "Succeeded",
                "retained PVC and shared bytes",
            )
            assert "retained-bytes-verified" in command(ns, "logs", "pod/qa-retained-reader")
            delete_pod(ns, "qa-retained-reader", read(ns, "pod/qa-retained-reader")["metadata"]["uid"])
            checks.append("fresh_reader_remounts_retained_pvc_and_shared_files")
            request("DELETE", "/organizations/" + row["org"], 204)
            assert request("GET", f"/runtime-cleanups/{cleanup_id}")["status"] == "completed"
            request("GET", "/organizations/" + row["org"], 404)
            checks.append("own_cleanup_receipt_remains_visible_after_organization_deletion")
            unknown_iid = str(uuid4())
            orphan_ns = _namespace_for(unknown_iid)
            orphan = {
                "apiVersion": "v1",
                "kind": "Namespace",
                "metadata": {
                    "name": orphan_ns,
                    "labels": {"eyot/instance-id": unknown_iid, "app.kubernetes.io/managed-by": "eyot"},
                },
            }
            command(qa.NAMESPACE, "create", "-f", "-", input=json.dumps(orphan))
            admin_headers = {"Authorization": "Bearer " + create_access_token(row["admin"], True, jwt)}
            request("POST", "/runtime-orphans/scan", headers=admin_headers)
            findings = request("GET", "/runtime-orphans", headers=admin_headers)["items"]
            assert any(r["namespace_name"] == orphan_ns and r["classification"] == "missing_identity" for r in findings)
            assert read(orphan_ns, "namespace/" + orphan_ns)["metadata"]["uid"]
            checks.append("platform_orphan_observation_does_not_delete_unknown_namespace")
    return {
        "source_commit": qa.command(["git", "rev-parse", "HEAD"]).strip(),
        "namespace": qa.NAMESPACE,
        "backend": backend,
        "instance_id": iid,
        "runtime_pod_uid": pod["metadata"]["uid"],
        "runtime_image": pod["status"]["containerStatuses"][0]["imageID"],
        "pvc_uid": pvc["metadata"]["uid"],
        "cleanup": completed,
        "checks": checks,
        "external_paid_calls": 0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--resume-fixture", action="store_true")
    args = parser.parse_args()
    qa.preflight()
    if args.state.exists():
        if not args.resume_fixture:
            raise RuntimeError("Use a new state path or explicitly resume the provisioned fixture")
        state = json.loads(args.state.read_text())
        if state["namespace"] != qa.NAMESPACE:
            raise RuntimeError("Cannot resume a different namespace")
        for name in (state["backend"], state["upstream"]):
            qa.kubectl("rollout", "status", "deployment/" + name, "--timeout=180s")
    else:
        genes.seed = seed
        state = genes.setup(args.state)
    qa.kubectl(
        "patch", "configmap/" + state["upstream"], "--type=merge", "-p", json.dumps({"data": {"fixture.mjs": FIXTURE}})
    )
    qa.kubectl("rollout", "restart", "deployment/" + state["upstream"])
    qa.kubectl("rollout", "status", "deployment/" + state["upstream"], "--timeout=180s")
    result = verify(state)
    args.state.with_suffix(".evidence.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"status": "passed", "checks": result["checks"]}, indent=2))
