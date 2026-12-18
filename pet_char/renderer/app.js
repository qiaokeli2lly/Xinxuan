import * as THREE from 'three';
import { VRMAdapter } from './vrm-adapter.js';
import { MusicPlayer } from './music.js';
import { LipSyncPlayer } from './lip-sync.js';
import { ClickZones } from './click-zones.js';
import { TouchBubble } from './touch-bubble.js';
import { TouchVoice } from './touch-voice.js';
import { ReactionDirector } from './reaction-director.js';
import { SpeechQueue } from './speech-queue.js';
import { FxLayer } from './fx-layer.js';
import { resolveOutfit } from './outfits.js';
import { resolveMotionPolicy } from './model-motion-policy.js';

const bootStarted = performance.now();

const canvas = document.getElementById('stage');
const statusEl = document.getElementById('status');
const api = window.petAPI;

function setStatus(text, show = true) {
  statusEl.textContent = text || '';
  statusEl.classList.toggle('show', Boolean(show && text));
}

function makeShadowTexture() {
  const c = document.createElement('canvas');
  c.width = 128;
  c.height = 128;
  const ctx = c.getContext('2d');
  const g = ctx.createRadialGradient(64, 64, 6, 64, 64, 62);
  g.addColorStop(0, 'rgba(0,0,0,0.38)');
  g.addColorStop(0.55, 'rgba(0,0,0,0.16)');
  g.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 128, 128);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

const renderer = new THREE.WebGLRenderer({
  canvas,
  alpha: true,
  antialias: true,
  preserveDrawingBuffer: true,
  powerPreference: 'high-performance',
});
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setSize(window.innerWidth, window.innerHeight, false);
renderer.setClearColor(0x000000, 0);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.NoToneMapping;

const scene = new THREE.Scene();
scene.background = null;

const camera = new THREE.PerspectiveCamera(
  30,
  window.innerWidth / window.innerHeight,
  0.05,
  30,
);
camera.position.set(0, 0.9, 3.4);
camera.lookAt(0, 0.8, 0);

// 查看视角：yaw 环绕角色，pitch 只允许小范围俯仰，避免转到裙底/头顶等异常角度。
const VIEW_STORAGE_KEY = 'xinxuan.petView.v1';
const VIEW_PITCH_MIN = -0.12;
const VIEW_PITCH_MAX = 0.42;
const viewRig = {
  target: new THREE.Vector3(0, 0.8, 0),
  radius: 2.67,
  yaw: 0,
  pitch: 0.01,
};

function clampViewPitch(value) {
  return Math.max(VIEW_PITCH_MIN, Math.min(VIEW_PITCH_MAX, value));
}

function loadViewAngles() {
  try {
    const saved = JSON.parse(localStorage.getItem(VIEW_STORAGE_KEY) || '{}');
    if (Number.isFinite(saved.yaw)) viewRig.yaw = saved.yaw;
    if (Number.isFinite(saved.pitch)) viewRig.pitch = clampViewPitch(saved.pitch);
  } catch (_) { /* 本地存储不可用时使用默认视角 */ }
}

function applyViewRig() {
  const cosPitch = Math.cos(viewRig.pitch);
  camera.position.set(
    viewRig.target.x + viewRig.radius * Math.sin(viewRig.yaw) * cosPitch,
    viewRig.target.y + viewRig.radius * Math.sin(viewRig.pitch),
    viewRig.target.z + viewRig.radius * Math.cos(viewRig.yaw) * cosPitch,
  );
  camera.lookAt(viewRig.target);
  camera.updateMatrixWorld();
}

function saveViewAngles() {
  try {
    localStorage.setItem(VIEW_STORAGE_KEY, JSON.stringify({
      yaw: viewRig.yaw,
      pitch: viewRig.pitch,
    }));
  } catch (_) { /* 持久化失败不影响本次旋转 */ }
}

function resetView() {
  viewRig.yaw = 0;
  viewRig.pitch = 0.01;
  applyViewRig();
  saveViewAngles();
}

loadViewAngles();
applyViewRig();

const hemi = new THREE.HemisphereLight(0xffffff, 0x445566, 2.0);
scene.add(hemi);

const key = new THREE.DirectionalLight(0xffffff, 2.2);
key.position.set(1.6, 2.4, 2.2);
scene.add(key);

const rim = new THREE.DirectionalLight(0xaa99ff, 1.1);
rim.position.set(-2.0, 1.4, -1.2);
scene.add(rim);

const shadow = new THREE.Mesh(
  new THREE.PlaneGeometry(1, 0.6),
  new THREE.MeshBasicMaterial({
    map: makeShadowTexture(),
    transparent: true,
    opacity: 0.55,
    depthWrite: false,
  }),
);
shadow.rotation.x = -Math.PI / 2;
shadow.position.set(0, 0.003, 0);
shadow.renderOrder = 1;
scene.add(shadow);

const adapter = new VRMAdapter({ scene, camera, renderer, shadow });
const musicPlayer = new MusicPlayer({
  scene, camera, adapter, rim,
});
const lipSync = new LipSyncPlayer();
// 单句结束只清口型；音乐恢复和说话情绪结束由 SpeechQueue 在整轮空闲时统一处理。
lipSync.onEnded = () => adapter.clearLip();
lipSync.onError = () => adapter.clearLip();

const fxLayer = new FxLayer(document.getElementById('fx-layer'));
adapter.fxLayer = fxLayer;

const clickZones = new ClickZones(adapter);
const touchBubble = new TouchBubble(document.getElementById('touch-bubble'));
const touchVoice = new TouchVoice({
  play: (url, meta) => playVoiceUrl(url, meta),
  enabled: localStorage.getItem('xinxuan.touchVoice') !== '0',
});
const reactionDirector = new ReactionDirector({
  bubble: touchBubble,
  voice: touchVoice,
  adapter,
});

const speechQueue = new SpeechQueue({
  playItem: (item) => new Promise((resolve) => {
    let settled = false;
    const done = (ok) => {
      if (settled) return;
      settled = true;
      adapter.clearLip();
      resolve(Boolean(ok));
    };
    lipSync.onEnded = (ok) => done(ok !== false);
    lipSync.onError = () => done(false);
    lipSync.play(item.url).then((result) => {
      if (!result?.ok) done(false);
    }).catch(() => done(false));
  }),
  onStart: (item) => {
    musicPlayer.setDuck(true);
    adapter.mouthUntil = 0;
    adapter.beginSpeech?.({
      emotion: item.emotion || null,
      source: item.source || 'chat',
    });
  },
  onIdle: () => {
    musicPlayer.setDuck(false);
    adapter.clearLip();
    adapter.endSpeech?.('queue_idle');
  },
});
speechQueue.setStopPlayer(() => lipSync.cancel());

let lastTouchAt = 0;
let zoomHintTimer = 0;

function readGpuName() {
  try {
    const gl = renderer.getContext();
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    return String(ext
      ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)
      : gl.getParameter(gl.RENDERER));
  } catch (_) {
    return 'unknown';
  }
}

const gpuName = readGpuName();
const perf = {
  bootMs: null,
  frames: 0,
  fps: 0,
  frameMs: 0,
  lastFrameMs: 0,
  maxFrameMs: 0,
  windowFrames: 0,
  windowStarted: performance.now(),
};

function renderStats() {
  return {
    gpu: gpuName,
    webgl: renderer.capabilities.isWebGL2 ? 'WebGL2' : 'WebGL1',
    calls: renderer.info.render.calls,
    triangles: renderer.info.render.triangles,
    lines: renderer.info.render.lines,
    points: renderer.info.render.points,
    geometries: renderer.info.memory.geometries,
    textures: renderer.info.memory.textures,
    programs: renderer.info.programs?.length ?? null,
    pixelRatio: renderer.getPixelRatio(),
    drawingBuffer: [renderer.domElement.width, renderer.domElement.height],
  };
}

async function loadConfig() {
  let config = { model: '../assets/vrm/placeholder.vrm', targetHeight: 1.55 };
  try {
    const res = await fetch('../models.json', { cache: 'no-store' });
    if (res.ok) config = { ...config, ...(await res.json()) };
  } catch (_) {
    // ignore
  }

  if (config.profile) {
    try {
      const modelsUrl = new URL('../models.json', window.location.href);
      const profileUrl = new URL(config.profile, modelsUrl);
      const profileRes = await fetch(profileUrl, { cache: 'no-store' });
      if (profileRes.ok) config.profileData = await profileRes.json();
      else console.warn(`[VRM] profile not found: ${profileUrl}`);
    } catch (err) {
      console.warn('[VRM] profile load failed:', err?.message || err);
    }
  }
  return config;
}

let pointerMoves = 0;
let cursorSamples = 0;
let dragStarts = 0;
let lastOpaqueValue = null;
const alphaPixel = new Uint8Array(4);

function isOpaqueAt(clientX, clientY) {
  const gl = renderer.getContext();
  const bufferW = renderer.domElement.width;
  const bufferH = renderer.domElement.height;
  const x = Math.max(0, Math.min(bufferW - 1, Math.floor(clientX * bufferW / window.innerWidth)));
  const y = Math.max(0, Math.min(bufferH - 1, Math.floor((window.innerHeight - clientY) * bufferH / window.innerHeight)));
  gl.readPixels(x, y, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, alphaPixel);
  return alphaPixel[3] > 12;
}

const pointer = {
  down: null,
  dragStarted: false,
  windowDragStarted: false,
  orbitActive: false,
};
let viewHintTimer = null;

function showViewHint(text, duration = 1200) {
  setStatus(text, true);
  if (viewHintTimer) clearTimeout(viewHintTimer);
  viewHintTimer = setTimeout(() => setStatus('', false), duration);
}

function endDrag(reason = 'pointerup', fallbackDown = null) {
  const wasWindowDrag = pointer.windowDragStarted;
  const activeDown = pointer.down || fallbackDown;
  const durationMs = activeDown
    ? Math.round(performance.now() - activeDown.time)
    : null;

  if (pointer.windowDragStarted) api?.dragEnd?.();
  pointer.dragStarted = false;
  pointer.windowDragStarted = false;
  pointer.orbitActive = false;
  pointer.down = null;

  // 放在状态清理之后：只播放落地微动，不补触发点击。
  if (wasWindowDrag) {
    reactionDirector.dragEnd({ reason, durationMs });
  }
}

window.addEventListener('pointermove', (event) => {
  pointerMoves += 1;

  if (pointer.down?.orbit) {
    const dx = event.clientX - pointer.down.x;
    const dy = event.clientY - pointer.down.y;
    pointer.down.x = event.clientX;
    pointer.down.y = event.clientY;

    if (!pointer.dragStarted && Math.hypot(dx, dy) > 2) {
      pointer.dragStarted = true;
      pointer.orbitActive = true;
    }
    if (pointer.dragStarted) {
      viewRig.yaw -= dx * 0.008;
      viewRig.pitch = clampViewPitch(viewRig.pitch + dy * 0.0045);
      applyViewRig();
      showViewHint('旋转视角中 · 松开保存 · Alt+R 复位', 500);
    }
    return;
  }

  const nx = (event.clientX / window.innerWidth) * 2 - 1;
  const ny = -((event.clientY / window.innerHeight) * 2 - 1);
  adapter.lookAt(nx, ny);

  if (pointer.down && !pointer.dragStarted) {
    const dx = event.clientX - pointer.down.x;
    const dy = event.clientY - pointer.down.y;
    if (Math.hypot(dx, dy) > 4) {
      pointer.dragStarted = true;
      pointer.windowDragStarted = true;
      dragStarts += 1;
      api?.dragStart?.();
      reactionDirector.dragStart({ reason: 'window_move' });
    }
  }
});

function triggerTouch(zone) {
  return reactionDirector.touch(zone);
}

function logTouch(payload) {
  try {
    api?.logTouch?.(payload);
  } catch (_) { /* 日志失败不影响交互 */ }
}

window.addEventListener('pointerdown', (event) => {
  if (event.button !== 0) return;
  const hit = clickZones.pick(event.clientX, event.clientY);
  if (!hit) return;
  try { canvas.setPointerCapture(event.pointerId); } catch (_) {}
  pointer.down = {
    x: event.clientX,
    y: event.clientY,
    hit,
    orbit: event.altKey,
    time: performance.now(),
    pointerType: event.pointerType || 'unknown',
  };
  pointer.dragStarted = false;
  pointer.windowDragStarted = false;
  pointer.orbitActive = false;
  adapter.noteInteraction();
  if (event.altKey) showViewHint('Alt+拖拽旋转视角 · Alt+R 复位', 1800);
});

window.addEventListener('pointerup', (event) => {
  try { canvas.releasePointerCapture(event.pointerId); } catch (_) {}
  if (!pointer.down) return;
  const down = pointer.down;

  if (down.orbit) {
    const rotated = pointer.dragStarted;
    endDrag();
    if (rotated) {
      saveViewAngles();
      showViewHint('视角已保存 · Alt+R 复位', 1000);
    }
    return;
  }

  if (pointer.dragStarted) {
    endDrag('pointerup_drag', down);
    logTouch({ zone: down.hit?.zone, reason: 'drag', pointerType: down.pointerType });
    return;
  }

  pointer.down = null;

  const durationMs = Math.round(performance.now() - down.time);
  const zone = down.hit && down.hit.zone;

  // 长按（按住超过 1.2s 再松开）多为拖拽/停留残余，不算戳一下。
  if (durationMs > 1200) {
    logTouch({ zone, reason: 'long_press', durationMs, pointerType: down.pointerType });
    return;
  }

  if (zone) {
    const now = performance.now();
    if (now - lastTouchAt < 600) {
      logTouch({ zone, reason: 'throttle', durationMs, pointerType: down.pointerType });
      return;
    }
    lastTouchAt = now;
    triggerTouch(zone);
    logTouch({
      zone,
      reason: 'triggered',
      durationMs,
      pointerType: down.pointerType,
      x: Math.round(event.clientX),
      y: Math.round(event.clientY),
    });
  }
});

window.addEventListener('pointercancel', endDrag);
window.addEventListener('blur', endDrag);

api?.onCursor?.((pos) => {
  if (!pos) return;
  cursorSamples += 1;
  const opaque = isOpaqueAt(pos.x, pos.y);
  lastOpaqueValue = opaque;
  api.reportOpaque?.(opaque);

  // Alt+拖拽旋转时不要让视线跟随抢占镜头操作。
  if (pointer.orbitActive) return;
  const nx = (pos.x / window.innerWidth) * 2 - 1;
  const ny = -((pos.y / window.innerHeight) * 2 - 1);
  adapter.lookAt(nx, ny);
});

window.addEventListener('contextmenu', (event) => {
  event.preventDefault();
  // 只有右键在人物画布上才弹角色菜单；透明穿透区域的右键仍交给下层窗口。
  if (event.target === canvas) api?.showContextMenu?.();
});

// 滚轮缩放：只有光标在人物不透明区域时窗口才接收得到 wheel（鼠标穿透由
// 主进程按 alpha 控制）；聊天壳是独立窗口，其列表滚动不会走到这里。
window.addEventListener('wheel', (event) => {
  if (event.target !== canvas) return;
  event.preventDefault();
  // deltaY>0（向下滚）→ 缩小；按比例给增量，触控板也顺滑。
  const delta = -event.deltaY * 0.0016;
  if (delta) api?.zoomBy?.(delta);
}, { passive: false });

api?.onZoomChanged?.((z) => {
  if (!z) return;
  setStatus(`缩放 ${Math.round(z * 100)}%`);
  if (zoomHintTimer) clearTimeout(zoomHintTimer);
  zoomHintTimer = setTimeout(() => setStatus('', false), 900);
});

function resetViewWithHint() {
  resetView();
  showViewHint('视角已复位', 900);
}

window.addEventListener('keydown', (event) => {
  if (event.altKey && !event.ctrlKey && !event.metaKey && event.key.toLowerCase() === 'r') {
    event.preventDefault();
    resetViewWithHint();
  }
});

api?.onResetView?.(() => resetViewWithHint());

function onResize() {
  renderer.setSize(window.innerWidth, window.innerHeight, false);
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
}
window.addEventListener('resize', onResize);

api?.onState?.((state) => {
  if (!state) return;
  adapter.setEmotion(state.emotion, state.padP, state.padA);
});

api?.onAction?.((actionId) => {
  if (!actionId) return;
  const result = adapter.playAction(actionId);
  if (!result?.ok) console.warn(`[VRM] action rejected: ${actionId} (${result?.reason || 'unknown'})`);
});

api?.onInstallAction?.((recipe) => {
  const result = adapter.installRecipe(recipe);
  if (!result?.ok) {
    console.warn(`[VRM] action install rejected: ${recipe?.motion_id || '?'} (${result?.reason || 'unknown'})`);
  }
});

api?.onRemoveAction?.((actionId) => {
  const result = adapter.removeRecipe(actionId);
  if (!result?.ok) console.warn(`[VRM] action remove rejected: ${actionId}`);
});

api?.onSpeak?.((text) => {
  adapter.noteInteraction();
  adapter.speak(text || '');
});

// 点击/试听等短语音：立即打断旧聊天队列。聊天逐句音频走 speechQueue 排队。
function playVoiceUrl(url, meta = {}) {
  if (!url) return;
  adapter.noteInteraction();
  speechQueue.enqueue({
    url,
    emotion: meta.emotion || null,
    source: meta.source || 'audio',
    interrupt: true,
  });
}

function enqueueSpeechAudio(payload) {
  const url = typeof payload === 'string' ? payload : payload?.url;
  if (!url) return;
  const item = typeof payload === 'object' && payload
    ? {
        url,
        emotion: payload.emotion || null,
        source: payload.source || 'chat',
        turnId: payload.turnId || null,
        seq: Number.isInteger(payload.seq) ? payload.seq : null,
        text: payload.text || '',
      }
    : { source: 'chat_legacy' };

  // 没有 turnId 的旧后端/手动广播按即时语音处理；有 turnId 时同轮排队、换轮打断。
  speechQueue.enqueue({
    ...item,
    interrupt: !item.turnId,
  });
}

// 后端推送的聊天 TTS 音频；兼容旧版主进程只传 URL 字符串。
api?.onSpeakAudio?.(enqueueSpeechAudio);

// 无音频句子（清理后为空/合成失败）也推进队列序号。
api?.onSpeechEvent?.((event) => {
  if (event?.event === 'skipped') speechQueue.markEvent('skipped', event);
});

api?.onEmotion?.((state) => {
  if (!state) return;
  adapter.setEmotion(state.emotion, state.padP, state.padA);
});

api?.onMusicPlay?.((track) => {
  musicPlayer.start(track);
});

api?.onMusicStop?.(() => {
  musicPlayer.stop();
});

let lastFrameTime = performance.now();

function animate(now = performance.now()) {
  requestAnimationFrame(animate);
  const rawDelta = now - lastFrameTime;
  lastFrameTime = now;
  const delta = Math.min(rawDelta / 1000, 0.05);
  const lipWeights = lipSync.update(delta);
  if (lipSync.active) adapter.setLipFrame(lipWeights);
  else adapter.clearLip();
  adapter.update(delta);
  touchBubble.update(clickZones.headAnchor());
  musicPlayer.update(delta);
  renderer.render(scene, camera);

  perf.frames += 1;
  perf.windowFrames += 1;
  perf.lastFrameMs = rawDelta;
  perf.frameMs = perf.frameMs * 0.9 + rawDelta * 0.1;
  perf.maxFrameMs = Math.max(perf.maxFrameMs, rawDelta);
  if (now - perf.windowStarted >= 1000) {
    perf.fps = perf.windowFrames * 1000 / (now - perf.windowStarted);
    perf.windowFrames = 0;
    perf.windowStarted = now;
  }
}

async function boot() {
  try {
    setStatus('正在加载 VRM…');
    const config = await loadConfig();
    const outfit = resolveOutfit({
      modelName: config.modelName,
      modelUrl: config.model,
    });
    const motionPolicy = resolveMotionPolicy({
      modelName: config.modelName,
      modelUrl: config.model,
      source: config.source,
      profile: config.profileData || {},
    });
    console.log(`[VRM] outfit=${outfit.id} (${outfit.label})`);
    console.log(`[VRM] motion=${motionPolicy.tier}/${motionPolicy.idleStyle}`);
    await adapter.load(config.model, {
      targetHeight: config.targetHeight ?? 1.55,
      profile: config.profileData || {},
      outfit,
      motionPolicy,
    });

    const h = adapter.height || 1.55;
    viewRig.target.set(0, h * 0.52, 0);
    viewRig.radius = h * 3.0;
    applyViewRig();
    camera.updateProjectionMatrix();

    perf.bootMs = Math.round(performance.now() - bootStarted);
    setStatus('', false);
    api?.modelReady?.();
    console.log(
      `[VRM] loaded: ${config.model}, height=${h.toFixed(2)}, `
      + `bones=${adapter.capabilities?.humanoidBoneCount ?? 0}, `
      + `expressions=${adapter.expressionNames.join(',')}`,
    );
  } catch (err) {
    console.error('[VRM] load failed:', err);
    setStatus(`VRM 加载失败：${err?.message || err}`, true);
  }
  lastFrameTime = performance.now();
  perf.windowStarted = lastFrameTime;
  perf.windowFrames = 0;
  animate();

  // 空闲预热反应台词（含情绪键），首次点击即可播放对应缓存。
  touchVoice.prewarm(reactionDirector.getPrewarmItems());
}

// 调试入口：控制台可调用 window.pet.playAction('wave')
window.pet = {
  adapter,
  music: musicPlayer,
  lipSync,
  zones: clickZones,
  bubble: touchBubble,
  voice: touchVoice,
  reactions: reactionDirector,
  speechQueue,
  speechState: () => speechQueue.snapshot(),
  setTouchVoice: (on) => {
    touchVoice.setEnabled(on);
    localStorage.setItem('xinxuan.touchVoice', on ? '1' : '0');
  },
  playAction: (id) => adapter.playAction(id),
  playVrma: (id) => adapter.playIdleVrma(id),
  stopVrma: () => adapter.stopIdleVrma(),
  vrmaList: () => adapter._vrma?.list?.() || [],
  touch: (zone) => triggerTouch(zone),
  react: (event, context) => reactionDirector.emit(event, context),
  dragStart: () => reactionDirector.dragStart(),
  dragEnd: () => reactionDirector.dragEnd(),
  zoomBy: (delta) => api?.zoomBy?.(delta),
  resetView: resetViewWithHint,
  setView: (yaw = 0, pitch = 0.01) => {
    viewRig.yaw = Number(yaw) || 0;
    viewRig.pitch = clampViewPitch(Number(pitch) || 0.01);
    applyViewRig();
    saveViewAngles();
  },
  installAction: (recipe) => adapter.installRecipe(recipe),
  removeAction: (id) => adapter.removeRecipe(id),
  speak: (text) => adapter.speak(text),
  setEmotion: (emotion, p, a) => adapter.setEmotion(emotion, p, a),
  diagnose: (x, y) => ({
    alpha: isOpaqueAt(x, y) ? 255 : 0,
    hit: adapter.hitTest(x, y),
    zone: clickZones.pick(x, y),
  }),
  debug: () => ({
    pointerMoves,
    cursorSamples,
    dragStarts,
    lastOpaque: lastOpaqueValue,
    actionId: adapter.action?.id || null,
    actionVariant: adapter.action?.variant ?? null,
    actionDuration: adapter.action?.duration ?? null,
    feet: adapter.footDebug(),
    reactions: reactionDirector.debug(),
    reactionMotion: adapter.reactionMotionDebug(),
    speech: {
      ...(adapter.speechDebug?.() || { active: false }),
      queue: speechQueue.snapshot(),
    },
    performance: {
      bootMs: perf.bootMs,
      fps: Math.round(perf.fps * 10) / 10,
      frameMs: Math.round(perf.frameMs * 10) / 10,
      lastFrameMs: Math.round(perf.lastFrameMs * 10) / 10,
      maxFrameMs: Math.round(perf.maxFrameMs * 10) / 10,
      frames: perf.frames,
      render: renderStats(),
    },
    capabilities: adapter.capabilities,
    animations: {
      clipActions: [...adapter._actionActions.keys()],
      clipVariants: Object.fromEntries(
        [...adapter._actionActions.entries()].map(([id, entries]) => [id, entries.length]),
      ),
      hasIdle: Boolean(adapter._idleAction),
      skeletalActionsEnabled: adapter.skeletalActionsEnabled,
      mixerTime: adapter._mixer?.time ?? null,
      motionPolicy: adapter.motionPolicy,
      idleStyle: adapter.motionPolicy?.idleStyle ?? null,
      idleMotion: adapter.idleMotionDebug,
      idleMicro: adapter.idleMicroDebug?.() || { enabled: false },
      idleVrma: adapter.idleVrmaDebug?.() || { enabled: false },
      vrma: adapter._vrma?.debug?.() || { count: 0 },
    },
    autonomousIdle: {
      enabled: adapter._autonomousEnabled,
      count: adapter._autonomousCount,
      last: adapter._lastAutonomous,
      nextIn: Math.max(0, adapter._nextAutonomousAt - adapter.time),
      sinceInteraction: Math.max(0, adapter.time - adapter._lastInteractionAt),
      emotion: adapter._emotionName,
      rawEmotion: adapter._rawEmotion,
      pad: [adapter._padP, adapter._padA],
      hour: new Date().getHours(),
    },
    innerWidth,
    innerHeight,
    dpr: window.devicePixelRatio,
  }),
};

boot();
