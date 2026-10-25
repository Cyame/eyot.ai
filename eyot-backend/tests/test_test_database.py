"""Safety properties of the configurable database test harness."""

import pytest

from app.core.test_database import TestDatabaseRegistry


def test_session_can_only_address_registered_test_databases():
    registry = TestDatabaseRegistry("postgresql://tester:password@127.0.0.1:45132/postgres")
    name = registry.mint()
    with pytest.raises(ValueError):
        registry.url(name)
    registry.register(name)
    assert registry.url(name).endswith(f":45132/{name}")
    other = TestDatabaseRegistry(registry.admin_dsn)
    with pytest.raises(ValueError):
        other.require_owned(name)
    with pytest.raises(ValueError):
        registry.register("postgres")
    with pytest.raises(ValueError):
        registry.register(name + '"; SELECT 1; --')


@pytest.mark.parametrize("dsn", ["sqlite:///postgres", "postgresql://localhost/business", "postgresql:///postgres"])
def test_rejects_business_database_or_implicit_host(dsn):
    with pytest.raises(ValueError):
        TestDatabaseRegistry(dsn)
