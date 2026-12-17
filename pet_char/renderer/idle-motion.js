import * as THREE from 'three';

// 低风险程序呼吸层：只在 AnimationMixer 写入 idle 姿势后，对胸腔/锁骨做很小的追加旋转。
// 不驱动头、颈、视线和重心；这些部分需要单独的骨骼空间验证后再接入。
const BREATH_PERIOD = 4.6;
const SHOULDER_DELAY = 0.16;
const SAMPLE_INTERVAL = 0.1;
const MAX_SAMPLES = 120;

const CHEST_X = 0.020;
const UPPER_CHEST_X = 0.012;
const SHOULDER_Z = 0.0045;

const _euler = new THREE.Euler();
const _sampleEuler = new THREE.Euler();
const _offsetQuaternion = new THREE.Quaternion();

function clamp01(value) {
  return Math.max(0, Math.min(1, value));
}

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function smoothStep01(value) {
  const t = clamp01(value);
  return t * t * (3 - 2 * t);
}

function breathEnvelopeAt(time) {
  const normalized = ((time % BREATH_PERIOD) + BREATH_PERIOD) % BREATH_PERIOD;
  const phase = normalized / BREATH_PERIOD;
  if (phase < 0.42) return smoothStep01(phase / 0.42);
  return 1 - smoothStep01((phase - 0.42) / 0.58);
}

function addLocalEulerOffset(bone, x, y, z, weight) {
  if (!bone || weight <= 1e-5) return;
  _euler.set(x * weight, y * weight, z * weight, 'XYZ');
  _offsetQuaternion.setFromEuler(_euler);
  // AnimationMixer 每帧会从 clip 重新写绝对 local quaternion，因此这里的乘法不会逐帧累积。
  bone.quaternion.multiply(_offsetQuaternion);
}

export class IdleMotionLayer {
  constructor() {
    this.enabled = false;
    this.breathScale = 1;
    this.shoulderScale = 1;

    this.time = 0;
    this.phase = 0;
    this.mixerWeight = 0;
    this.weight = 0;
    this.breath = 0;
    this.shoulderBreath = 0;
    this.appliedBreath = 0;

    this._sampleClock = 0;
    this.samples = [];
    this.debug = {
      enabled: this.enabled,
      breathScale: this.breathScale,
      shoulderScale: this.shoulderScale,
      period: BREATH_PERIOD,
      mixerWeight: this.mixerWeight,
      weight: this.weight,
      phase: this.phase,
      breath: this.breath,
      shoulderBreath: this.shoulderBreath,
      appliedBreath: this.appliedBreath,
      sampleFields: [
        'time', 'idleWeight', 'layerWeight', 'appliedBreath',
        'chestX', 'chestY', 'chestZ', 'headX', 'headY', 'headZ',
      ],
      samples: this.samples,
    };
  }

  configure(options = {}) {
    this.enabled = options.enabled !== false;
    this.breathScale = Number.isFinite(Number(options.breathScale))
      ? clamp(Number(options.breathScale), 0, 1.6)
      : 1;
    this.shoulderScale = Number.isFinite(Number(options.shoulderScale))
      ? clamp(Number(options.shoulderScale), 0, 1.6)
      : 1;

    this.debug.enabled = this.enabled;
    this.debug.breathScale = this.breathScale;
    this.debug.shoulderScale = this.shoulderScale;
    this.resetSamples();
  }

  resetSamples() {
    this._sampleClock = 0;
    this.samples.length = 0;
  }

  _boneEuler(bone) {
    if (!bone?.quaternion) return [null, null, null];
    _sampleEuler.setFromQuaternion(bone.quaternion, 'XYZ');
    const round = (v) => Math.round(v * 10000) / 10000;
    return [round(_sampleEuler.x), round(_sampleEuler.y), round(_sampleEuler.z)];
  }

  _recordSample(delta, bones = {}) {
    this._sampleClock += Number.isFinite(delta) ? Math.max(0, delta) : 0;
    if (this._sampleClock < SAMPLE_INTERVAL) return;
    this._sampleClock %= SAMPLE_INTERVAL;

    // 采样实际 normalized bone local Euler，而不只是理论偏移量；
    // 若出现轴向错误/数值爆炸，可直接从 /debug 的 samples 看出。
    const chest = this._boneEuler(bones.chest);
    const head = this._boneEuler(bones.head);
    this.samples.push([
      Math.round(this.time * 100) / 100,
      Math.round(this.mixerWeight * 1000) / 1000,
      Math.round(this.weight * 1000) / 1000,
      Math.round(this.appliedBreath * 10000) / 10000,
      ...chest,
      ...head,
    ]);
    if (this.samples.length > MAX_SAMPLES) this.samples.shift();
  }

  update(context = {}) {
    const delta = Number(context.delta);
    this.time = Number.isFinite(context.time) ? context.time : 0;
    const idleWeight = Number(context.idleWeight);
    this.mixerWeight = Number.isFinite(idleWeight) ? clamp01(idleWeight) : 1;
    this.weight = this.enabled ? this.mixerWeight : 0;

    if (!this.enabled || !context.bones) {
      this.phase = 0;
      this.breath = 0;
      this.shoulderBreath = 0;
      this.appliedBreath = 0;
      this._syncDebug();
      this._recordSample(delta, context.bones);
      return;
    }

    this.phase = (((this.time % BREATH_PERIOD) + BREATH_PERIOD) % BREATH_PERIOD)
      / BREATH_PERIOD;

    // 很慢的幅度变化，避免每一次呼吸都完全相同。
    const variation = 0.86 + 0.14 * Math.sin(this.time * 0.17 + 0.4);
    this.breath = breathEnvelopeAt(this.time) * variation * this.breathScale;
    this.shoulderBreath = breathEnvelopeAt(this.time - SHOULDER_DELAY)
      * variation
      * this.breathScale
      * this.shoulderScale;
    this.appliedBreath = this.breath * this.weight;

    const bones = context.bones;
    addLocalEulerOffset(
      bones.upperChest,
      this.breath * UPPER_CHEST_X,
      0,
      0,
      this.weight,
    );
    addLocalEulerOffset(
      bones.chest,
      this.breath * CHEST_X,
      0,
      0,
      this.weight,
    );
    addLocalEulerOffset(
      bones.leftShoulder,
      0,
      0,
      this.shoulderBreath * SHOULDER_Z,
      this.weight,
    );
    addLocalEulerOffset(
      bones.rightShoulder,
      0,
      0,
      -this.shoulderBreath * SHOULDER_Z,
      this.weight,
    );

    this._syncDebug();
    this._recordSample(delta, bones);
  }

  _syncDebug() {
    Object.assign(this.debug, {
      mixerWeight: Math.round(this.mixerWeight * 1000) / 1000,
      weight: Math.round(this.weight * 1000) / 1000,
      phase: Math.round(this.phase * 1000) / 1000,
      breath: Math.round(this.breath * 10000) / 10000,
      shoulderBreath: Math.round(this.shoulderBreath * 10000) / 10000,
      appliedBreath: Math.round(this.appliedBreath * 10000) / 10000,
    });
  }
}
