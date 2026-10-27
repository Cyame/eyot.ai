"""Versioned, runtime-neutral executable asset validation."""

import re
from pathlib import PurePosixPath

from app.core.errors import ValidationError
from app.core.gene_versions import content_hash

_TYPES = {"skill", "command", "tool", "mcp", "lsp"}
_RESERVED = {
    "read",
    "list",
    "write",
    "archive",
    "pause",
    "resume",
    "interrupt",
    "status",
    "snapshot",
    "distill",
    "consolidate",
    "reflect",
}


def invalid(reason: str):
    return ValidationError("asset.invalid", "errors.asset.invalid", reason)


def validate_assets(capabilities: list[dict]) -> dict:
    assets = []
    names = {}
    for cap in capabilities:
        raw_config = cap.get("config_template")
        if not isinstance(raw_config, dict):
            raise invalid("Executable configuration is required")
        config = dict(raw_config)
        name, kind = config.pop("execution_name", cap.get("name")), cap.get("type")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", name) or kind not in _TYPES:
            raise invalid("Unsupported capability name or type")
        if not isinstance(config, dict):
            raise invalid("Executable configuration is required")
        files = config.get("files", {})
        if not isinstance(files, dict):
            raise invalid("Asset files must map relative paths to text")
        for relative, value in files.items():
            path = PurePosixPath(relative)
            if (
                path.is_absolute()
                or ".." in path.parts
                or "\\" in relative
                or not path.parts
                or any(part.startswith(".") for part in path.parts)
                or not isinstance(value, str)
            ):
                raise invalid("Invalid asset resource path or content")
        if kind == "skill" and not isinstance(config.get("body"), str):
            raise invalid("A skill requires its body")
        if kind == "command":
            if name.removeprefix("cmd-") in _RESERVED or not isinstance(config.get("template"), str):
                raise invalid("A command requires a template and a non-reserved name")
        if kind in {"tool", "lsp"} or (kind == "mcp" and config.get("transport", "stdio") == "stdio"):
            if not isinstance(config.get("command"), str) or not config["command"]:
                raise invalid("A local process requires an executable")
            args = config.get("args", [])
            if not isinstance(args, list) or any(not isinstance(a, str) for a in args):
                raise invalid("Process arguments must be an array of strings")
        if kind == "tool" and not isinstance(config.get("input_schema"), dict):
            raise invalid("A tool requires an input JSON schema")
        if kind == "mcp":
            transport = config.get("transport", "stdio")
            if transport not in {"stdio", "streamable-http"}:
                raise invalid("Unsupported MCP transport")
            if transport == "streamable-http":
                from urllib.parse import urlparse

                url = urlparse(config.get("url", ""))
                if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
                    raise invalid("MCP requires an HTTP endpoint without embedded credentials")
        refs = config.get("credential_refs", {})
        if not isinstance(refs, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in refs.items()):
            raise invalid("Credential references must be a mapping")
        asset = {
            "name": name,
            "type": kind,
            "description": cap.get("description") or "",
            "config": config,
            "required_knowledge": cap.get("required_knowledge") or [],
        }
        if name in names and names[name] != asset:
            raise invalid("Conflicting executable names")
        if name not in names:
            assets.append(asset)
        names[name] = asset
    bundle = {"schema_version": 1, "assets": sorted(assets, key=lambda a: a["name"])}
    bundle["content_hash"] = content_hash(bundle)
    return bundle
