// Controlled upstream and two authenticated proxies for the isolated K8s QA.
// Deliberately accepts only the synthetic keys/models below; records no keys.
import http from "node:http";
import net from "node:net";

const requests = [], proxies = [], failures = [];
const host = process.env.QA_SERVICE_HOST;
const labels = ["a", "b"];
function fail(response, reason) {
  failures.push(reason);
  response.writeHead(403).end("Controlled fixture rejected request");
}
http.createServer(async (request, response) => {
  if (request.url === "/stats") {
    response.setHeader("content-type", "application/json");
    response.end(JSON.stringify({ requests, proxies, failures }));
    return;
  }
  let raw = "";
  for await (const chunk of request) raw += chunk;
  const body = JSON.parse(raw || "{}");
  const label = labels.find(value => request.headers.authorization === `Bearer synthetic-key-${value}`);
  if (!label || body.model !== `boundary/model-${label}`) { fail(response, "credential_model_mismatch"); return; }
  requests.push({ label, model: body.model, stream: !!body.stream });
  const text = `controlled reply ${label}`;
  if (!body.stream) {
    response.setHeader("content-type", "application/json");
    response.end(JSON.stringify({ id: "controlled", object: "chat.completion", created: 1, model: body.model,
      choices: [{ index: 0, message: { role: "assistant", content: text }, finish_reason: "stop" }],
      usage: { prompt_tokens: 1, completion_tokens: 2, total_tokens: 3 } }));
    return;
  }
  response.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache" });
  for (const [delta, finish] of [[{ role: "assistant", content: text }, null], [{}, "stop"]]) {
    response.write(`data: ${JSON.stringify({ id: "controlled", object: "chat.completion.chunk", created: 1,
      model: body.model, choices: [{ index: 0, delta, finish_reason: finish }] })}\n\n`);
  }
  response.end("data: [DONE]\n\n");
}).listen(8080, "0.0.0.0");

for (const [index, label] of labels.entries()) {
  const expected = `Basic ${Buffer.from(`proxy-${label}:password-${label}`).toString("base64")}`;
  const proxy = http.createServer((request, response) => {
    // HTTPX sends an absolute HTTP request; pi uses CONNECT for HTTP as well.
    if (request.headers["proxy-authorization"] !== expected || request.url !== `http://${host}:8080/v1/chat/completions`) {
      fail(response, `proxy_${label}_rejected`); return;
    }
    proxies.push({ label, mode: "http" });
    const headers = { ...request.headers };
    delete headers["proxy-authorization"];
    const outgoing = http.request({ host: "127.0.0.1", port: 8080, path: "/v1/chat/completions", method: request.method, headers }, upstream => {
      response.writeHead(upstream.statusCode, upstream.headers); upstream.pipe(response);
    });
    outgoing.on("error", () => response.destroy()); request.pipe(outgoing);
  });
  proxy.on("connect", (request, client, head) => {
    if (request.headers["proxy-authorization"] !== expected || request.url !== `${host}:8080`) {
      failures.push(`connect_${label}_rejected`); client.end("HTTP/1.1 403 Forbidden\r\n\r\n"); return;
    }
    proxies.push({ label, mode: "connect" });
    const destination = net.connect(8080, "127.0.0.1", () => {
      client.write("HTTP/1.1 200 Connection Established\r\n\r\n");
      if (head.length) destination.write(head);
      client.pipe(destination); destination.pipe(client);
    });
    client.on("error", () => destination.destroy());
    destination.on("error", () => client.destroy());
  });
  proxy.listen(8081 + index, "0.0.0.0");
}
