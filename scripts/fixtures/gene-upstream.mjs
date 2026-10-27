// Deterministic model for gene acceptance. Real pi executes every requested tool.
import http from 'node:http';
const requests = [], counts = new Map(), held = new Set();
let hold = false;
http.createServer(async (req,res) => {
  if(req.url === '/stats') {res.setHeader('content-type','application/json');res.end(JSON.stringify({requests,held:[...held]}));return;}
  if(req.url === '/hold') {hold=true;res.end('ok');return;}
  if(req.url === '/release') {hold=false;res.end('ok');return;}
  let raw='';for await(const chunk of req)raw+=chunk;
  const body=JSON.parse(raw||'{}');
  if(req.headers.authorization!=='Bearer synthetic-cqa-key'||body.model!=='cqa-model') {res.writeHead(403).end('invalid synthetic identity');return;}
  const serialized=JSON.stringify(body);
  const inputs=serialized.match(/eyot_input:[a-z0-9-]+/g)||[];
  const input=inputs.at(-1)||'unknown';
  const number=(counts.get(input)||0)+1;counts.set(input,number);
  requests.push({input,number,body});
  if(hold) {held.add(input);while(hold)await new Promise(resolve=>setTimeout(resolve,50));held.delete(input);}
  const skill=serialized.match(/\/data\/\.eyot\/assets\/[a-f0-9]{64}\/cqa-guide\/SKILL\.md/)?.[0];
  const calls=number===1 ? [
    ['cqa-tool',{value:'real-native-result'}],
    ['cqa-mcp__echo',{value:'real-mcp-result'}],
    ['cqa-lsp__query',{operation:'diagnostics',path:'AGENTS.md'}],
    ['cqa-lsp__query',{operation:'definition',path:'AGENTS.md'}],
    ['cqa-lsp__query',{operation:'references',path:'AGENTS.md'}],
    ...(skill?[['read',{path:skill}],['read',{path:skill.replace('SKILL.md','reference.txt')}]]:[]),
  ] : number===2 ? [
    ['memory_append',{kind:'lesson',key:'cqa-observed',content:'Real native, MCP, LSP and skill resource execution was observed.'}],
    ['report_event',{outcome:'ok',tldr:'CQA completed real asset calls',changes:['initialized shared records'],validation:['native, MCP and LSP results received','skill resource read']}],
  ] : [];
  res.writeHead(200,{'content-type':'text/event-stream'});
  const tool_calls=calls.map(([name,args],index)=>({index,id:`${input.replace(':','_')}_${number}_${index}`,type:'function',function:{name,arguments:JSON.stringify(args)}}));
  const send=(delta,finish_reason)=>res.write(`data: ${JSON.stringify({id:'cqa',object:'chat.completion.chunk',created:1,model:body.model,choices:[{index:0,delta,finish_reason}],usage:{prompt_tokens:5,completion_tokens:3,total_tokens:8}})}\n\n`);
  send({role:'assistant',...(calls.length?{tool_calls}:{content:'CQA real execution complete'})},null);
  send({},calls.length?'tool_calls':'stop');res.end('data: [DONE]\n\n');
}).listen(8080,'0.0.0.0');
