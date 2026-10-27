"""Upgrade real pre-hardening rows in a new registry-owned isolated database."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import asyncpg

from tests.conftest import _REGISTRY, _create_database, _drop_database


async def test_existing_binding_is_assigned_only_to_its_provider_owner():
    assert _REGISTRY is not None
    name = _REGISTRY.mint()
    await _create_database(name)
    backend = Path(__file__).resolve().parents[1]
    environment = {**os.environ, "DATABASE_URL": _REGISTRY.url(name)}

    def migrate(target):
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", target],
            cwd=backend,
            env=environment,
            check=True,
            capture_output=True,
        )

    try:
        migrate("8c3f73feaac4")
        connection = await asyncpg.connect(_REGISTRY.url(name, asynchronous=False))
        org_a, org_b, provider, base, binding = [str(uuid.uuid4()) for _ in range(5)]
        try:
            await connection.execute(
                "INSERT INTO organizations (id, slug, name, proxy_host, proxy_port, proxy_username, proxy_password) "
                "VALUES ($1, 'migration-a', 'A', 'proxy.invalid', 8080, 'fixture-user', 'fixture-password')",
                org_a,
            )
            await connection.execute(
                "INSERT INTO organizations (id, slug, name) VALUES ($1, 'migration-b', 'B')", org_b
            )
            await connection.execute(
                "INSERT INTO organization_providers (id, organization_id, origin, name, slug, "
                "request_format, api_key_ref, default_model, base_url) "
                "VALUES ($1, $2, 'custom', 'fixture', 'fixture', 'completion', "
                "'synthetic-migration-key', 'fixture-model', 'http://fixture.invalid/v1')",
                provider,
                org_a,
            )
            await connection.execute(
                "INSERT INTO base_classes (id, slug, name, scope) VALUES ($1, 'migration-system', 'Fixture', 'system')",
                base,
            )
            await connection.execute(
                "INSERT INTO base_class_provider_defaults (id, base_class_id, provider_id, model) "
                "VALUES ($1, $2, $3, 'fixture-model')",
                binding,
                base,
                provider,
            )
        finally:
            await connection.close()
        migrate("head")
        connection = await asyncpg.connect(_REGISTRY.url(name, asynchronous=False))
        try:
            assert (
                await connection.fetchval(
                    "SELECT organization_id FROM base_class_provider_defaults WHERE id = $1", binding
                )
                == org_a
            )
            assert (
                await connection.fetchval(
                    "SELECT count(*) FROM base_class_provider_defaults WHERE organization_id = $1", org_b
                )
                == 0
            )
            assert await connection.fetchval("SELECT count(*) FROM base_class_provider_defaults") == 1
            proxy = await connection.fetchval("SELECT http_proxy FROM organizations WHERE id = $1", org_a)
            assert proxy == "http://fixture-user:fixture-password@proxy.invalid:8080"
            assert await connection.fetchval("SELECT https_proxy FROM organizations WHERE id = $1", org_a) == proxy
            assert (
                await connection.fetchval("SELECT api_key_ref FROM organization_providers WHERE id = $1", provider)
                == "synthetic-migration-key"
            )
            from alembic.script import ScriptDirectory
            head = ScriptDirectory(str(backend / "alembic")).get_current_head()
            assert await connection.fetchval("SELECT version_num FROM alembic_version") == head
        finally:
            await connection.close()
        subprocess.run(
            [sys.executable, "-m", "alembic", "check"], cwd=backend, env=environment, check=True, capture_output=True
        )
    finally:
        await _drop_database(name)
