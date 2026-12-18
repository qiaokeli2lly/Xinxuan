// 统一调度点击、拖拽等即时反应。
//
// 设计目标：app.js 只报告“发生了什么事件”，这里决定台词、表情、语音和
// 根节点微动；不直接播放旧的全身骨骼 action，避免与动作安全闸门冲突。

import {
  REACTION_EVENTS,
  REACTION_PRESETS,
  getTouchEvent,
} from './reaction-presets.js';

const LINE_REPEAT_MS = 10_000;

export class ReactionDirector {
  constructor({ bubble, voice, adapter, now = () => performance.now() } = {}) {
    this.bubble = bubble || null;
    this.voice = voice || null;
    this.adapter = adapter || null;
    this.now = now;

    this._recentLines = new Map();
    this._announceUntil = new Map();
    this._combo = { count: 0, lastAt: 0 };
    this._last = null;
  }

  /** 点击部位入口；短时间连续点击会升级为 combo 反应。 */
  touch(zone, context = {}) {
    const event = getTouchEvent(zone);
    if (!event) return { ok: false, reason: 'unknown_zone', zone };

    const comboPreset = REACTION_PRESETS[REACTION_EVENTS.TOUCH_COMBO];
    const windowMs = comboPreset?.comboWindowMs ?? 2600;
    const threshold = comboPreset?.comboThreshold ?? 3;
    const now = this.now();

    if (now - this._combo.lastAt > windowMs) {
      this._combo.count = 0;
    }
    this._combo.count += 1;
    this._combo.lastAt = now;

    if (this._combo.count >= threshold) {
      this._combo.count = 0;
      return this.emit(REACTION_EVENTS.TOUCH_COMBO, { ...context, zone, combo: true });
    }

    return this.emit(event, { ...context, zone });
  }

  dragStart(context = {}) {
    return this.emit(REACTION_EVENTS.DRAG_START, context);
  }

  dragEnd(context = {}) {
    return this.emit(REACTION_EVENTS.DRAG_END, context);
  }

  emit(event, context = {}) {
    const preset = REACTION_PRESETS[event];
    const at = this.now();
    if (!preset) {
      return { ok: false, reason: 'unknown_event', event };
    }

    const announcementAllowed = this._allowAnnouncement(event, preset, at);
    const line = announcementAllowed ? this._pickLine(event, preset, at) : '';

    if (line) {
      this.bubble?.show?.(line);
      if (preset.voiceEmotion) {
        this.voice?.speak?.(line, preset.voiceEmotion);
      }
    }

    if (preset.expression) {
      this.adapter?.setExpression?.(
        preset.expression,
        preset.expressionWeight ?? 0.7,
        (preset.expressionHoldMs ?? 1400) / 1000,
      );
    }

    let motion = null;
    if (preset.motion) {
      motion = this.adapter?.playReactionMotion?.(preset.motion) || null;
    }

    const result = {
      ok: true,
      event,
      line,
      announced: Boolean(line),
      expression: preset.expression || null,
      motion: preset.motion || null,
      motionResult: motion,
      context,
      at,
    };
    this._last = result;
    return result;
  }

  getPrewarmItems() {
    return Object.values(REACTION_PRESETS).flatMap((preset) => (
      (preset.lines || []).map((text) => ({
        text,
        emotion: preset.voiceEmotion || 'calm',
      }))
    ));
  }

  debug() {
    return {
      last: this._last,
      comboCount: this._combo.count,
      comboLastAt: this._combo.lastAt,
      announceCooldowns: Object.fromEntries(this._announceUntil.entries()),
    };
  }

  _allowAnnouncement(event, preset, at) {
    const cooldownMs = Number(preset.announceCooldownMs) || 0;
    if (cooldownMs <= 0) return true;
    const until = this._announceUntil.get(event) || 0;
    if (at < until) return false;
    this._announceUntil.set(event, at + cooldownMs);
    return true;
  }

  _pickLine(event, preset, at) {
    const pool = Array.isArray(preset.lines) ? preset.lines : [];
    if (!pool.length) return '';

    const recent = this._recentLines.get(event);
    let candidates = pool;
    if (recent && at - recent.at < LINE_REPEAT_MS && pool.length > 1) {
      const filtered = pool.filter((text) => text !== recent.text);
      if (filtered.length) candidates = filtered;
    }

    const text = candidates[Math.floor(Math.random() * candidates.length)];
    this._recentLines.set(event, { text, at });
    return text;
  }
}
