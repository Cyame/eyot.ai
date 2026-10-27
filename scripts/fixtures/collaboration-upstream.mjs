// Controlled model; every requested tool executes in a real managed pi.
import http from 'node:http';
const requests = [], counts = new Map(), failed = new Set();
let released = false;
http.createServer(async (req, res) => {
  if (req.url === '/stats') { res.setHeader('content-type', 'application/json'); res.end(JSON.stringify({ requests })); return; }
  if (req.url === '/release') { released = true; res.end('ok'); return; }
  let raw = ''; for await (const chunk of req) raw += chunk;
  const body = JSON.parse(raw || '{}');
  const label = body.model?.split('-').at(-1);
  if (req.headers.authorization !== 'Bearer synthetic-dqa-key' || !['a', 'b'].includes(label)) {
    res.writeHead(403).end('invalid synthetic identity'); return;
  }
  let input, payload, lastIndex = 0;
  for (const [index, message] of body.messages.entries()) {
    const content = typeof message.content === 'string' ? message.content : (message.content || []).map(p => p.text || '').join('');
    for (const match of content.matchAll(/\[eyot_input:([a-f0-9-]+)\]\n([\s\S]*?)\n\[\/eyot_input\]/g)) {
      input = match[1]; payload = JSON.parse(match[2]); lastIndex = index;
    }
  }
  if (!input) { res.writeHead(422).end('missing task context'); return; }
  const number = (counts.get(input) || 0) + 1; counts.set(input, number);
  requests.push({ input, label, number, body });
  const text = payload.text || '';
  if (text.includes('DQA-HOLD')) while (!released) await new Promise(resolve => setTimeout(resolve, 40));
  const send = text.includes('DQA-SEND') || text.includes('DQA-NOTIFY');
  const receive = text.includes('DQA-RECEIVE');
  const observed = JSON.stringify(body.messages.slice(lastIndex));
  const failureKey = `${label}:${text}`;
  if (number === 1 && label === 'b' && text.includes('DQA-MEETING-FAIL') && !failed.has(failureKey)) {
    failed.add(failureKey); failed.add(input);
  }
  const blocked = observed.includes('passage_missing');
  let calls = [];
  if (number === 1) calls = receive ? [['hub_read', { refs: [{ scope: 'hub', path: 'shared/handoff-a.txt' }] }]] :
    [['hub_write', { scope: 'shared', path: send ? 'handoff-a.txt' : `result-${label}.txt`, content: send ? 'dqa-seed' : `dqa-real-${label}` }]];
  else if (number === 2) calls = send ? [['collab_send', { target_entity: 'qa-b', text: 'DQA-RECEIVE', tldr: 'Read the shared handoff',
    delivery_mode: text.includes('DQA-NOTIFY') ? 'notify' : 'wake', content_refs: [{ scope: 'hub', path: 'shared/handoff-a.txt' }] }]] :
    receive ? [['hub_write', { scope: 'shared', path: 'received-b.txt', content: 'dqa-seed-received' }]] :
      [['hub_read', { refs: [{ scope: 'hub', path: `shared/result-${label}.txt` }] }]];
  else if (number === 3) {
    const verified = send ? observed.includes('input_id') : observed.includes(receive ? 'dqa-seed' : `dqa-real-${label}`);
    calls = [['report_event', { outcome: blocked ? 'blocked' : failed.has(input) || !verified ? 'failed' : 'ok',
      tldr: `${label}: observed DQA result`, changes: [send ? 'requested peer delivery' : 'wrote shared result'],
      validation: verified ? [send ? 'peer input receipt returned' : 'read real shared bytes'] : [],
      blockers: blocked ? ['Passage rejected peer delivery'] : failed.has(input) ? ['Controlled participant failure'] : [],
      content_refs: [{ scope: 'hub', path: receive ? 'shared/received-b.txt' : send ? 'shared/handoff-a.txt' : `shared/result-${label}.txt` }] }]];
  }
  const tool_calls = calls.map(([name, args], index) => ({ index, id: `dqa_${input}_${number}_${index}`, type: 'function',
    function: { name, arguments: JSON.stringify(args) } }));
  res.writeHead(200, { 'content-type': 'text/event-stream' });
  for (const [delta, finish_reason] of [[{ role: 'assistant', ...(calls.length ? { tool_calls } : { content: `DQA ${label} finished` }) }, null],
    [{}, calls.length ? 'tool_calls' : 'stop']]) {
    res.write(`data: ${JSON.stringify({ id: 'dqa', object: 'chat.completion.chunk', created: 1, model: body.model,
      choices: [{ index: 0, delta, finish_reason }], usage: { prompt_tokens: 5, completion_tokens: 3, total_tokens: 8 } })}\n\n`);
  }
  res.end('data: [DONE]\n\n');
}).listen(8080, '0.0.0.0');
