"""Destructive test-reset guards do not require a database or Kubernetes."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("reset_tests", Path(__file__).resolve().parents[2]
                                        / "scripts/reset-orbstack-test-namespaces.py")
reset = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reset)


def test_only_labelled_eyot_test_namespaces_are_candidates():
    assert reset.test_namespace("eyot-gene-test-057", {"app.kubernetes.io/part-of": "eyot-tests"})
    assert reset.test_namespace("eyot-inst-123", {"app.kubernetes.io/managed-by": "eyot", "eyot/instance-id": "123"})
    assert reset.test_namespace("cocoa-inst-123", {"app.kubernetes.io/managed-by": "cocoa", "cocoa/instance-id": "123"})
    for name in reset.PROTECTED | {"eyot-inst-123", "eyot-test-other", "company-test"}:
        assert not reset.test_namespace(name, {})
    assert not reset.test_namespace("nodeskclaw-staging", {"app.kubernetes.io/part-of": "eyot-tests"})


def test_reset_plan_rejects_another_cluster_or_protected_or_reused_identity():
    row = {"name": "eyot-inst-123", "uid": "frozen-uid", "labels": {
        "app.kubernetes.io/managed-by": "eyot", "eyot/instance-id": "123"}}
    plan = {"context": "orbstack", "server": "https://127.0.0.1:26443", "namespaces": [row]}
    reset.validate_plan(plan, plan["server"])
    with pytest.raises(RuntimeError):
        reset.validate_plan(plan, "https://another-cluster")
    for invalid in ({**row, "name": "eyot"}, {**row, "uid": ""}, {**row, "labels": {}}):
        with pytest.raises(RuntimeError):
            reset.validate_plan({**plan, "namespaces": [invalid]}, plan["server"])
    with pytest.raises(RuntimeError):
        reset.validate_plan({**plan, "namespaces": [row, row]}, plan["server"])
