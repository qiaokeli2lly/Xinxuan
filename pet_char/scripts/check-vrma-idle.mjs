import assert from 'node:assert/strict';
import { VrmaIdleDirector } from '../renderer/vrma-idle-director.js';

const clips = [
  { id: 'pose', idleEligible: true, idleWeight: 2, idleCooldownSeconds: 100 },
  { id: 'peace', idleEligible: true, idleWeight: 1, idleCooldownSeconds: 100 },
  { id: 'manual', idleEligible: false },
];

const context = (time, overrides = {}) => ({
  blocked: false,
  busy: false,
  idleSeconds: time,
  pointerIdleSeconds: time,
  clips,
  canPlay: () => ({ ok: true }),
  ...overrides,
});

const director = new VrmaIdleDirector({
  enabled: true,
  random: () => 0,
  firstMin: 1,
  firstMax: 1,
  min: 5,
  max: 5,
  minIdleSeconds: 2,
  minPointerIdleSeconds: 1,
});

assert.equal(director.update(0, context(0)), null, '未达到空闲阈值不能播放');
const first = director.update(3, context(3));
assert.ok(['pose', 'peace'].includes(first), '达到阈值后应选择闲置片段');
assert.equal(director.update(3.1, context(3.1, { busy: true })), null, '播放/加载中不能重入');

director.markFinished(12, { interrupted: false });
assert.equal(director.nextStartAt, 17, '自然结束后按间隔调度');

// 两个候选都在冷却时不能强行选择 manual。
director._lastPlayedAt.set('pose', 12);
director._lastPlayedAt.set('peace', 12);
const blockedByCooldown = director.update(100, context(100));
assert.equal(blockedByCooldown, null);
assert.equal(director.nextStartAt, 105);

// 冷却过期后 canPlay 拒绝时也不能启动。
director._lastPlayedAt.clear();
const denied = director.update(200, context(200, {
  canPlay: () => ({ ok: false, reason: 'tier_blocked' }),
}));
assert.equal(denied, null);

director.configure({ enabled: false });
assert.equal(director.update(300, context(300)), null);

console.log('vrma idle director checks passed');
