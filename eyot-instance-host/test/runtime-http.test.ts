import assert from 'node:assert/strict';
import { once } from 'node:events';
import http from 'node:http';
import test from 'node:test';
import { createRuntimeApi } from '../src/runtime-http.js';

test('runtime tool errors retain neutral semantics without exposing raw messages or native codes', async () => {
  const server = http.createServer((request, response) => {
    assert.equal(request.headers['x-eyot-instance-id'], 'owned-instance');
    assert.equal(request.headers.authorization, 'Bearer synthetic-token');
    response.writeHead(409, { 'content-type': 'application/json' });
    response.end(JSON.stringify({ error_code: request.url?.endsWith('/neutral') ? 'runtime.passage_missing' : 'pi.abort',
      message: 'synthetic-private-key', details: { credential: 'synthetic-private-value' } }));
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const address = server.address();
  assert.ok(address && typeof address === 'object');
  try {
    const api = createRuntimeApi(`http://127.0.0.1:${address.port}`, 'owned-instance', 'synthetic-token');
    await assert.rejects(api('/neutral', {}), error => error instanceof Error && error.message === 'runtime.passage_missing');
    await assert.rejects(api('/native', {}), error => error instanceof Error && error.message === 'runtime.tool_http_409');
  } finally { await new Promise<void>(resolve => server.close(() => resolve())); }
});
