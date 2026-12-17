'use strict';

// 多源音乐库（主进程模块，不依赖 Electron，便于命令行直接测试）。
//
// 音乐来源：
//   1. 应用曲库：<userData>/music（内置 BGM 与历史导入，manifest.json 提供元数据）；
//   2. 外部文件夹：<userData>/music-sources.json 的 sources，或环境变量
//      PET_MUSIC_DIRS（Windows 用分号分隔）。例如直接引用 E:\music，不复制文件。
//
// 每首歌分配一个不含路径信息的稳定 id，播放时由 resolve(id) 反查真实文件，
// 避免把绝对路径暴露给渲染层，也防止通过 id/相对路径进行目录穿越。

const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const AUDIO_EXTS = new Set([
  '.mp3', '.wav', '.ogg', '.m4a', '.flac', '.aac', '.opus', '.webm',
]);

const MUSIC_MIME = {
  '.mp3': 'audio/mpeg',
  '.wav': 'audio/wav',
  '.ogg': 'audio/ogg',
  '.opus': 'audio/ogg',
  '.m4a': 'audio/mp4',
  '.flac': 'audio/flac',
  '.aac': 'audio/aac',
  '.webm': 'audio/webm',
};

const MAX_WALK_DEPTH = 12;

function shortHash(value, len = 10) {
  return crypto.createHash('sha1').update(String(value)).digest('hex').slice(0, len);
}

function sourceIdForDir(dir) {
  return `src-${shortHash(path.resolve(dir), 8)}`;
}

function createMusicLibrary(options = {}) {
  const userDataDir = options.userDataDir;
  if (!userDataDir) throw new Error('musicLibrary: userDataDir is required');

  const mainDir = path.join(userDataDir, 'music');
  const sourcesFile = path.join(userDataDir, 'music-sources.json');
  const envDirs = String(options.envDirs || '')
    .split(path.delimiter)
    .map((s) => s.trim())
    .filter(Boolean);

  // id -> { abs, rootDir, mime, size }；每次 list() 重建。
  let index = new Map();

  function ensureMainDir() {
    try { fs.mkdirSync(mainDir, { recursive: true }); } catch (_) { /* 忽略 */ }
  }

  function readManifest() {
    try {
      const data = JSON.parse(fs.readFileSync(path.join(mainDir, 'manifest.json'), 'utf8'));
      return Array.isArray(data.tracks) ? data.tracks : [];
    } catch (_) {
      return [];
    }
  }

  // 读取外部目录配置；兼容 {"dirs":[...]} 旧/简格式与字符串数组项。
  function readConfigDirs() {
    const out = [];
    try {
      const data = JSON.parse(fs.readFileSync(sourcesFile, 'utf8'));
      const raw = Array.isArray(data?.sources)
        ? data.sources
        : Array.isArray(data?.dirs)
          ? data.dirs
          : [];
      for (const item of raw) {
        if (typeof item === 'string') {
          out.push({ label: '', dir: item });
        } else if (item && typeof item.dir === 'string') {
          out.push({ label: String(item.label || ''), dir: item.dir });
        }
      }
    } catch (_) {
      // 无配置文件或解析失败：只用环境变量。
    }
    for (const dir of envDirs) out.push({ label: '', dir });
    return out;
  }

  // 返回去重后的全部音乐根目录；不存在的外部盘（如移动盘未挂载）也保留 exists=false，
  // 由 list() 跳过、由 /music/dir 展示状态。
  function listSources() {
    ensureMainDir();
    const seen = new Set([path.resolve(mainDir).toLowerCase()]);
    const roots = [{
      id: 'local',
      label: '应用曲库',
      dir: mainDir,
      builtin: true,
      exists: true,
    }];

    for (const { label, dir } of readConfigDirs()) {
      let abs;
      try { abs = path.resolve(dir); } catch (_) { continue; }
      const key = abs.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      let exists = false;
      try { exists = fs.existsSync(abs) && fs.statSync(abs).isDirectory(); } catch (_) {}
      roots.push({
        id: sourceIdForDir(abs),
        label: label || path.basename(abs) || abs,
        dir: abs,
        builtin: false,
        exists,
      });
    }
    return roots;
  }

  // 递归收集音频；用显式栈避免深层目录递归调用，跳过点文件与过深目录。
  function walk(rootDir) {
    const out = [];
    const stack = [{ abs: rootDir, rel: '', depth: 0 }];
    while (stack.length) {
      const cur = stack.pop();
      let entries;
      try {
        entries = fs.readdirSync(cur.abs, { withFileTypes: true });
      } catch (_) {
        continue;
      }
      for (const ent of entries) {
        if (ent.name.startsWith('.')) continue;
        const abs = path.join(cur.abs, ent.name);
        const rel = cur.rel ? `${cur.rel}/${ent.name}` : ent.name;
        if (ent.isDirectory()) {
          if (cur.depth + 1 <= MAX_WALK_DEPTH) {
            stack.push({ abs, rel, depth: cur.depth + 1 });
          }
        } else if (ent.isFile()
                   && AUDIO_EXTS.has(path.extname(ent.name).toLowerCase())) {
          let size = 0;
          try { size = fs.statSync(abs).size; } catch (_) {}
          out.push({ abs, rel, size });
        }
      }
    }
    return out;
  }

  function list() {
    ensureMainDir();
    const manifest = readManifest();
    const metaByBase = new Map(manifest.map((m) => [String(m.file || ''), m]));
    const nextIndex = new Map();
    const tracks = [];

    for (const root of listSources()) {
      if (!root.exists) continue;
      for (const file of walk(root.dir)) {
        const ext = path.extname(file.rel).toLowerCase();
        const base = path.basename(file.rel);
        const id = `${root.id}-${shortHash(file.rel)}`;
        // manifest 的 bpm/style 等元数据只作用于应用曲库内置文件。
        const meta = root.builtin ? (metaByBase.get(base) || {}) : {};
        const title = meta.title || base.slice(0, base.length - ext.length);

        tracks.push({
          id,
          // file 保留为唯一标识字段，兼容旧的选歌/去重逻辑；不再是可读文件名。
          file: id,
          title,
          style: meta.style || '',
          bpm: meta.bpm ?? null,
          source: root.id,
          sourceLabel: root.label,
          external: !root.builtin,
          size: file.size,
        });
        nextIndex.set(id, {
          abs: file.abs,
          rootDir: root.dir,
          mime: MUSIC_MIME[ext] || 'application/octet-stream',
          size: file.size,
        });
      }
    }

    index = nextIndex;
    return tracks;
  }

  // id -> 可安全读取的真实文件；校验 realpath 仍位于对应音乐根目录内。
  function resolve(id) {
    const key = String(id || '');
    let item = index.get(key);
    if (!item) {
      list();
      item = index.get(key);
    }
    if (!item) return null;

    try {
      const realRoot = fs.realpathSync(item.rootDir);
      const realFile = fs.realpathSync(item.abs);
      const rel = path.relative(realRoot, realFile);
      if (!rel || rel.startsWith('..') || path.isAbsolute(rel)) return null;
      const stat = fs.statSync(realFile);
      if (!stat.isFile()) return null;
      return { abs: realFile, mime: item.mime, size: stat.size };
    } catch (_) {
      return null;
    }
  }

  // 追加一个外部目录到配置（供未来“添加音乐文件夹”接口/命令复用）。
  function addSource(dir, label) {
    const abs = path.resolve(String(dir || ''));
    let stat;
    try { stat = fs.statSync(abs); } catch (_) {
      throw new Error(`目录不存在: ${abs}`);
    }
    if (!stat.isDirectory()) throw new Error(`不是目录: ${abs}`);

    let data = { version: 1, sources: [] };
    try {
      const parsed = JSON.parse(fs.readFileSync(sourcesFile, 'utf8'));
      if (Array.isArray(parsed.sources)) data = parsed;
      else if (Array.isArray(parsed.dirs)) {
        data = {
          version: 1,
          sources: parsed.dirs.map((d) => (typeof d === 'string' ? { dir: d } : d)),
        };
      }
    } catch (_) { /* 首次写入 */ }

    const duplicated = data.sources.some(
      (s) => s && path.resolve(s.dir || '').toLowerCase() === abs.toLowerCase(),
    );
    if (!duplicated) {
      data.sources.push({ label: label || path.basename(abs), dir: abs });
      fs.writeFileSync(sourcesFile, `${JSON.stringify(data, null, 2)}\n`, 'utf8');
    }
    return { id: sourceIdForDir(abs), label: label || path.basename(abs), dir: abs };
  }

  return { list, resolve, listSources, addSource, sourcesFile, mainDir };
}

module.exports = { createMusicLibrary, AUDIO_EXTS, MUSIC_MIME };
