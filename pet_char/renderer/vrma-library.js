// VRMA 小动作素材库。
//
// 只负责清单读取、按模型 retarget、缓存 AnimationClip 和一次性播放；
// 是否允许某类模型播放、何时随机调度，由 VRMAdapter / 后续调度器决定。
// 没有清单或没有 .vrma 时保持空闲，不影响现有待机和表情系统。

import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import {
  VRMAnimationLoaderPlugin,
  createVRMAnimationClip,
} from '@pixiv/three-vrm-animation';

const ID_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/i;
const FILE_RE = /^[a-z0-9][a-z0-9._-]{0,120}\.vrma$/i;

function stemOf(modelName) {
  return String(modelName || '')
    .split(/[\\/]/)
    .pop()
    .replace(/\.vrm$/i, '')
    .toLowerCase();
}

export class VrmaMotionLibrary {
  constructor({ baseUrl = '/motions/idle/', fetchImpl = fetch } = {}) {
    this.baseUrl = baseUrl.endsWith('/') ? baseUrl : `${baseUrl}/`;
    // 不能直接保存裸 fetch 后以 this._fetch() 调用，否则 Chromium 会因 receiver 错误抛 Illegal invocation。
    this._fetch = typeof fetchImpl === 'function'
      ? fetchImpl.bind(globalThis)
      : (...args) => fetch(...args);
    this._manifest = { version: 1, clips: [] };
    this._manifestLoaded = false;
    this._loadingManifest = null;
    this._clipCache = new Map();
    this._loadingClips = new Map();
    this._current = null;
    this._mixer = null;
    this._vrm = null;
    this._modelStem = '';
  }

  setRig({ mixer, vrm, modelName } = {}) {
    this.stop(0.12, { notify: false });
    this._mixer = mixer || null;
    this._vrm = vrm || null;
    this._modelStem = stemOf(modelName);
    // clip 绑定具体 VRM humanoid，模型切换后旧缓存不能复用。
    this._clipCache.clear();
    this._loadingClips.clear();
  }

  async loadManifest({ force = false } = {}) {
    if (this._manifestLoaded && !force) return this._manifest;
    if (this._loadingManifest && !force) return this._loadingManifest;

    this._loadingManifest = (async () => {
      try {
        const response = await this._fetch(`${this.baseUrl}manifest.json`, {
          cache: 'no-cache',
        });
        if (!response.ok) throw new Error(`manifest HTTP ${response.status}`);
        const data = await response.json();
        const clips = Array.isArray(data.clips)
          ? data.clips.filter((clip) => this._isValidEntry(clip))
          : [];
        this._manifest = { ...data, clips };
        this._manifestLoaded = true;
        return this._manifest;
      } catch (err) {
        // 开发目录/旧打包版本没有 motions 目录时按空库处理。
        this._manifest = { version: 1, clips: [], error: String(err?.message || err) };
        this._manifestLoaded = true;
        return this._manifest;
      } finally {
        this._loadingManifest = null;
      }
    })();

    return this._loadingManifest;
  }

  isPlaying() {
    return Boolean(this._current);
  }

  list() {
    return this._manifest.clips.map((clip) => ({
      id: clip.id,
      label: clip.label || clip.id,
      duration: clip.duration ?? null,
      loop: Boolean(clip.loop),
      trigger: clip.trigger || 'manual',
      tags: clip.tags || [],
      idleEligible: Boolean(clip.idleEligible),
      idleWeight: Number(clip.idleWeight ?? clip.weight ?? 1),
      idleCooldownSeconds: Number(clip.idleCooldownSeconds ?? clip.cooldownSeconds ?? 0),
      cooldownSeconds: Number(clip.cooldownSeconds ?? 0),
      allowedTiers: clip.allowedTiers || [],
      source: clip.source?.name || null,
    }));
  }

  find(id) {
    const key = String(id || '');
    return this._manifest.clips.find((clip) => clip.id === key) || null;
  }

  canPlay(id, context = {}) {
    const entry = this.find(id);
    if (!entry) return { ok: false, reason: 'unknown_vrma' };
    if (!this._mixer || !this._vrm) return { ok: false, reason: 'rig_not_ready' };

    const tier = context.tier || 'unknown';
    if (Array.isArray(entry.allowedTiers) && entry.allowedTiers.length
      && !entry.allowedTiers.includes(tier)) {
      return { ok: false, reason: 'tier_blocked', tier };
    }

    const stem = this._modelStem || stemOf(context.modelName);
    const blockedStems = (entry.blockedStems || []).map((s) => String(s).toLowerCase());
    if (stem && blockedStems.some((pattern) => stem.includes(pattern))) {
      return { ok: false, reason: 'stem_blocked', stem };
    }

    const allowedStems = (entry.allowedStems || []).map((s) => String(s).toLowerCase());
    if (allowedStems.length && stem
      && !allowedStems.some((pattern) => stem.includes(pattern))) {
      return { ok: false, reason: 'stem_not_allowed', stem };
    }

    return { ok: true, entry };
  }

  async play(id, options = {}) {
    const check = this.canPlay(id, options);
    if (!check.ok) return check;
    const entry = check.entry;

    try {
      const clip = await this._loadClip(entry);
      if (!this._mixer || !this._vrm) return { ok: false, reason: 'rig_gone' };

      this.stop(options.fadeOut ?? 0.18, { notify: false });

      const action = this._mixer.clipAction(clip);
      action.reset();
      action.setLoop(
        entry.loop ? THREE.LoopRepeat : THREE.LoopOnce,
        Infinity,
      );
      action.clampWhenFinished = !entry.loop;
      action.setEffectiveWeight(1);
      action.fadeIn(options.fadeIn ?? 0.22).play();

      const current = {
        id: entry.id,
        action,
        startedAt: options.now?.() ?? performance.now() / 1000,
        duration: entry.duration || clip.duration || 0,
        finished: false,
        onFinish: options.onFinish,
      };
      this._current = current;

      if (!entry.loop) {
        const onFinished = (event) => {
          if (event.action !== action || current.finished) return;
          current.finished = true;
          this._mixer?.removeEventListener('finished', onFinished);
          if (this._current === current) this._current = null;
          options.onFinish?.({ completed: true, id: entry.id });
        };
        this._mixer.addEventListener('finished', onFinished);
        current.cleanup = () => this._mixer?.removeEventListener('finished', onFinished);
      }

      options.onStart?.(entry);
      return { ok: true, id: entry.id, duration: current.duration };
    } catch (err) {
      return {
        ok: false,
        reason: 'load_failed',
        error: String(err?.message || err),
      };
    }
  }

  stop(fadeSeconds = 0.18, { notify = true } = {}) {
    const current = this._current;
    if (!current) return { ok: true, stopped: false };
    this._current = null;
    current.cleanup?.();
    try {
      if (fadeSeconds > 0) current.action.fadeOut(fadeSeconds);
      else current.action.stop();
    } catch (_) {
      // mixer/action 已释放时忽略。
    }
    if (notify) {
      queueMicrotask(() => {
        try {
          current.onFinish?.({ completed: false, id: current.id, interrupted: true });
        } catch (_) {}
      });
    }
    return { ok: true, stopped: true, id: current.id };
  }

  debug() {
    return {
      manifestLoaded: this._manifestLoaded,
      count: this._manifest.clips.length,
      clips: this.list(),
      current: this._current?.id || null,
      cacheSize: this._clipCache.size,
      error: this._manifest.error || null,
    };
  }

  _isValidEntry(clip) {
    return clip
      && ID_RE.test(String(clip.id || ''))
      && FILE_RE.test(String(clip.file || ''));
  }

  _resolveUrl(file) {
    const name = String(file || '');
    if (!FILE_RE.test(name) || name.includes('..')) {
      throw new Error('invalid_vrma_file');
    }
    return `${this.baseUrl}${encodeURIComponent(name)}`;
  }

  async _loadClip(entry) {
    const cacheKey = `${this._vrm?.uuid || 'vrm'}:${entry.file}`;
    if (this._clipCache.has(cacheKey)) return this._clipCache.get(cacheKey);
    if (this._loadingClips.has(cacheKey)) return this._loadingClips.get(cacheKey);

    const promise = (async () => {
      const loader = new GLTFLoader();
      loader.register((parser) => new VRMAnimationLoaderPlugin(parser));
      const gltf = await loader.loadAsync(this._resolveUrl(entry.file));
      const animation = gltf.userData.vrmAnimations?.[0];
      if (!animation) throw new Error('no_vrm_animation');
      const clip = createVRMAnimationClip(animation, this._vrm);
      clip.name = `vrma:${entry.id}`;
      this._clipCache.set(cacheKey, clip);
      return clip;
    })().finally(() => this._loadingClips.delete(cacheKey));

    this._loadingClips.set(cacheKey, promise);
    return promise;
  }
}
