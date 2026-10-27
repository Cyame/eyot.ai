/** Isolated Job entry point. Children have Node filesystem permissions and no pod egress. */
import fs from 'node:fs';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';

const spec = JSON.parse(fs.readFileSync(process.env.EYOT_MIGRATION_SPEC || '/migration/spec.json','utf8'));
const root = fs.realpathSync(process.env.EYOT_MIGRATION_ROOT || '/volume');
const validate = relative => {
  if (typeof relative !== 'string' || !relative || relative.startsWith('/') || relative.includes('\\') ||
      relative.split('/').some(p => !p || p.startsWith('.'))) throw Error('migration.path_invalid');
  let current = root;
  for (const part of relative.split('/')) {
    current = path.join(current, part);
    if (fs.existsSync(current) && fs.lstatSync(current).isSymbolicLink()) throw Error('migration.symlink');
  }
  return current;
};
function atomic(file,value) {
  const fd=fs.openSync(file+'.tmp','w',0o600);
  try {fs.writeFileSync(fd,JSON.stringify(value));fs.fsyncSync(fd);} finally {fs.closeSync(fd);}
  fs.renameSync(file+'.tmp',file);
  const directory=fs.openSync(path.dirname(file),'r');try{fs.fsyncSync(directory);}finally{fs.closeSync(directory);}
}
function scan(directory) {
  for(const entry of fs.readdirSync(directory,{withFileTypes:true})) {
    if(entry.isSymbolicLink() || (!entry.isFile()&&!entry.isDirectory())) throw Error('migration.special_file');
    const target=path.join(directory,entry.name);
    if(entry.isDirectory()) scan(target);
    else {const fd=fs.openSync(target,'r');try{fs.fsyncSync(fd);}finally{fs.closeSync(fd);}}
  }
}
const parent=path.join(root,'.eyot-migrations');
if(fs.existsSync(parent)&&fs.lstatSync(parent).isSymbolicLink()) throw Error('migration.symlink');
fs.mkdirSync(parent,{recursive:true,mode:0o700});
const directory=path.join(parent,spec.id);
fs.mkdirSync(directory,{recursive:true,mode:0o700});
const marker=path.join(directory,'state.json');
const digest=createHash('sha256').update(JSON.stringify(spec.steps)).digest('hex');
let state=fs.existsSync(marker)?JSON.parse(fs.readFileSync(marker,'utf8')):{digest,prepared:false,committed:[]};
if(state.digest!==digest) throw Error('migration.plan_changed');
const groups=new Map();
for(const step of spec.steps) {
  validate(step.path);
  if(!groups.has(step.path)) groups.set(step.path,[]);
  groups.get(step.path).push(step);
}
if(spec.action==='prepare'&&!state.prepared) {
  // A retry starts a fresh attempt directory; incomplete attempts are retained.
  const attempt=path.join(directory,`attempt-${spec.attempt}`);
  if(fs.existsSync(attempt)) throw Error('migration.attempt_incomplete');
  fs.mkdirSync(attempt);
  let index=0;
  const prepared=[];
  for(const [relative,steps] of groups) {
    const original=validate(relative), staged=path.join(attempt,String(index++));
    if(fs.existsSync(original)) {scan(original);fs.cpSync(original,staged,{recursive:true,errorOnExist:true});}
    else fs.mkdirSync(staged);
    for(const [n,step] of steps.entries()) for(const field of ['script','verify']) {
      const script=path.join(attempt,`${index}-${n}-${field}.cjs`);
      fs.writeFileSync(script,step[field],{mode:0o400});
      const guard=process.env.EYOT_MIGRATION_NETGUARD;
      if(process.env.EYOT_POD_MODE==='true'&&!guard)throw Error('migration.sandbox_required');
      const result=spawnSync(guard||process.execPath,[...(guard?[process.execPath]:[]),'--permission',`--allow-fs-read=${staged}`,`--allow-fs-read=${script}`,
        `--allow-fs-write=${staged}`,script],{cwd:staged,env:{PATH:process.env.PATH,LANG:'C.UTF-8'},timeout:600000,maxBuffer:65536});
      if(result.error||result.status!==0) throw Error(`migration.${field}_failed`);
    }
    scan(staged);prepared.push({relative,staged,backup:path.join(directory,`original-${index}`)});
  }
  state={...state,prepared:true,entries:prepared};atomic(marker,state);
}
if(spec.action==='commit') {
  if(!state.prepared) throw Error('migration.not_prepared');
  for(const entry of state.entries) {
    if(state.committed.includes(entry.relative))continue;
    const target=validate(entry.relative);
    fs.mkdirSync(path.dirname(target),{recursive:true});
    if(fs.existsSync(entry.staged)) {
      if(fs.existsSync(target)) {
        if(fs.existsSync(entry.backup))throw Error('migration.switch_conflict');
        fs.renameSync(target,entry.backup);
      }
      fs.renameSync(entry.staged,target);
    } else if(!fs.existsSync(target)) throw Error('migration.switch_missing');
    state.committed.push(entry.relative);atomic(marker,state);
  }
}
console.log(JSON.stringify({status:'complete',action:spec.action,digest}));
