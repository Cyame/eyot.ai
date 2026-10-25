import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import http, { type Server } from "node:http";
import https from "node:https";
import { spawnSync } from "node:child_process";
import net from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { PiRpc } from "../src/pi-rpc.js";
import { ChatBridge } from "../src/chat-bridge.js";
import { makeMessage, type TunnelMessage } from "../src/protocol.js";
import type { TunnelClient } from "../src/tunnel-client.js";
import { buildPiEnvironment, materializeProvider, safeDiagnostic } from "../src/provider-runtime.js";

function fixtureEnvironment(root: string, baseUrl: string, api: string, proxy: Record<string, string> = {}, model = "fixture-model") {
  return {
    PI_CODING_AGENT_DIR: join(root, "agent"), PI_SKIP_VERSION_CHECK: "1",
    PI_PROVIDER: "eyot-test", PI_MODEL: model, EYOT_PROVIDER_API_KEY: "synthetic-organization-key",
    EYOT_PI_MODELS_JSON: JSON.stringify({ providers: { "eyot-test": {
      baseUrl, api, apiKey: "$EYOT_PROVIDER_API_KEY", authHeader: api.startsWith("openai"),
      models: [{ id: model, input: ["text"], maxTokens: 128, contextWindow: 8192 }],
    } } }),
    EYOT_PI_PROXY_JSON: JSON.stringify(proxy), EYOT_PI_VERIFY_SSL: "true",
    OPENAI_API_KEY: "unrelated-global-key", ANTHROPIC_API_KEY: "unrelated-anthropic-key",
    HTTP_PROXY: "http://unrelated.invalid:9", https_proxy: "http://unrelated.invalid:9",
    NODE_OPTIONS: "--invalid-option", EYOT_API_TOKEN: "obsolete-shared-credential",
  };
}

test("child environment removes ambient credentials and proxies while native config stores an env reference", () => {
  const root = mkdtempSync(join(tmpdir(), "eyot-pi-environment-"));
  try {
    const source = fixtureEnvironment(root, "http://localhost:1/v1", "openai-completions");
    const env = buildPiEnvironment(source);
    assert.equal(env.OPENAI_API_KEY, undefined);
    assert.equal(env.ANTHROPIC_API_KEY, undefined);
    assert.equal(env.https_proxy, undefined);
    assert.equal(env.NODE_OPTIONS, undefined);
    assert.equal(env.EYOT_API_TOKEN, undefined);
    assert.equal(env.HTTP_PROXY, "");
    materializeProvider(env);
    const content = readFileSync(join(root, "agent/models.json"), "utf8");
    assert.ok(content.includes("$EYOT_PROVIDER_API_KEY"));
    assert.ok(!content.includes(source.EYOT_PROVIDER_API_KEY));
    assert.equal(safeDiagnostic(`http://user:password@proxy ${source.EYOT_PROVIDER_API_KEY}`, env), "http://***@proxy ***");
  } finally { rmSync(root, { recursive: true, force: true }); }
});

async function listen(server: Server): Promise<number> {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = server.address();
  assert.ok(address && typeof address === "object");
  return address.port;
}

function streamResponse(response: http.ServerResponse, api: string) {
  response.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache" });
  const send = (event: string | null, data: unknown) => {
    response.write(`${event ? `event: ${event}\n` : ""}data: ${JSON.stringify(data)}\n\n`);
  };
  if (api === "openai-completions") {
    send(null, { id: "fixture", object: "chat.completion.chunk", created: 1, model: "fixture-model",
      choices: [{ index: 0, delta: { role: "assistant", content: "controlled reply" }, finish_reason: null }] });
    send(null, { id: "fixture", object: "chat.completion.chunk", created: 1, model: "fixture-model",
      choices: [{ index: 0, delta: {}, finish_reason: "stop" }], usage: { prompt_tokens: 1, completion_tokens: 2, total_tokens: 3 } });
    response.write("data: [DONE]\n\n");
  } else if (api === "anthropic-messages") {
    send("message_start", { type: "message_start", message: { id: "fixture", type: "message", role: "assistant",
      content: [], model: "fixture-model", stop_reason: null, usage: { input_tokens: 1, output_tokens: 0 } } });
    send("content_block_start", { type: "content_block_start", index: 0, content_block: { type: "text", text: "" } });
    send("content_block_delta", { type: "content_block_delta", index: 0, delta: { type: "text_delta", text: "controlled reply" } });
    send("content_block_stop", { type: "content_block_stop", index: 0 });
    send("message_delta", { type: "message_delta", delta: { stop_reason: "end_turn", stop_sequence: null }, usage: { output_tokens: 2 } });
    send("message_stop", { type: "message_stop" });
  } else if (api === "google-generative-ai") {
    send(null, { candidates: [{ content: { role: "model", parts: [{ text: "controlled reply" }] }, finishReason: "STOP" }],
      usageMetadata: { promptTokenCount: 1, candidatesTokenCount: 2, totalTokenCount: 3 }, modelVersion: "fixture-model" });
  } else {
    const item = { id: "message_fixture", type: "message", role: "assistant", status: "completed",
      content: [{ type: "output_text", text: "controlled reply", annotations: [] }] };
    const complete = { id: "response_fixture", object: "response", status: "completed", model: "fixture-model",
      output: [item], usage: { input_tokens: 1, output_tokens: 2, total_tokens: 3 } };
    send("response.created", { type: "response.created", response: { ...complete, status: "in_progress", output: [] } });
    send("response.output_item.added", { type: "response.output_item.added", output_index: 0, item: { ...item, content: [] } });
    send("response.content_part.added", { type: "response.content_part.added", item_id: item.id, output_index: 0, content_index: 0,
      part: { type: "output_text", text: "", annotations: [] } });
    send("response.output_text.delta", { type: "response.output_text.delta", item_id: item.id, output_index: 0, content_index: 0, delta: "controlled reply" });
    send("response.output_item.done", { type: "response.output_item.done", output_index: 0, item });
    send("response.completed", { type: "response.completed", response: complete });
  }
  response.end();
}

test("pinned pi RPC uses custom providers through the configured proxy without ambient fallback", { timeout: 120_000 }, async t => {
  const requests: Array<{ path: string; authorization: string; model: string }> = [];
  let selectedApi = "openai-completions";
  const handler = async (request: http.IncomingMessage, response: http.ServerResponse) => {
    let text = "";
    for await (const chunk of request) text += chunk;
    const body = JSON.parse(text || "{}");
    requests.push({ path: request.url || "", authorization: String(request.headers.authorization || request.headers["x-api-key"] || request.headers["x-goog-api-key"] || ""), model: body.model || request.url || "" });
    streamResponse(response, selectedApi);
  };
  const upstream = http.createServer(handler);
  const upstreamPort = await listen(upstream);
  const tlsRoot = mkdtempSync(join(tmpdir(), "eyot-pi-tls-"));
  const certificate = spawnSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
    "-keyout", join(tlsRoot, "key.pem"), "-out", join(tlsRoot, "cert.pem"), "-subj", "/CN=localhost"], { stdio: "ignore" });
  assert.equal(certificate.status, 0);
  const tlsUpstream = https.createServer({ key: readFileSync(join(tlsRoot, "key.pem")),
    cert: readFileSync(join(tlsRoot, "cert.pem")) }, handler);
  const tlsPort = await listen(tlsUpstream);
  const unused = http.createServer();
  const unavailablePort = await listen(unused);
  await new Promise<void>(resolve => unused.close(() => resolve()));
  const sockets = new Set<net.Socket>();
  const proxyCalls: string[] = [];
  const proxy = http.createServer();
  proxy.on("connect", (request, client, head) => {
    proxyCalls.push(String(request.headers["proxy-authorization"] || ""));
    const targetPort = Number(new URL("http://" + request.url).port);
    if (![upstreamPort, tlsPort].includes(targetPort)) { client.destroy(); return; }
    const destination = net.connect(targetPort, "127.0.0.1", () => {
      client.write("HTTP/1.1 200 Connection Established\r\n\r\n");
      if (head.length) destination.write(head);
      client.pipe(destination); destination.pipe(client);
    });
    sockets.add(destination); sockets.add(client as net.Socket);
    destination.on("error", () => client.destroy());
    client.on("error", () => destination.destroy());
  });
  const proxyPort = await listen(proxy);
  try {
    const authenticatedProxy = `http://proxy-user:proxy-password@127.0.0.1:${proxyPort}`;
    const cases = [
      ...["openai-completions", "openai-responses", "anthropic-messages", "google-generative-ai"].map(api => ({
        name: api, api, base: `http://127.0.0.1:${upstreamPort}/v1`, proxy: { HTTP_PROXY: authenticatedProxy },
        expectProxy: true, expectError: false, verifySsl: true,
      })),
      { name: "model_id_with_slash", api: "openai-completions", base: `http://127.0.0.1:${upstreamPort}/v1`,
        proxy: { HTTP_PROXY: authenticatedProxy }, model: "vendor/fixture-model", expectProxy: true, expectError: false, verifySsl: true },
      { name: "credential_value_is_not_a_shell_command", api: "openai-completions", base: `http://127.0.0.1:${upstreamPort}/v1`,
        proxy: { HTTP_PROXY: authenticatedProxy }, key: "!printf should-not-run", expectProxy: true, expectError: false, verifySsl: true },
      { name: "credential_value_is_not_recursively_interpolated", api: "openai-completions", base: `http://127.0.0.1:${upstreamPort}/v1`,
        proxy: { HTTP_PROXY: authenticatedProxy }, key: "$EYOT_PROXY_TOKEN", expectProxy: true, expectError: false, verifySsl: true },
      { name: "all_proxy", api: "openai-completions", base: `http://127.0.0.1:${upstreamPort}/v1`,
        proxy: { ALL_PROXY: authenticatedProxy }, expectProxy: true, expectError: false, verifySsl: true },
      { name: "no_proxy", api: "openai-completions", base: `http://127.0.0.1:${upstreamPort}/v1`,
        proxy: { HTTP_PROXY: authenticatedProxy, NO_PROXY: "127.0.0.1" }, expectProxy: false, expectError: false, verifySsl: true },
      { name: "ambient_proxy_disabled", api: "openai-completions", base: `http://127.0.0.1:${upstreamPort}/v1`,
        proxy: {}, expectProxy: false, expectError: false, verifySsl: true },
      { name: "https_proxy_and_explicit_tls_setting", api: "openai-completions", base: `https://127.0.0.1:${tlsPort}/v1`,
        proxy: { HTTPS_PROXY: authenticatedProxy }, expectProxy: true, expectError: false, verifySsl: false },
      { name: "tls_failure_does_not_bypass_proxy", api: "openai-completions", base: `https://127.0.0.1:${tlsPort}/v1`,
        proxy: { HTTPS_PROXY: authenticatedProxy }, expectProxy: true, expectError: true, verifySsl: true },
      { name: "proxy_failure_does_not_connect_directly", api: "openai-completions", base: `http://127.0.0.1:${upstreamPort}/v1`,
        proxy: { HTTP_PROXY: `http://127.0.0.1:${unavailablePort}` }, expectProxy: false, expectError: true, verifySsl: true },
    ];
    for (const scenario of cases) {
      await t.test(scenario.name, { timeout: 25_000 }, async () => {
        selectedApi = scenario.api;
        const root = mkdtempSync(join(tmpdir(), "eyot-real-pi-"));
        const logs: string[] = [], events: unknown[] = [];
        const env = fixtureEnvironment(root, scenario.base, scenario.api, scenario.proxy as Record<string, string>, "model" in scenario ? String(scenario.model) : "fixture-model");
        if ("key" in scenario) env.EYOT_PROVIDER_API_KEY = String(scenario.key);
        Object.assign(env, { EYOT_PROXY_TOKEN: "own-instance-credential" });
        env.EYOT_PI_VERIFY_SSL = scenario.verifySsl ? "true" : "false";
        const before = requests.length, beforeProxy = proxyCalls.length;
        const rpc = new PiRpc({ piBin: join(process.cwd(), "node_modules/.bin/pi"), cwd: root, env,
          extraArgs: ["--approve", "--no-extensions"], log: (...args) => logs.push(args.join(" ")) });
        const frames: TunnelMessage[] = [];
        const bridge = new ChatBridge({ pi: rpc, tunnel: { send(message: TunnelMessage) {
          frames.push(message); return true;
        } } as unknown as TunnelClient, log: () => {} });
        try {
          const ended = new Promise<void>((resolve, reject) => {
            const timer = setTimeout(() => reject(new Error(`RPC timed out: ${logs.join(" ").slice(-1000)}`)), 20_000);
            rpc.on("event", event => { events.push(event); if (event.type === "agent_end") { clearTimeout(timer); resolve(); } });
            rpc.once("error", error => { clearTimeout(timer); reject(error); });
            rpc.once("exit", code => { if (code) { clearTimeout(timer); reject(new Error(`pi exit ${code}: ${logs.join(" ")}`)); } });
          });
          await bridge.handleTunnelMessage(makeMessage("chat.request", {
            text: "Return a short controlled reply.",
          }, { turn_id: "controlled-turn" }));
          await ended;
          if (scenario.expectError) {
            assert.equal(requests.length, before, "failed configuration silently fell back to the origin");
            assert.ok(JSON.stringify(events).includes("error"));
          } else {
            assert.ok(requests.length > before, `upstream untouched: ${JSON.stringify(events).slice(-1000)}`);
            assert.ok(requests.at(-1)?.authorization.includes(env.EYOT_PROVIDER_API_KEY), "wrong provider credential");
            if (scenario.api !== "google-generative-ai") assert.equal(requests.at(-1)?.model, env.PI_MODEL);
            else assert.ok(requests.at(-1)?.model.includes("fixture-model"), "wrong model selected");
            assert.ok(JSON.stringify(events).includes("controlled reply"));
            assert.equal(frames.filter(frame => frame.type === "chat.response.chunk")
              .map(frame => frame.payload.token).join(""), "controlled reply");
            assert.equal(frames.find(frame => frame.type === "chat.response.done")?.payload.text, "controlled reply");
          }
          if (scenario.expectProxy) {
            assert.ok(proxyCalls.length > beforeProxy, "configured proxy was bypassed");
            assert.equal(proxyCalls.at(-1), `Basic ${Buffer.from("proxy-user:proxy-password").toString("base64")}`);
          } else {
            assert.equal(proxyCalls.length, beforeProxy);
          }
          assert.ok(!JSON.stringify(events).includes("unrelated-global-key"));
          assert.ok(!logs.join(" ").includes(env.EYOT_PROVIDER_API_KEY));
          assert.ok(!logs.join(" ").includes("proxy-password"));
        } finally {
          const exited = once(rpc, "exit"); rpc.kill();
          await Promise.race([exited, new Promise(resolve => setTimeout(resolve, 1000).unref())]);
          rmSync(root, { recursive: true, force: true });
        }
      });
    }
  } finally {
    for (const socket of sockets) socket.destroy();
    upstream.closeAllConnections(); tlsUpstream.closeAllConnections(); proxy.closeAllConnections();
    await Promise.all([new Promise<void>(resolve => upstream.close(() => resolve())), new Promise<void>(resolve => proxy.close(() => resolve())), new Promise<void>(resolve => tlsUpstream.close(() => resolve()))]);
    rmSync(tlsRoot, { recursive: true, force: true });
  }
});
