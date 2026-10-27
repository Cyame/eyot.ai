import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';

function fixture(script: string) {
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'eyot-migrate-'));
  fs.mkdirSync(path.join(root,'records'));
  fs.writeFileSync(path.join(root,'records/data.json'),JSON.stringify({old:1}));
  const spec={id:'test-upgrade',action:'prepare',attempt:1,steps:[{path:'records',script,verify:"const fs=require('fs');if(JSON.parse(fs.readFileSync('data.json')).value!==1)process.exit(1);"}]};
  const run=(action: string)=>{
    spec.action=action;const specFile=path.join(root,'spec.json');fs.writeFileSync(specFile,JSON.stringify(spec));
    return spawnSync(process.execPath,[path.resolve('src/migration-runner.mjs')],{env:{...process.env,EYOT_MIGRATION_SPEC:specFile,EYOT_MIGRATION_ROOT:root},encoding:'utf8'});
  };
  return {root,run,spec};
}
test('migration prepares without changing live data then commits idempotently',()=>{
 const {root,run}=fixture("const fs=require('fs');const old=JSON.parse(fs.readFileSync('data.json'));fs.writeFileSync('data.json',JSON.stringify({value:old.old}));");
 assert.equal(run('prepare').status,0);
 assert.deepEqual(JSON.parse(fs.readFileSync(path.join(root,'records/data.json'),'utf8')),{old:1});
 assert.equal(run('commit').status,0);
 assert.equal(run('commit').status,0);
 assert.deepEqual(JSON.parse(fs.readFileSync(path.join(root,'records/data.json'),'utf8')),{value:1});
 assert.ok(fs.existsSync(path.join(root,'.eyot-migrations/test-upgrade/original-1/data.json')));
});
test('migration cannot access outside staging and failure leaves originals untouched',()=>{
 const {root,run}=fixture("require('fs').writeFileSync('../escape','bad')");
 assert.notEqual(run('prepare').status,0);
 assert.deepEqual(JSON.parse(fs.readFileSync(path.join(root,'records/data.json'),'utf8')),{old:1});
 assert.notEqual(run('commit').status,0);
});
