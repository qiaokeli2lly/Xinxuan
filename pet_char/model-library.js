'use strict';

// 3D 形象（VRM/GLB）模型库。
//
// 模型来源有两个：
//   1. builtin：随程序打包的 pet_char/assets/vrm（只读，重新 pack 会被覆盖）；
//   2. user：用户数据目录下的 models/（自己导入的模型，重新安装不丢）。
//
// 当前激活选择写入用户数据目录 active-model.json；renderer 启动时请求的
// models.json 由主进程动态合并（见 buildRuntimeConfig），因此切换模型后
// 只需 reload 角色窗，不必改安装目录里的原始 models.json。
//
// 注意：不同模型的骨骼比例、点击碰撞体、弹簧骨参数可能不同。没有同名
// profile（profiles/<name>.json 或模型同目录 <name>.json）时使用默认身高，
// 点击区域/站姿可能需要后续单独校准。

const path = require('path');
const fs = require('fs');

const MODEL_EXTS = new Set(['.vrm', '.glb']);
const USER_MODELS_PREFIX = '/__user_models__/';
const DEFAULT_HEIGHT = 1.55;

function createModelLibrary({ root, getUserDataDir }) {
  const builtinDir = path.join(root, 'assets', 'vrm');
  const builtinProfileDir = path.join(root, 'profiles');
  const defaultConfigFile = path.join(root, 'models.json');

  function userDataDir() {
    const dir = getUserDataDir();
    if (!dir) throw new Error('userData 不可用');
    return dir;
  }

  let _userDir = '';
  function userDir() {
    if (_userDir) return _userDir;
    const dir = path.join(userDataDir(), 'models');
    try { fs.mkdirSync(dir, { recursive: true }); } catch (_) { /* 忽略 */ }
    _userDir = dir;
    return dir;
  }

  function activationFile() {
    return path.join(userDataDir(), 'active-model.json');
  }

  function isSafeModelFile(name) {
    const file = String(name || '');
    if (!file || file.includes('/') || file.includes('\\') || file.includes('..')) {
      return false;
    }
    if (file.startsWith('.') || file.length > 160) return false;
    return MODEL_EXTS.has(path.extname(file).toLowerCase());
  }

  function sourceDir(source) {
    if (source === 'builtin') return builtinDir;
    if (source === 'user') return userDir();
    return null;
  }

  function modelPath(source, file) {
    const dir = sourceDir(source);
    if (!dir || !isSafeModelFile(file)) return null;
    const full = path.join(dir, file);
    // 双保险：规范化后必须仍在来源目录内。
    const relative = path.relative(dir, full);
    if (relative.startsWith('..') || path.isAbsolute(relative)) return null;
    try {
      if (!fs.statSync(full).isFile()) return null;
    } catch (_) {
      return null;
    }
    return full;
  }

  function readDefaultConfig() {
    try {
      return JSON.parse(fs.readFileSync(defaultConfigFile, 'utf8'));
    } catch (_) {
      return {
        model: '../assets/vrm/placeholder.vrm',
        targetHeight: DEFAULT_HEIGHT,
      };
    }
  }

  function defaultSelection() {
    const cfg = readDefaultConfig();
    const base = String(cfg.model || '').split(/[\\/]/).pop() || 'redgirl.vrm';
    return { source: 'builtin', file: base };
  }

  function readActivation() {
    try {
      const data = JSON.parse(fs.readFileSync(activationFile(), 'utf8'));
      if (data && (data.source === 'builtin' || data.source === 'user')
        && isSafeModelFile(data.file)) {
        return { source: data.source, file: data.file };
      }
    } catch (_) {
      // 无激活文件或损坏时回落默认。
    }
    return null;
  }

  function writeActivation(source, file) {
    if (!sourceDir(source) || !isSafeModelFile(file)) {
      throw new Error('非法模型选择');
    }
    const payload = { source, file, updatedAt: new Date().toISOString() };
    const tmp = activationFile() + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify(payload, null, 2), 'utf8');
    fs.renameSync(tmp, activationFile());
    return payload;
  }

  function clearActivation() {
    try { fs.unlinkSync(activationFile()); } catch (_) { /* 本来就没有 */ }
  }

  function stemOf(file) {
    return path.basename(file, path.extname(file));
  }

  // 返回某模型可用的 profile 磁盘路径与它在 pet 协议下的 URL。
  function findProfile(source, file) {
    const stem = stemOf(file);
    const candidates = [];
    if (source === 'builtin') {
      candidates.push({
        fsPath: path.join(builtinProfileDir, `${stem}.json`),
        url: `/profiles/${encodeURIComponent(stem)}.json`,
      });
      candidates.push({
        fsPath: path.join(builtinDir, `${stem}.json`),
        url: `/assets/vrm/${encodeURIComponent(stem)}.json`,
      });
    } else {
      candidates.push({
        fsPath: path.join(userDir(), `${stem}.json`),
        url: `${USER_MODELS_PREFIX}${encodeURIComponent(`${stem}.json`)}`,
      });
    }
    return candidates.find((c) => {
      try { return fs.statSync(c.fsPath).isFile(); } catch (_) { return false; }
    }) || null;
  }

  function readProfileHeight(profileFsPath) {
    try {
      const data = JSON.parse(fs.readFileSync(profileFsPath, 'utf8'));
      const h = Number(data.targetHeight);
      if (Number.isFinite(h) && h > 0.5 && h < 3) return h;
    } catch (_) { /* 忽略损坏 profile */ }
    return DEFAULT_HEIGHT;
  }

  function modelUrl(source, file) {
    const enc = encodeURIComponent(file);
    if (source === 'user') return `${USER_MODELS_PREFIX}${enc}`;
    return `/assets/vrm/${enc}`;
  }

  function listModels() {
    const active = currentSelection();
    const entries = [];
    const scan = (source, dir) => {
      let files = [];
      try { files = fs.readdirSync(dir); } catch (_) { return; }
      for (const file of files) {
        if (!isSafeModelFile(file)) continue;
        // placeholder 是 renderer 加载失败时的兜底模型，不作为可切换形象展示。
        if (file.toLowerCase() === 'placeholder.vrm') continue;
        const full = path.join(dir, file);
        let sizeMB = 0;
        try { sizeMB = Math.round(fs.statSync(full).size / 1048576 * 10) / 10; } catch (_) {}
        const profile = findProfile(source, file);
        entries.push({
          id: `${source}/${file}`,
          source,
          file,
          name: stemOf(file),
          ext: path.extname(file).slice(1).toLowerCase(),
          sizeMB,
          calibrated: Boolean(profile),
          active: active.source === source && active.file === file,
        });
      }
    };
    scan('builtin', builtinDir);
    scan('user', userDir());
    // 当前选中排最前，其次“我的模型”，再按名称。
    entries.sort((a, b) => {
      if (a.active !== b.active) return a.active ? -1 : 1;
      if (a.source !== b.source) return a.source === 'user' ? -1 : 1;
      return a.name.localeCompare(b.name, 'zh-Hans-CN');
    });
    return entries;
  }

  function currentSelection() {
    const activation = readActivation();
    if (activation && modelPath(activation.source, activation.file)) {
      return activation;
    }
    const fallback = defaultSelection();
    if (modelPath(fallback.source, fallback.file)) return fallback;
    // 默认文件也缺失时，仍返回默认描述，renderer 会走自己的 placeholder 兜底。
    return fallback;
  }

  // 给 renderer 的动态 models.json：默认选择直接透传原始文件，保持历史相对路径；
  // 切换到其他模型时生成绝对 pet URL 与 profile URL。
  function buildRuntimeConfig() {
    const base = readDefaultConfig();
    const selection = currentSelection();
    const def = defaultSelection();
    const isDefault = selection.source === def.source && selection.file === def.file;

    if (isDefault && !readActivation()) {
      return base;
    }

    const full = modelPath(selection.source, selection.file);
    if (!full) return base;

    const profile = findProfile(selection.source, selection.file);
    const targetHeight = profile
      ? readProfileHeight(profile.fsPath)
      : DEFAULT_HEIGHT;

    const config = {
      ...base,
      model: modelUrl(selection.source, selection.file),
      targetHeight,
      source: selection.source,
      modelName: stemOf(selection.file),
    };
    if (profile) {
      config.profile = profile.url;
    } else {
      delete config.profile;
      config.profileData = {};
    }
    return config;
  }

  // 选择接口的统一校验入口。
  function resolveForSelect(source, file) {
    if (source !== 'builtin' && source !== 'user') {
      return { ok: false, error: 'bad_source' };
    }
    if (!isSafeModelFile(file)) {
      return { ok: false, error: 'bad_file', hint: '只允许 .vrm/.glb 文件名' };
    }
    const full = modelPath(source, file);
    if (!full) {
      return { ok: false, error: 'not_found', file };
    }
    const profile = findProfile(source, file);
    return {
      ok: true,
      source,
      file,
      name: stemOf(file),
      calibrated: Boolean(profile),
      targetHeight: profile ? readProfileHeight(profile.fsPath) : DEFAULT_HEIGHT,
    };
  }

  // pet 协议访问 /__user_models__/<file> 时的安全磁盘映射。
  function resolveUserRequestPath(pathname) {
    const raw = String(pathname || '');
    if (!raw.startsWith(USER_MODELS_PREFIX)) return null;
    let file = raw.slice(USER_MODELS_PREFIX.length);
    try { file = decodeURIComponent(file); } catch (_) { return null; }
    // 只取文件名，忽略任何子路径，彻底杜绝穿越。
    file = path.basename(file);
    if (!isSafeModelFile(file) && path.extname(file).toLowerCase() !== '.json') {
      return null;
    }
    if (path.extname(file).toLowerCase() === '.json') {
      const full = path.join(userDir(), file);
      const rel = path.relative(userDir(), full);
      if (rel.startsWith('..') || path.isAbsolute(rel)) return null;
      try { return fs.statSync(full).isFile() ? full : null; } catch (_) { return null; }
    }
    return modelPath('user', file);
  }

  return {
    userDir,
    builtinDir,
    listModels,
    currentSelection,
    buildRuntimeConfig,
    resolveForSelect,
    writeActivation,
    clearActivation,
    resolveUserRequestPath,
  };
}

module.exports = {
  createModelLibrary,
  MODEL_EXTS,
  USER_MODELS_PREFIX,
  DEFAULT_HEIGHT,
};
