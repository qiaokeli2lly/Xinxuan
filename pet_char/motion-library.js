'use strict';

// 用户导入的 VRMA 动作库。
//
// 与内置 motions/ 分开：BOOTH 等来源的动作可能禁止以“可提取状态”二次分发，
// 因此导入到 userData/motions，不写入 Git 仓库和便携安装包。
// 主进程只通过 /__user_motions__/ 前缀只读暴露该目录，并阻止路径穿越。

const fs = require('fs');
const path = require('path');

const USER_MOTIONS_PREFIX = '/__user_motions__/';
const CATEGORY_RE = /^[a-z0-9_-]{1,32}$/i;
const VRMA_FILE_RE = /\.vrma$/i;
const ID_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/i;

function createMotionLibrary({ getUserDataDir }) {
  function userDataDir() {
    const dir = getUserDataDir?.();
    if (!dir) throw new Error('userData 不可用');
    return dir;
  }

  function rootDir() {
    const dir = path.join(userDataDir(), 'motions');
    fs.mkdirSync(dir, { recursive: true });
    return dir;
  }

  function categoryDir(category = 'idle') {
    const name = CATEGORY_RE.test(category) ? category : 'idle';
    const dir = path.join(rootDir(), name);
    fs.mkdirSync(dir, { recursive: true });
    return dir;
  }

  function manifestFile(category = 'idle') {
    return path.join(categoryDir(category), 'manifest.json');
  }

  function readManifest(category = 'idle') {
    const file = manifestFile(category);
    try {
      const data = JSON.parse(fs.readFileSync(file, 'utf8'));
      return {
        version: data.version || 1,
        updatedAt: data.updatedAt || null,
        licenseNote: data.licenseNote || '',
        clips: Array.isArray(data.clips) ? data.clips : [],
      };
    } catch (_) {
      return { version: 1, updatedAt: null, licenseNote: '', clips: [] };
    }
  }

  function writeManifest(category, manifest) {
    const file = manifestFile(category);
    const payload = {
      ...manifest,
      version: 1,
      updatedAt: new Date().toISOString(),
    };
    const tmp = `${file}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify(payload, null, 2), 'utf8');
    fs.renameSync(tmp, file);
    return { file, manifest: payload };
  }

  function listClips(category = 'idle') {
    return readManifest(category).clips;
  }

  function resolveRequestPath(pathname) {
    if (!String(pathname || '').startsWith(USER_MOTIONS_PREFIX)) return null;

    let rel = '';
    try {
      rel = decodeURIComponent(String(pathname).slice(USER_MOTIONS_PREFIX.length));
    } catch (_) {
      return null;
    }

    rel = path.posix.normalize(rel.replace(/\\/g, '/'));
    if (!rel || rel.startsWith('../') || rel === '..' || path.posix.isAbsolute(rel)) {
      return null;
    }

    const root = rootDir();
    const full = path.resolve(root, rel);
    const relative = path.relative(root, full);
    if (relative.startsWith('..') || path.isAbsolute(relative)) return null;

    try {
      if (!fs.statSync(full).isFile()) return null;
    } catch (_) {
      return null;
    }
    return full;
  }

  function walkVrmaFiles(sourceDir, maxDepth = 4) {
    const result = [];
    const start = path.resolve(sourceDir);

    function walk(dir, depth) {
      if (depth < 0) return;
      let entries = [];
      try {
        entries = fs.readdirSync(dir, { withFileTypes: true });
      } catch (_) {
        return;
      }
      for (const entry of entries) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) {
          if (!entry.name.startsWith('.') && entry.name !== 'node_modules') {
            walk(full, depth - 1);
          }
        } else if (entry.isFile() && VRMA_FILE_RE.test(entry.name)) {
          result.push(full);
        }
      }
    }

    walk(start, maxDepth);
    return result.sort();
  }

  function safeFileStem(name) {
    return String(name || '')
      .replace(/\.vrma$/i, '')
      .replace(/[^a-z0-9._-]+/gi, '_')
      .slice(0, 100);
  }

  function importPack(options = {}) {
    const sourceDir = path.resolve(String(options.sourceDir || ''));
    const category = CATEGORY_RE.test(options.category) ? options.category : 'idle';
    const packId = ID_RE.test(options.packId) ? options.packId : 'local_pack';
    const packLabel = String(options.packLabel || packId).slice(0, 120);
    const source = options.source && typeof options.source === 'object' ? options.source : {};
    const clipMeta = options.clips && typeof options.clips === 'object' ? options.clips : {};
    const defaultAllowedTiers = Array.isArray(options.allowedTiers) && options.allowedTiers.length
      ? options.allowedTiers
      : ['vroid-native', 'vroid-derived'];

    let stat;
    try {
      stat = fs.statSync(sourceDir);
    } catch (_) {
      throw new Error(`源目录不存在: ${sourceDir}`);
    }
    if (!stat.isDirectory()) throw new Error(`源路径不是目录: ${sourceDir}`);

    const targetDir = categoryDir(category);
    const files = walkVrmaFiles(sourceDir);
    if (!files.length) throw new Error('没有找到 .vrma 文件');

    const imported = [];
    for (const file of files) {
      const originalStem = path.basename(file, '.vrma');
      const meta = clipMeta[originalStem]
        || clipMeta[originalStem.toLowerCase()]
        || {};
      const id = ID_RE.test(meta.id)
        ? meta.id
        : `${packId}_${safeFileStem(originalStem)}`.toLowerCase();
      const targetName = `${packId}_${safeFileStem(originalStem)}.vrma`;
      const targetPath = path.join(targetDir, targetName);
      fs.copyFileSync(file, targetPath);

      imported.push({
        id,
        file: targetName,
        label: String(meta.label || originalStem).slice(0, 80),
        duration: Number.isFinite(meta.duration) ? meta.duration : null,
        loop: Boolean(meta.loop),
        weight: Number.isFinite(meta.weight) ? meta.weight : 1,
        cooldownSeconds: Number.isFinite(meta.cooldownSeconds) ? meta.cooldownSeconds : 60,
        allowedTiers: Array.isArray(meta.allowedTiers) && meta.allowedTiers.length
          ? meta.allowedTiers
          : defaultAllowedTiers,
        allowedStems: Array.isArray(meta.allowedStems) ? meta.allowedStems : [],
        blockedStems: Array.isArray(meta.blockedStems) ? meta.blockedStems : [],
        trigger: meta.trigger || 'manual',
        tags: Array.isArray(meta.tags) ? meta.tags : [],
        idleEligible: Boolean(meta.idleEligible),
        idleWeight: Number.isFinite(meta.idleWeight) ? meta.idleWeight : undefined,
        idleCooldownSeconds: Number.isFinite(meta.idleCooldownSeconds)
          ? meta.idleCooldownSeconds
          : undefined,
        packId,
        packLabel,
        source: {
          name: source.name || packLabel,
          url: source.url || '',
          license: source.license || '',
          credit: source.credit || '',
          originalFile: path.basename(file),
        },
      });
    }

    // 保留其他动作包和手工条目；同 packId + id 的条目以本次导入覆盖。
    const manifest = readManifest(category);
    const others = manifest.clips.filter((clip) => clip?.packId !== packId);
    const byId = new Map();
    for (const clip of [...others, ...imported]) {
      if (ID_RE.test(String(clip.id)) && typeof clip.file === 'string') {
        byId.set(clip.id, clip);
      }
    }
    manifest.clips = [...byId.values()];
    if (!manifest.licenseNote && source.license) manifest.licenseNote = source.license;

    // 复制随包说明，便于离线保留授权文本。
    try {
      for (const entry of fs.readdirSync(sourceDir, { withFileTypes: true })) {
        if (entry.isFile() && /^readme/i.test(entry.name)) {
          fs.copyFileSync(
            path.join(sourceDir, entry.name),
            path.join(targetDir, `${packId}_${entry.name}`),
          );
        }
      }
    } catch (_) { /* README 复制失败不影响动作导入 */ }

    const written = writeManifest(category, manifest);
    return {
      ok: true,
      sourceDir,
      category,
      dir: targetDir,
      count: imported.length,
      ids: imported.map((clip) => clip.id),
      manifestFile: written.file,
    };
  }

  return {
    rootDir,
    categoryDir,
    readManifest,
    writeManifest,
    listClips,
    resolveRequestPath,
    importPack,
  };
}

module.exports = {
  createMotionLibrary,
  USER_MOTIONS_PREFIX,
};
