// Controlled upstream and two authenticated proxies for the isolated K8s QA.
// Deliberately accepts only the synthetic keys/models below; records no keys.
import http from "node:http";
import net from "node:net";

const requests = [], proxies = [], failures = [];
const released = new Set();
const counts = {};
const scenarios = {};
const host = process.env.QA_SERVICE_HOST;
const labels = ["a", "b"];
function fail(response, reason) {
  failures.push(reason);
  response.writeHead(403).end("Controlled fixture rejected request");
}
http.createServer(async (request, response) => {
  if (request.url.startsWith('/scenario/')) {
    const [, , label, scenario] = request.url.split('/');
    scenarios[label] = scenario; response.end('ok'); return;
  }
  if (request.url.startsWith('/release/')) {
    released.add(request.url.split('/').at(-1)); response.end('ok'); return;
  }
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
  const number = counts[label] = (counts[label] || 0) + 1;
  requests.push({ label, number, model: body.model, body });
  // Hold the first in-flight provider response until the test requests pause.
  if (number === 1) while (!released.has(label)) await new Promise(r => setTimeout(r, 50));
  if (number > 1) await new Promise(r => setTimeout(r, 500));
  const calls = scenarios[label] === 'tool' ? [
    ['bash', {command: `node -e "const fs=require('fs');let n=0;try{n=Number(fs.readFileSync('/data/effects','utf8'))}catch{}fs.writeFileSync('/data/effects',String(n+1));fs.writeFileSync('/data/tool.pid',String(process.pid));setInterval(()=>{},1000)"`}],
  ] : number === 1 ? [
    ['hub_write', {scope:'shared',path:'observed.md',content:`real bytes ${label}`}],
    ['topology_status', {}],
  ] : number === 2 ? [
    ['hub_read', {refs:[{scope:'hub',path:'shared/observed.md'}]}],
    ['memory_append', {kind:'lesson',content:`observed lesson ${label}`}],
    ['checkpoint', {todos:[{text:'write and read',status:'completed',completion_note:`read real bytes ${label}`}]}],
  ] : number >= 3 && number % 2 === 1 ? [
    ['report_event', {outcome:'ok',tldr:`observed report ${label}`,changes:['wrote observed.md'],validation:[`read real bytes ${label}`]}],
  ] : [];
  const text = `controlled reply ${label}`;
  const tool_calls = calls.map(([name,args],index) => ({index,id:`call_${label}_${number}_${index}`,type:'function',
    function:{name,arguments:JSON.stringify(args)}}));
  response.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache" });
  for (const [delta, finish] of [[{ role: "assistant", ...(calls.length ? {tool_calls} : {content:text}) }, null], [{}, calls.length ? "tool_calls" : "stop"]]) {
    response.write(`data: ${JSON.stringify({ id: "controlled", object: "chat.completion.chunk", created: 1,
      model: body.model, choices: [{ index: 0, delta, finish_reason: finish }], usage: {prompt_tokens:5,completion_tokens:3,total_tokens:8} })}\n\n`);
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
