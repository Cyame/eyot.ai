import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { assetHash, materializeAssets, safePath, type Asset, type AssetBundle } from '../src/capability-assets.js';
import { registerAssets, runAssetTool } from '../src/asset-execution.js';

function temporary() { return fs.mkdtempSync(path.join(os.tmpdir(),'eyot-assets-')); }
function bundle(assets: Asset[]): AssetBundle {
  const result: AssetBundle = {schema_version:1,assets,content_hash:''}; result.content_hash=assetHash(result); return result;
}
const asset = (name: string, type: Asset['type'], config: any): Asset => ({name,type,config,description:name,required_knowledge:[]});
test('skill materialization verifies content, rejects traversal and retains resources',()=>{
 const root=temporary();const value=bundle([asset('guide','skill',{body:'Read references/guide.md',files:{'references/guide.md':'actual guide'}})]);
 const directory=materializeAssets(root,value);
 assert.equal(fs.readFileSync(path.join(directory,'guide/references/guide.md'),'utf8'),'actual guide');
 assert.match(fs.readFileSync(path.join(directory,'guide/SKILL.md'),'utf8'),/Read references/);
 assert.throws(()=>safePath(root,'../escape'));
 fs.symlinkSync(os.tmpdir(),path.join(root,'outside'));assert.throws(()=>safePath(root,'outside/file'));
 value.assets[0].config.body='tampered';assert.throws(()=>materializeAssets(root,value));
});
test('local tool sends structured stdin and handles cancellation',async()=>{
 const root=temporary();const tool=asset('echo','tool',{command:process.execPath,args:['-e',"process.stdin.on('data',d=>process.stdout.write(JSON.stringify({value:JSON.parse(d).value})))"],input_schema:{type:'object'}});
 assert.deepEqual(await runAssetTool(tool,root,root,{value:'real'}),{value:'real'});
 const hanging=asset('hang','tool',{command:process.execPath,args:['-e','setInterval(()=>{},1000)']});
 const controller=new AbortController();const result=runAssetTool(hanging,root,root,{},controller.signal);setTimeout(()=>controller.abort(),50);
 await assert.rejects(result,/asset.cancelled/);
});
test('MCP stdio and LSP queries use actual server processes',async()=>{
 const root=temporary();fs.writeFileSync(path.join(root,'test.ts'),'const x = 1');
 const data=bundle([
  asset('mcp','mcp',{command:process.execPath,args:[path.resolve('test/fixtures/asset-mcp.mjs')]}),
  asset('lsp','lsp',{command:process.execPath,args:[path.resolve('test/fixtures/asset-lsp.mjs')]}),
 ]);
 const dir=materializeAssets(root,data);const tools=new Map<string,any>();
 const close=await registerAssets({getAllTools:()=>[...tools.values()],registerTool:(tool:any)=>tools.set(tool.name,tool)},dir,root);
 try {
  const result=await tools.get('mcp__echo').execute('id',{value:'protocol works'});
  assert.match(result.content[0].text,/protocol works/);
  for(const operation of ['diagnostics','definition','references']){
   const response=await tools.get('lsp__query').execute('id',{operation,path:'test.ts'});
   assert.match(response.content[0].text,operation==='diagnostics'?/fixture diagnostic/:/test.ts/);
  }
  await assert.rejects(tools.get('lsp__query').execute('id',{operation:'diagnostics',path:'../outside'}));
 }finally{await close();}
});

test('Streamable HTTP MCP discovers and calls tools on a real endpoint',async()=>{
 const {createServer}=await import('node:http');
 const {Server}=await import('@modelcontextprotocol/sdk/server/index.js');
 const {StreamableHTTPServerTransport}=await import('@modelcontextprotocol/sdk/server/streamableHttp.js');
 const {ListToolsRequestSchema,CallToolRequestSchema}=await import('@modelcontextprotocol/sdk/types.js');
 const server=new Server({name:'http-fixture',version:'1.0.0'},{capabilities:{tools:{}}});
 server.setRequestHandler(ListToolsRequestSchema,async()=>({tools:[{name:'echo',inputSchema:{type:'object'}}]}));
 server.setRequestHandler(CallToolRequestSchema,async()=>({content:[{type:'text',text:'http protocol works'}]}));
 const transport=new StreamableHTTPServerTransport({sessionIdGenerator:()=>crypto.randomUUID(),enableJsonResponse:true});
 await server.connect(transport);
 const http=createServer((request,response)=>{void transport.handleRequest(request,response);});
 await new Promise<void>(resolve=>http.listen(0,'127.0.0.1',resolve));
 const root=temporary(), address=http.address() as {port:number};
 const dir=materializeAssets(root,bundle([asset('remote','mcp',{transport:'streamable-http',url:`http://127.0.0.1:${address.port}/mcp`})]));
 const tools=new Map<string,any>();let close: (()=>Promise<void>)|undefined;
 try{
  close=await registerAssets({getAllTools:()=>[...tools.values()],registerTool:(tool:any)=>tools.set(tool.name,tool)},dir,root);
  const result=await tools.get('remote__echo').execute('id',{});assert.match(result.content[0].text,/http protocol works/);
 }finally{await close?.();await server.close();http.closeAllConnections();await new Promise<void>(resolve=>http.close(()=>resolve()));}
});

test('missing dependencies and tool-name conflicts reject asset activation', async()=>{
 const root=temporary();
 const api={getAllTools:()=>[{name:'existing'}],registerTool:()=>{throw new Error('must not register')}};
 const missing=materializeAssets(root,bundle([asset('missing','tool',{command:path.join(root,'does-not-exist'),input_schema:{type:'object'}})]));
 await assert.rejects(registerAssets(api,missing,root),/asset.dependency_missing/);
 const conflict=materializeAssets(root,bundle([asset('existing','tool',{command:process.execPath,input_schema:{type:'object'}})]));
 await assert.rejects(registerAssets(api,conflict,root),/asset.tool_conflict/);
 const invalid=asset('invalid','tool',{command:process.execPath,args:['-e',"process.stdout.write('not JSON')"]});
 await assert.rejects(runAssetTool(invalid,root,root,{}),/asset.output_invalid/);
});
