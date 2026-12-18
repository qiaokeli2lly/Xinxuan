// 便携版打包：复制 Electron 运行时，把 app 放进 resources/app。
// 不依赖 electron-builder / NSIS，零网络、零安装器，双击 exe 即可运行。
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const DIST = path.join(ROOT, 'dist');
const OUT = path.join(DIST, 'XinxuanPetChar');
const ELECTRON_DIST = path.dirname(require('electron'));

const APP_FILES = ['main.js', 'model-library.js', 'motion-library.js', 'music-library.js', 'preload.js', 'renderer', 'profiles', 'motion-presets', 'assets', 'models.json', 'package.json', 'music', 'motions'];

// 便携版只带 models.json 指向的当前模型 + placeholder，避免把 maid/modelone 等
// 未使用模型一起塞进 200MB+ 的包里。源文件仍保留在 assets/vrm/，方便随时切换。
const modelConfig = JSON.parse(fs.readFileSync(path.join(ROOT, 'models.json'), 'utf8'));
const keepVrm = new Set([
  path.basename((modelConfig.model || '').replace(/\\/g, '/')),
  'placeholder.vrm',
].filter(Boolean));

function copy(src, dest) {
  fs.cpSync(src, dest, { recursive: true, force: true });
}

function copyAssets(src, dest) {
  fs.cpSync(src, dest, {
    recursive: true,
    force: true,
    filter: (source) => {
      const ext = path.extname(source).toLowerCase();
      if (ext === '.vrm') return keepVrm.has(path.basename(source));
      // .xroid 是早期实验模型，和当前 VRM 管线无关；不打包。
      if (ext === '.xroid') return false;
      return true;
    },
  });
}

// Windows 下刚结束角色窗进程时，文件句柄/杀软扫描可能短暂占用 dist，
// 直接 rmSync 偶发 ENOTEMPTY/EBUSY/EPERM；按递增等待重试。
function rmWithRetry(target, retries = 6) {
  for (let i = 0; i < retries; i++) {
    try {
      fs.rmSync(target, { recursive: true, force: true });
      return;
    } catch (err) {
      if (i === retries - 1) throw err;
      const waitMs = 800 * (i + 1);
      console.warn(`[pack] 删除旧产物失败（${err.code || err.message}），${waitMs}ms 后重试…`);
      const sleep = new Int32Array(new SharedArrayBuffer(4));
      Atomics.wait(sleep, 0, 0, waitMs);
    }
  }
}

rmWithRetry(OUT);
fs.mkdirSync(OUT, { recursive: true });
copy(ELECTRON_DIST, OUT);

const defaultApp = path.join(OUT, 'resources', 'default_app.asar');
if (fs.existsSync(defaultApp)) fs.rmSync(defaultApp, { force: true });

const appDir = path.join(OUT, 'resources', 'app');
fs.mkdirSync(appDir, { recursive: true });
for (const name of APP_FILES) {
  const src = path.join(ROOT, name);
  if (!fs.existsSync(src)) continue;
  const dest = path.join(appDir, name);
  if (name === 'assets') {
    copyAssets(src, dest);
  } else {
    copy(src, dest);
  }
}

// 打包后自检：main.js 里的每个相对 require 都必须能在 appDir 解析到，
// 避免“打包成功但启动即 MODULE_NOT_FOUND”。
function verifyLocalRequires() {
  const mainSrc = fs.readFileSync(path.join(ROOT, 'main.js'), 'utf8');
  const specs = [...mainSrc.matchAll(/require\(\s*['"](\.[^'"]+)['"]\s*\)/g)].map((m) => m[1]);
  const missing = [];
  for (const spec of specs) {
    const base = path.join(appDir, spec);
    const candidates = [base, `${base}.js`, `${base}.json`, path.join(base, 'index.js')];
    if (!candidates.some((p) => fs.existsSync(p))) missing.push(spec);
  }
  if (missing.length) {
    throw new Error(`[pack] 以下本地模块未打进 resources/app: ${missing.join(', ')}`);
  }
  console.log(`[pack] local require check ok (${specs.length} modules)`);
}
verifyLocalRequires();

// 便携版只需要 main 入口，去掉开发脚本和打包配置，避免误触发。
const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
const appPkg = {
  name: pkg.name,
  version: pkg.version,
  private: true,
  description: pkg.description,
  main: 'main.js',
};
fs.writeFileSync(path.join(appDir, 'package.json'), JSON.stringify(appPkg, null, 2));

const exe = path.join(OUT, 'electron.exe');
if (fs.existsSync(exe)) {
  fs.renameSync(exe, path.join(OUT, 'XinxuanPetChar.exe'));
}

console.log(`[pack] portable app: ${OUT}`);
console.log('[pack] run: XinxuanPetChar.exe');
