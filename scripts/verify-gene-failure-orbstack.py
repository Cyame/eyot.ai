"""Inject a private migration failure against retained synthetic gene QA only."""

import argparse
import base64
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "gene_qa", Path(__file__).with_name("verify-genes-orbstack.py")
)
gene_qa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gene_qa)
qa = gene_qa.qa


def verify(state):
    import httpx
    from app.core.security import create_access_token

    assert state.get("verified") and state["backend"].startswith("gene-qa-")
    fixture = state["fixture"]
    secret = json.loads(qa.kubectl("get", "secret/" + state["backend"], "-o", "json"))
    jwt = base64.b64decode(secret["data"]["JWT_SECRET"]).decode()
    with (
        qa.forward(state["backend"], 4510) as port,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1",
            trust_env=False,
            timeout=60,
            headers={
                "Authorization": "Bearer "
                + create_access_token(fixture["user"], False, jwt),
                "X-Organization-Id": fixture["org"],
            },
        ) as client,
    ):

        def request(method, url, expected=200, **kwargs):
            response = client.request(method, url, **kwargs)
            assert response.status_code == expected, (
                url,
                response.status_code,
                response.text[:500],
            )
            return response.json() if response.content else None

        iid = state["cloned_instance"]
        instance = request("GET", f"/instances/{iid}")
        entity = request("GET", f"/entities/{state['clone']}")
        binding = entity["ai_genes"][0]
        versions = request("GET", f"/ai-genes/{binding['id']}/versions")
        old = next(v for v in versions if v["id"] == binding["version_id"])
        next_version = "v0.1.99"
        release = request(
            "POST",
            f"/ai-genes/{binding['id']}/versions",
            201,
            json={
                "version": next_version,
                "manifest": old["manifest"],
                "migrations": [
                    {
                        "from_version": old["version"],
                        "directories": [
                            {
                                "scope": "private",
                                "path": "work",
                                "script": "require('fs').writeFileSync('must-not-reach-live','staged');const e=new Error('Injected ENOSPC');e.code='ENOSPC';throw e",
                                "verify": "throw Error('must not verify failed migration')",
                            }
                        ],
                    }
                ],
            },
        )
        body = {
            "entity_id": entity["id"],
            "instance_id": iid,
            "versions": {binding["id"]: release["id"]},
        }
        preview = request("POST", "/config-upgrades/preview", json=body)
        upgrade = request(
            "POST",
            "/config-upgrades",
            201,
            json={
                **body,
                "request_key": "injected-private-disk-failure",
                "expected_hash": preview["preview_hash"],
            },
        )
        uid = upgrade["id"]
        request("POST", f"/config-upgrades/{uid}/apply", 202)

        def failed():
            row = request("GET", f"/config-upgrades/{uid}")
            assert row["status"] != "applied", row
            return row if row["status"] == "failed" else None

        first = gene_qa.until(failed, "injected migration failure", timeout=240)
        assert first["error_code"] == "upgrade.migration_failed", first
        request("POST", f"/config-upgrades/{uid}/retry", 202)
        second = gene_qa.until(failed, "repeat migration failure", timeout=240)
        assert second["attempt"] == 2
        current = request("GET", f"/instances/{iid}")
        assert current["active_hash"] == instance["active_hash"]
        assert current["runtime_config"].get("applied_upgrade_id") != uid
        request(
            "POST",
            "/instances",
            409,
            json={"entity_id": entity["id"], "workspace_id": instance["workspace_id"]},
        )
        ns = "eyot-inst-" + iid.replace("-", "")[:20]
        name = "inst-" + iid.replace("-", "")[:20]

        def kubectl(*args, **kwargs):
            return qa.command(
                ["kubectl", "--context=orbstack", "-n", ns, *args], **kwargs
            )

        deployment = json.loads(kubectl("get", "deployment/" + name, "-o", "json"))
        assert deployment["spec"]["replicas"] == 0
        volume = next(
            v
            for v in deployment["spec"]["template"]["spec"]["volumes"]
            if v["name"] == "data"
        )
        check = {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {"name": "verify-original-" + uid[:8]},
            "spec": {
                "backoffLimit": 0,
                "template": {
                    "spec": {
                        "restartPolicy": "Never",
                        "automountServiceAccountToken": False,
                        "volumes": [volume],
                        "containers": [
                            {
                                "name": "verify",
                                "image": deployment["spec"]["template"]["spec"][
                                    "containers"
                                ][0]["image"],
                                "command": [
                                    "node",
                                    "-e",
                                    "const fs=require('fs');if(fs.existsSync('/volume/work/must-not-reach-live'))throw Error('live modified');console.log('original directory unchanged')",
                                ],
                                "volumeMounts": [
                                    {
                                        "name": "data",
                                        "mountPath": "/volume",
                                        "readOnly": True,
                                    }
                                ],
                            }
                        ],
                    }
                },
            },
        }
        kubectl("create", "-f", "-", input=json.dumps(check))
        kubectl(
            "wait",
            "--for=condition=complete",
            "job/" + check["metadata"]["name"],
            "--timeout=120s",
        )
        proof = kubectl("logs", "job/" + check["metadata"]["name"]).strip()
        return {
            "upgrade_id": uid,
            "attempts": second["attempt"],
            "error_code": second["error_code"],
            "original_data": proof,
            "active_hash_unchanged": True,
            "consumer_gate_retained": True,
            "injection": "ENOSPC error from staged migration; no physical disk exhaustion",
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    qa.preflight()
    result = verify(json.loads(args.state.read_text()))
    args.state.with_suffix(".failure.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    print(json.dumps(result, indent=2))
