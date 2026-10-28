// Browser checks against built artifacts and the isolated API. Node 24/CDP.
// Session input contains synthetic tokens; output never includes them.
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { execFileSync } from 'node:child_process';

const [baselineDir, currentDir, sessionPath, outputPrefix] = process.argv.slice(2);
if (!outputPrefix) throw Error('Usage: baseline-dist current-dist synthetic-session output-prefix');
const session = JSON.parse(fs.readFileSync(sessionPath, 'utf8'));
const servers = [];
for (const [index, directory] of [baselineDir, currentDir].entries()) {
  const root = path.resolve(directory);
  const server = http.createServer((req, res) => {
    if (req.url.startsWith('/api/')) {
      const upstream = http.request({ hostname: '127.0.0.1', port: session.port, path: req.url,
        method: req.method, headers: req.headers }, reply => {
        res.writeHead(reply.statusCode, reply.headers); reply.pipe(res);
      });
      upstream.on('error', () => { res.writeHead(502); res.end('Isolated API unavailable'); });
      req.pipe(upstream); return;
    }
    const requested = path.resolve(root, '.' + decodeURIComponent(req.url.split('?')[0]));
    if (!requested.startsWith(root + '/')) { res.writeHead(400); res.end(); return; }
    const target = fs.existsSync(requested) && fs.statSync(requested).isFile() ? requested : path.join(root, 'index.html');
    const mime = { '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.html': 'text/html' };
    res.writeHead(200, { 'content-type': mime[path.extname(target)] || 'application/octet-stream', 'cache-control': 'no-store' });
    fs.createReadStream(target).pipe(res);
  });
  await new Promise(resolve => server.listen(5189 + index, '127.0.0.1', resolve));
  servers.push(server);
}
const tabs = await (await fetch('http://127.0.0.1:9259/json')).json();
const socket = new WebSocket(tabs.find(tab => tab.type === 'page').webSocketDebuggerUrl);
await new Promise(resolve => { socket.onopen = resolve; });
let serial = 0;
const pending = new Map(), exceptions = [];
socket.onmessage = event => {
  const message = JSON.parse(event.data);
  if (message.id) { pending.get(message.id)?.(message); pending.delete(message.id); }
  if (message.method === 'Runtime.exceptionThrown') exceptions.push(message.params.exceptionDetails.text);
};
const call = (method, params = {}) => new Promise((resolve, reject) => {
  const id = ++serial;
  const timer = setTimeout(() => reject(Error('CDP timeout: ' + method)), 20000);
  pending.set(id, result => { clearTimeout(timer); result.error ? reject(Error(result.error.message)) : resolve(result.result); });
  socket.send(JSON.stringify({ id, method, params }));
});
const evaluate = async expression => {
  const result = await call('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (result.exceptionDetails) throw Error(result.exceptionDetails.text);
  return result.result?.value;
};
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const until = async (expression, label) => {
  for (let n = 0; n < 150; n++) { if (await evaluate(expression)) return; await delay(100); }
  throw Error('Browser timeout: ' + label);
};
const screenshot = async name => {
  const result = await call('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
  fs.writeFileSync(outputPrefix + '-' + name + '.png', Buffer.from(result.data, 'base64'));
};
const store = async admin => {
  const token = admin ? session.adminToken : session.token;
  const user = { user_id: admin ? session.adminId : session.userId, username: admin ? 'lifecycle-platform' : 'gene-qa',
    identity: admin ? 'system' : 'member', is_super_admin: admin, token };
  await evaluate(`localStorage.setItem('eyot.locale','en');localStorage.setItem('eyot.session',${JSON.stringify(
    JSON.stringify({ state: { token, user, currentOrgId: admin ? session.org : null, currentNamespaceId: null }, version: 1 }))})`);
};
const navigate = url => call('Page.navigate', { url });
try {
  await call('Page.enable'); await call('Runtime.enable'); await call('Network.enable');
  await call('Network.setCacheDisabled', { cacheDisabled: true });
  await call('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1100, deviceScaleFactor: 1, mobile: false });
  const measurements = [];
  for (const port of [5189, 5190]) {
    const origin = 'http://127.0.0.1:' + port;
    await call('Storage.clearDataForOrigin', { origin, storageTypes: 'all' });
    await navigate(origin + '/login');
    await until("!!document.querySelector('input[type=password]')", 'login');
    await delay(500);
    const result = await evaluate(`({ scripts: performance.getEntriesByType('resource').filter(r=>r.name.includes('/assets/')&&r.name.endsWith('.js')).map(r=>({name:r.name.split('/').at(-1),bytes:r.encodedBodySize})), text:document.body.innerText })`);
    measurements.push({ port, scripts: result.scripts, total_js_bytes: result.scripts.reduce((sum, row) => sum + row.bytes, 0) });
    if (!result.text.includes('Eyot')) throw Error('Login content missing');
  }
  if (measurements[1].total_js_bytes >= measurements[0].total_js_bytes * 0.6) throw Error('Login loading did not improve');
  if (measurements[1].scripts.some(r=>/WorkspaceIdePage|WorldSettingsPage|WorldMembersPage/.test(r.name))) throw Error('Unopened route preloaded');
  await store(false);
  await navigate('http://127.0.0.1:5190/account');
  await until("document.body.innerText.includes('Runtime stop confirmed')", 'own receipt after org deletion');
  await screenshot('account');
  await store(true);
  const ide = `http://127.0.0.1:5190/orgs/${session.org}/workspaces/${session.workspace}`;
  await navigate(ide);
  await until("!!document.querySelector('[data-testid=workspace-introduce-topology]')", 'empty IDE');
  await screenshot('ide');
  await navigate(`http://127.0.0.1:5190/workspaces/${session.workspace}`);
  await until(`location.pathname === '/orgs/${session.org}/workspaces/${session.workspace}'`, 'legacy redirect');
  await navigate(`http://127.0.0.1:5190/orgs/${session.org}/members`);
  await until("performance.getEntriesByType('resource').some(r=>r.name.includes('WorldMembersPage'))", 'management route chunk');
  await screenshot('members');
  await navigate(`http://127.0.0.1:5190/orgs/${session.org}/workspaces/00000000-0000-4000-8000-000000000059`);
  await until("document.querySelector('[role=alert]') && !document.querySelector('[data-testid=workspace-introduce-topology]')", 'missing Workspace error');
  await screenshot('missing');
  await call('Network.setBlockedURLs', { urls: [`*/api/v1/workspaces/${session.workspace}*`] });
  await navigate(ide);
  await until("[...document.querySelectorAll('[role=alert]')].some(r=>r.innerText.includes('fetch')) && !document.querySelector('[data-testid=workspace-introduce-topology]')", 'network failure distinct from empty IDE');
  await screenshot('network');
  await call('Network.setBlockedURLs', { urls: [] });
  await store(false);
  await navigate(ide);
  await until("location.pathname === '/403'", 'permission denial route');
  await screenshot('forbidden');
  if (exceptions.length) throw Error('Uncaught browser exceptions: ' + exceptions.join(', '));
  const evidence = { source_commit: execFileSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim(),
    baseline_commit: '5304459', measurements, login_reduction_percent: Math.round((1 - measurements[1].total_js_bytes / measurements[0].total_js_bytes) * 100),
    checks: ['cold_login_defers_ide_and_management', 'own_cleanup_receipt_after_org_deletion', 'empty_ide_usable', 'legacy_workspace_redirect',
      'management_route_loads_on_open', 'missing_workspace_has_error', 'network_failure_has_error', 'cross_org_permission_denied', 'no_uncaught_exceptions'] };
  fs.writeFileSync(outputPrefix + '.json', JSON.stringify(evidence, null, 2) + '\n');
  console.log(JSON.stringify(evidence));
} finally {
  socket.close();
  for (const server of servers) { server.closeAllConnections(); server.close(); }
}
