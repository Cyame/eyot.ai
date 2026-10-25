"""Organization-owned HTTP proxy policy with no ambient environment fallback."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import httpx

from app.core.errors import ValidationError

PROXY_FIELDS = ("http_proxy", "https_proxy", "all_proxy", "no_proxy")
LEGACY_PROXY_FIELDS = ("proxy_host", "proxy_port", "proxy_username", "proxy_password")


def validate_no_proxy(value: str | None) -> str | None:
    if not value or not value.strip():
        return None
    entries = re.split(r"[,\s]+", value.strip())
    clean = []
    try:
        for entry in entries:
            if not entry:
                continue
            if entry == "*":
                if len([part for part in entries if part]) != 1:
                    raise ValueError
                return "*"
            if "/" in entry or "@" in entry or "?" in entry:
                raise ValueError
            if entry.count(":") > 1 and not entry.startswith("["):
                entry = "[" + str(ipaddress.ip_address(entry)) + "]"
            parsed = urlsplit("http://" + entry.lstrip("*."))
            if not parsed.hostname or (parsed.port is not None and not 0 < parsed.port <= 65535):
                raise ValueError
            if not entry.startswith("[") and not re.fullmatch(r"(?:\*\.)?[\w.-]+(?::\d+)?", entry):
                raise ValueError
            clean.append(entry.lower())
    except ValueError:
        raise ValidationError(
            "proxy.no_proxy_invalid",
            "errors.proxy.no_proxy_invalid",
            "NO_PROXY requires hosts or IP addresses with optional ports",
        ) from None
    return ",".join(clean)


def validate_proxy_url(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.fragment or parsed.query:
            raise ValueError
        if parsed.path not in {"", "/"} or any(c.isspace() for c in value):
            raise ValueError
        if parsed.port is not None and not 0 < parsed.port <= 65535:
            raise ValueError
    except (TypeError, ValueError):
        raise ValidationError(
            "proxy.url_invalid", "errors.proxy.url_invalid", "Proxy requires an HTTP or HTTPS URL"
        ) from None
    return value.rstrip("/")


def public_url(value: str | None) -> str | None:
    if not value:
        return value
    parsed = urlsplit(value)
    return urlunsplit((parsed.scheme, parsed.netloc.rsplit("@", 1)[-1], parsed.path, parsed.query, parsed.fragment))


def legacy_proxy_url(values) -> str | None:
    host = values.get("proxy_host") if isinstance(values, dict) else values.proxy_host
    if not host:
        return None
    get = values.get if isinstance(values, dict) else lambda k: getattr(values, k, None)
    parsed = urlsplit(host if "://" in host else "http://" + host)
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValidationError("proxy.url_invalid", "errors.proxy.url_invalid", "Invalid legacy proxy address")
    hostname = parsed.hostname or ""
    if ":" in hostname:
        hostname = "[" + hostname + "]"
    port = get("proxy_port") or parsed.port
    authority = hostname + (f":{port}" if port else "")
    username = get("proxy_username")
    password = get("proxy_password")
    if username is None and parsed.username is not None:
        username = unquote(parsed.username)
    if password is None and parsed.password is not None:
        password = unquote(parsed.password)
    if username is not None or password is not None:
        authority = quote(username or "", safe="") + ":" + quote(password or "", safe="") + "@" + authority
    return validate_proxy_url(urlunsplit((parsed.scheme, authority, "", "", "")))


def normalize_proxy_patch(data: dict, organization=None) -> dict:
    patch = dict(data)
    new = set(PROXY_FIELDS).intersection(patch)
    old = set(LEGACY_PROXY_FIELDS).intersection(patch)
    if new and old:
        raise ValidationError(
            "proxy.input_conflict", "errors.proxy.input_conflict", "Use standard or legacy proxy fields"
        )
    if old:
        legacy = {k: getattr(organization, k, None) for k in LEGACY_PROXY_FIELDS} if organization else {}
        legacy.update({k: patch[k] for k in old})
        value = legacy_proxy_url(legacy)
        patch.update(http_proxy=value, https_proxy=value)
    for key in ("http_proxy", "https_proxy", "all_proxy"):
        if key in patch:
            patch[key] = validate_proxy_url(patch[key])
    if "no_proxy" in patch:
        patch["no_proxy"] = validate_no_proxy(patch["no_proxy"])
    if new:
        # Materialize untouched legacy defaults before retiring legacy values.
        if organization and not any(getattr(organization, k, None) for k in PROXY_FIELDS[:3]):
            inherited = legacy_proxy_url(organization)
            if inherited:
                patch.setdefault("http_proxy", inherited)
                patch.setdefault("https_proxy", inherited)
        patch.update({key: None for key in LEGACY_PROXY_FIELDS})
    return patch


def _bypass(url: str, no_proxy: str | None) -> bool:
    target = urlsplit(url)
    host = (target.hostname or "").lower().rstrip(".")
    port = target.port or (443 if target.scheme == "https" else 80)
    for raw in re.split(r"[,\s]+", no_proxy or ""):
        item = raw.strip().lower()
        if not item:
            continue
        if item == "*":
            return True
        try:
            if "/" in item and ipaddress.ip_address(host) in ipaddress.ip_network(item, strict=False):
                return True
        except ValueError:
            pass
        if item.startswith("["):
            parsed = urlsplit("http://" + item)
            pattern, wanted_port = parsed.hostname, parsed.port
        elif item.count(":") == 1:
            pattern, suffix = item.rsplit(":", 1)
            if not suffix.isdigit():
                continue
            wanted_port = int(suffix)
        else:
            pattern, wanted_port = item, None
        if wanted_port and wanted_port != port:
            continue
        pattern = (pattern or "").lstrip("*.").rstrip(".")
        if host == pattern or (pattern and host.endswith("." + pattern)):
            return True
    return False


@dataclass(frozen=True)
class ProxyPolicy:
    http_proxy: str | None = field(default=None, repr=False)
    https_proxy: str | None = field(default=None, repr=False)
    all_proxy: str | None = field(default=None, repr=False)
    no_proxy: str | None = None

    @classmethod
    def from_organization(cls, organization):
        if not organization.use_proxy:
            return cls()
        values = {key: getattr(organization, key, None) for key in PROXY_FIELDS}
        if not any(values[k] for k in PROXY_FIELDS[:3]):
            values["http_proxy"] = values["https_proxy"] = legacy_proxy_url(organization)
        if not any(values[k] for k in PROXY_FIELDS[:3]):
            raise ValidationError(
                "proxy.unconfigured", "errors.proxy.unconfigured", "Enabled proxy requires an address"
            )
        for key in PROXY_FIELDS[:3]:
            values[key] = validate_proxy_url(values[key])
        values["no_proxy"] = validate_no_proxy(values["no_proxy"])
        return cls(**values)

    def for_url(self, url: str) -> str | None:
        if _bypass(url, self.no_proxy):
            return None
        return (self.https_proxy if urlsplit(url).scheme == "https" else self.http_proxy) or self.all_proxy

    def child_environment(self) -> dict[str, str]:
        return {
            "HTTP_PROXY": self.http_proxy or self.all_proxy or "",
            "HTTPS_PROXY": self.https_proxy or self.all_proxy or "",
            "ALL_PROXY": self.all_proxy or "",
            "NO_PROXY": self.no_proxy or "",
        }


class ProxyRoutingTransport(httpx.AsyncBaseTransport):
    def __init__(self, policy: ProxyPolicy, verify: bool):
        self.policy, self.verify = policy, verify
        self.transports: dict[str | None, httpx.AsyncHTTPTransport] = {}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        proxy = self.policy.for_url(str(request.url))
        if proxy not in self.transports:
            self.transports[proxy] = httpx.AsyncHTTPTransport(proxy=proxy, verify=self.verify, trust_env=False)
        return await self.transports[proxy].handle_async_request(request)

    async def aclose(self):
        for transport in self.transports.values():
            await transport.aclose()


def http_client(*, organization=None, policy: ProxyPolicy | None = None, verify=True, timeout=15.0):
    if policy is None:
        policy = ProxyPolicy.from_organization(organization) if organization else ProxyPolicy()
    return httpx.AsyncClient(transport=ProxyRoutingTransport(policy, verify), trust_env=False, timeout=timeout)
