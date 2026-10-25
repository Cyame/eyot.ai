"""Regression tests for tracked Kubernetes manifests."""

import os
import subprocess
from pathlib import Path

import yaml


def test_eyot_portal_uses_the_non_legacy_node_port() -> None:
    """The Eyot portal must not collide with the legacy Cocoa Service."""
    manifest_path = (
        Path(__file__).resolve().parents[2]
        / "eyot-artifacts"
        / "k8s"
        / "portal-deployment.yaml"
    )
    documents = list(yaml.safe_load_all(manifest_path.read_text()))
    service = next(
        document
        for document in documents
        if document.get("kind") == "Service"
        and document.get("metadata", {}).get("name") == "eyot-portal"
    )

    assert service["spec"]["type"] == "NodePort"
    assert service["spec"]["ports"][0]["nodePort"] == 30174


def test_portal_acceptance_scripts_use_the_non_legacy_node_port() -> None:
    """Acceptance scripts must target the same port as the tracked manifest."""
    repository_root = Path(__file__).resolve().parents[2]
    scripts = (
        repository_root / "scripts" / "v4-9-2-acceptance.sh",
        repository_root / "scripts" / "v4-9-3-acceptance.sh",
    )

    for script in scripts:
        content = script.read_text()
        assert "30174" in content
        assert "30173" not in content


def test_portal_nginx_api_proxy_read_timeout() -> None:
    """Portal nginx must keep /api/ SSE connections open for the deploy window."""
    dockerfile = (
        Path(__file__).resolve().parents[2]
        / "eyot-artifacts"
        / "docker"
        / "Dockerfile.portal"
    )
    content = dockerfile.read_text()
    assert "proxy_read_timeout 300s;" in content


def test_deploy_rejects_other_local_contexts(tmp_path) -> None:
    """Even another developer cluster must be rejected before any mutation."""
    kubectl = tmp_path / "kubectl"
    kubectl.write_text('#!/bin/sh\nif [ "$*" = "config current-context" ]; then echo kind-local; exit; fi\nexit 99\n')
    kubectl.chmod(0o755)
    script = Path(__file__).resolve().parents[2] / "scripts/deploy-to-orbstack.sh"
    result = subprocess.run(
        ["bash", str(script), "--status"],
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True, text=True,
    )
    assert result.returncode == 1
    assert "only orbstack is allowed" in result.stderr

