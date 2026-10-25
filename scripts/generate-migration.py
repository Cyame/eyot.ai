"""Autogenerate against a fresh, session-owned isolated test database."""

import asyncio
import os
import subprocess
import sys

import asyncpg

from app.core.test_database import TestDatabaseRegistry


async def main() -> None:
    registry = TestDatabaseRegistry(os.environ["EYOT_TEST_ADMIN_DSN"])
    name = registry.mint()
    registry.validate_name(name)
    conn = await asyncpg.connect(registry.admin_dsn)
    await conn.execute(f'CREATE DATABASE "{name}"')
    registry.register(name)
    try:
        env = {**os.environ, "DATABASE_URL": registry.url(name)}
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True)
        subprocess.run([sys.executable, "-m", "alembic", "revision", "--autogenerate", "-m", sys.argv[1]],
                       env=env, check=True)
    finally:
        registry.require_owned(name)
        if os.environ.get("EYOT_TEST_ALLOW_DROP") == "1":
            await conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await conn.close()


asyncio.run(main())
