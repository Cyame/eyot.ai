"""Explicit, session-owned database names for the integration test harness.

Kept independent of application Settings so importing it never loads a business
database URL. Only names minted by this object may be dropped.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy.engine import make_url


@dataclass
class TestDatabaseRegistry:
    __test__ = False

    admin_dsn: str
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    owned: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        url = make_url(self.admin_dsn)
        if url.get_backend_name() != "postgresql" or url.database != "postgres":
            raise ValueError("EYOT_TEST_ADMIN_DSN must address the postgres administrative database")
        if not url.host or not re.fullmatch(r"[a-f0-9]{12}", self.run_id):
            raise ValueError("Invalid test database host or run identifier")

    def mint(self, *, template: bool = False) -> str:
        suffix = "template" if template else uuid.uuid4().hex[:12]
        return f"eyot_test_{self.run_id}_{suffix}"

    def validate_name(self, name: str) -> None:
        if not re.fullmatch(rf"eyot_test_{self.run_id}_(?:template|[a-f0-9]{{12}})", name):
            raise ValueError("Refusing an unowned database name")

    def register(self, name: str) -> None:
        self.validate_name(name)
        self.owned.add(name)

    def require_owned(self, name: str) -> None:
        if name not in self.owned:
            raise ValueError("Refusing to drop a database not created by this test session")

    def url(self, name: str, *, asynchronous: bool = True) -> str:
        self.require_owned(name)
        return make_url(self.admin_dsn).set(
            drivername="postgresql+asyncpg" if asynchronous else "postgresql",
            database=name,
        ).render_as_string(hide_password=False)
