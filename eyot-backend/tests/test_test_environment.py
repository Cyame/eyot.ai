"""Tests for deterministic pytest environment setup."""

import os
from unittest.mock import patch

import pytest

from tests import conftest


@pytest.mark.asyncio
async def test_database_suite_never_loads_a_real_kubeconfig(monkeypatch):
    from app.services.k8s.client_manager import k8s_manager
    with patch("app.services.k8s.client_manager.load_kube_config") as load:
        with pytest.raises(RuntimeError, match="Kubernetes must be mocked"):
            await k8s_manager.get_gateway_client()
    load.assert_not_called()


def test_pytest_configure_removes_external_proxy_settings(monkeypatch) -> None:
    """Mocked provider tests must not inherit a host HTTP or SOCKS proxy."""
    proxy_vars = (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    )
    for name in proxy_vars:
        monkeypatch.setenv(name, "socks5://127.0.0.1:7897")

    conftest.pytest_configure(None)

    assert all(name not in os.environ for name in proxy_vars)


def test_alembic_subprocess_restores_original_proxy_settings(monkeypatch) -> None:
    """Alembic retains the original proxy without leaking it into pytest."""
    original_proxy = {
        "HTTP_PROXY": "http://proxy.example:8080",
        "https_proxy": "socks5://proxy.example:1080",
    }
    monkeypatch.setattr(conftest, "_ORIGINAL_PROXY_ENV", original_proxy)
    for name in conftest._PROXY_ENV_VARS:
        monkeypatch.delenv(name, raising=False)

    monkeypatch.setattr(conftest, "_url", lambda _: "postgresql+asyncpg://tester:test@127.0.0.1:1234/eyot_test_fake")
    with patch.object(conftest.subprocess, "run") as run:
        conftest._run_alembic_upgrade("eyot_test_template")

    env = run.call_args.kwargs["env"]
    assert env["HTTP_PROXY"] == original_proxy["HTTP_PROXY"]
    assert env["https_proxy"] == original_proxy["https_proxy"]
    assert all(name not in os.environ for name in conftest._PROXY_ENV_VARS)
