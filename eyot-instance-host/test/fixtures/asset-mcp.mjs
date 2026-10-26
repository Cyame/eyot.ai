import { Server } from '@modelcontextprotocol/sdk/server/index.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { ListToolsRequestSchema, CallToolRequestSchema } from '@modelcontextprotocol/sdk/types.js';
const server = new Server({name:'fixture',version:'1.0.0'},{capabilities:{tools:{}}});
server.setRequestHandler(ListToolsRequestSchema,async()=>({tools:[{name:'echo',inputSchema:{type:'object',properties:{value:{type:'string'}},required:['value']}}]}));
server.setRequestHandler(CallToolRequestSchema,async request=>({content:[{type:'text',text:String(request.params.arguments.value)}]}));
await server.connect(new StdioServerTransport());
