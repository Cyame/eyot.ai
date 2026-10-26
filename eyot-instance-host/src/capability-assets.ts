/** Neutral asset materialization; pi layout is confined to this adapter module. */
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';

export type Asset = { name: string; type: 'skill'|'command'|'tool'|'mcp'|'lsp'; description: string;
  config: Record<string, any>; required_knowledge: string[] };
export type AssetBundle = { schema_version: number; assets: Asset[]; content_hash: string; configuration_hash?: string };

export function canonical(value: any): string {
  if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']';
  if (value && typeof value === 'object') return '{' + Object.keys(value).sort().map(k => JSON.stringify(k)+':'+canonical(value[k])).join(',') + '}';
  return JSON.stringify(value);
}
export function assetHash(bundle: AssetBundle): string {
  return createHash('sha256').update(canonical({ schema_version: bundle.schema_version, assets: bundle.assets })).digest('hex');
}
export function safePath(root: string, relative: string): string {
  if (!relative || path.isAbsolute(relative) || relative.includes('\\') || relative.split('/').some(p => !p || p === '..' || p.startsWith('.'))) {
    throw new Error('asset.path_invalid');
  }
  const target = path.resolve(root, relative);
  if (!target.startsWith(path.resolve(root)+path.sep)) throw new Error('asset.path_invalid');
  let current = root;
  for (const part of relative.split('/')) {
    current = path.join(current, part);
    if (fs.existsSync(current) && fs.lstatSync(current).isSymbolicLink()) throw new Error('asset.symlink');
  }
  return target;
}
export function materializeAssets(root: string, bundle: AssetBundle): string {
  if (bundle.schema_version !== 1 || bundle.content_hash !== assetHash(bundle)) throw new Error('asset.checksum_invalid');
  const directory = path.join(root, '.eyot', 'assets', bundle.content_hash);
  for (const relative of ['.eyot', '.eyot/assets', `.eyot/assets/${bundle.content_hash}`]) {
    const target = path.join(root, relative);
    if (fs.existsSync(target) && fs.lstatSync(target).isSymbolicLink()) throw new Error('asset.symlink');
    fs.mkdirSync(target, { recursive: true, mode: 0o700 });
  }
  for (const asset of bundle.assets) {
    if (!/^[a-z][a-z0-9-]{0,63}$/.test(asset.name)) throw new Error('asset.name_invalid');
    const assetDir = safePath(directory, asset.name);
    fs.mkdirSync(assetDir, { recursive: true });
    for (const [relative, content] of Object.entries(asset.config.files || {})) {
      const destination = safePath(assetDir, relative);
      if (typeof content !== 'string') throw new Error('asset.resource_invalid');
      fs.mkdirSync(path.dirname(destination), { recursive: true });
      fs.writeFileSync(destination, content, { mode: 0o600 });
    }
    if (asset.type === 'skill') {
      if (typeof asset.config.body !== 'string') throw new Error('asset.skill_invalid');
      const description = JSON.stringify(asset.description || asset.name);
      fs.writeFileSync(path.join(assetDir, 'SKILL.md'), `---\nname: ${asset.name}\ndescription: ${description}\n---\n\n${asset.config.body}\n`);
    }
  }
  fs.writeFileSync(path.join(directory, 'bundle.json'), JSON.stringify(bundle));
  return directory;
}
