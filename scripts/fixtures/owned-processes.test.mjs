// Run inside the built Linux Host image as PID 1, using node (not --test).
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {readFileSync, existsSync} from 'node:fs';
import {OwnedProcesses} from '/app/dist/owned-processes.js';
const marker='/tmp/detached-child.pid';
const source=`const {spawn}=require('child_process');
setTimeout(()=>{const child=spawn(process.execPath,['-e',"require('fs').writeFileSync('${marker}',String(process.pid));setInterval(()=>{},1000)"],{detached:true,stdio:'ignore'});child.unref();process.exit(0)},150);`;
const root=spawn(process.execPath,['-e',source],{detached:true,stdio:'ignore'});
const owned=new OwnedProcesses(root.pid);
try {
  const deadline=Date.now()+5000;
  while (!existsSync(marker) && Date.now()<deadline) await new Promise(r=>setTimeout(r,25));
  assert.ok(existsSync(marker),'detached child failed to start');
  const pid=Number(readFileSync(marker,'utf8'));
  assert.ok(owned.alive());
  owned.signal('SIGKILL');
  while (owned.alive() && Date.now()<deadline) await new Promise(r=>setTimeout(r,25));
  assert.equal(owned.alive(),false,'adopted detached tool survived interruption');
  try { assert.match(readFileSync(`/proc/${pid}/stat`,'utf8'), /\) [ZX] /); }
  catch(error) { if(error.code !== 'ENOENT') throw error; }
  console.log('PASS: detached double-forked tool stopped by PID 1 Host ownership tracking');
} finally { owned.signal('SIGKILL'); owned.close(); }
