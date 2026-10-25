"""Actual backend HTTP traffic through controlled authenticated HTTP proxies."""

from __future__ import annotations

import http.client
import json
import select
import socket
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from app.models.organization_provider import OrganizationProvider
from app.services.llm.llm_client import LLMError
from app.services.llm.org_provider import build_llm_client_from_org_provider, fetch_custom_models


class Origin(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, dict(self.headers)))
        self.respond({"data": [{"id": "fixture-model"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or "{}")
        self.server.requests.append((self.path, dict(self.headers)))
        if "generateContent" in self.path:
            self.respond(
                {
                    "candidates": [{"content": {"parts": [{"text": "controlled"}]}}],
                    "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 2},
                }
            )
        elif self.path.endswith("/messages"):
            self.respond(
                {
                    "id": "fixture",
                    "type": "message",
                    "role": "assistant",
                    "model": "fixture-model",
                    "content": [{"type": "text", "text": "controlled"}],
                    "stop_reason": "end_turn",
                    "stop_sequence": None,
                    "usage": {"input_tokens": 1, "output_tokens": 2},
                }
            )
        elif self.path.endswith("/responses"):
            self.respond(
                {
                    "id": "fixture",
                    "object": "response",
                    "status": "completed",
                    "model": "fixture-model",
                    "output": [
                        {
                            "type": "message",
                            "id": "fixture-message",
                            "role": "assistant",
                            "status": "completed",
                            "content": [{"type": "output_text", "text": "controlled", "annotations": []}],
                        }
                    ],
                    "usage": {"input_tokens": 1, "output_tokens": 2, "total_tokens": 3},
                }
            )
        else:
            self.respond(
                {
                    "id": "fixture",
                    "object": "chat.completion",
                    "created": 1,
                    "model": body.get("model"),
                    "choices": [
                        {"index": 0, "message": {"role": "assistant", "content": "controlled"}, "finish_reason": "stop"}
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
                }
            )

    def respond(self, value):
        body = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Proxy(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_CONNECT(self):
        self.server.requests.append((self.command, self.headers.get("Proxy-Authorization")))
        target = urlsplit("http://" + self.path)
        assert target.hostname == "127.0.0.1" and target.port in self.server.allowed_ports
        with socket.create_connection((target.hostname, target.port)) as remote:
            self.send_response(200)
            self.end_headers()
            sockets = [self.connection, remote]
            while not self.server.stopping.is_set():
                readable, _, _ = select.select(sockets, [], [], 0.1)
                for source in readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    (remote if source is self.connection else self.connection).sendall(data)

    def forward(self):
        self.server.requests.append((self.command, self.headers.get("Proxy-Authorization")))
        target = urlsplit(self.path)
        assert target.hostname == "127.0.0.1" and target.port in self.server.allowed_ports
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        headers = {
            key: value
            for key, value in self.headers.items()
            if key.lower() not in {"proxy-authorization", "host", "connection"}
        }
        connection = http.client.HTTPConnection(target.hostname, target.port, timeout=5)
        try:
            connection.request(self.command, target.path + ("?" + target.query if target.query else ""), body, headers)
            response = connection.getresponse()
            content = response.read()
            self.send_response(response.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        finally:
            connection.close()

    do_GET = forward
    do_POST = forward


@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    root = tmp_path_factory.mktemp("provider-tls")
    key, cert = root / "key.pem", root / "cert.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-subj",
            "/CN=localhost",
        ],
        check=True,
        capture_output=True,
    )
    return key, cert


@pytest.fixture
def controlled_egress(certificate):
    servers = []

    def start(handler, *, tls=False):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = True
        server.requests, server.stopping = [], threading.Event()
        if tls:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(str(certificate[1]), str(certificate[0]))
            server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        servers.append((server, thread))
        return server

    origin, tls_origin = start(Origin), start(Origin, tls=True)
    proxy = start(Proxy)
    proxy.allowed_ports = {origin.server_port, tls_origin.server_port}
    result = SimpleNamespace(
        origin=origin,
        tls_origin=tls_origin,
        proxy=proxy,
        proxy_url=f"http://proxy-user:proxy-password@127.0.0.1:{proxy.server_port}",
    )
    try:
        yield result
    finally:
        for server, _thread in servers:
            server.stopping.set()
            server.shutdown()
            server.server_close()
        for _server, thread in servers:
            thread.join(timeout=2)


def configured(egress, *, protocol="completion", tls=False, field="http_proxy", enabled=True, no_proxy=None):
    origin = egress.tls_origin if tls else egress.origin
    organization = SimpleNamespace(
        id="organization-a",
        deleted_at=None,
        use_proxy=enabled,
        http_proxy=None,
        https_proxy=None,
        all_proxy=None,
        no_proxy=no_proxy,
        proxy_host=None,
        proxy_port=None,
        proxy_username=None,
        proxy_password=None,
    )
    setattr(organization, field, egress.proxy_url)
    provider = OrganizationProvider(
        id="provider-a",
        organization_id=organization.id,
        origin="custom",
        name="fixture",
        slug="fixture",
        api_key_ref="synthetic-provider-key",
        request_format=protocol,
        enabled=True,
        base_url=f"{'https' if tls else 'http'}://127.0.0.1:{origin.server_port}/v1",
        default_model="fixture-model",
        verify_ssl=not tls,
    )
    return organization, provider, origin


@pytest.mark.parametrize("protocol", ["completion", "response", "anthropic", "gemini"])
async def test_backend_protocols_reach_owned_upstream_through_authenticated_proxy(controlled_egress, protocol):
    egress = controlled_egress
    organization, provider, origin = configured(egress, protocol=protocol)
    client = build_llm_client_from_org_provider(provider, organization=organization)
    try:
        response = await client.complete([{"role": "user", "content": "fixture"}])
        assert response.content == "controlled"
    finally:
        await client.aclose()
    assert len(origin.requests) == 1
    assert egress.proxy.requests
    assert all(auth and auth.startswith("Basic ") for _method, auth in egress.proxy.requests)
    path, headers = origin.requests[0]
    credential = (
        headers.get("Authorization") or headers.get("X-Api-Key") or parse_qs(urlsplit(path).query).get("key", [""])[0]
    )
    assert provider.api_key_ref in credential
    assert "Proxy-Authorization" not in headers


@pytest.mark.parametrize("scenario", ["http", "https", "all", "no_proxy", "disabled"])
async def test_backend_proxy_fields_and_ambient_isolation(controlled_egress, scenario, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://unrelated.invalid:9")
    monkeypatch.setenv("HTTPS_PROXY", "http://unrelated.invalid:9")
    organization, provider, origin = configured(
        controlled_egress,
        tls=scenario == "https",
        field={"https": "https_proxy", "all": "all_proxy"}.get(scenario, "http_proxy"),
        enabled=scenario != "disabled",
        no_proxy="127.0.0.1" if scenario == "no_proxy" else None,
    )
    client = build_llm_client_from_org_provider(provider, organization=organization)
    try:
        assert (await client.complete([{"role": "user", "content": "fixture"}])).content == "controlled"
    finally:
        await client.aclose()
    assert len(origin.requests) == 1
    assert bool(controlled_egress.proxy.requests) is (scenario not in {"no_proxy", "disabled"})


async def test_proxy_failure_never_retries_directly(controlled_egress):
    organization, provider, origin = configured(controlled_egress)
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    organization.http_proxy = f"http://127.0.0.1:{port}"
    client = build_llm_client_from_org_provider(provider, organization=organization)
    try:
        with pytest.raises(LLMError):
            await client.complete([{"role": "user", "content": "fixture"}])
    finally:
        await client.aclose()
    assert origin.requests == []


async def test_model_listing_uses_the_same_organization_proxy(controlled_egress):
    organization, provider, origin = configured(controlled_egress)
    provider.models_endpoint_mode = "inherit"
    items, error = await fetch_custom_models(provider, organization=organization)
    assert error is None
    assert items[0]["id"] == "fixture-model"
    assert len(origin.requests) == 1 and len(controlled_egress.proxy.requests) == 1
    assert origin.requests[0][1]["Authorization"] == "Bearer synthetic-provider-key"


async def test_new_backend_request_observes_proxy_configuration_change(controlled_egress):
    organization, provider, origin = configured(controlled_egress)
    first = build_llm_client_from_org_provider(provider, organization=organization)
    try:
        await first.complete([{"role": "user", "content": "fixture"}])
    finally:
        await first.aclose()
    count = len(controlled_egress.proxy.requests)
    organization.use_proxy = False
    second = build_llm_client_from_org_provider(provider, organization=organization)
    try:
        await second.complete([{"role": "user", "content": "fixture"}])
    finally:
        await second.aclose()
    assert len(origin.requests) == 2 and len(controlled_egress.proxy.requests) == count
