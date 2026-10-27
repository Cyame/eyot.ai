/** Instance-bound HTTP transport; expose neutral codes, never raw error bodies. */
import http from 'node:http';
import https from 'node:https';

const PUBLIC_CODE = /^(runtime|collaboration|fornix|knowledge|internal|resource|auth|organization|entity|instance|workspace|scope|central_hub)\.[a-z][a-z0-9_.-]{0,79}$/;

export function createRuntimeApi(apiUrl: string, instanceId: string, proxyToken: string) {
  return async (path: string, body?: unknown): Promise<unknown> => {
    const url = new URL(`${apiUrl.replace(/\/$/, '')}/api/v1${path}`);
    const transport = url.protocol === 'https:' ? https : http;
    return new Promise((resolve, reject) => {
      const request = transport.request(url, { method: body === undefined ? 'GET' : 'POST', agent: false,
        headers: { 'Content-Type': 'application/json', 'X-Eyot-Instance-Id': instanceId,
          Authorization: `Bearer ${proxyToken}` } }, response => {
        let content = '';
        response.on('data', chunk => { content += chunk; if (content.length > 1048576) request.destroy(new Error('runtime.response_too_large')); });
        response.on('end', () => {
          if ((response.statusCode || 500) >= 400) {
            let code = `runtime.tool_http_${response.statusCode}`;
            try {
              const parsed = JSON.parse(content);
              if (typeof parsed.error_code === 'string' && PUBLIC_CODE.test(parsed.error_code)) code = parsed.error_code;
            } catch { /* Malformed upstream bodies stay private. */ }
            reject(new Error(code));
            return;
          }
          try { resolve(JSON.parse(content)); } catch { reject(new Error('runtime.response_invalid')); }
        });
      });
      request.setTimeout(15000, () => request.destroy(new Error('runtime.tool_timeout')));
      request.on('error', reject);
      request.end(body === undefined ? undefined : JSON.stringify(body));
    });
  };
}
