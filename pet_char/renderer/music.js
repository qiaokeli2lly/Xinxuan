// 音乐播放 + 可视化特效：WebAudio 分析节拍，驱动粒子、光环和自动伴舞。
import * as THREE from 'three';

const DANCE_POOL = ['dance', 'spin', 'wave', 'blow_heart', 'raise_hand'];

function makeGlowTexture() {
  const c = document.createElement('canvas');
  c.width = 64;
  c.height = 64;
  const ctx = c.getContext('2d');
  const g = ctx.createRadialGradient(32, 32, 0, 32, 32, 32);
  g.addColorStop(0, 'rgba(255,255,255,1)');
  g.addColorStop(0.35, 'rgba(255,170,220,0.75)');
  g.addColorStop(1, 'rgba(255,120,200,0)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 64, 64);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export class MusicPlayer {
  constructor({ scene, camera, adapter, rim, ringColor = 0xff5fa8 }) {
    this.scene = scene;
    this.camera = camera;
    this.adapter = adapter;
    this.rim = rim || null;
    this.ringColor = ringColor;

    this.ctx = null;
    this.audio = null;
    this.source = null;
    this.analyser = null;
    this.gain = null;
    this.data = null;

    this.playing = false;
    this.paused = false;
    this.ducked = false;
    this.volume = 0.85;
    this.title = '';
    this.startedAt = 0;
    this.pulse = 0;
    this._lastBeat = 0;
    this._danceIn = 7 + Math.random() * 4;
    this._baseRim = rim ? rim.intensity : 1.1;

    this._buildEffects();
  }

  _buildEffects() {
    const count = 220;
    const positions = new Float32Array(count * 3);
    const seeds = new Float32Array(count);
    for (let i = 0; i < count; i += 1) {
      const angle = Math.random() * Math.PI * 2;
      const radius = 0.35 + Math.random() * 0.9;
      positions[i * 3] = Math.cos(angle) * radius;
      positions[i * 3 + 1] = Math.random() * 1.7;
      positions[i * 3 + 2] = Math.sin(angle) * radius * 0.7;
      seeds[i] = 0.3 + Math.random() * 0.9;
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    this._seeds = seeds;
    this._positions = positions;

    const mat = new THREE.PointsMaterial({
      size: 0.055,
      map: makeGlowTexture(),
      transparent: true,
      opacity: 0,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      color: 0xffc2e2,
    });
    this.particles = new THREE.Points(geo, mat);
    this.particles.visible = false;
    this.particles.renderOrder = 3;
    this.scene.add(this.particles);

    const ringMat = new THREE.MeshBasicMaterial({
      color: this.ringColor,
      transparent: true,
      opacity: 0,
      side: THREE.DoubleSide,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    this.ring = new THREE.Mesh(
      new THREE.RingGeometry(0.46, 0.58, 64),
      ringMat,
    );
    this.ring.rotation.x = -Math.PI / 2;
    this.ring.position.y = 0.012;
    this.ring.visible = false;
    this.ring.renderOrder = 2;
    this.scene.add(this.ring);
  }

  _ensureAudio() {
    if (this.ctx) return;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    this.ctx = new AudioCtx();
    this.audio = new Audio();
    this.audio.loop = false;
    this.audio.volume = 1;
    this.source = this.ctx.createMediaElementSource(this.audio);
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 256;
    this.analyser.smoothingTimeConstant = 0.78;
    this.gain = this.ctx.createGain();
    this.gain.gain.value = 0.85;
    this.source.connect(this.analyser);
    this.analyser.connect(this.gain);
    this.gain.connect(this.ctx.destination);
    this.data = new Uint8Array(this.analyser.frequencyBinCount);
    this.audio.addEventListener('ended', () => this.stop());
  }

  _targetGain() {
    // 语音 duck 时压到约 26%，与历史 0.85 -> 0.22 的听感一致。
    return this.volume * (this.ducked ? 0.26 : 1);
  }

  async start(track) {
    if (!track || !track.url) return { ok: false, reason: 'no_track' };
    this._ensureAudio();
    try {
      if (this.ctx.state === 'suspended') await this.ctx.resume();
      this.audio.pause();
      this.audio.src = track.url;
      this.audio.currentTime = 0;
      this.paused = false;
      this.ducked = false;
      this.gain.gain.cancelScheduledValues(this.ctx.currentTime);
      this.gain.gain.setValueAtTime(0.0001, this.ctx.currentTime);
      this.gain.gain.linearRampToValueAtTime(
        this._targetGain(), this.ctx.currentTime + 0.6);
      await this.audio.play();
      this.playing = true;
      this.title = track.title || '';
      this.startedAt = performance.now();
      this._danceIn = 5 + Math.random() * 3;
      this.particles.visible = true;
      this.ring.visible = true;
      return { ok: true, title: this.title };
    } catch (err) {
      console.warn('[music] play failed:', err?.message || err);
      return { ok: false, reason: String(err?.message || err) };
    }
  }

  pause() {
    if (!this.playing || this.paused) return { ok: true, paused: true };
    try {
      this.audio.pause();
      this.paused = true;
    } catch (_) {}
    return { ok: true, paused: true };
  }

  async resume() {
    if (!this.playing || !this.paused) return { ok: true, paused: false };
    try {
      if (this.ctx?.state === 'suspended') await this.ctx.resume();
      await this.audio.play();
      this.paused = false;
    } catch (err) {
      return { ok: false, reason: String(err?.message || err) };
    }
    return { ok: true, paused: false };
  }

  toggle() {
    return this.paused ? this.resume() : this.pause();
  }

  setVolume(value) {
    const v = Math.max(0, Math.min(1, Number(value) || 0));
    this.volume = v;
    if (this.ctx && this.gain && this.playing) {
      const t = this.ctx.currentTime;
      this.gain.gain.cancelScheduledValues(t);
      this.gain.gain.linearRampToValueAtTime(this._targetGain(), t + 0.12);
    }
    return { ok: true, volume: v };
  }

  stop() {
    if (!this.playing) return;
    this.playing = false;
    this.paused = false;
    this.ducked = false;
    this.title = '';
    try {
      if (this.ctx && this.gain) {
        const t = this.ctx.currentTime;
        this.gain.gain.cancelScheduledValues(t);
        this.gain.gain.setValueAtTime(this.gain.gain.value, t);
        this.gain.gain.linearRampToValueAtTime(0.0001, t + 0.45);
        setTimeout(() => {
          try { this.audio.pause(); } catch (_) {}
        }, 480);
      }
    } catch (_) {}
    if (this.rim) this.rim.intensity = this._baseRim;
    this.pulse = 0;
  }

  // 语音说话时压低背景音乐（ducking），说完恢复。
  setDuck(ducked) {
    if (!this.ctx || !this.gain || !this.playing) return;
    this.ducked = Boolean(ducked);
    try {
      const t = this.ctx.currentTime;
      this.gain.gain.cancelScheduledValues(t);
      this.gain.gain.setValueAtTime(Math.max(0.0001, this.gain.gain.value), t);
      this.gain.gain.linearRampToValueAtTime(this._targetGain(), t + 0.25);
    } catch (_) {}
  }

  get state() {
    return {
      playing: this.playing,
      paused: this.paused,
      title: this.title,
      volume: this.volume,
      elapsed: this.playing ? (performance.now() - this.startedAt) / 1000 : 0,
      position: this.audio ? this.audio.currentTime : 0,
      duration: this.audio && Number.isFinite(this.audio.duration)
        ? this.audio.duration : 0,
    };
  }

  update(dt) {
    if (!this.playing || !this.analyser) {
      // 停止后特效淡出
      if (this.particles.visible) {
        const m = this.particles.material;
        m.opacity = Math.max(0, m.opacity - dt * 1.6);
        this.ring.material.opacity = Math.max(0, this.ring.material.opacity - dt * 1.6);
        if (m.opacity <= 0.01) {
          this.particles.visible = false;
          this.ring.visible = false;
        }
      }
      return;
    }

    this.analyser.getByteFrequencyData(this.data);
    const bass = this._avg(1, 8);
    const mid = this._avg(8, 28);
    const high = this._avg(28, 90);
    const now = performance.now() / 1000;

    // 简易节拍检测：低频突变 → 脉冲
    if (bass > 0.58 && now - this._lastBeat > 0.22) {
      this._lastBeat = now;
      this.pulse = Math.min(1, this.pulse + 0.55);
    }
    this.pulse = Math.max(0, this.pulse - dt * 2.2);

    const energy = 0.25 + bass * 0.75 + this.pulse * 0.35;

    // 粒子：向上飘，越靠上越淡，随低频闪烁
    const pos = this._positions;
    for (let i = 0; i < this._seeds.length; i += 1) {
      const iy = i * 3 + 1;
      pos[iy] += dt * (0.18 + this._seeds[i] * 0.5) * (0.6 + bass);
      if (pos[iy] > 1.85) {
        const angle = Math.random() * Math.PI * 2;
        const radius = 0.35 + Math.random() * 0.9;
        pos[i * 3] = Math.cos(angle) * radius;
        pos[iy] = 0.02;
        pos[i * 3 + 2] = Math.sin(angle) * radius * 0.7;
      }
    }
    this.particles.geometry.attributes.position.needsUpdate = true;
    this.particles.material.opacity = 0.18 + energy * 0.5;
    this.particles.material.size = 0.045 + bass * 0.045;

    // 地面光环：随节拍扩散
    const scale = 1 + this.pulse * 0.55 + bass * 0.18;
    this.ring.scale.setScalar(scale);
    this.ring.material.opacity = 0.22 + energy * 0.45;
    this.ring.rotation.z += dt * (0.25 + high * 0.8);

    if (this.rim) this.rim.intensity = this._baseRim + energy * 1.2;

    // 自动伴舞：隔几秒来一个小动作，不打断当前动作
    this._danceIn -= dt;
    const busy = Boolean(this.adapter.action && this.adapter.action.id);
    if (this._danceIn <= 0 && !busy) {
      this._danceIn = 8 + Math.random() * 5;
      const id = DANCE_POOL[Math.floor(Math.random() * DANCE_POOL.length)];
      this.adapter.playAction(id);
    }
  }

  _avg(from, to) {
    let sum = 0;
    let n = 0;
    for (let i = from; i < Math.min(to, this.data.length); i += 1) {
      sum += this.data[i];
      n += 1;
    }
    return n ? sum / n / 255 : 0;
  }
}
