/** Instance Host: authenticated neutral transport and one owned executor. */
import http from 'node:http';
import https from 'node:https';
import { PiAdapter } from './pi-adapter.js';
import { RuntimeSession } from './runtime-session.js';
import { RuntimeJournal } from './runtime-journal.js';
import { TunnelClient } from './tunnel-client.js';
import { materializeAgentBundle } from './workspace-bootstrap.js';
import { safeDiagnostic } from './provider-runtime.js';
import { join } from 'node:path';

function requireEnv(name: string): string {
  const value = process.env[name]?.trim();
  if (!value) throw new Error(`missing required env ${name}`);
  return value;
}
async function main(): Promise<void> {
  const apiUrl = process.env.EYOT_API_URL?.trim() || 'http://127.0.0.1:4510';
  const instanceId = requireEnv('EYOT_INSTANCE_ID');
  const proxyToken = requireEnv('EYOT_PROXY_TOKEN');
  const workspace = process.env.EYOT_WORKSPACE_PATH?.trim() || '/data';
  materializeAgentBundle(workspace, message => console.log('[host]', message));
  const journal = new RuntimeJournal(join(workspace, '.eyot'));
  const adapter = new PiAdapter(workspace, {}, undefined, journal);
  const api = async (path: string, body?: unknown): Promise<unknown> => {
    const url = new URL(`${apiUrl.replace(/\/$/, '')}/api/v1${path}`);
    const transport = url.protocol === 'https:' ? https : http;
    return new Promise((resolve, reject) => {
      const request = transport.request(url, { method: body === undefined ? 'GET' : 'POST', agent: false,
        headers: { 'Content-Type': 'application/json', 'X-Eyot-Instance-Id': instanceId,
                   Authorization: `Bearer ${proxyToken}` } }, response => {
        let content = '';
        response.on('data', chunk => { content += chunk; if (content.length > 1048576) request.destroy(new Error('runtime.response_too_large')); });
        response.on('end', () => {
          if ((response.statusCode || 500) >= 400) { reject(new Error(`runtime.tool_http_${response.statusCode}`)); return; }
          try { resolve(JSON.parse(content)); } catch (error) { reject(error); }
        });
      });
      request.setTimeout(15000, () => request.destroy(new Error('runtime.tool_timeout')));
      request.on('error', reject);
      request.end(body === undefined ? undefined : JSON.stringify(body));
    });
  };
  let session: RuntimeSession;
  const tunnel = new TunnelClient({ apiUrl, instanceId, proxyToken,
    tunnelUrlOverride: process.env.EYOT_TUNNEL_URL,
    authPayload: { contract_version: 2, owner_id: crypto.randomUUID(), support: [...adapter.support], pod_name: process.env.HOSTNAME },
    onMessage: message => session.handle(message),
    onAuthOk: payload => session.authenticate(payload),
    onDisconnect: () => session.disconnect(),
    onAuthError: reason => console.error('[host] auth failed', safeDiagnostic(reason)),
  });
  session = new RuntimeSession(adapter, journal, message => tunnel.send(message), api,
    () => tunnel.reconnect());
  const health = http.createServer((request, response) => {
    const liveness = request.url === '/healthz' || request.url === '/health';
    if (liveness || request.url === '/readyz') {
      response.writeHead(liveness || session.ready ? 200 : 503, { 'Content-Type': 'application/json' });
      response.end(JSON.stringify({ status: liveness ? 'alive' : session.ready ? 'ready' : 'unavailable' }));
    } else { response.writeHead(404); response.end(); }
  });
  health.listen(Number(process.env.EYOT_HOST_PORT || '8080'));
  tunnel.start();
  let closing = false;
  const shutdown = async () => {
    if (closing) return; closing = true;
    await session.close();
    // Give the durable stop fact a short chance to reach the control plane.
    await new Promise(resolve => setTimeout(resolve, 200));
    tunnel.stop(); health.close(); process.exit(0);
  };
  process.on('SIGTERM', () => { void shutdown(); });
  process.on('SIGINT', () => { void shutdown(); });
}
main().catch(error => { console.error('[host] fatal', safeDiagnostic(String(error))); process.exit(1); });
