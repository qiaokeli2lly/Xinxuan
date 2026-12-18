// 多句 TTS 顺序播放队列。
//
// 后端按 ||| 拆句后会顺序推送同一 turnId/seq 的音频；本队列保证：
// - 同一轮回复按句播放，不互相打断；
// - 新的一轮或点击语音可以立即清空旧队列；
// - 合成失败的 skipped 事件也能推进 completedSeq，供 Flutter 对齐文字；
// - 音乐压低和说话表情由 onStart/onIdle 在整轮边界处理，避免每句闪烁。

export class SpeechQueue {
  constructor({ playItem, onStart, onIdle, onState } = {}) {
    this._playItem = typeof playItem === 'function' ? playItem : async () => false;
    this._onStart = typeof onStart === 'function' ? onStart : null;
    this._onIdle = typeof onIdle === 'function' ? onIdle : null;
    this._onState = typeof onState === 'function' ? onState : null;

    this._items = [];
    this._current = null;
    this._busy = false;
    this._generation = 0;

    this._turnId = null;
    this._emotion = null;
    this._source = null;
    this._completedSeq = null;
    this._seenSeq = new Set();
    this._pendingSkipped = new Set();
    this._lastEvent = null;
    this._updatedAt = 0;
  }

  enqueue(item = {}) {
    const normalized = this._normalizeItem(item);
    if (!normalized) return { ok: false, reason: 'invalid_item' };

    const interrupt = normalized.interrupt
      || !normalized.turnId
      || (this._turnId && normalized.turnId !== this._turnId && (this._busy || this._items.length));

    if (interrupt) this._interrupt('interrupt');

    if (normalized.turnId) {
      if (this._turnId !== normalized.turnId) this._resetTurn(normalized);
      if (this._isDuplicateSeq(normalized)) {
        return { ok: false, reason: 'duplicate_seq' };
      }
      if (Number.isInteger(normalized.seq)) this._seenSeq.add(normalized.seq);
    } else if (interrupt) {
      // 点击/试听等无轮次语音插队后，旧聊天轮次不再拥有队列状态。
      this._resetTurn(normalized);
    }

    this._items.push(normalized);
    this._emit('queued');
    this._pump();
    return { ok: true, queued: this._items.length };
  }

  /** 后端某一句没有音频（清理后为空/合成失败）时推进序号。 */
  markEvent(event, payload = {}) {
    if (event !== 'skipped') return { ok: false, reason: 'unsupported_event' };
    const turnId = String(payload.turnId || '');
    const seq = Number(payload.seq);
    if (!turnId || !Number.isInteger(seq)) {
      return { ok: false, reason: 'invalid_event' };
    }

    if (this._turnId !== turnId) {
      this._interrupt('new_turn_event');
      this._resetTurn({ turnId, emotion: payload.emotion, source: payload.source });
    }

    // skipped 可能在前面的音频仍播放时到达；先缓存，等前面的句子按序结束。
    if (Number.isInteger(seq)) {
      this._seenSeq.add(seq);
      this._pendingSkipped.add(seq);
    }
    this._lastEvent = { event, turnId, seq };
    this._applyPendingSkipped();
    this._emit(event);
    return { ok: true };
  }

  clear(reason = 'clear') {
    this._interrupt(reason);
    this._turnId = null;
    this._emotion = null;
    this._source = null;
    this._completedSeq = null;
    this._seenSeq.clear();
    this._lastEvent = { event: reason, at: Date.now() };
    this._emit(reason);
    this._onIdle?.(reason);
  }

  snapshot() {
    return {
      status: this._busy ? 'playing' : 'idle',
      turnId: this._turnId,
      seq: this._current?.seq ?? null,
      currentUrl: this._current?.url ? this._current.url.slice(0, 96) : null,
      completedSeq: this._completedSeq,
      pendingSkipped: this._pendingSkipped.size,
      queueLength: this._items.length,
      emotion: this._emotion,
      source: this._source,
      lastEvent: this._lastEvent,
      updatedAt: this._updatedAt,
    };
  }

  _normalizeItem(item) {
    const url = String(item.url || '');
    if (!url) return null;
    const turnId = item.turnId ? String(item.turnId) : null;
    const seq = Number.isInteger(item.seq) ? item.seq : null;
    return {
      url,
      turnId,
      seq,
      text: item.text ? String(item.text).slice(0, 300) : '',
      emotion: item.emotion || null,
      source: String(item.source || 'audio').slice(0, 32),
      interrupt: Boolean(item.interrupt),
    };
  }

  _resetTurn(item) {
    this._turnId = item.turnId || null;
    this._emotion = item.emotion || null;
    this._source = item.source || null;
    this._completedSeq = -1;
    this._seenSeq.clear();
    this._pendingSkipped.clear();
  }

  _isDuplicateSeq(item) {
    if (!Number.isInteger(item.seq)) return false;
    if (this._seenSeq.has(item.seq) || this._pendingSkipped.has(item.seq)) return true;
    if (Number.isInteger(this._completedSeq) && item.seq <= this._completedSeq) {
      return true;
    }
    if (this._current?.turnId === item.turnId && this._current.seq === item.seq) {
      return true;
    }
    return false;
  }

  _completeSeq(seq) {
    if (!Number.isInteger(seq)) return;
    this._completedSeq = Math.max(this._completedSeq ?? -1, seq);
  }

  _applyPendingSkipped() {
    let changed = false;
    while (true) {
      const next = (this._completedSeq ?? -1) + 1;
      if (!this._pendingSkipped.has(next)) break;
      // 前面的真实音频还在播放时，不能提前提交后续 skipped 序号。
      if (
        this._current
        && Number.isInteger(this._current.seq)
        && this._current.seq >= next
      ) {
        break;
      }
      this._pendingSkipped.delete(next);
      this._completedSeq = next;
      changed = true;
    }
    return changed;
  }

  _interrupt(reason) {
    this._generation += 1;
    this._items = [];
    this._current = null;
    try {
      this._stopPlayer?.(reason);
    } catch (_) {
      // 播放器未初始化时忽略。
    }
  }

  async _pump() {
    if (this._busy) return;
    this._busy = true;
    const generation = this._generation;
    try {
      while (this._items.length) {
        if (generation !== this._generation) return;
        const item = this._items.shift();
        this._current = item;
        if (item.emotion) this._emotion = item.emotion;
        this._emit('start');
        this._onStart?.(item);

        let ok = false;
        try {
          ok = await this._playItem(item);
        } catch (_) {
          ok = false;
        }

        if (generation !== this._generation) return;
        this._completeSeq(item.seq);
        this._current = null;
        this._applyPendingSkipped();
        this._emit(ok ? 'ended' : 'error');
      }

      if (generation === this._generation) {
        this._current = null;
        this._emit('idle');
        this._onIdle?.('queue_drained');
      }
    } finally {
      this._busy = false;
      // clear/interrupt 后可能已有新条目入队，而旧 pump 因 generation 退出。
      if (generation !== this._generation && this._items.length) {
        this._pump();
      }
    }
  }

  _emit(reason) {
    this._updatedAt = Date.now();
    const state = this.snapshot();
    this._onState?.(state, reason);
  }

  // 由 app 注入，避免队列直接依赖具体播放器实例。
  setStopPlayer(fn) {
    this._stopPlayer = fn;
  }
}
