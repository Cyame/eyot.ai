"""Unit tests for OrganizationProvider → pi pod env mapping."""

from __future__ import annotations

import json

from app.models.organization_provider import OrganizationProvider
from app.services.llm.instance_pi_env import provider_to_pi_env, redact_env_for_snapshot


def test_custom_catalog_provider_maps_to_native_pi_configuration() -> None:
    provider = OrganizationProvider(
        organization_id="org",
        enabled=True,
        verify_ssl=True,
        origin="catalog",
        catalog_provider_id="deepseek",
        name="DeepSeek",
        slug="deepseek",
        request_format="completion",
        base_url="https://api.deepseek.com",
        api_key_ref="sk-test-deepseek-key",
        default_model="deepseek-v4-flash",
    )
    env = provider_to_pi_env(provider)
    assert env["EYOT_PROVIDER_API_KEY"] == "sk-test-deepseek-key"
    assert "OPENAI_API_KEY" not in env
    assert env["PI_MODEL"] == "deepseek-v4-flash"
    native = json.loads(env["EYOT_PI_MODELS_JSON"])["providers"][env["PI_PROVIDER"]]
    assert native["baseUrl"] == "https://api.deepseek.com"
    assert native["apiKey"] == "$EYOT_PROVIDER_API_KEY"
    assert native["api"] == "openai-completions"


def test_redact_env_hides_keys() -> None:
    redacted = redact_env_for_snapshot(
        {"DEEPSEEK_API_KEY": "sk-secret", "PI_MODEL": "deepseek/x", "EYOT_API_URL": "http://x"}
    )
    assert redacted["DEEPSEEK_API_KEY"] == "***"
    assert redacted["PI_MODEL"] == "deepseek/x"
