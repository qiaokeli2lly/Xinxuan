// 音频驱动的 VRM 口型：用 AnalyserNode 提取响度与频段能量，
// 映射到 VRM 内置元音表情 aa / ih / ou / ee / oh。
// 只输出 0~1 权重，由 vrm-adapter 在每帧写表情时统一应用。

const VISEMES = ['aa', 'ih', 'ou', 'ee', 'oh'];

// VRoid 系模型的 aa/ih/ou/ee/oh 是独立 morph，横纵幅度都偏大：
// 五个同时叠加会把嘴撑爆、露出红色口腔材质（看起来像下巴发红）。
// 因此一次只让一个主元音出声，并给总开口度设上限。
const MAX_MOUTH_WEIGHT = 0.55;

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
    this._vowel = 'aa';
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

  // 被队列主动打断时走结束回调，让等待 ended 的播放 Promise 能释放。
  cancel() {
    if (this.active || this.audio) {
      this._finish(false);
    } else {
      this.stop();
    }
  }

  _resetWeights() {
    for (const k of VISEMES) this.weights[k] = 0;
    this._level = 0;
    this._vowel = 'aa';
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
    const scores = {
      aa: mid * 1.6 + low * 0.15,
      ih: high * 1.5,
      ee: high * 1.1 + mid * 0.25,
      ou: low * 1.4,
      oh: low * 0.9 + mid * 0.7,
    };

    // 一次只选一个主元音；轻微迟滞避免频谱抖动时嘴型来回跳。
    let best = this._vowel;
    let bestScore = scores[best] || 0;
    for (const v of VISEMES) {
      if (v === best) continue;
      if (scores[v] > bestScore * 1.18 + 0.015) {
        best = v;
        bestScore = scores[v];
      }
    }
    this._vowel = best;

    const gate = level > 0.04 ? 1 : level / 0.04;
    const loudness = clamp01(0.25 + level * 1.5);
    // 单一口型 + 上限，嘴不会张到露出大片内腔。
    const goal = best ? gate * loudness * MAX_MOUTH_WEIGHT : 0;

    // attack 快、release 稍慢，更像说话而不是抖动
    const attackK = 1 - Math.exp(-28 * dt);
    const releaseK = 1 - Math.exp(-12 * dt);
    for (const v of VISEMES) {
      const target = v === best ? goal : 0;
      const k = target > this.weights[v] ? attackK : releaseK;
      this.weights[v] += (target - this.weights[v]) * k;
      this.weights[v] = clamp01(this.weights[v]);
    }

    // 元音交替的瞬间两个权重会短暂重叠，兜一个总上限。
    let total = 0;
    for (const v of VISEMES) total += this.weights[v];
    if (total > MAX_MOUTH_WEIGHT) {
      const k = MAX_MOUTH_WEIGHT / total;
      for (const v of VISEMES) this.weights[v] *= k;
    }
    this._level = level;
    return this.weights;
  }
}

export { VISEMES };
