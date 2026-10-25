"""Credential redaction for API output, audit payloads and snapshots."""

import re

_SECRET_NAME = re.compile(r"(?:api[_-]?key|token|secret|password|credential|authorization)", re.I)
_URL_AUTH = re.compile(r"(https?://)[^/\s@]+@", re.I)
_BEARER = re.compile(r"\bBearer\s+[^\s,;\"']+", re.I)
_QUERY_SECRET = re.compile(r"([?&](?:api_key|key|token|password|secret)=)[^&\s]+", re.I)


def redact(value, *, key: str = "", keep_text_token: bool = False):
    if (
        _SECRET_NAME.search(key) and not (keep_text_token and key == "token")
        and not key.lower().endswith(("_estimate", "_count", "_limit", "_tokens"))
    ):
        return None if value is None else "***"
    if isinstance(value, dict):
        if key == "knowledge":
            # Knowledge.env contains user-authored documents, not the process environment.
            return {name: redact(item, key="" if name == "env" else str(name)) for name, item in value.items()}
        if key in {"env", "env_vars"}:
            safe_names = {"EYOT_API_URL", "EYOT_INSTANCE_ID", "EYOT_POD_MODE", "EYOT_WORKSPACE_PATH",
                          "PI_MODEL", "PI_PROVIDER"}
            return {name: redact(item) if name in safe_names else "***" for name, item in value.items()}
        return {name: redact(item, key=str(name), keep_text_token=keep_text_token) for name, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return _QUERY_SECRET.sub(r"\1***", _BEARER.sub("Bearer ***", _URL_AUTH.sub(r"\1***@", value)))
    return value
