"""Fence a retained QA Host across lease expiry, then restore its native task."""

import argparse
import base64
import importlib.util
import json
from pathlib import Path

import httpx

spec = importlib.util.spec_from_file_location("collaboration_qa", Path(__file__).with_name(
    "verify-collaboration-orbstack.py"))
collaboration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collaboration)
qa, until = collaboration.qa, collaboration.until


def verify(state, reuse_paused=False):
    from app.core.security import create_access_token

    qa.preflight()
    assert state["verified"] and state["namespace"] == qa.NAMESPACE
    backend, upstream = state["backend"], state["upstream"]
    host = "collab-qa-" + state["run_id"] + "-host-a"
    row = state["fixture"]["rows"][0]
    secret = json.loads(qa.kubectl("get", f"secret/{backend}", "-o", "json"))
    token = create_access_token(state["fixture"]["user"], False,
                                base64.b64decode(secret["data"]["JWT_SECRET"]).decode())

    def facts():
        return qa.backend_value(backend, f"""
            from sqlalchemy import select
            from app.models.loop_state import InstanceLoopState
            from app.models.execution import InstanceExecution, RuntimeCheckpoint
            loop = await s.scalar(select(InstanceLoopState).where(
                InstanceLoopState.instance_id == {row['instance']!r}, InstanceLoopState.deleted_at.is_(None)))
            run = await s.get(InstanceExecution, {execution!r})
            checkpoint = await s.scalar(select(RuntimeCheckpoint).where(
                RuntimeCheckpoint.execution_id == run.id, RuntimeCheckpoint.deleted_at.is_(None)
            ).order_by(RuntimeCheckpoint.created_at.desc()).limit(1))
            result = dict(owner_epoch=loop.owner_epoch, execution_id=run.id, status=run.status,
                          checkpoint_id=checkpoint.id if checkpoint else None, result=run.result)
        """)

    def pod():
        value = json.loads(qa.kubectl("get", "pods", "-l", f"app={host}", "-o", "json"))["items"]
        assert len(value) == 1
        return dict(uid=value[0]["metadata"]["uid"], restarts=sum(c["restartCount"]
                    for c in value[0]["status"]["containerStatuses"]))

    # Reset only the controlled model's in-memory hold gate; all prior results
    # and execution records remain durable in the same isolated database.
    if not reuse_paused:
        qa.kubectl("rollout", "restart", f"deployment/{upstream}")
        qa.kubectl("rollout", "status", f"deployment/{upstream}", "--timeout=180s")
        until(lambda: len(json.loads(qa.kubectl("get", "pods", "-l", f"app={upstream}", "-o", "json"))[
            "items"]) == 1, "old controlled model terminates")
    with qa.forward(backend, 4510) as port, qa.forward(upstream, 8080) as model_port:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}/api/v1", trust_env=False, timeout=30,
                          headers={"Authorization": "Bearer " + token,
                                   "X-Organization-Id": state["fixture"]["org"]}) as client:
            def request(method, path, expected=200, **kwargs):
                response = client.request(method, path, **kwargs)
                assert response.status_code == expected, (path, response.status_code, response.text[:1000])
                return response.json()

            def status():
                return request("GET", f"/instances/{row['instance']}/status")

            if reuse_paused:
                assert status()["loop_status"] == "paused"
                execution = status()["active_execution_id"]
            else:
                assert status()["active_execution_id"] is None
                request("POST", "/messaging/messages", json={"workspace_id": state["fixture"]["workspace"],
                                                              "turn_text": "@qa-a DQA-HOLD-FENCE"})
                until(lambda: "DQA-HOLD-FENCE" in json.dumps(httpx.get(
                    f"http://127.0.0.1:{model_port}/stats", trust_env=False).json()), "held native task")
                execution = status()["active_execution_id"]
                pause = request("POST", f"/instances/{row['instance']}/pause", expected=202)
                control_path = f"/instances/{row['instance']}/control-requests/{pause['control_request_id']}"
                until(lambda: request("GET", control_path)["control_status"] == "accepted", "pause accepted")
                httpx.get(f"http://127.0.0.1:{model_port}/release", trust_env=False).raise_for_status()
                until(lambda: request("GET", control_path)["control_status"] == "applied", "safe native checkpoint")
            before, before_pod = facts(), pod()
            assert before["checkpoint_id"]
            print(json.dumps({"stage": "safe_checkpoint", "epoch": before["owner_epoch"]}), flush=True)
            # PID 1 ignores SIGSTOP inside its own PID namespace. Use Node's
            # loopback inspector to stall only the already-paused QA Host for
            # longer than its 30-second lease, with no product test endpoint.
            qa.kubectl("exec", f"deployment/{host}", "--", "node", "-e", """
                (async () => {
                    process.kill(1, 'SIGUSR1');
                    let targets;
                    for (let attempt=0; attempt<50; attempt++) {
                        try { targets=await (await fetch('http://127.0.0.1:9229/json')).json(); break; }
                        catch { await new Promise(r=>setTimeout(r,100)); }
                    }
                    const ws=new WebSocket(targets[0].webSocketDebuggerUrl);
                    await new Promise(r=>ws.onopen=r);
                    const completed=new Promise((resolve,reject)=>{ws.onmessage=e=>{
                        const message=JSON.parse(e.data);
                        if(message.id===1) message.error?reject(Error('inspector evaluation failed')):resolve();
                    }});
                    ws.send(JSON.stringify({id:1,method:'Runtime.evaluate',params:{
                        expression:'Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,42000)'}}));
                    await completed;
                    const closing=new Promise(resolve=>{ws.onmessage=e=>{
                        if(JSON.parse(e.data).id===2) resolve();
                    }});
                    ws.send(JSON.stringify({id:2,method:'Runtime.evaluate',params:{
                        expression:'setTimeout(()=>process.getBuiltinModule("node:inspector").close(),100)'}}));
                    await closing; ws.close();
                })().catch(()=>{process.exitCode=1});
            """, timeout=70)
            after = until(lambda: (value if (value := facts())["owner_epoch"] > before["owner_epoch"] else None),
                          "confirmed stop proof enables a new owner epoch", timeout=60)
            until(lambda: status()["runtime_ready"], "replacement native executor ready")
            assert after["execution_id"] == execution
            resumed = request("POST", f"/instances/{row['instance']}/resume", expected=202)
            resume_path = f"/instances/{row['instance']}/control-requests/{resumed['control_request_id']}"
            until(lambda: request("GET", resume_path)["control_status"] == "applied", "explicit resume")
            completed = until(lambda: (value if (value := facts())["status"] == "completed" else None),
                              "same native execution finishes from checkpoint")
            assert pod() == before_pod, "Host restarted instead of delivering stop proof"
            assert completed["execution_id"] == execution
    return dict(check="paused_real_pi_lease_expiry_stop_proof_same_execution_restore", before=before,
                completed=completed, host=host, pod=before_pod,
                source_commit=qa.command(["git", "rev-parse", "HEAD"]).strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("state", type=Path)
    parser.add_argument("--reuse-paused", action="store_true")
    args = parser.parse_args()
    evidence = verify(json.loads(args.state.read_text()), args.reuse_paused)
    output = args.state.with_suffix(".lease.evidence.json")
    output.write_text(json.dumps(evidence, indent=2) + "\n")
    print(json.dumps({"status": "passed", "evidence": str(output)}))
