#!/usr/bin/env node
// @feature F-HR-001 @scenario S-001 S-002
// 解析当前项目选用的中文表达方法（humanize-rewrite），校验提供方入口并返回完整 SKILL.md 路径。
// 本脚本只读取目录与覆盖配置，不调用大模型，也不修改业务原稿。

import { readFile, realpath, stat, lstat } from 'node:fs/promises';
import { dirname, resolve, relative, isAbsolute } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { buildEffectiveIndex, resolveEntry } from 'agent-method-registry';

const packageRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../../..');
const CANONICAL_HOSTS = [
  'codex',
  'claude-code',
  'antigravity',
  'kimi',
  'qoder',
  'codebuddy',
  'workbuddy',
  'grok',
  'cursor',
  'deepseek-harness',
];
const HOST_ALIASES = Object.freeze({
  claude: 'claude-code',
  'antigravity-ide': 'antigravity',
  agy: 'antigravity',
  'kimi-code': 'kimi',
  dsh: 'deepseek-harness',
});
const SUPPORTED_HOSTS = [...CANONICAL_HOSTS, ...Object.keys(HOST_ALIASES)];
const FORBIDDEN_KEYS = new Set(['__proto__', 'constructor', 'prototype']);
const DEFAULT_OVERLAY_CANDIDATES = ['agent-methods.yaml', 'agent-methods.yml', 'agent-methods.json'];

function assertSafeKey(key, lineNo) {
  if (FORBIDDEN_KEYS.has(key)) {
    const prefix = lineNo ? `第 ${lineNo} 行` : '配置文件';
    throw new Error(`${prefix}禁止使用保留原型键 "${key}"`);
  }
}

function assertSafeObjectKeys(value) {
  if (value === null || typeof value !== 'object') return;
  if (Array.isArray(value)) {
    for (const item of value) assertSafeObjectKeys(item);
    return;
  }
  for (const key of Object.keys(value)) {
    assertSafeKey(key);
    assertSafeObjectKeys(value[key]);
  }
}

function extractSkillFrontmatterName(markdownText) {
  const match = /^\uFEFF?---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/.exec(markdownText);
  if (!match) return null;
  try {
    const parsed = parseFallbackData(match[1]);
    return parsed && typeof parsed === 'object' && typeof parsed.name === 'string'
      ? parsed.name.trim()
      : null;
  } catch {
    return null;
  }
}

function normalizeHostId(host) {
  if (typeof host !== 'string') return '';
  return Object.hasOwn(HOST_ALIASES, host) ? HOST_ALIASES[host] : host;
}

let externalParseDocument = null;
try {
  ({ parseDocument: externalParseDocument } = await import('yaml'));
} catch (error) {
  if (error?.code !== 'ERR_MODULE_NOT_FOUND') throw error;
}

// 检查 JSON 文本在同一对象层级是否出现重复键，避免静默覆盖配置项。
function assertUniqueJsonKeys(raw) {
  const stack = [];
  let inString = false;
  let escaped = false;
  let lastString = null;
  let expectingKey = false;

  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i];
    if (inString) {
      if (escaped) {
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === '"') {
        inString = false;
      }
      continue;
    }
    if (ch === '"') {
      let end = i + 1;
      let strEscaped = false;
      while (end < raw.length) {
        const cur = raw[end];
        if (strEscaped) strEscaped = false;
        else if (cur === '\\') strEscaped = true;
        else if (cur === '"') break;
        end += 1;
      }
      if (end < raw.length) {
        lastString = JSON.parse(raw.slice(i, end + 1));
        i = end;
      } else {
        inString = true;
      }
      continue;
    }
    if (ch === '{') {
      stack.push({ type: 'object', keys: new Set() });
      expectingKey = true;
      lastString = null;
    } else if (ch === '[') {
      stack.push({ type: 'array' });
      expectingKey = false;
      lastString = null;
    } else if (ch === '}' || ch === ']') {
      stack.pop();
      const top = stack[stack.length - 1];
      expectingKey = false;
      lastString = null;
      if (top?.type === 'object') expectingKey = false;
    } else if (ch === ':') {
      const top = stack[stack.length - 1];
      if (top?.type === 'object' && expectingKey && lastString !== null) {
        assertSafeKey(lastString);
        if (top.keys.has(lastString)) {
          throw new Error(`配置文件包含重复键 "${lastString}"；请删除重复声明`);
        }
        top.keys.add(lastString);
        expectingKey = false;
        lastString = null;
      }
    } else if (ch === ',') {
      const top = stack[stack.length - 1];
      if (top?.type === 'object') {
        expectingKey = true;
        lastString = null;
      }
    }
  }
}

function stripInlineComment(line) {
  let inSingle = false;
  let inDouble = false;
  let escaped = false;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (inDouble) {
      if (escaped) escaped = false;
      else if (ch === '\\') escaped = true;
      else if (ch === '"') inDouble = false;
      continue;
    }
    if (inSingle) {
      if (ch === "'") {
        if (line[i + 1] === "'") i += 1;
        else inSingle = false;
      }
      continue;
    }
    if (ch === '"') inDouble = true;
    else if (ch === "'") inSingle = true;
    else if (ch === '#' && (i === 0 || /\s/.test(line[i - 1]))) {
      return line.slice(0, i).trimEnd();
    }
  }
  if (inSingle || inDouble) throw new Error('YAML 引号未闭合；请检查配置项引号配对');
  return line.trimEnd();
}

function parseScalar(raw, lineNo) {
  const value = raw.trim();
  if (value === '[]') return [];
  if (value === '{}') return Object.create(null);
  if (value.startsWith('[') && value.endsWith(']')) {
    const inner = value.slice(1, -1).trim();
    if (!inner) return [];
    return inner.split(',').map(part => parseScalar(part, lineNo));
  }
  if (value.startsWith('"') && value.endsWith('"')) return JSON.parse(value);
  if (value.startsWith("'") && value.endsWith("'")) return value.slice(1, -1).replace(/''/g, "'");
  if (value === 'true') return true;
  if (value === 'false') return false;
  if (value === 'null' || value === '~') return null;
  if (/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/.test(value)) return Number(value);
  if (value.includes(': ') || value.startsWith('[') || value.startsWith('{')) {
    throw new Error(`第 ${lineNo} 行 YAML 值 "${value}" 格式无效；复杂字符请加引号`);
  }
  return value;
}

// 当运行环境未安装外部 yaml 包时，使用内置轻量解析器读取 catalog.json 与简单的 agent-methods.yaml。
function parseFallbackData(text) {
  const cleaned = text.replace(/^\uFEFF/, '');
  const trimmed = cleaned.trim();
  if (!trimmed) return null;
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    assertUniqueJsonKeys(trimmed);
    return JSON.parse(trimmed);
  }

  const lines = [];
  const rawLines = cleaned.split(/\r?\n/);
  for (let idx = 0; idx < rawLines.length; idx += 1) {
    const rawLine = rawLines[idx];
    const lineNo = idx + 1;
    if (/^\s*\t/.test(rawLine)) {
      throw new Error(`第 ${lineNo} 行使用了制表符（Tab）缩进；请改用空格缩进`);
    }
    const withoutComment = stripInlineComment(rawLine);
    if (!withoutComment.trim()) continue;
    const indent = withoutComment.match(/^ */)[0].length;
    lines.push({ indent, text: withoutComment.slice(indent), lineNo });
  }
  if (!lines.length) return null;

  let cursor = 0;
  function parseBlock(expectedIndent) {
    if (cursor >= lines.length) return null;
    if (lines[cursor].indent !== expectedIndent) {
      throw new Error(`第 ${lines[cursor].lineNo} 行缩进层级不一致；请核对上下级空格数`);
    }
    if (lines[cursor].text.startsWith('- ') || lines[cursor].text === '-') {
      const items = [];
      while (cursor < lines.length && lines[cursor].indent === expectedIndent) {
        const current = lines[cursor];
        if (!current.text.startsWith('- ') && current.text !== '-') {
          throw new Error(`第 ${current.lineNo} 行不能在同一缩进层级混写列表项与键值对`);
        }
        const rest = current.text.slice(1).trim();
        cursor += 1;
        if (!rest) {
          if (cursor < lines.length && lines[cursor].indent > expectedIndent) {
            items.push(parseBlock(lines[cursor].indent));
          } else {
            items.push(null);
          }
        } else if (/^[^"'\s][^:]*:(?:\s.*|$)/.test(rest)) {
          const colonIdx = rest.indexOf(':');
          const key = rest.slice(0, colonIdx).trim();
          assertSafeKey(key, current.lineNo);
          const valPart = rest.slice(colonIdx + 1).trim();
          const itemObj = Object.create(null);
          const seen = new Set([key]);
          if (valPart) {
            itemObj[key] = parseScalar(valPart, current.lineNo);
          } else if (cursor < lines.length && lines[cursor].indent > expectedIndent + 2) {
            itemObj[key] = parseBlock(lines[cursor].indent);
          } else {
            itemObj[key] = null;
          }
          if (cursor < lines.length && lines[cursor].indent > expectedIndent) {
            const extraIndent = lines[cursor].indent;
            const extra = parseMapping(extraIndent, seen);
            for (const [ek, ev] of Object.entries(extra)) {
              assertSafeKey(ek, current.lineNo);
              itemObj[ek] = ev;
            }
          }
          items.push(itemObj);
        } else {
          items.push(parseScalar(rest, current.lineNo));
        }
      }
      return items;
    }
    return parseMapping(expectedIndent, new Set());
  }

  function parseMapping(expectedIndent, seen) {
    const obj = Object.create(null);
    while (cursor < lines.length && lines[cursor].indent === expectedIndent) {
      const current = lines[cursor];
      if (current.text.startsWith('- ') || current.text === '-') {
        throw new Error(`第 ${current.lineNo} 行列表项缺少上级键名或缩进不足`);
      }
      const colonIdx = current.text.indexOf(':');
      if (colonIdx <= 0) {
        throw new Error(`第 ${current.lineNo} 行缺少冒号键值分隔符`);
      }
      const rawKey = current.text.slice(0, colonIdx).trim();
      const key = (rawKey.startsWith('"') && rawKey.endsWith('"')) || (rawKey.startsWith("'") && rawKey.endsWith("'"))
        ? String(parseScalar(rawKey, current.lineNo))
        : rawKey;
      assertSafeKey(key, current.lineNo);
      if (seen.has(key)) {
        throw new Error(`第 ${current.lineNo} 行包含重复键 "${key}"；请删除重复配置项`);
      }
      seen.add(key);
      const valPart = current.text.slice(colonIdx + 1).trim();
      cursor += 1;
      if (valPart) {
        obj[key] = parseScalar(valPart, current.lineNo);
      } else if (cursor < lines.length && lines[cursor].indent > expectedIndent) {
        obj[key] = parseBlock(lines[cursor].indent);
      } else {
        obj[key] = null;
      }
    }
    if (cursor < lines.length && lines[cursor].indent > expectedIndent) {
      throw new Error(`第 ${lines[cursor].lineNo} 行存在悬空缩进块；请检查上级配置项`);
    }
    return obj;
  }

  const result = parseBlock(lines[0].indent);
  if (cursor < lines.length) {
    throw new Error(`第 ${lines[cursor].lineNo} 行缩进回退到了根层级之外`);
  }
  return result;
}

async function readData(path) {
  const raw = await readFile(path, 'utf8');
  let parsed;
  if (externalParseDocument && process.env.HUMANIZE_FORCE_BUILTIN_YAML !== '1') {
    const document = externalParseDocument(raw, { uniqueKeys: true });
    if (document.errors.length) throw new Error(document.errors.map(error => error.message).join('\n'));
    parsed = document.toJS();
  } else {
    parsed = parseFallbackData(raw);
  }
  assertSafeObjectKeys(parsed);
  return parsed;
}

export async function resolveHumanize({ projectRoot, host = 'codex', catalogPath, overlayPath, providerRoot = packageRoot } = {}) {
  if (!projectRoot) {
    throw new Error('缺少 projectRoot 参数；请通过 --project-root 传入目标项目的根目录路径');
  }
  const normalizedHost = normalizeHostId(host);
  if (!CANONICAL_HOSTS.includes(normalizedHost)) {
    throw new Error(`不支持的宿主 "${host}"；请传入已支持的宿主名称：${SUPPORTED_HOSTS.join('、')}`);
  }
  const root = await realpath(projectRoot);
  const catalog = await readData(catalogPath ?? fileURLToPath(new URL('../registry/catalog.json', import.meta.url)));
  let overlay = null;
  let hasOverlay = false;
  if (overlayPath) {
    overlay = resolve(root, overlayPath);
    await lstat(overlay);
    hasOverlay = true;
  } else {
    const found = [];
    for (const candidateName of DEFAULT_OVERLAY_CANDIDATES) {
      const candidatePath = resolve(root, candidateName);
      try {
        await lstat(candidatePath);
        found.push(candidatePath);
      } catch (error) {
        if (error.code !== 'ENOENT') throw error;
      }
    }
    if (found.length > 1) {
      throw new Error(`项目根目录同时存在多个覆盖配置文件（${found.map(p => relative(root, p)).join('、')}）；请保留唯一一份或通过 --overlay 显式指定`);
    }
    if (found.length === 1) {
      overlay = found[0];
      hasOverlay = true;
    }
  }
  // 如果 agent-methods.* 是损坏的软链接或在检查后被移除，必须报错停止，不能当作未配置覆盖而回退默认方法。
  const project = hasOverlay ? await readData(overlay) : undefined;
  const built = buildEffectiveIndex({ catalogs: [catalog], ...(project === undefined ? {} : { project }) });
  if (!built.ok) return built;
  const resolved = resolveEntry({
    index: built.index,
    ref: 'humanize-rewrite',
    host: normalizedHost,
    pluginRoots: { 'humanize-rewrite': [providerRoot] },
    projectRoots: [root],
    strictProvider: true,
  });
  if (!resolved.ok) return resolved;
  const entry = resolved.data.entry;
  const selectedRoot = entry.provider.scope === 'project' ? root : await realpath(providerRoot);
  const skillPath = await realpath(resolve(selectedRoot, entry.provider.skill, 'SKILL.md'));
  // 项目覆盖允许通过项目内的相对路径软链接指向外部已安装技能，但声明字段本身不得越出根目录。
  const declared = entry.provider.skill;
  const rel = relative(selectedRoot, resolve(selectedRoot, declared));
  if (isAbsolute(declared) || rel === '..' || rel.startsWith('../')) {
    throw new Error('提供方技能路径必须声明在当前根目录内；如需引用外部已安装技能，请在项目内建立相对路径软链接');
  }
  if (!(await stat(skillPath)).isFile()) {
    throw new Error('解析到的 SKILL.md 不是普通文件；请检查技能目录与软链接目标是否完整');
  }
  const selfPaths = [await realpath(resolve(packageRoot, 'skills/humanize-rewrite/SKILL.md'))];
  const projectedSelf = resolve(packageRoot, '.agents/skills/humanize-rewrite/SKILL.md');
  try {
    selfPaths.push(await realpath(projectedSelf));
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
  const targetSkillName = extractSkillFrontmatterName(await readFile(skillPath, 'utf8'));
  if (selfPaths.includes(skillPath) || targetSkillName === 'humanize-rewrite') {
    throw new Error('humanize-rewrite 不能将自身共享入口设为提供方；请指向具体的中文编辑或重写技能');
  }
  return {
    ok: true,
    ref: 'humanize-rewrite',
    language: 'zh-CN',
    protocol: 'registry-v1',
    provider: entry.provider,
    skillPath,
    verification: resolved.data.verification,
    projectOverlay: project === undefined ? null : overlay,
    diagnostics: [],
  };
}

const invokedPath = process.argv[1] ? await realpath(process.argv[1]).catch(() => null) : null;
if (invokedPath === fileURLToPath(import.meta.url)) {
  const usage = [
    '用法: node scripts/resolve.mjs --project-root <项目根目录绝对或相对路径> [--host <宿主标识>] [--catalog <目录文件>] [--overlay <覆盖文件>] [--provider-root <包根目录>]',
    `支持宿主: ${SUPPORTED_HOSTS.join('、')}（默认 codex）`,
  ].join('\n');
  try {
    const { values } = parseArgs({
      options: {
        help: { type: 'boolean', short: 'h', default: false },
        'project-root': { type: 'string' },
        host: { type: 'string', default: 'codex' },
        catalog: { type: 'string' },
        overlay: { type: 'string' },
        'provider-root': { type: 'string' },
      },
      strict: true,
      allowPositionals: false,
    });
    if (values.help) {
      process.stdout.write(`${usage}\n`);
      process.exit(0);
    }
    const result = await resolveHumanize({
      projectRoot: values['project-root'],
      host: values.host,
      catalogPath: values.catalog,
      overlayPath: values.overlay,
      providerRoot: values['provider-root'],
    });
    process.stdout.write(`${JSON.stringify(result)}\n`);
    if (!result.ok) process.exitCode = 1;
  } catch (error) {
    process.stdout.write(`${JSON.stringify({ ok: false, diagnostics: [{ code: 'HUMANIZE_RESOLUTION_FAILED', message: error.message }] })}\n`);
    process.exitCode = 1;
  }
}
