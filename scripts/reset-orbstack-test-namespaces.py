"""Inventory, then erase explicitly authorised Eyot test namespaces by UID.

This is an operator test-environment reset, not the product deletion path.
Run with eyot-backend/.venv/bin/python and an orbstack-only KUBECONFIG.
"""

import argparse
import asyncio
import json
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

PROTECTED = {"eyot", "default", "kube-system", "kube-public", "kube-node-lease",
             "ingress-nginx", "nodeskclaw-staging"}
RESOURCE_TYPES = "pods,deployments,statefulsets,jobs,cronjobs,pvc,services,configmaps,secrets,networkpolicies"


def kubectl(*args):
    return subprocess.check_output(["kubectl", *args], text=True, timeout=60)


def test_namespace(name, labels):
    if name in PROTECTED:
        return False
    for owner in ("eyot", "cocoa"):
        if (name.startswith(owner + "-inst-")
                and labels.get("app.kubernetes.io/managed-by") == owner
                and labels.get(owner + "/instance-id")):
            return True
    return (name.startswith("eyot-") and "test" in name.split("-")
            and labels.get("app.kubernetes.io/part-of") == "eyot-tests")


def environment():
    if kubectl("config", "current-context").strip() != "orbstack":
        raise RuntimeError("Refuse any context other than orbstack")
    return kubectl("config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}").strip()


def prepare(path):
    server = environment()
    namespaces = json.loads(kubectl("get", "namespaces", "-o", "json"))["items"]
    selected = []
    for item in namespaces:
        metadata = item["metadata"]
        labels = metadata.get("labels", {})
        if test_namespace(metadata["name"], labels):
            selected.append({"name": metadata["name"], "uid": metadata["uid"], "labels": labels})
    selected.sort(key=lambda row: row["name"])
    names = {row["name"] for row in selected}
    # Formatted metadata only: no Secret data or environment values are saved.
    output = kubectl("get", RESOURCE_TYPES, "-A", "--no-headers", "-o",
                     "custom-columns=KIND:.kind,NS:.metadata.namespace,NAME:.metadata.name,UID:.metadata.uid")
    resources = []
    for line in output.splitlines():
        fields = line.split()
        if len(fields) == 4 and fields[1] in names:
            resources.append(dict(zip(("kind", "namespace", "name", "uid"), fields, strict=True)))
    result = {"created_at": datetime.now(timezone.utc).isoformat(), "context": "orbstack", "server": server,
              "authorisation": "2026-10-28 user: erase all current test namespaces and contained resources",
              "protected": sorted(PROTECTED), "namespaces": selected, "resources": resources}
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"plan": str(path), "namespaces": len(selected),
                      "resources_by_kind": dict(Counter(row["kind"] for row in resources))}), flush=True)


def validate_plan(plan, server):
    if plan["context"] != "orbstack" or plan["server"] != server:
        raise RuntimeError("Reset plan belongs to another cluster")
    names = set()
    for row in plan["namespaces"]:
        if (not row.get("uid") or not test_namespace(row["name"], row["labels"])
                or row["name"] in names):
            raise RuntimeError("Reset plan contains an unowned, protected or duplicate namespace")
        names.add(row["name"])


async def apply(path):
    from kubernetes_asyncio import client, config
    from kubernetes_asyncio.client.exceptions import ApiException

    plan = json.loads(path.read_text())
    validate_plan(plan, environment())
    await config.load_kube_config(context="orbstack")
    results = []
    semaphore = asyncio.Semaphore(6)
    async with client.ApiClient() as api:
        core = client.CoreV1Api(api)

        async def erase(row):
            async with semaphore:
                try:
                    current = await core.read_namespace(row["name"])
                    if (current.metadata.uid != row["uid"]
                            or not test_namespace(row["name"], current.metadata.labels or {})):
                        raise RuntimeError("Namespace UID or ownership changed")
                    await core.delete_namespace(row["name"], body=client.V1DeleteOptions(
                        preconditions=client.V1Preconditions(uid=row["uid"])))
                    results.append({"name": row["name"], "uid": row["uid"], "status": "requested"})
                except ApiException as error:
                    if error.status == 404:
                        results.append({"name": row["name"], "uid": row["uid"], "status": "absent"})
                    else:
                        results.append({"name": row["name"], "uid": row["uid"], "status": "failed",
                                        "error": f"kubernetes_http_{error.status}"})
                except RuntimeError as error:
                    results.append({"name": row["name"], "uid": row["uid"], "status": "blocked", "error": str(error)})

        await asyncio.gather(*(erase(row) for row in plan["namespaces"]))
        wanted = {row["name"] for row in results if row["status"] == "requested"}
        deadline = asyncio.get_running_loop().time() + 300
        remaining = set(wanted)
        while remaining and asyncio.get_running_loop().time() < deadline:
            live = await core.list_namespace()
            remaining = wanted.intersection(row.metadata.name for row in live.items)
            if remaining:
                await asyncio.sleep(1)
        for row in results:
            if row["status"] == "requested":
                row["status"] = "pending" if row["name"] in remaining else "deleted"
    plan["result"] = sorted(results, key=lambda row: row["name"])
    plan["finished_at"] = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
    statuses = dict(Counter(row["status"] for row in results))
    print(json.dumps({"plan": str(path), "statuses": statuses}), flush=True)
    if any(row["status"] not in {"deleted", "absent"} for row in results):
        raise RuntimeError("Reset incomplete; inspect the persisted results, no finalisers were forced")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--apply", action="store_true",
                        help="Erase the exact inventoried UIDs after user authorisation")
    args = parser.parse_args()
    if args.apply:
        asyncio.run(apply(args.plan))
    else:
        prepare(args.plan)
