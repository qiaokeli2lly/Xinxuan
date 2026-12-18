import * as THREE from 'three';

const AXIS_X = new THREE.Vector3(1, 0, 0);
const AXIS_Y = new THREE.Vector3(0, 1, 0);
const AXIS_Z = new THREE.Vector3(0, 0, 1);

function axisVector(axis) {
  if (axis === 'x') return AXIS_X;
  if (axis === 'y') return AXIS_Y;
  return AXIS_Z;
}

function clamp01(v) {
  return Math.max(0, Math.min(1, v));
}

function smoothStep01(v) {
  const t = clamp01(v);
  return t * t * (3 - 2 * t);
}

// 安静呼吸包络：吸气约占 42%，呼气更长；phase 为 [0,1)。
// 端点速度为 0，且 idle duration 内包含整数个周期，因此循环接缝不会跳变。
function quietBreathEnvelope(phase) {
  if (phase < 0.42) return smoothStep01(phase / 0.42);
  return 1 - smoothStep01((phase - 0.42) / 0.58);
}

function cyclicPhase(time, duration, cycles = 1, delay = 0) {
  const phase = ((time * cycles) / duration - delay) % 1;
  return phase < 0 ? phase + 1 : phase;
}

// 慢侧屈曲线：基频 + 少量二次谐波，避免完全像单一正弦节拍器。
// 所有频率在 duration 内均为整数周期，delay 只改变相位，不破坏循环接缝。
function quietSway(time, duration, delay = 0) {
  const phase = cyclicPhase(time, duration, 1, delay);
  return 0.82 * Math.sin(2 * Math.PI * phase)
    + 0.18 * Math.sin(4 * Math.PI * phase + 0.7);
}

// 重心曲线在无延迟时必须从 0 开始，避免位移轨道首帧相对缓存站姿跳变。
function quietBalance(time, duration, delay = 0) {
  const phase = cyclicPhase(time, duration, 1, delay);
  return 0.86 * Math.sin(2 * Math.PI * phase)
    + 0.14 * Math.sin(4 * Math.PI * phase);
}

function axisMotion(axis, value) {
  return { axis, value };
}

// A 批灰度待机曲线。旋转返回值为 normalized humanoid 局部空间弧度。
// quiet-v1：只有呼吸；quiet-v2：呼吸 + 脊柱侧屈 + 头部延迟补偿。
// quiet-v3：在 v2 基础上加入胯部重心转移；腿脚接地由 adapter 的待机 IK 处理。
function getQuietActionItems(style, boneName, time, duration) {
  if (style === 'quiet-v1') {
    const breath = quietBreathEnvelope(cyclicPhase(time, duration, 2));
    if (boneName === 'spine') return [axisMotion('x', breath * 0.005)];
    if (boneName === 'chest') return [axisMotion('x', breath * 0.014)];
    if (boneName === 'upperChest') return [axisMotion('x', breath * 0.008)];
    return [];
  }

  if (style === 'quiet-v2') {
    const breath = quietBreathEnvelope(cyclicPhase(time, duration, 2));
    const chestBreath = quietBreathEnvelope(cyclicPhase(time, duration, 2, 0.025));
    const upperBreath = quietBreathEnvelope(cyclicPhase(time, duration, 2, 0.05));
    const bodySway = quietSway(time, duration);
    const chestSway = quietSway(time, duration, 0.025);
    const upperSway = quietSway(time, duration, 0.05);
    // 头部稍晚于胸腔，并反向补偿一部分侧屈，形成跟随而不是和身体硬绑在一起。
    const headSway = quietSway(time, duration, 0.075);

    if (boneName === 'spine') {
      return [
        axisMotion('x', breath * 0.0105),
        axisMotion('z', bodySway * 0.0306),
      ];
    }
    if (boneName === 'chest') {
      return [
        axisMotion('x', chestBreath * 0.030),
        axisMotion('z', chestSway * 0.0204),
      ];
    }
    if (boneName === 'upperChest') {
      return [
        axisMotion('x', upperBreath * 0.018),
        axisMotion('z', upperSway * 0.0119),
      ];
    }
    if (boneName === 'head') {
      return [axisMotion('z', -headSway * 0.0364)];
    }
  }

  if (style === 'quiet-v3') {
    const breath = quietBreathEnvelope(cyclicPhase(time, duration, 2));
    const chestBreath = quietBreathEnvelope(cyclicPhase(time, duration, 2, 0.025));
    const upperBreath = quietBreathEnvelope(cyclicPhase(time, duration, 2, 0.05));
    // 重心曲线是慢周期；脊柱/头使用轻微相位差形成跟随和反向平衡。
    const weight = quietBalance(time, duration);
    const chestWeight = quietBalance(time, duration, 0.025);
    const upperWeight = quietBalance(time, duration, 0.05);
    const headWeight = quietBalance(time, duration, 0.075);

    if (boneName === 'hips') {
      return [axisMotion('z', weight * 0.012)];
    }
    if (boneName === 'spine') {
      return [
        axisMotion('x', breath * 0.0105),
        axisMotion('z', -weight * 0.014),
      ];
    }
    if (boneName === 'chest') {
      return [
        axisMotion('x', chestBreath * 0.030),
        axisMotion('z', -chestWeight * 0.010),
      ];
    }
    if (boneName === 'upperChest') {
      return [
        axisMotion('x', upperBreath * 0.018),
        axisMotion('z', -upperWeight * 0.006),
      ];
    }
    if (boneName === 'head') {
      return [axisMotion('z', headWeight * 0.026)];
    }
  }

  return [];
}

// 位移曲线使用 normalized hips 局部空间，单位与模型缩放后的 Three.js 单位一致。
function getQuietPositionItems(style, boneName, time, duration, metrics = {}) {
  if (style !== 'quiet-v3' || boneName !== 'hips') return [];
  const amplitude = Number(metrics.hipsShiftAmplitude) || 0;
  if (amplitude <= 0) return [];
  return [axisMotion('x', quietBalance(time, duration) * amplitude)];
}

/** Catmull-Rom 采样：连续速度和切线，避免每个关键帧都归零。 */
export function sampleCurve(times, values, time) {
  if (!times.length) return 0;
  if (time <= times[0]) return values[0];
  if (time >= times[times.length - 1]) return values[values.length - 1];

  let i = 0;
  while (i < times.length - 2 && time > times[i + 1]) i += 1;
  const t1 = times[i];
  const t2 = times[i + 1];
  const span = Math.max(1e-6, t2 - t1);
  const u = clamp01((time - t1) / span);
  const p0 = values[i - 1] ?? values[i];
  const p1 = values[i];
  const p2 = values[i + 1];
  const p3 = values[i + 2] ?? values[i + 1];

  // 标准 Catmull-Rom，端点复制相邻点作为切线参考。
  return 0.5 * (
    2 * p1
    + (-p0 + p2) * u
    + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u * u
    + (-p0 + 3 * p1 - 3 * p2 + p3) * u * u * u
  );
}

function buildQuat(rest, baseItems = [], actionItems = []) {
  const q = new THREE.Quaternion().copy(rest ?? new THREE.Quaternion());
  for (const item of baseItems) {
    q.multiply(new THREE.Quaternion().setFromAxisAngle(axisVector(item.axis), item.value));
  }
  for (const item of actionItems) {
    q.multiply(new THREE.Quaternion().setFromAxisAngle(axisVector(item.axis), item.value));
  }
  return q;
}

function trackName(bone) {
  return `${bone.name || bone.uuid}.quaternion`;
}

function sampleTimes(duration, hz) {
  const count = Math.max(2, Math.ceil(duration * hz));
  const times = [];
  for (let i = 0; i <= count; i += 1) {
    times.push((i / count) * duration);
  }
  return times;
}

function groupActionTracks(recipe) {
  const byBone = new Map();
  for (const track of recipe.tracks || []) {
    if (!byBone.has(track.bone)) byBone.set(track.bone, []);
    byBone.get(track.bone).push(track);
  }
  return byBone;
}
/**
 * 构建一个动作 clip：所有模型骨骼都写 base pose，动作骨骼再叠加 recipe 曲线。
 * 这样 action 播放时可以安全地把 idle 权重淡出，不会让未参与动作的骨骼冻结。
 */
export function buildActionClip({
  id,
  recipe,
  bones,
  basePose,
  getRestQuat,
  getRestPos,
  hz = 60,
}) {
  const grouped = groupActionTracks(recipe);
  const tracks = [];

  for (const boneName of Object.keys(bones)) {
    const bone = bones[boneName];
    if (!bone) continue;
    const actionTracks = grouped.get(boneName) || [];
    // rotation 和 position 走两条独立轨道：旋转用四元数，位移用 vector。
    // 目前只给 hips 的 position 使用（下蹲需要真正降低重心，单靠旋转做不到）。
    const rotationTracks = actionTracks.filter((track) => track.type !== 'position');
    const positionTracks = actionTracks.filter((track) => track.type === 'position');
    const times = actionTracks.length ? sampleTimes(recipe.duration, hz) : [0, recipe.duration];
    const quatValues = [];
    const posValues = [];

    for (const time of times) {
      const actionItems = rotationTracks.map((track) => ({
        axis: track.axis,
        value: sampleCurve(track.times, track.values, time),
      }));
      const q = buildQuat(getRestQuat(boneName), basePose[boneName], actionItems);
      quatValues.push(q.x, q.y, q.z, q.w);

      if (positionTracks.length) {
        const rest = getRestPos?.(boneName) || bone.position.clone();
        for (const track of positionTracks) {
          const value = sampleCurve(track.times, track.values, time);
          if (track.axis === 'x') rest.x += value;
          else if (track.axis === 'y') rest.y += value;
          else rest.z += value;
        }
        posValues.push(rest.x, rest.y, rest.z);
      }
    }

    tracks.push(new THREE.QuaternionKeyframeTrack(trackName(bone), times, quatValues));
    if (positionTracks.length) {
      tracks.push(new THREE.VectorKeyframeTrack(`${bone.name}.position`, times, posValues));
    }
  }

  return new THREE.AnimationClip(id, recipe.duration, tracks);
}

/**
 * 12 秒无缝 idle：基础站姿 + 低频呼吸/摆胯/头部微动。
 * 所有骨骼都写入 base pose，保证 idle 权重恢复时不会留下动作残留。
 */
export function buildIdleClip({
  duration = 12,
  bones,
  basePose,
  getRestQuat,
  getRestPos,
  positionMetrics = {},
  hz = 30,
  amplitudeScale = 1,
  motionScale = 1,
  style = 'legacy-v1',
}) {
  const tracks = [];
  const effectiveScale = amplitudeScale * motionScale;
  const motion = {
    spine: [{ axis: 'z', cycles: 1, amplitude: 0.016 }],
    chest: [{ axis: 'x', cycles: 2, amplitude: 0.032 }],
    upperChest: [{ axis: 'x', cycles: 2, amplitude: 0.018 }],
    hips: [
      { axis: 'y', cycles: 2, amplitude: 0.052 },
      { axis: 'z', cycles: 1, amplitude: 0.012 },
    ],
    head: [
      { axis: 'x', cycles: 2, amplitude: 0.012 },
      { axis: 'y', cycles: 1, amplitude: 0.020 },
      { axis: 'z', cycles: 1, amplitude: 0.010 },
    ],
    leftUpperArm: [{ axis: 'z', cycles: 1, amplitude: 0.024 }],
    rightUpperArm: [{ axis: 'z', cycles: 1, amplitude: -0.024 }],
  };

  const isQuietStyle = style === 'quiet-v1'
    || style === 'quiet-v2'
    || style === 'quiet-v3';

  for (const boneName of Object.keys(bones)) {
    const bone = bones[boneName];
    if (!bone) continue;
    // quiet 系列必须完全忽略旧的头/胯/手臂正弦表，只使用 getQuietActionItems。
    const motionItems = isQuietStyle ? [] : (motion[boneName] || []);
    const quietSampleItems = isQuietStyle
      ? getQuietActionItems(style, boneName, 0, duration)
      : [];
    const quietPositionItems = isQuietStyle
      ? getQuietPositionItems(style, boneName, 0, duration, positionMetrics)
      : [];
    const hasRotation = quietSampleItems.length > 0 || motionItems.length > 0;
    const hasPosition = quietPositionItems.length > 0;
    const times = hasRotation || hasPosition ? sampleTimes(duration, hz) : [0, duration];
    const values = [];
    const posValues = [];

    for (const time of times) {
      let actionItems;
      if (isQuietStyle) {
        actionItems = getQuietActionItems(style, boneName, time, duration)
          .map((item) => ({ ...item, value: item.value * effectiveScale }));
      } else {
        actionItems = motionItems.map((item) => ({
          axis: item.axis,
          value: Math.sin((2 * Math.PI * item.cycles * time) / duration)
            * item.amplitude * effectiveScale,
        }));
      }
      const q = buildQuat(getRestQuat(boneName), basePose[boneName], actionItems);
      values.push(q.x, q.y, q.z, q.w);

      if (hasPosition) {
        const restPos = getRestPos?.(boneName) || bone.position.clone();
        const positionItems = getQuietPositionItems(
          style,
          boneName,
          time,
          duration,
          positionMetrics,
        );
        for (const item of positionItems) {
          const offset = item.value * effectiveScale;
          if (item.axis === 'x') restPos.x += offset;
          else if (item.axis === 'y') restPos.y += offset;
          else if (item.axis === 'z') restPos.z += offset;
        }
        posValues.push(restPos.x, restPos.y, restPos.z);
      }
    }

    tracks.push(new THREE.QuaternionKeyframeTrack(trackName(bone), times, values));
    if (hasPosition) {
      tracks.push(new THREE.VectorKeyframeTrack(`${bone.name}.position`, times, posValues));
    }
  }

  return new THREE.AnimationClip('idle', duration, tracks);
}
