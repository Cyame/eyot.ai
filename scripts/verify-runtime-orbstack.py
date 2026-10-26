"""Real backend–Host–pi acceptance using retained synthetic orbstack resources.

Only controlled upstreams are used. This script creates no production records
and never deletes resources. Run with eyot-backend/.venv/bin/python.
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import importlib.util
import json
import time
from pathlib import Path

spec = importlib.util.spec_from_file_location("boundary_qa", Path(__file__).with_name("verify-boundaries-orbstack.py"))
qa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qa)
qa.NAMESPACE = "eyot-execution-test-056"


def until(check, label, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.25)
    raise AssertionError(f"Timed out: {label}")


def verify(state):
    import httpx

    from app.core.security import create_access_token

    backend, upstream = state["backend"], state["upstream"]
    secret = json.loads(qa.kubectl("get", f"secret/{backend}", "-o", "json"))
    jwt_secret = base64.b64decode(secret["data"]["JWT_SECRET"]).decode()
    checks = []
    with qa.forward(backend, 4510) as port, qa.forward(upstream, 8080) as model_port:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}/api/v1", trust_env=False, timeout=90) as client:

            def headers(row):
                return {
                    "Authorization": "Bearer " + create_access_token(row["user"], False, jwt_secret),
                    "X-Organization-Id": row["org"],
                }

            def request(method, path, row, expected=200, **kwargs):
                response = client.request(method, path, headers={**headers(row), **kwargs.pop("headers", {})}, **kwargs)
                assert response.status_code == expected, (path, response.status_code, response.text[:1000])
                return response

            def stats():
                return httpx.get(f"http://127.0.0.1:{model_port}/stats", trust_env=False).json()

            def kill_native(host):
                qa.kubectl(
                    "exec",
                    f"deployment/{host}",
                    "--",
                    "node",
                    "-e",
                    "const fs=require('fs');for(const pid of fs.readdirSync('/proc')){try{"
                    "const name=fs.readFileSync('/proc/'+pid+'/comm','utf8').trim();"
                    "const stat=fs.readFileSync('/proc/'+pid+'/stat','utf8').split(') ')[1].split(' ');"
                    "if(stat[1]==='1' && name==='pi'){process.kill(Number(pid),'SIGKILL');break}"
                    "}catch{}}",
                )

            for row in state["rows"]:
                iid, wid, label = row["instance"], row["workspace"], row["label"]
                status_path = f"/instances/{iid}/status"
                until(lambda: request("GET", status_path, row).json().get("runtime_ready"), "native readiness")
                checks.append(f"{label}:authenticated_native_ready")

                def send(text):
                    response = request(
                        "POST",
                        "/messaging/messages",
                        row,
                        json={
                            "workspace_id": wid,
                            "turn_text": "@qa-agent " + text,
                        },
                    ).json()
                    delivery = response["results"][0]["delivery"][0]
                    assert delivery["delivered"], delivery
                    return delivery["turn_id"]

                turn = send(f"Observe real work {label}")
                until(lambda: any(r["label"] == label for r in stats()["requests"]), "provider started")
                pause = request("POST", f"/instances/{iid}/pause", row, expected=202).json()
                control_path = f"/instances/{iid}/control-requests/{pause['control_request_id']}"
                until(
                    lambda: request("GET", control_path, row).json()["control_status"] == "accepted", "pause accepted"
                )
                assert not request("GET", control_path, row).json()["confirmed"]
                second = send(f"Additional instruction {label}")
                httpx.get(f"http://127.0.0.1:{model_port}/release/{label}", trust_env=False).raise_for_status()
                until(
                    lambda: request("GET", control_path, row).json()["control_status"] == "applied",
                    "pause after tool batch",
                )
                assert request("GET", status_path, row).json()["loop_status"] == "paused"
                files = request("GET", f"/central-hubs/{wid}/files", row).json()
                assert f"real bytes {label}" in json.dumps(files), files
                count = len([r for r in stats()["requests"] if r["label"] == label])
                time.sleep(0.5)
                assert len([r for r in stats()["requests"] if r["label"] == label]) == count
                checks.append(f"{label}:pause_waits_for_provider_and_tools_preserves_readiness")
                assert request("GET", status_path, row).json()["runtime_ready"]
                if label == "b":
                    # Crash only the owned pi process after a confirmed safe pause.
                    host = f"boundary-qa-{state['run_id']}-host-{label}"
                    kill_native(host)
                    until(
                        lambda: request("GET", status_path, row).json().get("execution_status") == "recovering",
                        "safe execution recovery after proven pi death",
                    )
                    until(
                        lambda: request("GET", status_path, row).json().get("runtime_ready"),
                        "replacement native readiness",
                    )
                    assert request("GET", status_path, row).json()["loop_status"] == "paused"
                    checks.append("b:safe_checkpoint_recovery_waits_for_explicit_resume")
                request("POST", f"/instances/{iid}/resume", row, expected=202)
                stream_path = f"/workspaces/{wid}/composer/stream?turn_id={turn}"
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                    futures = [pool.submit(request, "GET", stream_path, row) for _ in range(2)]
                    streams = [f.result().text for f in futures]
                for stream in streams:
                    assert "chat.response.done" in stream and f"controlled reply {label}" in stream, stream[-2000:]
                    assert "chat.response.error" not in stream
                ids = [[line[4:] for line in stream.splitlines() if line.startswith("id: ")] for stream in streams]
                assert ids[0] == ids[1] and len(ids[0]) == len(set(ids[0]))
                midpoint = len(ids[0]) // 2
                resumed = request("GET", stream_path, row, headers={"Last-Event-ID": ids[0][midpoint]}).text
                assert [line[4:] for line in resumed.splitlines() if line.startswith("id: ")] == ids[0][midpoint + 1 :]
                second_stream = request("GET", f"/workspaces/{wid}/composer/stream?turn_id={second}", row).text
                assert "chat.response.done" in second_stream
                transcript = request("GET", f"/workspaces/{wid}/composer/messages", row).json()["items"]
                users = [m for m in transcript if m["role"] == "user"]
                assistants = [m for m in transcript if m["role"] == "assistant"]
                assert len(users) == 2 and len(assistants) == 1, transcript
                assert len({m["execution_id"] for m in transcript}) == 1
                chunks = [json.loads(line[6:]) for line in streams[0].splitlines() if line.startswith("data: ")]
                text = "".join(frame.get("token", "") for frame in chunks if frame["type"] == "chat.response.chunk")
                assert assistants[0]["status"] == "completed" and assistants[0]["content"] == text
                assert f"controlled reply {label}" in text
                checks.append(f"{label}:concurrent_inputs_one_execution_one_reply_independent_sse_resume")
                observed = [r["body"] for r in stats()["requests"] if r["label"] == label]
                assert any(f"Additional instruction {label}" in json.dumps(body) for body in observed[1:])
                assert any(f"real bytes {label}" in json.dumps(body) for body in observed[2:])
                memory = qa.backend_value(
                    backend,
                    f"""
                    from sqlalchemy import select
                    from app.models.memory import Memory
                    rows = list(await s.scalars(select(Memory).where(
                        Memory.entity_id == {row["entity"]!r}, Memory.deleted_at.is_(None))))
                    result = [dict(content=r.content, report=r.source_report_id,
                                   execution=r.source_execution_id) for r in rows]
                """,
                )
                assert len(memory) == 2 and f"observed report {label}" in json.dumps(memory), memory
                assert f"observed lesson {label}" in json.dumps(memory)
                checks.append(f"{label}:native_tools_real_files_readback_boulder_report_and_memory")
                other = next(item for item in state["rows"] if item is not row)
                request("GET", f"/instances/{other['instance']}", row, expected=403)
                request("GET", f"/workspaces/{other['workspace']}/composer/messages", row, expected=403)
            # A fresh real executor in another Workspace must consume the same
            # Entity's committed experience, using public lifecycle APIs.
            row = state["rows"][0]
            entity = request("GET", f"/entities/{row['entity']}", row).json()
            ws = request(
                "POST",
                "/workspaces",
                row,
                expected=201,
                json={
                    "namespace_id": entity["namespace_id"],
                    "slug": "memory-sibling",
                    "name": "Memory sibling",
                },
            ).json()
            instance = request(
                "POST",
                "/instances",
                row,
                expected=201,
                json={
                    "workspace_id": ws["id"],
                    "entity_id": row["entity"],
                },
            ).json()
            members = request("GET", f"/messaging/memberships?workspace_id={ws['id']}", row).json()["items"]
            human = next(m for m in members if m.get("user_id") == row["user"])
            agent = next(m for m in members if m.get("instance_id") == instance["id"])
            request(
                "POST",
                "/messaging/passages",
                row,
                expected=201,
                json={
                    "workspace_id": ws["id"],
                    "from_membership_id": human["id"],
                    "to_membership_id": agent["id"],
                },
            )
            effective = qa.backend_value(
                backend,
                f"""
                result = await resolve_pi_env_for_instance(s, {instance["id"]!r})
                result['EYOT_PROXY_TOKEN'] = (await s.get(Instance, {instance["id"]!r})).proxy_token
            """,
            )
            effective.update(
                EYOT_INSTANCE_ID=instance["id"], EYOT_API_URL=f"http://{backend}:4510", PI_SKIP_VERSION_CHECK="1"
            )
            name = f"boundary-qa-{state['run_id']}-host-sibling"
            qa.create_resource("Secret", name, state, Path(state["state_path"]), stringData=effective)
            qa.deployment(name, qa.INSTANCE_IMAGE, state, Path(state["state_path"]), secret=name)
            until(
                lambda: request("GET", f"/instances/{instance['id']}/status", row).json().get("runtime_ready"),
                "sibling real executor readiness",
            )
            before = len(stats()["requests"])
            response = request(
                "POST",
                "/messaging/messages",
                row,
                json={
                    "workspace_id": ws["id"],
                    "turn_text": "@qa-agent Use the prior observed lesson.",
                },
            ).json()
            turn = response["results"][0]["delivery"][0]["turn_id"]
            stream = request("GET", f"/workspaces/{ws['id']}/composer/stream?turn_id={turn}", row).text
            assert "chat.response.done" in stream and "chat.response.error" not in stream, stream[-1500:]
            bodies = stats()["requests"][before:]
            assert bodies and "observed lesson a" in json.dumps(bodies[0]["body"])
            assert "observed report a" in json.dumps(bodies[0]["body"])
            checks.append("a:fresh_executor_in_sibling_workspace_consumes_shared_entity_memory")
            for row in state["rows"]:
                label, iid, wid = row["label"], row["instance"], row["workspace"]
                host = f"boundary-qa-{state['run_id']}-host-{label}"
                httpx.get(f"http://127.0.0.1:{model_port}/scenario/{label}/tool", trust_env=False).raise_for_status()
                delivery = request(
                    "POST",
                    "/messaging/messages",
                    row,
                    json={
                        "workspace_id": wid,
                        "turn_text": "@qa-agent Run the owned long tool.",
                    },
                ).json()["results"][0]["delivery"][0]

                def tool_state():
                    return json.loads(
                        qa.kubectl(
                            "exec",
                            f"deployment/{host}",
                            "--",
                            "node",
                            "-e",
                            "const fs=require('fs');let pid=0,n=0,alive=false;try{"
                            "pid=Number(fs.readFileSync('/data/tool.pid','utf8'));"
                            "n=Number(fs.readFileSync('/data/effects','utf8'));"
                            "const stat=fs.readFileSync('/proc/'+pid+'/stat','utf8');"
                            "alive=!/\\) [ZX] /.test(stat)}catch{};console.log(JSON.stringify({pid,n,alive}))",
                        )
                    )

                until(lambda: tool_state()["alive"], "real owned tool started")
                if label == "a":
                    kill_native(host)
                else:
                    control = request("POST", f"/instances/{iid}/interrupt", row, expected=202).json()
                    path = f"/instances/{iid}/control-requests/{control['control_request_id']}"
                    until(lambda: request("GET", path, row).json()["control_status"] == "applied", "actual interrupt")
                stream = request("GET", f"/workspaces/{wid}/composer/stream?turn_id={delivery['turn_id']}", row).text
                expected = "runtime.recovery_unsafe" if label == "a" else "runtime.interrupted"
                assert "chat.response.error" in stream and expected in stream, stream[-1500:]
                assert not tool_state()["alive"] and tool_state()["n"] == 1
                checks.append(
                    f"{label}:unknown_tool_not_replayed"
                    if label == "a"
                    else "b:interrupt_stops_owned_tool_before_applied"
                )
            owner = state["rows"][0]
            entity = request("GET", f"/entities/{owner['entity']}", owner).json()
            for reason, limits in [
                ("max_continuations", {"max_continuations": 0}),
                ("token_budget", {"max_token_estimate": 1}),
                ("wall_clock", {"max_wall_clock_seconds": 1}),
                ("idle_timeout", {"idle_timeout_seconds": 1}),
            ]:
                slug = "breaker-" + reason.replace("_", "-")
                ws = request(
                    "POST",
                    "/workspaces",
                    owner,
                    expected=201,
                    json={
                        "namespace_id": entity["namespace_id"],
                        "slug": slug,
                        "name": slug,
                    },
                ).json()
                inst = request(
                    "POST",
                    "/instances",
                    owner,
                    expected=201,
                    json={
                        "workspace_id": ws["id"],
                        "entity_id": owner["entity"],
                    },
                ).json()
                members = request("GET", f"/messaging/memberships?workspace_id={ws['id']}", owner).json()["items"]
                human = next(m for m in members if m.get("user_id") == owner["user"])
                agent = next(m for m in members if m.get("instance_id") == inst["id"])
                request(
                    "POST",
                    "/messaging/passages",
                    owner,
                    expected=201,
                    json={
                        "workspace_id": ws["id"],
                        "from_membership_id": human["id"],
                        "to_membership_id": agent["id"],
                    },
                )
                effective = qa.backend_value(
                    backend,
                    f"""
                    from app.models.loop_state import InstanceLoopState
                    s.add(InstanceLoopState(instance_id={inst["id"]!r}, **{limits!r}))
                    await s.commit()
                    result = await resolve_pi_env_for_instance(s, {inst["id"]!r})
                    result['EYOT_PROXY_TOKEN'] = (await s.get(Instance, {inst["id"]!r})).proxy_token
                """,
                )
                effective.update(
                    EYOT_INSTANCE_ID=inst["id"], EYOT_API_URL=f"http://{backend}:4510", PI_SKIP_VERSION_CHECK="1"
                )
                host = f"boundary-qa-{state['run_id']}-host-{slug}"
                qa.create_resource("Secret", host, state, Path(state["state_path"]), stringData=effective)
                qa.deployment(host, qa.INSTANCE_IMAGE, state, Path(state["state_path"]), secret=host)
                until(
                    lambda: request("GET", f"/instances/{inst['id']}/status", owner).json().get("runtime_ready"),
                    "breaker executor readiness",
                )
                delivery = request(
                    "POST",
                    "/messaging/messages",
                    owner,
                    json={
                        "workspace_id": ws["id"],
                        "turn_text": "@qa-agent Run the bounded probe.",
                    },
                ).json()["results"][0]["delivery"][0]
                stream = request(
                    "GET", f"/workspaces/{ws['id']}/composer/stream?turn_id={delivery['turn_id']}", owner
                ).text
                assert "chat.response.error" in stream and "runtime.interrupted" in stream, stream[-1500:]
                status = request("GET", f"/instances/{inst['id']}/status", owner).json()
                assert status["breaker_reason"] == reason and status["loop_status"] == "interrupted", status
                controls = qa.backend_value(
                    backend,
                    f"""
                    from sqlalchemy import select
                    from app.models.execution import RuntimeControlRequest
                    rows = list(await s.scalars(select(RuntimeControlRequest).where(
                        RuntimeControlRequest.instance_id == {inst["id"]!r})))
                    result = [dict(action=r.action, status=r.status, confirmed=r.confirmed) for r in rows]
                """,
                )
                assert controls == [{"action": "interrupt", "status": "applied", "confirmed": True}], controls
                checks.append(reason + ":real_breaker_interrupt_confirmed_by_native_executor")
            observed = stats()
            assert not observed["failures"], observed["failures"]
    return {
        "checks": checks,
        "external_paid_calls": 0,
        "run_id": state["run_id"],
        "source_commit": state["source_commit"],
        "verification_commit": qa.command(["git", "rev-parse", "HEAD"]).strip(),
        "provider_requests": [{"label": r["label"], "number": r["number"]} for r in observed["requests"]],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    qa.preflight()
    if args.state.exists():
        parser.error("Use a new state path; existing resources are retained")
    qa.run(args.state, runtime_v2=True, verifier=verify)
