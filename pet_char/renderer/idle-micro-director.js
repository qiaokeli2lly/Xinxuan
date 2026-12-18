// 不经意待机微表演调度器。
//
// 这里只产出“看哪里、头部小角度、用哪个表情”的归一化状态，不直接操作骨骼。
// VRMAdapter 负责把状态安全地叠加到 LookAt、表情和 head 骨骼上。
// 手部/全身动作不在这里伪造，后续由经过授权的 .vrma 片段承担。

const clamp01 = (v) => Math.max(0, Math.min(1, v));
const smooth = (t) => {
  const x = clamp01(t);
  return x * x * (3 - 2 * x);
};

// 关键帧：[时间比例, 数值...]。时间比例会乘上 duration。
const PRESETS = {
  glance_side: {
    duration: 3.8,
    weight: 0.9,
    gaze: [
      [0.0, 0, 0.02],
      [0.24, 0.42, 0.03],
      [0.62, 0.36, 0.01],
      [1.0, 0, 0.02],
    ],
    headY: [
      [0.0, 0],
      [0.28, 0.085],
      [0.66, 0.068],
      [1.0, 0],
    ],
  },
  look_down: {
    duration: 4.4,
    weight: 0.82,
    gaze: [
      [0.0, 0, 0],
      [0.3, 0.03, -0.42],
      [0.72, 0.02, -0.36],
      [1.0, 0, 0],
    ],
    headX: [
      [0.0, 0],
      [0.32, 0.07],
      [0.72, 0.058],
      [1.0, 0],
    ],
    expression: 'relaxed',
    expressionWeight: 0.32,
  },
  look_around: {
    duration: 5.4,
    weight: 0.76,
    gaze: [
      [0.0, 0, 0.01],
      [0.18, -0.38, 0.03],
      [0.4, -0.31, 0.01],
      [0.58, 0.36, -0.01],
      [0.8, 0.29, 0.01],
      [1.0, 0, 0.01],
    ],
    headY: [
      [0.0, 0],
      [0.2, -0.075],
      [0.42, -0.058],
      [0.6, 0.072],
      [0.82, 0.056],
      [1.0, 0],
    ],
  },
  shy_smile: {
    duration: 4.8,
    weight: 0.9,
    mirrorable: true,
    gaze: [
      [0.0, 0, 0],
      [0.28, 0.2, -0.34],
      [0.72, 0.16, -0.3],
      [1.0, 0, 0],
    ],
    headX: [
      [0.0, 0],
      [0.3, 0.06],
      [0.72, 0.05],
      [1.0, 0],
    ],
    headZ: [
      [0.0, 0],
      [0.34, 0.05],
      [0.72, 0.04],
      [1.0, 0],
    ],
    expression: 'happy',
    expressionWeight: 0.55,
  },
  quiet_tilt: {
    duration: 3.6,
    weight: 0.72,
    mirrorable: true,
    gaze: [
      [0.0, 0, 0],
      [0.34, 0.12, -0.08],
      [0.7, 0.1, -0.05],
      [1.0, 0, 0],
    ],
    headZ: [
      [0.0, 0],
      [0.36, 0.07],
      [0.7, 0.054],
      [1.0, 0],
    ],
    expression: 'happy',
    expressionWeight: 0.34,
  },
};

const WEIGHTS = {
  glance_side: 3,
  look_down: 2,
  look_around: 2,
  shy_smile: 2,
  quiet_tilt: 1,
};

function sampleTrack(keys, progress, valueIndex) {
  if (!Array.isArray(keys) || !keys.length) return 0;
  if (progress <= keys[0][0]) return keys[0][valueIndex] ?? 0;
  const last = keys[keys.length - 1];
  if (progress >= last[0]) return last[valueIndex] ?? 0;

  for (let i = 0; i < keys.length - 1; i += 1) {
    const a = keys[i];
    const b = keys[i + 1];
    if (progress >= a[0] && progress <= b[0]) {
      const span = Math.max(1e-5, b[0] - a[0]);
      const u = smooth((progress - a[0]) / span);
      return (a[valueIndex] ?? 0) * (1 - u) + (b[valueIndex] ?? 0) * u;
    }
  }
  return last[valueIndex] ?? 0;
}

export class IdleMicroDirector {
  constructor({
    enabled = true,
    random = Math.random,
    intervals = {},
    interactionDelay = [3, 7],
    interruptDelay = [3, 6],
    idleSecondsThreshold = 2.5,
    pointerIdleSecondsThreshold = 1.8,
  } = {}) {
    this.enabled = Boolean(enabled);
    this._random = random;
    this._intervals = {
      firstMin: intervals.firstMin ?? 2.5,
      firstMax: intervals.firstMax ?? 5,
      min: intervals.min ?? 4.5,
      max: intervals.max ?? 9,
    };
    this._interactionDelay = interactionDelay;
    this._interruptDelay = interruptDelay;
    this._idleSecondsThreshold = idleSecondsThreshold;
    this._pointerIdleSecondsThreshold = pointerIdleSecondsThreshold;

    this.time = 0;
    this.active = null;
    this.nextStartAt = this._range(this._intervals.firstMin, this._intervals.firstMax);
    this.count = 0;
    this.lastId = null;
    this.lastInterruptReason = null;
  }

  configure({ enabled, intervals } = {}) {
    if (typeof enabled === 'boolean') this.enabled = enabled;
    if (intervals && typeof intervals === 'object') {
      this._intervals = { ...this._intervals, ...intervals };
    }
  }

  reset(time = this.time) {
    this.time = time;
    this.active = null;
    this.lastInterruptReason = 'reset';
    this.nextStartAt = time + this._range(this._intervals.firstMin, this._intervals.firstMax);
  }

  noteInteraction(time = this.time) {
    this.time = time;
    if (this.active) this._interrupt(time, 'interaction');
    this.nextStartAt = time + this._range(...this._interactionDelay);
  }

  interrupt(time = this.time, reason = 'interrupt') {
    if (!this.active) return false;
    this._interrupt(time, reason);
    return true;
  }

  update(time, context = {}) {
    this.time = time;
    if (!this.enabled || context.hidden) {
      if (this.active) this._interrupt(time, context.reason || 'disabled');
      return this._emptyState();
    }

    const idleSeconds = Number(context.idleSeconds) || 0;
    const pointerIdleSeconds = Number(context.pointerIdleSeconds) || 0;
    const blocked = Boolean(context.blocked)
      || idleSeconds < this._idleSecondsThreshold
      || pointerIdleSeconds < this._pointerIdleSecondsThreshold;

    if (blocked) {
      if (this.active) {
        this._interrupt(time, context.reason || 'blocked');
      } else if (time >= this.nextStartAt) {
        // 鼠标还在动/刚互动时不要反复尝试启动。
        this.nextStartAt = time + 1.5;
      }
      return this._emptyState();
    }

    if (!this.active && time >= this.nextStartAt) {
      this._start(time);
    }

    if (!this.active) return this._emptyState();

    const elapsed = time - this.active.startedAt;
    const duration = this.active.duration;
    if (elapsed >= duration) {
      this._finish(time);
      return this._emptyState();
    }

    const p = clamp01(elapsed / duration);
    const enter = 0.55;
    const exit = 0.85;
    const envelope = smooth(elapsed / enter)
      * smooth((duration - elapsed) / exit);
    const preset = this.active.preset;
    const mirror = this.active.mirror;

    const gazeX = sampleTrack(preset.gaze, p, 1) * mirror;
    const gazeY = sampleTrack(preset.gaze, p, 2);
    const headX = sampleTrack(preset.headX, p, 1);
    const headY = sampleTrack(preset.headY, p, 1) * mirror;
    const headZ = sampleTrack(preset.headZ, p, 1) * mirror;

    return {
      active: true,
      id: this.active.id,
      elapsed,
      duration,
      progress: p,
      weight: envelope * (preset.weight ?? 1),
      gaze: { x: gazeX, y: gazeY },
      head: { x: headX, y: headY, z: headZ },
      expression: preset.expression
        ? {
            name: preset.expression,
            weight: (preset.expressionWeight ?? 0.3) * envelope,
          }
        : null,
    };
  }

  debug() {
    return {
      enabled: this.enabled,
      active: this.active?.id || null,
      elapsed: this.active ? this.time - this.active.startedAt : 0,
      duration: this.active?.duration || null,
      nextIn: Math.max(0, this.nextStartAt - this.time),
      count: this.count,
      lastId: this.lastId,
      lastInterruptReason: this.lastInterruptReason,
      intervals: { ...this._intervals },
    };
  }

  _start(time) {
    const id = this._pickId();
    const preset = PRESETS[id];
    this.active = {
      id,
      preset,
      startedAt: time,
      duration: preset.duration,
      mirror: preset.mirrorable && this._random() < 0.5 ? -1 : 1,
    };
    this.count += 1;
    this.lastId = id;
    this.lastInterruptReason = null;
  }

  _finish(time) {
    const id = this.active?.id;
    this.active = null;
    this.nextStartAt = time + this._range(this._intervals.min, this._intervals.max);
    this.lastInterruptReason = `finished:${id}`;
  }

  _interrupt(time, reason) {
    const id = this.active?.id;
    this.active = null;
    this.lastInterruptReason = `${reason}:${id || 'none'}`;
    this.nextStartAt = time + this._range(...this._interruptDelay);
  }

  _pickId() {
    const entries = Object.entries(WEIGHTS);
    const pool = [];
    for (const [id, weight] of entries) {
      const repeatPenalty = id === this.lastId ? 0.25 : 1;
      const count = Math.max(1, Math.round(weight * repeatPenalty));
      for (let i = 0; i < count; i += 1) pool.push(id);
    }
    return pool[Math.floor(this._random() * pool.length)] || 'glance_side';
  }

  _range(min, max) {
    const lo = Number.isFinite(min) ? min : 8;
    const hi = Number.isFinite(max) ? max : lo + 8;
    return lo + this._random() * Math.max(0.1, hi - lo);
  }

  _emptyState() {
    return {
      active: false,
      weight: 0,
      gaze: { x: 0, y: 0 },
      head: { x: 0, y: 0, z: 0 },
      expression: null,
    };
  }
}

export const IDLE_MICRO_PRESET_IDS = Object.keys(PRESETS);
