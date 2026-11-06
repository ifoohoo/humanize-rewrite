#!/usr/bin/env node
import { readFile, realpath, stat, lstat } from 'node:fs/promises';
import { dirname, resolve, relative, isAbsolute } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { parseDocument } from 'yaml';
import { buildEffectiveIndex, resolveEntry } from 'agent-method-registry';

const packageRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../../..');

async function readData(path) {
  const document = parseDocument(await readFile(path, 'utf8'), { uniqueKeys: true });
  if (document.errors.length) throw new Error(document.errors.map(error => error.message).join('\n'));
  return document.toJS();
}

export async function resolveHumanize({ projectRoot, host = 'codex', catalogPath, overlayPath, providerRoot = packageRoot } = {}) {
  if (!projectRoot) throw new Error('projectRoot is required');
  if (!['codex', 'claude-code'].includes(host)) throw new Error('Registry supports codex and claude-code hosts; this host has not been verified');
  const root = await realpath(projectRoot);
  const catalog = await readData(catalogPath ?? fileURLToPath(new URL('../registry/catalog.json', import.meta.url)));
  const overlay = overlayPath ? resolve(root, overlayPath) : resolve(root, 'agent-methods.yaml');
  let hasOverlay = true;
  try { await lstat(overlay); }
  catch (error) {
    if (overlayPath || error.code !== 'ENOENT') throw error;
    hasOverlay = false;
  }
  // A present but broken symlink, or a file removed after this check, must fail.
  const project = hasOverlay ? await readData(overlay) : undefined;
  const built = buildEffectiveIndex({ catalogs: [catalog], ...(project === undefined ? {} : { project }) });
  if (!built.ok) return built;
  const resolved = resolveEntry({ index: built.index, ref: 'humanize-rewrite', host,
    pluginRoots: { 'humanize-rewrite': [providerRoot] }, projectRoots: [root], strictProvider: true });
  if (!resolved.ok) return resolved;
  const entry = resolved.data.entry;
  const selectedRoot = entry.provider.scope === 'project' ? root : await realpath(providerRoot);
  const skillPath = await realpath(resolve(selectedRoot, entry.provider.skill, 'SKILL.md'));
  // Project overrides may intentionally be symlinks to an installed provider.
  // They must nevertheless be declared by a project-local relative path.
  const declared = entry.provider.skill;
  const rel = relative(selectedRoot, resolve(selectedRoot, declared));
  if (isAbsolute(declared) || rel === '..' || rel.startsWith('../')) throw new Error('Provider skill must be declared inside its root; use an explicit project-local symlink for an external installation');
  if (!(await stat(skillPath)).isFile()) throw new Error('Resolved SKILL.md is not a regular file');
  if (skillPath === await realpath(resolve(packageRoot, 'skills/humanize-rewrite/SKILL.md'))) throw new Error('humanize-rewrite cannot resolve to its own dispatcher');
  return { ok: true, ref: 'humanize-rewrite', language: 'zh-CN', protocol: 'registry-v1',
    provider: entry.provider, skillPath, verification: resolved.data.verification,
    projectOverlay: project === undefined ? null : overlay, diagnostics: [] };
}

const invokedPath = process.argv[1] ? await realpath(process.argv[1]).catch(() => null) : null;
if (invokedPath === fileURLToPath(import.meta.url)) {
  try {
    const { values } = parseArgs({ options: {
      'project-root': { type: 'string' }, host: { type: 'string', default: 'codex' },
      catalog: { type: 'string' }, overlay: { type: 'string' }, 'provider-root': { type: 'string' },
    }, strict: true, allowPositionals: false });
    const result = await resolveHumanize({ projectRoot: values['project-root'], host: values.host,
      catalogPath: values.catalog, overlayPath: values.overlay, providerRoot: values['provider-root'] });
    process.stdout.write(`${JSON.stringify(result)}\n`);
    if (!result.ok) process.exitCode = 1;
  } catch (error) {
    process.stdout.write(`${JSON.stringify({ ok: false, diagnostics: [{ code: 'HUMANIZE_RESOLUTION_FAILED', message: error.message }] })}\n`);
    process.exitCode = 1;
  }
}
