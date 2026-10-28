"""UID-fenced runtime removal. Namespace, PVCs and mounted files are retained."""

from kubernetes_asyncio import client as k8s

from app.services.deploy_service import _namespace_for
from app.services.k8s.resource_builder import LABEL_INSTANCE_ID, LABEL_MANAGED_BY


class CleanupBlocked(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class RuntimeReclaimer:
    def __init__(self, api):
        core, apps = k8s.CoreV1Api(api), k8s.AppsV1Api(api)
        batch, network = k8s.BatchV1Api(api), k8s.NetworkingV1Api(api)
        self.core = core
        # Workload inventory is unfiltered: foreign work in a dedicated
        # namespace is a conflict, never evidence that the runtime stopped.
        self.types = {
            "CronJob": (batch, "cron_job", True), "Deployment": (apps, "deployment", True),
            "StatefulSet": (apps, "stateful_set", True), "DaemonSet": (apps, "daemon_set", True),
            "Job": (batch, "job", True), "ReplicaSet": (apps, "replica_set", True),
            "Pod": (core, "pod", True), "Service": (core, "service", False),
            "ConfigMap": (core, "config_map", False), "Secret": (core, "secret", False),
            "NetworkPolicy": (network, "network_policy", False),
        }

    @staticmethod
    def owned(obj, iid):
        labels = obj.metadata.labels or {}
        return labels.get(LABEL_INSTANCE_ID) == iid and labels.get(LABEL_MANAGED_BY) == "eyot"

    @staticmethod
    def describe(kind, obj, *, retained=False):
        return {"kind": kind, "name": obj.metadata.name, "uid": str(obj.metadata.uid),
                "labels": obj.metadata.labels or {}, "retained": retained,
                "owners": [str(ref.uid) for ref in (obj.metadata.owner_references or [])]}

    async def namespace(self, iid):
        try:
            return await self.core.read_namespace(_namespace_for(iid), _request_timeout=10)
        except k8s.ApiException as exc:
            if exc.status != 404:
                raise
            return None

    async def current(self, iid):
        ns = _namespace_for(iid)
        rows = []
        for kind, (api, singular, workload) in self.types.items():
            result = await getattr(api, f"list_namespaced_{singular}")(ns, _request_timeout=10)
            for obj in result.items:
                if workload and not self.owned(obj, iid):
                    raise CleanupBlocked("cleanup.ownership_conflict")
                if self.owned(obj, iid):
                    rows.append(self.describe(kind, obj))
        return rows

    async def snapshot(self, iid):
        ns = await self.namespace(iid)
        if ns is None:
            return []
        if not self.owned(ns, iid):
            raise CleanupBlocked("cleanup.ownership_conflict")
        resources = [self.describe("Namespace", ns, retained=True), *await self.current(iid)]
        pvcs = await self.core.list_namespaced_persistent_volume_claim(_namespace_for(iid), _request_timeout=10)
        resources.extend(self.describe("PersistentVolumeClaim", pvc, retained=True) for pvc in pvcs.items)
        return resources

    async def step(self, iid, resources):
        ns = await self.namespace(iid)
        if ns is None:
            return True
        frozen_ns = next((r for r in resources if r["kind"] == "Namespace"), None)
        if frozen_ns is None or str(ns.metadata.uid) != frozen_ns["uid"]:
            raise CleanupBlocked("cleanup.uid_changed")
        if not self.owned(ns, iid):
            raise CleanupBlocked("cleanup.ownership_conflict")
        current = await self.current(iid)
        frozen = {(r["kind"], r["name"]): r for r in resources if not r["retained"]}
        known = {r["uid"] for r in resources}
        # Kubernetes can create descendants between snapshot and foreground
        # deletion. Only garbage collection may remove these new descendants.
        descendants = set(known)
        for _ in range(len(current) + 1):
            children = {r["uid"] for r in current if descendants.intersection(r["owners"])}
            if children <= descendants:
                break
            descendants.update(children)
        for obj in current:
            previous = frozen.get((obj["kind"], obj["name"]))
            if previous and previous["uid"] != obj["uid"]:
                raise CleanupBlocked("cleanup.uid_changed")
            if previous is None and obj["uid"] not in descendants:
                raise CleanupBlocked("cleanup.unplanned_resource")
        by_uid = {r["uid"]: r for r in current}
        for resource in resources:
            if resource["retained"] or resource["uid"] not in by_uid:
                continue
            api, singular, _ = self.types[resource["kind"]]
            body = k8s.V1DeleteOptions(preconditions=k8s.V1Preconditions(uid=resource["uid"]),
                                       propagation_policy="Foreground")
            try:
                await getattr(api, f"delete_namespaced_{singular}")(
                    resource["name"], _namespace_for(iid), body=body, _request_timeout=10)
            except k8s.ApiException as exc:
                if exc.status == 409:
                    raise CleanupBlocked("cleanup.uid_changed") from exc
                if exc.status != 404:
                    raise
        # Pod disappearance is checked after deletion, not inferred from HTTP
        # acceptance or desired replicas. Retained PVCs are never deleted.
        return not await self.current(iid)
