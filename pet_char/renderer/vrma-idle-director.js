// 闲置 VRMA 长动作调度器。
//
// 与 IdleMicroDirector 分开：微表演是几秒内的视线/表情，VRMA 是 7–12 秒的
// 全身片段。这里只负责“什么时候允许选一个片段”和片段冷却，不直接操作骨骼。
// 播放、打断和回 idle 由 VRMAdapter / VrmaMotionLibrary 完成。

const DEFAULTS = {
  firstMin: 6,
  firstMax: 10,
  min: 12,
  max: 24,
  interactionMin: 5,
  interactionMax: 10,
  interruptMin: 4,
  interruptMax: 8,
  minIdleSeconds: 6,
  minPointerIdleSeconds: 4,
};

function toNumber(value, fallback) {
  const n = Number(value);
  return Number.isFinite(n) && n >= 0 ? n : fallback;
}

export class VrmaIdleDirector {
  constructor({ enabled = false, random = Math.random, ...options } = {}) {
    this.enabled = Boolean(enabled);
    this._random = random;
    this._options = { ...DEFAULTS };
    this.configure(options);
    this.time = 0;
    this.nextStartAt = this._range(this._options.firstMin, this._options.firstMax);
    this.lastId = null;
    this.startedCount = 0;
    this.finishedCount = 0;
    this.interruptedCount = 0;
    this.lastReason = null;
    this._lastPlayedAt = new Map();
  }

  configure(options = {}) {
    if (typeof options.enabled === 'boolean') this.enabled = options.enabled;
    const map = {
      firstMin: 'firstMin',
      firstMax: 'firstMax',
      min: 'min',
      max: 'max',
      interactionMin: 'interactionMin',
      interactionMax: 'interactionMax',
      interruptMin: 'interruptMin',
      interruptMax: 'interruptMax',
      minIdleSeconds: 'minIdleSeconds',
      minPointerIdleSeconds: 'minPointerIdleSeconds',
    };
    for (const [source, target] of Object.entries(map)) {
      if (options[source] !== undefined) {
        this._options[target] = toNumber(options[source], this._options[target]);
      }
    }
    return this._options;
  }

  reset(time = this.time) {
    this.time = time;
    this.nextStartAt = time + this._range(this._options.firstMin, this._options.firstMax);
    this.lastReason = 'reset';
  }

  noteInteraction(time = this.time) {
    this.time = time;
    this.nextStartAt = time + this._range(
      this._options.interactionMin,
      this._options.interactionMax,
    );
    this.lastReason = 'interaction';
  }

  interrupt(time = this.time, reason = 'interrupt') {
    this.time = time;
    this.interruptedCount += 1;
    this.lastReason = reason;
    this.nextStartAt = time + this._range(
      this._options.interruptMin,
      this._options.interruptMax,
    );
  }

  markStarted(time, clipId) {
    this.time = time;
    this.lastId = clipId;
    this.startedCount += 1;
    this._lastPlayedAt.set(clipId, time);
    // 播放期间由 busy 阻止重入；结束时间未知，先放到很远，finish 时重排。
    this.nextStartAt = Number.POSITIVE_INFINITY;
  }

  markFinished(time, { interrupted = false } = {}) {
    this.time = time;
    if (interrupted) {
      this.interruptedCount += 0; // interrupt() 已计数，避免重复。
      this.nextStartAt = time + this._range(
        this._options.interruptMin,
        this._options.interruptMax,
      );
    } else {
      this.finishedCount += 1;
      this.nextStartAt = time + this._range(this._options.min, this._options.max);
    }
  }

  markFailed(time = this.time) {
    this.time = time;
    this.lastReason = 'load_failed';
    this.nextStartAt = time + 8;
  }

  /**
   * @param {number} time adapter 运行时间（秒）
   * @param {object} context
   * @param {Array<object>} context.clips VrmaMotionLibrary.list() 的片段摘要
   * @param {Function} [context.canPlay] 返回 {ok,reason}
   */
  update(time, context = {}) {
    this.time = time;
    if (!this.enabled || context.hidden || context.blocked || context.busy) {
      return null;
    }

    const idleSeconds = Number(context.idleSeconds) || 0;
    const pointerIdleSeconds = Number(context.pointerIdleSeconds) || 0;
    if (
      idleSeconds < this._options.minIdleSeconds
      || pointerIdleSeconds < this._options.minPointerIdleSeconds
    ) {
      return null;
    }

    if (time < this.nextStartAt) return null;

    const candidates = this._pickCandidates(time, context.clips || [], context.canPlay);
    if (!candidates.length) {
      // 所有片段都在冷却时，隔一段时间再检查，而不是每帧扫描随机池。
      this.nextStartAt = time + 5;
      this.lastReason = 'all_cooldown';
      return null;
    }

    const chosen = this._weightedPick(candidates);
    this.markStarted(time, chosen.id);
    this.lastReason = `started:${chosen.id}`;
    return chosen.id;
  }

  debug() {
    return {
      enabled: this.enabled,
      nextIn: Number.isFinite(this.nextStartAt)
        ? Math.max(0, this.nextStartAt - this.time)
        : null,
      lastId: this.lastId,
      startedCount: this.startedCount,
      finishedCount: this.finishedCount,
      interruptedCount: this.interruptedCount,
      lastReason: this.lastReason,
      options: { ...this._options },
      cooldowns: Object.fromEntries(this._lastPlayedAt),
    };
  }

  _pickCandidates(time, clips, canPlay) {
    const result = [];
    for (const clip of clips) {
      if (!clip?.id || clip.idleEligible !== true) continue;
      const cooldown = Number(clip.idleCooldownSeconds ?? clip.cooldownSeconds ?? 0);
      const lastAt = this._lastPlayedAt.get(clip.id);
      if (Number.isFinite(cooldown) && lastAt !== undefined && time - lastAt < cooldown) {
        continue;
      }
      if (typeof canPlay === 'function') {
        const check = canPlay(clip.id);
        if (!check?.ok) continue;
      }
      result.push({
        id: clip.id,
        weight: Math.max(0.1, Number(clip.idleWeight ?? clip.weight ?? 1)),
      });
    }

    // 避免连续随机到同一个长动作。
    if (result.length > 1 && this.lastId) {
      const filtered = result.filter((clip) => clip.id !== this.lastId);
      if (filtered.length) return filtered;
    }
    return result;
  }

  _weightedPick(candidates) {
    const total = candidates.reduce((sum, clip) => sum + clip.weight, 0);
    let roll = this._random() * total;
    for (const clip of candidates) {
      roll -= clip.weight;
      if (roll <= 0) return clip;
    }
    return candidates[candidates.length - 1];
  }

  _range(min, max) {
    const lo = Math.min(min, max);
    const hi = Math.max(min, max);
    return lo + this._random() * (hi - lo);
  }
}
