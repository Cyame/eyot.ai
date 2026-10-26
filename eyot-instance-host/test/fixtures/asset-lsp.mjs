let buffer=Buffer.alloc(0);
const send=value=>{const body=JSON.stringify({jsonrpc:'2.0',...value});process.stdout.write(`Content-Length: ${Buffer.byteLength(body)}\r\n\r\n${body}`);};
process.stdin.on('data',data=>{
 buffer=Buffer.concat([buffer,data]);
 for(;;){
  const end=buffer.indexOf('\r\n\r\n');if(end<0)return;
  const len=Number(/Content-Length:\s*(\d+)/i.exec(buffer.subarray(0,end).toString())?.[1]);
  if(buffer.length<end+4+len)return;
  const msg=JSON.parse(buffer.subarray(end+4,end+4+len).toString());buffer=buffer.subarray(end+4+len);
  if(msg.id===undefined)continue;
  if(msg.method==='initialize')send({id:msg.id,result:{capabilities:{diagnosticProvider:{},definitionProvider:true,referencesProvider:true}}});
  else if(msg.method==='textDocument/diagnostic')send({id:msg.id,result:{kind:'full',items:[{message:'fixture diagnostic',severity:1,range:{start:{line:0,character:0},end:{line:0,character:1}}}]}});
  else send({id:msg.id,result:[{uri:msg.params.textDocument.uri,range:{start:{line:0,character:0},end:{line:0,character:1}}}]});
 }
});
