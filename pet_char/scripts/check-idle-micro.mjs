// 待机微表演调度器的无渲染自测：
// node --experimental-detect-module scripts/check-idle-micro.mjs
import assert from 'node:assert/strict';
import { IdleMicroDirector } from '../renderer/idle-micro-director.js';

function context(time, overrides = {}) {
  return {
    blocked: false,
    idleSeconds: time,
    pointerIdleSeconds: time,
    ...overrides,
  };
}

// 固定随机数，避免测试依赖真实概率。
const director = new IdleMicroDirector({ random: () => 0.42 });

let state = director.update(0, context(0, { blocked: true }));
assert.equal(state.active, false, '初始 blocked 时不应播放');

// 首次间隔为 5–9 秒；10 秒且无互动时必须已经进入某个微表演。
state = director.update(10, context(10));
assert.equal(state.active, true, '长时间空闲后应启动微表演');
assert.ok(['glance_side', 'look_down', 'look_around', 'shy_smile', 'quiet_tilt'].includes(state.id));

let maxWeight = 0;
for (let t = 10; t < 16; t += 0.1) {
  state = director.update(t, context(t));
  assert.ok(Number.isFinite(state.weight), 'weight 必须是有限数');
  assert.ok(state.weight >= 0 && state.weight <= 0.95, 'weight 应在安全范围内');
  assert.ok(Math.abs(state.gaze.x) <= 0.5, 'gaze.x 不能超过小角度范围');
  assert.ok(Math.abs(state.gaze.y) <= 0.5, 'gaze.y 不能超过小角度范围');
  // 头部只允许小角度（<6°）：放大后出现「头单独拧」的恐怖片观感，已回滚。
  assert.ok(Math.abs(state.head.x) <= 0.1, 'head.x 必须是很小的弧度');
  assert.ok(Math.abs(state.head.y) <= 0.1, 'head.y 必须是很小的弧度');
  assert.ok(Math.abs(state.head.z) <= 0.1, 'head.z 必须是很小的弧度');
  if (state.expression) {
    assert.ok(state.expression.weight >= 0 && state.expression.weight <= 1);
  }
  maxWeight = Math.max(maxWeight, state.weight);
}
assert.ok(maxWeight > 0.2, '微表演不能弱到几乎始终为 0');

// 说话/动作等高优先级状态应立即打断。
const interruptTime = 40;
director.update(interruptTime, context(interruptTime));
const interrupted = director.update(
  interruptTime + 0.1,
  context(interruptTime + 0.1, { blocked: true, reason: 'speech' }),
);
assert.equal(interrupted.active, false);
assert.match(director.debug().lastInterruptReason, /speech/);

// 互动后进入新的冷却，不会立刻又开始。
director.noteInteraction(30);
state = director.update(30.1, context(30.1, { idleSeconds: 0.1, pointerIdleSeconds: 0.1 }));
assert.equal(state.active, false);

// 禁用开关必须立即清空状态。
const disabled = new IdleMicroDirector({ enabled: false, random: () => 0 });
assert.equal(disabled.update(99, context(99)).active, false);

console.log('idle-micro director checks passed');
