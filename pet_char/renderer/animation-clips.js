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
  hz = 30,
}) {
  const tracks = [];
  // 原来幅度太小，正视时几乎像静止；这里把呼吸和重心摆动提高到
  // “能看出来但不夸张”的程度，同时保留整数周期保证无缝循环。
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

  for (const boneName of Object.keys(bones)) {
    const bone = bones[boneName];
    if (!bone) continue;
    const motionItems = motion[boneName] || [];
    const times = motionItems.length ? sampleTimes(duration, hz) : [0, duration];
    const values = [];

    for (const time of times) {
      const actionItems = motionItems.map((item) => ({
        axis: item.axis,
        value: Math.sin((2 * Math.PI * item.cycles * time) / duration) * item.amplitude,
      }));
      const q = buildQuat(getRestQuat(boneName), basePose[boneName], actionItems);
      values.push(q.x, q.y, q.z, q.w);
    }

    tracks.push(new THREE.QuaternionKeyframeTrack(trackName(bone), times, values));
  }

  return new THREE.AnimationClip('idle', duration, tracks);
}
