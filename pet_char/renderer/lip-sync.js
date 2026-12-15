// 音频驱动的 VRM 口型：用 AnalyserNode 提取响度与频段能量，
// 映射到 VRM 内置元音表情 aa / ih / ou / ee / oh。
// 只输出 0~1 权重，由 vrm-adapter 在每帧写表情时统一应用。

const VISEMES = ['aa', 'ih', 'ou', 'ee', 'oh'];

// 频段范围（Hz），按常见人声共振峰粗略划分。
const BANDS = {
  low: [85, 300],    // 圆唇音 ou/oh
  mid: [300, 900],   // 开口音 aa
  high: [900, 3000], // 扁唇音 ih/ee
};

function clamp01(v) {
  return Math.max(0, Math.min(1, v));
}

export class LipSyncPlayer {
  constructor() {
    this.ctx = null;
    this.analyser = null;
    this.freq = null;
    this.time = null;

    this.audio = null;
    this.source = null;
    this.active = false;
    this.url = '';

    // 平滑后的元音权重
    this.weights = { aa: 0, ih: 0, ou: 0, ee: 0, oh: 0 };
    this._level = 0;
    this.onEnded = null;
    this.onError = null;
  }

  _ensureContext() {
    if (this.ctx) return;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    this.ctx = new AudioCtx();
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 256;
    this.analyser.smoothingTimeConstant = 0.55;
    this.freq = new Uint8Array(this.analyser.frequencyBinCount);
    this.time = new Uint8Array(this.analyser.fftSize);
  }

  async play(url) {
    if (!url) return { ok: false, reason: 'empty_url' };
    this.stop();
    this._ensureContext();
    try {
      if (this.ctx.state === 'suspended') await this.ctx.resume();

      const audio = new Audio();
      audio.crossOrigin = 'anonymous';
      audio.preload = 'auto';
      audio.src = url;

      const source = this.ctx.createMediaElementSource(audio);
      source.connect(this.analyser);
      this.analyser.connect(this.ctx.destination);

      this.audio = audio;
      this.source = source;
      this.url = url;
      this.active = true;

      audio.addEventListener('ended', () => this._finish(true));
      audio.addEventListener('error', () => this._finish(false));

      await audio.play();
      return { ok: true };
    } catch (err) {
      console.warn('[lipsync] play failed:', err?.message || err);
      this._cleanupAudio();
      this.active = false;
      if (this.onError) this.onError(err);
      return { ok: false, reason: String(err?.message || err) };
    }
  }

  _finish(success) {
    const wasActive = this.active;
    this.active = false;
    this._resetWeights();
    this._cleanupAudio();
    if (wasActive && this.onEnded) this.onEnded(success);
  }

  _cleanupAudio() {
    try {
      if (this.audio) {
        this.audio.pause();
        this.audio.removeAttribute('src');
        this.audio.load();
      }
    } catch (_) {}
    try {
      if (this.source) this.source.disconnect();
    } catch (_) {}
    this.audio = null;
    this.source = null;
    this.url = '';
  }

  stop() {
    if (!this.active && !this.audio) {
      this._resetWeights();
      return;
    }
    this.active = false;
    this._resetWeights();
    this._cleanupAudio();
  }

  _resetWeights() {
    for (const k of VISEMES) this.weights[k] = 0;
    this._level = 0;
  }

  _bandEnergy(lowHz, highHz) {
    const sr = this.ctx.sampleRate;
    const binHz = sr / this.analyser.fftSize;
    const start = Math.max(1, Math.floor(lowHz / binHz));
    const end = Math.min(this.freq.length - 1, Math.ceil(highHz / binHz));
    let sum = 0;
    let n = 0;
    for (let i = start; i <= end; i += 1) {
      sum += this.freq[i];
      n += 1;
    }
    return n ? sum / n / 255 : 0;
  }

  /** 每帧调用，返回当前五元音权重；非播放时返回全 0。 */
  update(dt = 1 / 60) {
    if (!this.active || !this.analyser) {
      // release 平滑归零，避免突然闭嘴
      const k = 1 - Math.exp(-10 * dt);
      for (const v of VISEMES) this.weights[v] += (0 - this.weights[v]) * k;
      return this.weights;
    }

    this.analyser.getByteFrequencyData(this.freq);
    this.analyser.getByteTimeDomainData(this.time);

    // 时域 RMS → 整体响度/开口度
    let sumSq = 0;
    for (let i = 0; i < this.time.length; i += 1) {
      const x = (this.time[i] - 128) / 128;
      sumSq += x * x;
    }
    const rms = Math.sqrt(sumSq / this.time.length);
    const level = clamp01((rms - 0.01) * 3.2);

    const low = this._bandEnergy(...BANDS.low);
    const mid = this._bandEnergy(...BANDS.mid);
    const high = this._bandEnergy(...BANDS.high);

    // 频段 → 元音倾向（未归一）
    const target = {
      aa: clamp01(mid * 1.6),
      ih: clamp01(high * 1.5),
      ee: clamp01(high * 1.1 + mid * 0.25),
      ou: clamp01(low * 1.4),
      oh: clamp01(low * 0.9 + mid * 0.7),
    };

    // 归一化，让最显著的元音主导，避免五个表情同时拉满
    let maxV = 0.0001;
    for (const v of VISEMES) maxV = Math.max(maxV, target[v]);
    const gate = level > 0.04 ? 1 : level / 0.04;
    const loudness = clamp01(0.25 + level * 1.5);

    // attack 快、release 稍慢，更像说话而不是抖动
    const attackK = 1 - Math.exp(-28 * dt);
    const releaseK = 1 - Math.exp(-12 * dt);
    for (const v of VISEMES) {
      const goal = (target[v] / maxV) * loudness * gate * 0.95;
      const k = goal > this.weights[v] ? attackK : releaseK;
      this.weights[v] += (goal - this.weights[v]) * k;
      this.weights[v] = clamp01(this.weights[v]);
    }
    this._level = level;
    return this.weights;
  }
}

export { VISEMES };
