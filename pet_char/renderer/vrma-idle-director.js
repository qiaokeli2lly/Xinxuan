// 闲置 VRMA 长动作调度器。
//
// 与 IdleMicroDirector 分开：微表演是几秒内的视线/表情，VRMA 是 7–12 秒的
// 全身片段。这里只负责“什么时候播下一个”和“播哪个”，不直接操作骨骼。
// 播放、打断和回 idle 由 VRMAdapter / VrmaMotionLibrary 完成。
//
// 调度模型是播放列表：所有允许待机的片段地位平等，按洗牌顺序一轮一轮播，
// 演完隔一小段间隔就接下一个。不使用“每片段冷却”——冷却会把池子排空，
// 造成几分钟没有任何动作的空窗。

const DEFAULTS = {
  firstMin: 6,
  firstMax: 10,
  min: 3,
  max: 6,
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
    this._queue = [];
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
    this._queue = [];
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

    const playable = this._playableIds(context.clips || [], context.canPlay);
    if (!playable.length) {
      // 一个可播的都没有（例如清单为空或全部被模型闸门拦下），隔一会儿再看。
      this.nextStartAt = time + 5;
      this.lastReason = 'no_candidate';
      return null;
    }

    const chosen = this._nextFromQueue(playable);
    if (!chosen) {
      this.nextStartAt = time + 5;
      this.lastReason = 'no_candidate';
      return null;
    }

    this.markStarted(time, chosen);
    this.lastReason = `started:${chosen}`;
    return chosen;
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
      queue: [...this._queue],
    };
  }

  /** 当前允许待机且播放资格通过的片段 id 列表（顺序不保证）。 */
  _playableIds(clips, canPlay) {
    const ids = [];
    for (const clip of clips) {
      if (!clip?.id || clip.idleEligible !== true) continue;
      if (typeof canPlay === 'function') {
        const check = canPlay(clip.id);
        if (!check?.ok) continue;
      }
      ids.push(clip.id);
    }
    return ids;
  }

  /**
   * 洗牌轮播：一轮内每个片段恰好出现一次；新一轮第一个不与上一轮最后一个相同。
   * 队列里当前不可播的片段直接丢弃（下一轮重新洗牌时会补回来）。
   */
  _nextFromQueue(playable) {
    const playableSet = new Set(playable);
    const maxTries = playable.length + 2;
    for (let i = 0; i < maxTries; i += 1) {
      if (!this._queue.length) this._refill(playable);
      const id = this._queue.shift();
      if (!id) return null;
      if (!playableSet.has(id)) continue;
      // 不连续播同一个：放回队尾；只有它一个可播时只能照播。
      if (id === this.lastId && playableSet.size > 1) {
        this._queue.push(id);
        continue;
      }
      return id;
    }
    return null;
  }

  /** Fisher–Yates 洗牌；首个与上一轮最后一个相同时与随机位置交换。 */
  _refill(playable) {
    const shuffled = [...playable];
    for (let k = shuffled.length - 1; k > 0; k -= 1) {
      const c = Math.floor(this._random() * (k + 1));
      [shuffled[k], shuffled[c]] = [shuffled[c], shuffled[k]];
    }
    if (shuffled.length > 1 && this.lastId && shuffled[0] === this.lastId) {
      const swapAt = 1 + Math.floor(this._random() * (shuffled.length - 1));
      [shuffled[0], shuffled[swapAt]] = [shuffled[swapAt], shuffled[0]];
    }
    this._queue = shuffled;
  }

  _range(min, max) {
    const lo = Math.min(min, max);
    const hi = Math.max(min, max);
    return lo + this._random() * (hi - lo);
  }
}
