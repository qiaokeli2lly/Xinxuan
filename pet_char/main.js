const {
  app,
  BrowserWindow,
  ipcMain,
  screen,
  Tray,
  Menu,
  dialog,
  globalShortcut,
  protocol,
  nativeImage,
  desktopCapturer,
  shell,
} = require('electron');
const path = require('path');
const fs = require('fs');
const http = require('http');
const BUILTIN_RECIPES = require('./renderer/actions.json');
const { createMusicLibrary } = require('./music-library');
const ACTION_RECIPES = { ...BUILTIN_RECIPES };
const BUILTIN_ACTION_IDS = new Set(Object.keys(BUILTIN_RECIPES));
const ACTION_IDS = new Set(Object.keys(ACTION_RECIPES));
const customActionIds = new Set();
const BACKEND_BASE = (process.env.PET_BACKEND_URL || 'http://127.0.0.1:8010').replace(/\/$/, '');
let customActionsLoaded = false;
let customLoadTimer = null;

const SMOKE = process.argv.includes('--smoke');
const SMOKE_ACTION = (process.argv.find((a) => a.startsWith('--smoke-action=')) || '').split('=')[1] || '';
const SMOKE_DELAY = Number((process.argv.find((a) => a.startsWith('--smoke-delay=')) || '').split('=')[1] || 500);
const DESKTOP_CAPTURE = process.argv.includes('--desktop-capture');
const ROOT = __dirname;
const { createModelLibrary, USER_MODELS_PREFIX } = require('./model-library');
const { createMotionLibrary, USER_MOTIONS_PREFIX } = require('./motion-library');
const modelLibrary = createModelLibrary({
  root: ROOT,
  getUserDataDir: () => app.getPath('userData'),
});
const motionLibrary = createMotionLibrary({
  getUserDataDir: () => app.getPath('userData'),
});
const WIN_W = 480;
const WIN_H = 720;

// ===== 人物缩放（窗口等比放大，相机垂直视野不变，因此不裁切、不影响脚 IK）=====
const ZOOM_MIN = 0.6;
const ZOOM_MAX = 1.6;
let zoom = 1;
let zoomSaveTimer = null;

function clampZoom(z) {
  const n = Number(z);
  return Number.isFinite(n) ? Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, n)) : 1;
}

// 小屏（如 1280x800 笔记本）上，720 高的基准窗几乎占满工作区，
// 必须按宽高里更紧的一侧等比收敛，否则宽高分别夹取会让比例失调。
function fitZoomForArea(area) {
  const margin = 16;
  return Math.min(
    (area.width - margin) / WIN_W,
    (area.height - margin) / WIN_H,
  );
}

function windowStateFile() {
  try {
    return path.join(app.getPath('userData'), 'window-state.json');
  } catch (_) {
    return path.join(ROOT, 'tmp-window-state.json');
  }
}

function loadZoom() {
  try {
    const raw = JSON.parse(fs.readFileSync(windowStateFile(), 'utf8'));
    zoom = clampZoom(raw && raw.zoom);
  } catch (_) {
    zoom = 1;
  }
  return zoom;
}

function saveZoomSoon() {
  if (zoomSaveTimer) clearTimeout(zoomSaveTimer);
  zoomSaveTimer = setTimeout(() => {
    try {
      fs.writeFileSync(windowStateFile(), JSON.stringify({ zoom }, null, 2));
    } catch (_) { /* 持久化失败不影响使用 */ }
  }, 400);
}

function applyZoom(next) {
  if (!win || win.isDestroyed()) return { ok: false, reason: 'no_window' };
  zoom = clampZoom(next);

  const b = win.getBounds();
  const area = screen.getDisplayMatching(b).workArea;
  // 等比收敛到当前屏幕可容纳范围，保持人物不拉伸、不被工作区裁切。
  zoom = Math.min(zoom, fitZoomForArea(area));
  const w = Math.round(WIN_W * zoom);
  const h = Math.round(WIN_H * zoom);

  // 锚定窗口右下角：桌宠默认站在屏幕右下角，缩放时像从脚下长大。
  const right = b.x + b.width;
  const bottom = b.y + b.height;
  let x = right - w;
  let y = bottom - h;
  x = Math.min(Math.max(x, area.x), area.x + area.width - w);
  y = Math.min(Math.max(y, area.y), area.y + area.height - h);

  if (w !== b.width || h !== b.height || x !== b.x || y !== b.y) {
    win.setBounds({ x, y, width: w, height: h });
  }
  saveZoomSoon();
  if (win && !win.isDestroyed()) {
    win.webContents.send('pet-zoom-changed', zoom);
  }
  return { ok: true, zoom, bounds: win.getBounds() };
}

protocol.registerSchemesAsPrivileged([
  {
    scheme: 'pet',
    privileges: {
      standard: true,
      secure: true,
      supportFetchAPI: true,
      corsEnabled: true,
      stream: true,
    },
  },
]);

let win = null;
let tray = null;
let dragTimer = null;
let dragStart = null;
let isQuitting = false;
let lastState = { emotion: 'calm', padP: 0, padA: 0 };
let mousePassthrough = true;
let modelReady = false;
const pendingActions = [];
const MAX_PENDING_ACTIONS = 16;

function flushPendingActions() {
  while (pendingActions.length) {
    const actionId = pendingActions.shift();
    if (win && !win.isDestroyed()) win.webContents.send('pet-action', actionId);
  }
}

function dispatchAction(actionId) {
  if (!actionId) return;
  if (!modelReady) {
    pendingActions.push(actionId);
    if (pendingActions.length > MAX_PENDING_ACTIONS) pendingActions.shift();
    return;
  }
  if (win && !win.isDestroyed()) win.webContents.send('pet-action', actionId);
}

// 切换形象后让 renderer 整体重载：先把 modelReady 置 false，重载期间到达的
// 动作会进入 pendingActions，等新模型 model-ready 后补发，避免动作丢失。
let modelReloadTimer = null;
function scheduleCharacterReload(delayMs = 450) {
  modelReady = false;
  if (modelReloadTimer) clearTimeout(modelReloadTimer);
  modelReloadTimer = setTimeout(() => {
    modelReloadTimer = null;
    try {
      if (win && !win.isDestroyed()) win.webContents.reload();
    } catch (err) {
      console.warn('[vrm] reload failed:', err?.message || err);
    }
  }, delayMs);
}

function validateRecipe(recipe) {
  if (!recipe || typeof recipe !== 'object') return 'recipe 不是对象';
  const id = String(recipe.motion_id || '');
  if (!/^custom_vrm_[a-z0-9_]+$/.test(id)) return 'motion_id 不合法';
  const duration = Number(recipe.duration);
  if (!Number.isFinite(duration) || duration < 0.3 || duration > 8) {
    return 'duration 不合法';
  }
  if (!Array.isArray(recipe.tracks) || recipe.tracks.length < 1 || recipe.tracks.length > 48) {
    return 'tracks 数量不合法';
  }
  let totalKeys = 0;
  for (const track of recipe.tracks) {
    if (!track || typeof track !== 'object') return 'track 不是对象';
    if (!/^[A-Za-z][A-Za-z0-9]+$/.test(String(track.bone || ''))) return 'bone 不合法';
    if (!['x', 'y', 'z'].includes(track.axis)) return 'axis 不合法';
    if (track.type && !['rotation', 'position'].includes(track.type)) return 'track type 不合法';
    if (!Array.isArray(track.times) || !Array.isArray(track.values)) return 'track 数组缺失';
    if (track.times.length < 2 || track.times.length > 32) return 'times 数量不合法';
    if (track.times.length !== track.values.length) return 'times/values 长度不一致';
    totalKeys += track.times.length;
    let previous = -1;
    for (const time of track.times) {
      if (!Number.isFinite(Number(time)) || Number(time) < 0) return 'time 不合法';
      if (Number(time) <= previous) return 'times 必须递增';
      previous = Number(time);
    }
    for (const value of track.values) {
      if (!Number.isFinite(Number(value))) return 'value 不合法';
    }
  }
  if (totalKeys > 512) return '关键帧总数过多';
  return null;
}

function installRecipe(recipe, { notify = true } = {}) {
  const error = validateRecipe(recipe);
  if (error) return { ok: false, error };
  const id = String(recipe.motion_id);
  if (BUILTIN_ACTION_IDS.has(id)) {
    return { ok: false, error: '不能覆盖内置动作' };
  }
  ACTION_RECIPES[id] = recipe;
  ACTION_IDS.add(id);
  customActionIds.add(id);
  if (notify && modelReady && win && !win.isDestroyed()) {
    win.webContents.send('pet-install-action', recipe);
  }
  return { ok: true, action_id: id };
}

function removeRecipe(actionId) {
  const id = String(actionId || '');
  if (!customActionIds.has(id)) {
    return { ok: false, error: '不是自定义动作' };
  }
  customActionIds.delete(id);
  ACTION_IDS.delete(id);
  delete ACTION_RECIPES[id];
  if (modelReady && win && !win.isDestroyed()) {
    win.webContents.send('pet-remove-action', id);
  }
  return { ok: true, action_id: id };
}

function sendAllCustomRecipes() {
  if (!win || win.isDestroyed()) return;
  for (const id of customActionIds) {
    win.webContents.send('pet-install-action', ACTION_RECIPES[id]);
  }
}

async function loadCustomActionsFromBackend() {
  try {
    const res = await fetch(`${BACKEND_BASE}/action/vrm_custom_list`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    let added = 0;
    for (const item of data.items || []) {
      if (installRecipe(item.recipe, { notify: true }).ok) added += 1;
    }
    customActionsLoaded = true;
    if (customLoadTimer) {
      clearInterval(customLoadTimer);
      customLoadTimer = null;
    }
    console.log(`[custom-actions] loaded=${added} total=${customActionIds.size}`);
  } catch (err) {
    console.warn('[custom-actions] backend not ready:', err.message || err);
    if (!customLoadTimer) {
      customLoadTimer = setInterval(loadCustomActionsFromBackend, 10000);
    }
  }
}

ipcMain.on('model-ready', () => {
  modelReady = true;
  sendAllCustomRecipes();
  flushPendingActions();
});

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8',
  '.vrm': 'model/gltf-binary',
  '.vrma': 'model/gltf-binary',
  '.glb': 'model/gltf-binary',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.mp3': 'audio/mpeg',
  '.wav': 'audio/wav',
  '.ogg': 'audio/ogg',
  '.m4a': 'audio/mp4',
  '.flac': 'audio/flac',
};

function servePetProtocol(request) {
  const url = new URL(request.url);

  // models.json 由激活选择动态合并，切换形象后 reload 即可生效，不改源文件。
  if (url.pathname === '/models.json') {
    try {
      const config = modelLibrary.buildRuntimeConfig();
      return new Response(JSON.stringify(config), {
        headers: { 'content-type': 'application/json; charset=utf-8' },
      });
    } catch (err) {
      console.warn('[vrm] runtime models.json failed:', err?.message || err);
      // 出错时回落下面的静态文件读取。
    }
  }

  // 用户导入的模型/同名 profile 位于 userData/models，映射到独立虚拟前缀，
  // 不允许通过 ../ 逃出该目录。
  if (url.pathname.startsWith(USER_MODELS_PREFIX)) {
    const userFile = modelLibrary.resolveUserRequestPath(url.pathname);
    if (!userFile) return new Response('forbidden', { status: 403 });
    try {
      const data = fs.readFileSync(userFile);
      const ext = path.extname(userFile).toLowerCase();
      return new Response(data, {
        headers: { 'content-type': MIME[ext] || 'application/octet-stream' },
      });
    } catch (_) {
      return new Response('not found', { status: 404 });
    }
  }

  // 用户导入的 VRMA 动作位于 userData/motions，同样禁止路径穿越。
  if (url.pathname.startsWith(USER_MOTIONS_PREFIX)) {
    const motionFile = motionLibrary.resolveRequestPath(url.pathname);
    if (!motionFile) return new Response('forbidden', { status: 403 });
    try {
      const data = fs.readFileSync(motionFile);
      const ext = path.extname(motionFile).toLowerCase();
      return new Response(data, {
        headers: {
          'content-type': MIME[ext] || 'application/octet-stream',
          'cache-control': 'no-cache',
        },
      });
    } catch (_) {
      return new Response('not found', { status: 404 });
    }
  }

  // 多源音乐库：/music-lib/<id> 由 music-library 反查真实文件（userData 或
  // E:\music 等外部目录），支持 Range；不把外部绝对路径交给静态文件服务。
  if (url.pathname.startsWith('/music-lib/')) {
    const musicId = decodeURIComponent(url.pathname.slice('/music-lib/'.length));
    const item = musicLib().resolve(musicId);
    if (!item) return new Response('not found', { status: 404 });

    let buffer;
    try {
      buffer = fs.readFileSync(item.abs);
    } catch (_) {
      return new Response('read error', { status: 500 });
    }

    const musicHeaders = {
      'content-type': item.mime,
      'accept-ranges': 'bytes',
      'cache-control': 'no-cache',
    };
    const range = request.headers.get('range');
    if (range) {
      const match = /bytes=(\d*)-(\d*)/.exec(range);
      let start = 0;
      let end = buffer.length - 1;
      if (match) {
        if (match[1] === '' && match[2] !== '') {
          const suffix = Number.parseInt(match[2], 10) || 0;
          start = Math.max(0, buffer.length - suffix);
        } else {
          start = Number.parseInt(match[1], 10) || 0;
          if (match[2]) end = Number.parseInt(match[2], 10);
        }
      }
      end = Math.min(end, buffer.length - 1);
      if (start > end || start >= buffer.length) {
        return new Response('range not satisfiable', {
          status: 416,
          headers: { 'content-range': `bytes */${buffer.length}` },
        });
      }
      return new Response(buffer.subarray(start, end + 1), {
        status: 206,
        headers: {
          ...musicHeaders,
          'content-range': `bytes ${start}-${end}/${buffer.length}`,
          'content-length': String(end - start + 1),
        },
      });
    }
    return new Response(buffer, {
      status: 200,
      headers: { ...musicHeaders, 'content-length': String(buffer.length) },
    });
  }

  const rel = decodeURIComponent(url.pathname).replace(/^\/+/, '');
  const filePath = path.join(ROOT, rel);
  const relative = path.relative(ROOT, filePath);
  if (relative.startsWith('..') || path.isAbsolute(relative)) {
    return new Response('forbidden', { status: 403 });
  }

  try {
    const data = fs.readFileSync(filePath);
    const mime = MIME[path.extname(filePath).toLowerCase()] || 'application/octet-stream';
    return new Response(data, { headers: { 'content-type': mime } });
  } catch (err) {
    return new Response(`not found: ${rel}`, { status: 404 });
  }
}

function ensureOnScreen() {
  if (!win || win.isDestroyed()) return;
  const b = win.getBounds();
  const area = screen.getDisplayMatching(b).workArea;
  const x = Math.min(Math.max(b.x, area.x), area.x + area.width - b.width);
  const y = Math.min(Math.max(b.y, area.y), area.y + area.height - b.height);
  if (x !== b.x || y !== b.y) {
    win.setBounds({ x, y, width: b.width, height: b.height });
  }
}

function createWindow() {
  loadZoom();
  const area = screen.getPrimaryDisplay().workArea;
  zoom = Math.min(zoom, fitZoomForArea(area));
  const initW = Math.round(WIN_W * zoom);
  const initH = Math.round(WIN_H * zoom);
  const x = area.x + area.width - initW - 24;
  const y = area.y + area.height - initH - 24;

  win = new BrowserWindow({
    width: initW,
    height: initH,
    x,
    y,
    frame: false,
    transparent: true,
    backgroundColor: '#00000000',
    hasShadow: false,
    resizable: false,
    maximizable: false,
    minimizable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    show: false,
    focusable: true,
    webPreferences: {
      preload: path.join(ROOT, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      // 窗口被隐藏/最小化时允许 Chromium 节流渲染与定时器；可见但失焦不算隐藏，
      // 动画照常。TTS 音频由 Web Audio 播放、状态由主进程轮询，均不依赖 rAF。
      backgroundThrottling: true,
      webSecurity: true,
      // TTS 音频由后端推送后自动播放，不需要每次用户点击窗口。
      autoplayPolicy: 'no-user-gesture-required',
    },
  });

  win.setAlwaysOnTop(true, 'screen-saver');
  win.setIgnoreMouseEvents(true, { forward: true });
  win.loadURL('pet://app/renderer/index.html');

  // 安全：角色窗只允许 pet:// 内部导航，拒绝任意新窗口/外部页面跳转。
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', (event, targetUrl) => {
    if (!String(targetUrl || '').startsWith('pet://')) event.preventDefault();
  });

  win.once('ready-to-show', () => {
    ensureOnScreen();
    setTimeout(ensureOnScreen, 800);
    if (SMOKE) win.show();
    else win.showInactive();
  });

  win.on('resize', () => ensureOnScreen());
  screen.on('display-metrics-changed', () => ensureOnScreen());

  win.on('close', (event) => {
    if (!isQuitting) {
      event.preventDefault();
      win.hide();
    }
  });

  win.webContents.on('console-message', (_event, level, message) => {
    console.log(`[renderer:${level}] ${message}`);
  });

  if (SMOKE) {
    let finished = false;
    const capture = async () => {
      if (finished) return;
      finished = true;
      try {
        if (SMOKE_ACTION) {
          await fetch(`http://127.0.0.1:8011/action?name=${encodeURIComponent(SMOKE_ACTION)}`);
          await new Promise((resolve) => setTimeout(resolve, SMOKE_DELAY));
        }
        const diag = await win.webContents.executeJavaScript(
          'JSON.stringify([window.pet.diagnose(20,20), window.pet.diagnose(240,300), window.pet.diagnose(240,220)])'
        );
        console.log(`[smoke] diag=${diag}`);
        const image = await win.webContents.capturePage();
        fs.writeFileSync(path.join(ROOT, 'smoke.png'), image.toPNG());
        console.log(`[smoke] screenshot saved: ${path.join(ROOT, 'smoke.png')}`);
      } catch (err) {
        console.error('[smoke] capture failed:', err);
      }
      isQuitting = true;
      app.quit();
    };

    ipcMain.once('model-ready', () => setTimeout(capture, 800));
    setTimeout(capture, 20000);
  }
}

async function captureDesktop() {
  try {
    const { width, height } = screen.getPrimaryDisplay().size;
    const sources = await desktopCapturer.getSources({
      types: ['screen'],
      thumbnailSize: { width, height },
    });
    if (sources[0]) {
      fs.writeFileSync(path.join(ROOT, 'desktop.png'), sources[0].thumbnail.toPNG());
      console.log(`[desktop] screenshot saved: ${path.join(ROOT, 'desktop.png')}`);
    }
  } catch (err) {
    console.error('[desktop] capture failed:', err);
  }
  isQuitting = true;
  app.quit();
}

function toggleVisible() {
  if (!win) return;
  if (win.isVisible()) win.hide();
  else win.showInactive();
}

function zoomMenuTemplate() {
  return [
    { label: '放大', click: () => applyZoom(zoom + 0.1) },
    { label: '缩小', click: () => applyZoom(zoom - 0.1) },
    { label: '恢复 100%', click: () => applyZoom(1) },
  ];
}

// 与聊天壳“退出整个桌宠”一致：二次确认后请后端统一结束 8010/8011、角色窗与
// 聊天壳（core/services/system_control.py，等价 stop_pet.bat）；后端未运行或
// 请求失败时，兜底只退出本角色窗，避免窗口残留。
async function quitWholePet() {
  if (!win || win.isDestroyed()) return;
  const choice = await dialog.showMessageBox(win, {
    type: 'question',
    buttons: ['取消', '全部退出'],
    defaultId: 1,
    cancelId: 0,
    title: '退出整个桌宠？',
    message: '会同时关闭 3D 角色、聊天窗和本地后端。',
    noLink: true,
  });
  if (choice.response !== 1) return;

  isQuitting = true;
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 1500);
    await fetch(`${BACKEND_BASE}/system/quit`, {
      method: 'POST',
      signal: controller.signal,
    });
    clearTimeout(timer);
  } catch (_) {
    // 后端不可达：直接走本进程退出兜底。
  }

  app.quit();
  // 正常情况下后端 detached 脚本约 0.5s 后强杀本进程；若 app.quit 被拦截或
  // 后端未杀到，900ms 后强制退出，保证右键退出一定生效。
  setTimeout(() => {
    try { app.exit(0); } catch (_) { /* 进程已在退出 */ }
  }, 900);
}

// 右键人物时的轻量菜单：缩放是窗口级能力，菜单入口比“必须精准停在人物上滚轮”更易发现。
function showPetContextMenu() {
  if (!win || win.isDestroyed()) return;
  const menu = Menu.buildFromTemplate([
    { label: '显示大小', submenu: zoomMenuTemplate() },
    { label: '复位视角（Alt+R）', click: () => win?.webContents.send('pet-reset-view') },
    { type: 'separator' },
    { label: '显示 / 隐藏', click: toggleVisible },
    { type: 'separator' },
    { label: '退出整个桌宠', click: () => { void quitWholePet(); } },
  ]);
  menu.popup({ window: win });
}

function createTray() {
  const iconPath = path.join(ROOT, 'assets', 'icon.png');
  if (!fs.existsSync(iconPath)) return;
  const image = nativeImage.createFromPath(iconPath);
  tray = new Tray(image);
  tray.setToolTip('玄宝桌宠 · 3D 角色窗');

  let autoStart = false;
  try {
    autoStart = app.getLoginItemSettings().openAtLogin;
  } catch (_) {}

  const menu = Menu.buildFromTemplate([
    { label: '显示 / 隐藏', click: toggleVisible },
    {
      label: '开机自启',
      type: 'checkbox',
      checked: autoStart,
      click: (item) => {
        try {
          app.setLoginItemSettings({ openAtLogin: item.checked });
        } catch (err) {
          console.warn('setLoginItemSettings failed:', err);
        }
      },
    },
    { type: 'separator' },
    { label: '显示大小', submenu: zoomMenuTemplate() },
    { type: 'separator' },
    {
      label: '退出',
      click: () => {
        isQuitting = true;
        app.quit();
      },
    },
  ]);
  tray.setContextMenu(menu);
  tray.on('click', toggleVisible);
}

function registerHotkey() {
  globalShortcut.register('CommandOrControl+Alt+X', toggleVisible);
}

function startStatePolling() {
  const poll = async () => {
    try {
      const res = await fetch('http://127.0.0.1:8010/state');
      if (!res.ok) return;
      const data = await res.json();
      const state = data.agent_state || {};
      const emotion = String(data.emotion || 'calm');
      const padP = Number(state.pad_p ?? state.padP ?? 0);
      const padA = Number(state.pad_a ?? state.padA ?? 0);
      lastState = { emotion, padP, padA };
      if (win && !win.isDestroyed()) win.webContents.send('pet-state', lastState);
    } catch (_) {
      // backend offline: keep idle
    }
  };
  poll();
  setInterval(poll, 5000);
}

// ---------------- 音乐：本地曲库 ----------------
// 免费/自制片段放 music/ 目录，manifest.json 记录标题与风格；用户也可以把自己的
// mp3 丢进去，下次启动会自动出现在曲库里。外部文件夹（如 E:\music）由
// music-library.js 读取 music-sources.json / PET_MUSIC_DIRS，直接引用、不复制。
let currentMusic = null;
let _musicLib = null;
function musicLib() {
  if (!_musicLib) {
    _musicLib = createMusicLibrary({
      userDataDir: app.getPath('userData'),
      envDirs: process.env.PET_MUSIC_DIRS || '',
    });
  }
  return _musicLib;
}

let _musicDir = '';
function musicDir() {
  if (_musicDir) return _musicDir;
  // 放到用户数据目录：重新打包/覆盖安装不会删掉用户导入的歌。
  const dir = path.join(app.getPath('userData'), 'music');
  try { fs.mkdirSync(dir, { recursive: true }); } catch (_) {}
  migrateLegacyMusic(dir);
  _musicDir = dir;
  return dir;
}

// 旧版本把音乐放在程序目录 pet_char/music（打包后位于 resources/app/music，
// 会随重新打包被覆盖）。首次切到用户数据目录时复制过去：不删原文件、不覆盖同名。
function migrateLegacyMusic(targetDir) {
  const legacy = path.join(ROOT, 'music');
  if (!legacy || path.resolve(legacy) === path.resolve(targetDir)) return;
  let files = [];
  try {
    files = fs.readdirSync(legacy);
  } catch (_) {
    return;
  }
  for (const file of files) {
    try {
      const src = path.join(legacy, file);
      const dst = path.join(targetDir, file);
      if (!fs.statSync(src).isFile() || fs.existsSync(dst)) continue;
      fs.copyFileSync(src, dst);
    } catch (_) {
      // 单个文件复制失败不影响其余文件与正常启动。
    }
  }
}

function listMusicTracks() {
  // 先触发旧程序目录 -> userData 的迁移，再由多源音乐库统一扫描
  // （应用曲库 + music-sources.json / 环境变量中的外部文件夹）。
  try { musicDir(); } catch (_) { /* userData 不可用时由库返回空 */ }
  try {
    return musicLib().list();
  } catch (err) {
    console.warn('[music] list failed:', err?.message || err);
    return [];
  }
}

function pickMusicTrack(query) {
  const tracks = listMusicTracks();
  if (!tracks.length) return null;
  const q = String(query || '').trim().toLowerCase();
  if (!q) return tracks[Math.floor(Math.random() * tracks.length)];
  const found = tracks.find((t) => t.file.toLowerCase() === q
    || t.title.toLowerCase() === q
    || t.title.toLowerCase().includes(q)
    || t.file.toLowerCase().includes(q));
  // 点了名但曲库没有：不硬塞第一首，随机换一首，听感上更像“随手放歌”。
  return found || tracks[Math.floor(Math.random() * tracks.length)];
}

function playMusic(track) {
  if (!track || !win || win.isDestroyed()) return null;
  // 统一走音乐库 id 解析：内置文件在 userData/music，外部歌在 E:\music 等目录，
  // 由 pet 协议的 /music-lib/<id> 分支读文件并支持 Range。
  const musicId = track.id || track.file;
  const url = `pet://app/music-lib/${encodeURIComponent(musicId)}`;
  currentMusic = { ...track, url, startedAt: Date.now() };
  win.webContents.send('pet-music-play', currentMusic);
  return currentMusic;
}

function stopMusic() {
  currentMusic = null;
  if (win && !win.isDestroyed()) win.webContents.send('pet-music-stop');
}

function startControlServer() {
  const port = Number(process.env.PET_CONTROL_PORT || 8011);
  const readBody = (req) => new Promise((resolve) => {
    let raw = '';
    req.on('data', (chunk) => {
      raw += chunk;
      if (raw.length > 256 * 1024) req.destroy();
    });
    req.on('end', () => {
      try {
        resolve(raw ? JSON.parse(raw) : {});
      } catch (_) {
        resolve({});
      }
    });
  });

  // 仅允许回环 Host，防 DNS rebinding；按来源回显 CORS，不再使用 ACAO:*。
  const ALLOWED_HOSTS = new Set([`127.0.0.1:${port}`, `localhost:${port}`]);
  const isAllowedHost = (req) => {
    const host = String(req.headers.host || '').toLowerCase();
    return ALLOWED_HOSTS.has(host);
  };
  const isAllowedOrigin = (origin) => {
    if (!origin) return true; // Flutter / 后端转发 / 本机脚本无 Origin
    if (origin === 'null') return true; // Electron 自定义协议可能被序列化为 null
    try {
      const u = new URL(origin);
      if (u.protocol === 'pet:') return true;
      if ((u.protocol === 'http:' || u.protocol === 'https:')
        && (u.hostname === '127.0.0.1' || u.hostname === 'localhost')) {
        return true;
      }
    } catch (_) {}
    return false;
  };

  const server = http.createServer(async (req, res) => {
    if (!isAllowedHost(req)) {
      res.writeHead(403, { 'Content-Type': 'application/json; charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: 'invalid_host' }));
      return;
    }

    const origin = String(req.headers.origin || '');
    const originOk = isAllowedOrigin(origin);

    // 状态变更请求必须来自本机/Electron；无 Origin 的非浏览器客户端放行。
    if (req.method !== 'GET' && req.method !== 'HEAD' && req.method !== 'OPTIONS'
        && origin && !originOk) {
      res.writeHead(403, { 'Content-Type': 'application/json; charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: 'forbidden_origin' }));
      return;
    }

    res.setHeader('Vary', 'Origin');
    if (origin && originOk) {
      res.setHeader('Access-Control-Allow-Origin', origin);
      res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
      res.setHeader('Access-Control-Allow-Headers', 'content-type');
    }
    res.setHeader('Content-Type', 'application/json; charset=utf-8');

    if (req.method === 'OPTIONS') {
      if (origin && !originOk) {
        res.writeHead(403);
        res.end();
        return;
      }
      res.writeHead(204);
      res.end();
      return;
    }

    const url = new URL(req.url || '/', `http://127.0.0.1:${port}`);
    const send = (code, obj) => {
      res.writeHead(code);
      res.end(JSON.stringify(obj));
    };

    if (req.method === 'GET' && url.pathname === '/health') {
      send(200, {
        ok: true,
        service: 'xinxuan-pet-char',
        port,
        passthrough: mousePassthrough,
        model_ready: modelReady,
        visible: Boolean(win && !win.isDestroyed() && win.isVisible()),
        custom_actions: customActionIds.size,
      });
      return;
    }

    if (req.method === 'GET' && url.pathname === '/window') {
      send(200, {
        ok: true,
        visible: win.isVisible(),
        alwaysOnTop: win.isAlwaysOnTop(),
        bounds: win.getBounds(),
        opacity: win.getOpacity(),
        focused: win.isFocused(),
        display: screen.getPrimaryDisplay().workArea,
        scaleFactor: screen.getPrimaryDisplay().scaleFactor,
      });
      return;
    }

    if (req.method === 'GET' && url.pathname === '/screenshot') {
      try {
        const image = await win.webContents.capturePage();
        const dir = path.join(ROOT, 'tmp');
        if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
        const file = path.join(dir, 'pet-shot.png');
        fs.writeFileSync(file, image.toPNG());
        send(200, { ok: true, path: file });
      } catch (err) {
        send(500, { ok: false, error: String(err.message || err) });
      }
      return;
    }

    if (req.method === 'POST' && url.pathname === '/window/position') {
      const body = await readBody(req);
      const area = screen.getDisplayMatching(win.getBounds()).workArea;
      const width = win.getBounds().width;
      const height = win.getBounds().height;
      const x = Math.max(area.x, Math.min(Number(body.x) || 0, area.x + area.width - width));
      const y = Math.max(area.y, Math.min(Number(body.y) || 0, area.y + area.height - height));
      win.setBounds({ x, y, width, height });
      send(200, { ok: true, bounds: win.getBounds() });
      return;
    }

    // 显式显示/隐藏/切换角色窗。托盘“隐藏”或被关闭按钮隐藏后，
    // 启动脚本和聊天壳都可以用它把角色窗召回，不必杀进程重启。
    if (req.method === 'POST' && (url.pathname === '/window/show'
        || url.pathname === '/window/hide'
        || url.pathname === '/window/toggle')) {
      const action = url.pathname.slice('/window/'.length);
      try {
        if (action === 'show' || (action === 'toggle' && !win.isVisible())) {
          ensureOnScreen();
          win.showInactive();
        } else {
          win.hide();
        }
        send(200, { ok: true, visible: win.isVisible(), bounds: win.getBounds() });
      } catch (err) {
        send(500, { ok: false, error: String(err.message || err) });
      }
      return;
    }

    if (req.method === 'GET' && url.pathname === '/debug') {
      try {
        const data = await win.webContents.executeJavaScript('window.pet && window.pet.debug()');
        send(200, { ok: true, data });
      } catch (err) {
        send(500, { ok: false, error: String(err.message || err) });
      }
      return;
    }

    if (req.method === 'GET' && url.pathname === '/perf') {
      try {
        const rendererData = await win.webContents.executeJavaScript('window.pet && window.pet.debug()');
        const processes = app.getAppMetrics().map((metric) => ({
          type: metric.type,
          cpuPercent: Math.round((metric.cpu?.percentCPUUsage ?? 0) * 10) / 10,
          workingSetMB: Math.round(((metric.memory?.workingSetSize ?? 0) / 1024) * 10) / 10,
          privateMB: Math.round(((metric.memory?.privateBytes ?? 0) / 1024) * 10) / 10,
        }));
        const mainMemory = process.memoryUsage();
        send(200, {
          ok: true,
          uptimeSec: Math.round(process.uptime() * 10) / 10,
          processes,
          main: {
            rssMB: Math.round((mainMemory.rss / 1024 / 1024) * 10) / 10,
            heapUsedMB: Math.round((mainMemory.heapUsed / 1024 / 1024) * 10) / 10,
          },
          renderer: rendererData?.performance ?? null,
        });
      } catch (err) {
        send(500, { ok: false, error: String(err.message || err) });
      }
      return;
    }

    if (req.method === 'GET' && url.pathname === '/music/list') {
      send(200, {
        ok: true,
        tracks: listMusicTracks(),
        current: currentMusic,
      });
      return;
    }

    if (req.method === 'GET' && url.pathname === '/music/state') {
      let renderer = null;
      try {
        renderer = await win.webContents.executeJavaScript(
          'window.pet && window.pet.music ? window.pet.music.state : null');
      } catch (_) {}
      send(200, { ok: true, current: currentMusic, renderer });
      return;
    }

    if (req.method === 'GET' && url.pathname === '/music/dir') {
      let dir = '';
      let sources = [];
      try {
        dir = musicDir();
        sources = musicLib().listSources().map((s) => ({
          id: s.id,
          label: s.label,
          dir: s.dir,
          builtin: s.builtin,
          exists: s.exists,
        }));
      } catch (_) {}
      send(200, { ok: Boolean(dir), dir, sources });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/music/play') {
      const body = await readBody(req);
      const track = pickMusicTrack(body.track || body.file || body.title || '');
      if (!track) {
        send(404, { ok: false, error: 'music_empty',
          hint: '在聊天音乐面板点“添加歌曲”，或打开音乐文件夹放入 mp3/wav' });
        return;
      }
      playMusic(track);
      send(200, { ok: true, playing: currentMusic });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/music/stop') {
      stopMusic();
      send(200, { ok: true, playing: null });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/music/delete') {
      const body = await readBody(req);
      const musicId = String(body.id || body.file || '');
      if (body.confirm !== true) {
        send(400, { ok: false, error: 'confirmation_required' });
        return;
      }
      const item = musicLib().resolve(musicId);
      if (!item) {
        send(404, { ok: false, error: 'track_not_found' });
        return;
      }

      // 正在播放的文件先停止，等音频释放后再移入回收站，避免 Windows 文件占用。
      if (currentMusic && (currentMusic.id === musicId || currentMusic.file === musicId)) {
        stopMusic();
        await new Promise((resolve) => setTimeout(resolve, 650));
      }

      try {
        // shell.trashItem 是“移入回收站”，用户可在资源管理器里还原；不做永久删除。
        await shell.trashItem(item.abs);
        send(200, { ok: true, id: musicId, trashed: true });
      } catch (err) {
        console.warn('[music] delete failed:', err?.message || err);
        send(500, { ok: false, error: 'delete_failed', detail: String(err?.message || err) });
      }
      return;
    }

    if (req.method === 'POST' && url.pathname === '/music/open-folder') {
      let dir = '';
      try {
        dir = musicDir();
        const openError = await shell.openPath(dir);
        if (openError) {
          send(500, { ok: false, error: String(openError), dir });
          return;
        }
      } catch (e) {
        send(500, {
          ok: false,
          error: String((e && e.message) || e),
          dir,
        });
        return;
      }
      send(200, { ok: true, dir });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/music/pause') {
      try {
        await win.webContents.executeJavaScript(
          'window.pet && window.pet.music && window.pet.music.pause()');
      } catch (_) {}
      send(200, { ok: true });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/music/resume') {
      try {
        await win.webContents.executeJavaScript(
          'window.pet && window.pet.music && window.pet.music.resume()');
      } catch (_) {}
      send(200, { ok: true });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/music/volume') {
      const body = await readBody(req);
      const volume = Number(body.volume);
      if (!Number.isFinite(volume)) {
        send(400, { ok: false, error: 'bad_volume' });
        return;
      }
      const clamped = Math.max(0, Math.min(1, volume));
      try {
        await win.webContents.executeJavaScript(
          `window.pet && window.pet.music && window.pet.music.setVolume(${clamped})`);
      } catch (_) {}
      send(200, { ok: true, volume: clamped });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/music/next') {
      const tracks = listMusicTracks();
      if (!tracks.length) {
        send(404, { ok: false, error: 'music_empty',
          hint: '在音乐面板添加歌曲，或把 mp3 放入音乐文件夹' });
        return;
      }
      const currentFile = currentMusic ? currentMusic.file : null;
      const candidates = tracks.filter((t) => t.file !== currentFile);
      const pool = candidates.length ? candidates : tracks;
      const track = pool[Math.floor(Math.random() * pool.length)];
      playMusic(track);
      send(200, { ok: true, playing: currentMusic });
      return;
    }

    // ================= 形象（VRM）选择 =================

    if (req.method === 'GET' && url.pathname === '/vrm/list') {
      let models = [];
      let dir = '';
      let active = null;
      try {
        models = modelLibrary.listModels();
        dir = modelLibrary.userDir();
        active = modelLibrary.currentSelection();
      } catch (err) {
        send(500, { ok: false, error: String(err?.message || err) });
        return;
      }
      send(200, { ok: true, models, dir, active });
      return;
    }

    if (req.method === 'GET' && url.pathname === '/vrm/dir') {
      let dir = '';
      try { dir = modelLibrary.userDir(); } catch (_) {}
      send(200, { ok: Boolean(dir), dir });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/vrm/open-folder') {
      let dir = '';
      try {
        dir = modelLibrary.userDir();
        const openError = await shell.openPath(dir);
        if (openError) {
          send(500, { ok: false, error: String(openError), dir });
          return;
        }
      } catch (e) {
        send(500, { ok: false, error: String(e?.message || e), dir });
        return;
      }
      send(200, { ok: true, dir });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/vrm/select') {
      const body = await readBody(req);
      const result = modelLibrary.resolveForSelect(body.source, body.file);
      if (!result.ok) {
        send(400, result);
        return;
      }
      try {
        modelLibrary.writeActivation(result.source, result.file);
      } catch (err) {
        send(500, { ok: false, error: String(err?.message || err) });
        return;
      }
      scheduleCharacterReload();
      send(200, {
        ok: true,
        selection: { source: result.source, file: result.file, name: result.name },
        calibrated: result.calibrated,
        reload: true,
      });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/vrm/reset') {
      try {
        modelLibrary.clearActivation();
      } catch (err) {
        send(500, { ok: false, error: String(err?.message || err) });
        return;
      }
      scheduleCharacterReload();
      send(200, { ok: true, reload: true });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/vrm/reload') {
      scheduleCharacterReload(100);
      send(200, { ok: true, reload: true });
      return;
    }

    if (req.method === 'GET' && url.pathname === '/action/list') {
      const items = [...ACTION_IDS].map((id) => ({
        action_id: id,
        name: ACTION_RECIPES[id]?.name || id,
        duration: ACTION_RECIPES[id]?.duration ?? null,
        custom: customActionIds.has(id),
      }));
      send(200, { ok: true, items });
      return;
    }

    if (req.method === 'POST' && (url.pathname === '/action/install'
      || url.pathname === '/action/preview')) {
      const body = await readBody(req);
      const recipe = body.recipe;
      const result = installRecipe(recipe, { notify: true });
      if (!result.ok) {
        send(400, result);
        return;
      }
      if (url.pathname === '/action/preview') {
        dispatchAction(result.action_id);
      }
      send(200, { ...result, custom_actions: customActionIds.size });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/action/remove') {
      const body = await readBody(req);
      const result = removeRecipe(body.action_id || body.action || '');
      send(result.ok ? 200 : 400, result);
      return;
    }

    const actionFromQuery = url.pathname === '/action' && (req.method === 'GET' || req.method === 'POST');
    if (actionFromQuery) {
      const body = req.method === 'POST' ? await readBody(req) : {};
      const actionId = String(body.action_id || body.action || url.searchParams.get('name') || '');
      if (!/^[a-z0-9_]+$/.test(actionId)) {
        send(400, { ok: false, error: 'invalid action id' });
        return;
      }
      if (!ACTION_IDS.has(actionId)) {
        send(400, { ok: false, error: 'unknown_action', action_id: actionId });
        return;
      }
      // 用户把 3D 窗收到托盘时，动作应回退给旧 Live2D，而不是播给隐藏窗口。
      if (!win || win.isDestroyed() || !win.isVisible()) {
        send(409, { ok: false, error: 'window_hidden' });
        return;
      }
      dispatchAction(actionId);
      send(200, {
        ok: true,
        action_id: actionId,
        queued: !modelReady,
      });
      return;
    }

    if (req.method === 'GET' && url.pathname === '/vrma/list') {
      send(200, {
        ok: true,
        category: 'idle',
        clips: motionLibrary.listClips('idle'),
      });
      return;
    }

    if ((req.method === 'GET' || req.method === 'POST') && url.pathname === '/vrma/play') {
      const body = req.method === 'POST' ? await readBody(req).catch(() => ({})) : {};
      const vrmaId = String(body.id || url.searchParams.get('id') || '');
      if (!/^[a-z0-9][a-z0-9_-]{0,63}$/i.test(vrmaId)) {
        send(400, { ok: false, error: 'invalid_vrma_id' });
        return;
      }
      if (!win || win.isDestroyed() || !win.isVisible()) {
        send(409, { ok: false, error: 'window_hidden' });
        return;
      }
      try {
        const raw = await win.webContents.executeJavaScript(
          `(async () => JSON.stringify(await window.pet.playVrma(${JSON.stringify(vrmaId)})))()`,
          true,
        );
        const result = JSON.parse(raw || '{}');
        send(result.ok ? 200 : 409, result);
      } catch (err) {
        send(500, { ok: false, error: String(err?.message || err) });
      }
      return;
    }

    if ((req.method === 'GET' || req.method === 'POST') && url.pathname === '/vrma/stop') {
      if (win && !win.isDestroyed()) {
        try {
          await win.webContents.executeJavaScript(
            'JSON.stringify(window.pet.stopVrma ? window.pet.stopVrma() : {ok:false})',
            true,
          );
        } catch (_) {}
      }
      send(200, { ok: true });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/speak') {
      const body = await readBody(req);
      const text = String(body.text || url.searchParams.get('text') || '').slice(0, 500);
      if (win && !win.isDestroyed()) win.webContents.send('pet-speak', text);
      send(200, { ok: true, text });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/speak-audio') {
      const body = await readBody(req);
      const audioUrl = String(body.url || '').slice(0, 500);
      const allowedEmotions = new Set([
        'happy', 'sad', 'excited', 'tired', 'calm', 'shy', 'neutral',
      ]);
      const emotion = allowedEmotions.has(String(body.emotion || ''))
        ? String(body.emotion)
        : null;
      const source = String(body.source || 'chat').replace(/[^\w:-]/g, '_').slice(0, 32);
      const turnId = /^[A-Za-z0-9_-]{1,64}$/.test(String(body.turnId || ''))
        ? String(body.turnId)
        : null;
      const seq = Number.isInteger(body.seq) && body.seq >= 0 && body.seq <= 99
        ? body.seq
        : null;
      const text = String(body.text || '').slice(0, 300);
      let allowed = false;
      try {
        const u = new URL(audioUrl);
        allowed = (u.protocol === 'http:' || u.protocol === 'https:')
          && (u.hostname === '127.0.0.1' || u.hostname === 'localhost')
          && u.pathname.startsWith('/static/tts/');
      } catch (_) { allowed = false; }
      if (!audioUrl || !allowed) {
        send(400, { ok: false, error: 'invalid_tts_url' });
        return;
      }
      if (win && !win.isDestroyed()) {
        win.webContents.send('pet-speak-audio', {
          url: audioUrl, emotion, source, turnId, seq, text,
        });
      }
      send(200, { ok: true, emotion, source, turnId, seq });
      return;
    }

    if (req.method === 'POST' && url.pathname === '/speech-event') {
      const body = await readBody(req);
      const event = body.event === 'skipped' ? 'skipped' : null;
      const turnId = /^[A-Za-z0-9_-]{1,64}$/.test(String(body.turnId || ''))
        ? String(body.turnId)
        : null;
      const seq = Number.isInteger(body.seq) && body.seq >= 0 && body.seq <= 99
        ? body.seq
        : null;
      if (!event || !turnId || seq === null) {
        send(400, { ok: false, error: 'invalid_speech_event' });
        return;
      }
      if (win && !win.isDestroyed()) {
        win.webContents.send('pet-speech-event', {
          event,
          turnId,
          seq,
          emotion: String(body.emotion || '').slice(0, 32),
          source: String(body.source || 'chat').slice(0, 32),
        });
      }
      send(200, { ok: true });
      return;
    }

    if (req.method === 'GET' && url.pathname === '/speech/state') {
      try {
        const data = win && !win.isDestroyed()
          ? await win.webContents.executeJavaScript(
              'window.pet && window.pet.speechState ? window.pet.speechState() : { status: "unavailable" }',
            )
          : { status: 'window_closed' };
        send(200, { ok: true, data });
      } catch (err) {
        send(500, { ok: false, error: String(err.message || err) });
      }
      return;
    }

    if (req.method === 'POST' && url.pathname === '/zoom') {
      const body = await readBody(req);
      let next;
      if (body.zoom != null) next = Number(body.zoom);
      else next = zoom + (Number(body.delta) || 0);
      const result = applyZoom(next);
      send(result.ok ? 200 : 400, result);
      return;
    }

    if (req.method === 'POST' && url.pathname === '/emotion') {
      const body = await readBody(req);
      const payload = {
        emotion: String(body.emotion || 'calm'),
        padP: Number(body.padP ?? body.pad_p ?? 0),
        padA: Number(body.padA ?? body.pad_a ?? 0),
      };
      if (win && !win.isDestroyed()) win.webContents.send('pet-emotion', payload);
      send(200, { ok: true, ...payload });
      return;
    }

    send(404, { ok: false, error: 'not found' });
  });

  server.on('error', (err) => {
    console.warn(`[control] server failed on 127.0.0.1:${port}:`, err.message);
  });
  server.listen(port, '127.0.0.1', () => {
    console.log(`[control] listening on http://127.0.0.1:${port}`);
  });
  return server;
}

function startCursorTracking() {
  setInterval(() => {
    if (!win || win.isDestroyed()) return;
    const cursor = screen.getCursorScreenPoint();
    const bounds = win.getBounds();
    const inside = cursor.x >= bounds.x && cursor.x < bounds.x + bounds.width
      && cursor.y >= bounds.y && cursor.y < bounds.y + bounds.height;

    if (!inside) {
      setPassthrough(true);
      return;
    }

    win.webContents.send('pet-cursor', {
      x: cursor.x - bounds.x,
      y: cursor.y - bounds.y,
    });
  }, 30);
}

function setPassthrough(value) {
  if (!win || win.isDestroyed()) return;
  const next = Boolean(value);
  if (next === mousePassthrough) return;
  mousePassthrough = next;
  win.setIgnoreMouseEvents(mousePassthrough, { forward: true });
}

app.whenReady().then(() => {
  app.setAppUserModelId('com.xinxuan.petchar');
  protocol.handle('pet', servePetProtocol);
  createWindow();
  createTray();
  registerHotkey();
  startStatePolling();
  startControlServer();
  startCursorTracking();
  loadCustomActionsFromBackend();
  if (DESKTOP_CAPTURE) setTimeout(captureDesktop, 6000);
});

ipcMain.on('mouse-passthrough', (_event, ignore) => {
  setPassthrough(Boolean(ignore));
});

ipcMain.on('pet-opaque', (_event, opaque) => {
  setPassthrough(!Boolean(opaque));
});

ipcMain.on('drag-start', () => {
  if (!win) return;
  const cursor = screen.getCursorScreenPoint();
  const [x, y] = win.getPosition();
  dragStart = { cursorX: cursor.x, cursorY: cursor.y, winX: x, winY: y };
  if (dragTimer) clearInterval(dragTimer);
  dragTimer = setInterval(() => {
    if (!dragStart || !win) return;
    const c = screen.getCursorScreenPoint();
    win.setPosition(
      Math.round(dragStart.winX + (c.x - dragStart.cursorX)),
      Math.round(dragStart.winY + (c.y - dragStart.cursorY)),
    );
  }, 16);
});

ipcMain.on('drag-end', () => {
  dragStart = null;
  if (dragTimer) {
    clearInterval(dragTimer);
    dragTimer = null;
  }
});

// 渲染层滚轮缩放：payload.delta 为带符号的缩放增量（向上滚为正）。
ipcMain.on('zoom-request', (_event, payload) => {
  const delta = Number((payload && payload.delta) ?? payload) || 0;
  if (delta) applyZoom(zoom + delta);
});

// 渲染层在人物上右键：弹出缩放/显隐原生菜单。
ipcMain.on('pet-context-menu', () => showPetContextMenu());

// 点击判定日志：排查“没碰却触发”/误判部位，追加到项目 tmp/touch.log。
ipcMain.on('touch-log', (_event, payload) => {
  try {
    const tmpDir = path.join(ROOT, '..', 'tmp');
    fs.mkdirSync(tmpDir, { recursive: true });
    const line = `[${new Date().toISOString()}] ${JSON.stringify(payload || {})}\n`;
    fs.appendFileSync(path.join(tmpDir, 'touch.log'), line);
  } catch (_) { /* 日志失败不影响交互 */ }
});

ipcMain.on('quit', () => {
  isQuitting = true;
  app.quit();
});

app.on('will-quit', () => {
  globalShortcut.unregisterAll();
  if (dragTimer) clearInterval(dragTimer);
});

app.on('window-all-closed', () => {
  // Keep the tray app alive; quit only from the tray menu.
});
