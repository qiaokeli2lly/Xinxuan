import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';
import { ACTION_RECIPES, getRecipe } from './actions.js';
import { buildActionClip, buildIdleClip } from './animation-clips.js';
import { IdleMotionLayer } from './idle-motion.js';
import { IdleMicroDirector } from './idle-micro-director.js';
import { VrmaMotionLibrary } from './vrma-library.js';
import { VrmaIdleDirector } from './vrma-idle-director.js';
import { VISEMES } from './lip-sync.js';

const FADE_SECONDS = 0.24;
const IDLE_DURATION = 12;
const DEFAULT_EMOTION_WEIGHT = 0.85;
// 呼吸/头胸实验层暂停；待骨骼空间采样确认后再小步开启。
const PROCEDURAL_BREATH_ENABLED = false;
// 旧 actions.json 骨骼 clip 在部分 PMX 转换模型上出现头身/手脚分离。
// 用户确认先全部停用；表情、眨眼、口型和语音互动不受影响。
const SKELETAL_ACTIONS_ENABLED = false;

// 用户/聊天命令 → 已逐模型验收的官方 VRMA 片段。
// 骨骼配方闸门关闭期间，用户明确命令落到这张表；自主待机仍走 idle 调度器。
// 只映射语义对得上的片段，映射不到就退回表情，绝不播未验收素材。
const USER_ACTION_VRMA = {
  wave: 'official_greeting',
  greet: 'official_greeting',
  bow: 'official_greeting',
  spin: 'official_spin',
  dance: 'official_spin',
  squat: 'official_squat',
  showcase: 'official_showcase',
  peace: 'official_peace',
  shoot: 'official_shoot',
  pose: 'official_pose',
};

// 站立时的“手臂自然下垂”基础姿势；VRM 默认是 T-pose。
// 正式模型通过 profiles/<model>.json 覆盖，不要把比例写死在每个动作里。
const DEFAULT_BASE_POSE = {
  rightUpperArm: [{ axis: 'z', value: 1.08 }],
  leftUpperArm: [{ axis: 'z', value: -1.08 }],
  rightLowerArm: [{ axis: 'z', value: 0.12 }],
  leftLowerArm: [{ axis: 'z', value: -0.12 }],
};

const DEFAULT_ALIASES = {
  happy: ['happy', 'joy', 'fun'],
  sad: ['sad', 'sorrow'],
  angry: ['angry'],
  surprised: ['surprised'],
  blink: ['blink'],
  neutral: ['neutral'],
  relaxed: ['relaxed'],
  aa: ['aa'],
  ih: ['ih'],
  ou: ['ou'],
  ee: ['ee'],
  oh: ['oh'],
};

function clamp01(v) {
  return Math.max(0, Math.min(1, v));
}

function smoothStep01(v) {
  const t = clamp01(v);
  return t * t * (3 - 2 * t);
}

export class VRMAdapter {
  constructor({ scene, camera, renderer, shadow }) {
    this.scene = scene;
    this.camera = camera;
    this.renderer = renderer;
    this.shadow = shadow;

    this.vrm = null;
    this.bones = {};
    this.expressionNames = [];
    this.expressionAliases = { ...DEFAULT_ALIASES };
    this.capabilities = null;
    this.height = 0;
    this.width = 0;
    this.depth = 0;

    this.basePose = { ...DEFAULT_BASE_POSE };
    this.profile = {};
    this.motionPolicy = {
      tier: 'unknown',
      idleStyle: 'legacy-v1',
      idleAmplitudeScale: 1,
      gazeDrift: false,
      proceduralBreath: false,
      skeletalActions: false,
      autonomousIdle: false,
      idleMicro: false,
      idleMicroHead: false,
      idleVrma: false,
      idleMicroInterval: { firstMin: 2.5, firstMax: 5, min: 4.5, max: 9 },
      idleVrmaInterval: {
        firstMin: 6, firstMax: 10, min: 12, max: 24,
        minIdleSeconds: 6, minPointerIdleSeconds: 4,
      },
    };

    this.time = 0;
    this.action = null; // 对外调试状态：{ id, recipe, priority, time }
    this._mixer = null;
    this._idleAction = null;
    this._actionActions = new Map();
    this._currentAction = null;
    this._currentActionId = null;
    this._playToken = 0;
    this._actionExpression = null;
    this._manualExpression = null;
    this._emotionName = 'neutral';
    this._emotionWeight = DEFAULT_EMOTION_WEIGHT;
    this._rawEmotion = 'neutral';
    this._padP = 0;
    this._padA = 0;

    // 待机自主行为：不依赖用户操作，也不依赖后端持续推送。
    // 只在一段时间没有互动、当前没有动作时，挑一个低优先级小动作或表情。
    // 自主动作调度暂停：旧 bow/spin/peek 等全身 clip 在部分转换模型上有骨骼分离风险。
    this._autonomousEnabled = false;
    this.skeletalActionsEnabled = SKELETAL_ACTIONS_ENABLED;
    this._autonomousCount = 0;
    this._lastAutonomous = null;
    this._lastInteractionAt = 0;
    this._nextAutonomousAt = 2 + Math.random() * 3;

    this.blink = {
      active: false,
      time: 0,
      duration: 0.2,
      wait: 2.8,
      weight: 0,
      doublePending: false,
    };
    this.mouthUntil = 0;
    this._mouthWeight = 0;
    // 真音频口型权重 {aa,ih,ou,ee,oh}；非 null 时覆盖按字数的假嘴型。
    this._lipWeights = null;

    this.lookTarget = null;
    this.lookTargetPos = new THREE.Vector3(0, 1.2, 2.2);
    this.lookCurrent = new THREE.Vector3(0, 1.2, 2.2);
    this._restQuats = {};
    this._footIk = { left: null, right: null };
    this._hipsRestWorld = null;
    this._idleFootIkWeight = 0;

    // 反应编排器使用的根节点短时微动。只动 VRM 根节点，不写人体骨骼，
    // 结束后必须精确回到模型加载时的位移和缩放。
    this._rootBasePosition = null;
    this._rootBaseScale = null;
    this._reactionMotion = null;

    // 一段 TTS/点击语音对应一个说话情绪会话。只影响表情混合，不驱动骨骼。
    this._speech = {
      active: false,
      emotion: null,
      source: null,
      startedAt: 0,
      endedAt: 0,
      endReason: null,
      level: 0,
      expressionWeight: 0.72,
    };

    // 服装/风格档案（idle 幅度、专属动作池）；由 app 按模型名解析后传入。
    this.outfit = {};
    // 视线：鼠标基础位置 + 动作期间的临时偏移。眼睛由 VRM LookAt 驱动。
    this._lookPointer = { x: 0, y: 0 };
    this._lastPointerAt = -100;
    this._lookOffset = new THREE.Vector2(0, 0);
    this._lookOffsetTarget = new THREE.Vector2(0, 0);
    this._idleMotion = new IdleMotionLayer();
    this.idleMotionDebug = this._idleMotion.debug;
    this._idleMicro = new IdleMicroDirector({ enabled: false });
    this._microState = this._idleMicro.update(0, { blocked: true });
    this._microGaze = new THREE.Vector2(0, 0);
    this._microHead = { x: 0, y: 0, z: 0 };
    this._microEuler = new THREE.Euler(0, 0, 0, 'XYZ');
    this._microQuat = new THREE.Quaternion();
    this._vrma = new VrmaMotionLibrary({
      baseUrl: '/__user_motions__/idle/',
    });
    this._vrmaIdle = new VrmaIdleDirector({ enabled: false });
    this._vrmaStarting = false;
    this._vrmaUserRequest = false;
    // 表情交叉淡变层；_fxFired 记录当前动作已触发的粒子事件下标。
    this._faceLayers = null;
    this._fxFired = new Set();
    this.fxLayer = null;
  }

  async load(url, opts = {}) {
    this._modelSource = opts.modelName || url;
    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));
    const gltf = await loader.loadAsync(url);
    const vrm = gltf.userData.vrm;
    if (!vrm) throw new Error('VRM not found in gltf.userData');

    this.profile = opts.profile || {};
    this.outfit = opts.outfit || {};
    this.motionPolicy = opts.motionPolicy || this.motionPolicy;
    this._configureIdleMotion();
    this._configureIdleMicro();
    this.basePose = { ...DEFAULT_BASE_POSE };
    if (this.profile.basePose) {
      for (const [boneName, items] of Object.entries(this.profile.basePose)) {
        this.basePose[boneName] = items;
      }
    }
    if (this.profile.expressionAliases) {
      this.expressionAliases = { ...DEFAULT_ALIASES, ...this.profile.expressionAliases };
    }
    console.log(`[VRM] profile=${this.profile.name || 'default'}`);

    VRMUtils.rotateVRM0(vrm);
    this._optimize(vrm);
    this.vrm = vrm;
    this.scene.add(vrm.scene);

    // 先按原始尺寸算包围盒，再缩放到目标身高
    vrm.scene.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(vrm.scene);
    const size = box.getSize(new THREE.Vector3());
    const targetHeight = this.profile.targetHeight ?? opts.targetHeight ?? 1.55;
    const scale = size.y > 1e-4 ? targetHeight / size.y : 1;
    vrm.scene.scale.multiplyScalar(scale);
    vrm.scene.updateMatrixWorld(true);

    box.setFromObject(vrm.scene);
    const center = box.getCenter(new THREE.Vector3());
    vrm.scene.position.x -= center.x;
    vrm.scene.position.z -= center.z;
    vrm.scene.position.y -= box.min.y;
    vrm.scene.updateMatrixWorld(true);

    this.height = box.max.y - box.min.y;
    this.width = box.max.x - box.min.x;
    this.depth = box.max.z - box.min.z;

    this._rootBasePosition = vrm.scene.position.clone();
    this._rootBaseScale = vrm.scene.scale.clone();
    this._reactionMotion = null;
    if (this._speech) {
      this._speech.active = false;
      this._speech.level = 0;
      this._speech.endReason = 'model_reloaded';
    }

    // 全量缓存 54 根 humanoid 骨骼；动作层按需使用，缺骨不崩。
    const normalizedBones = vrm.humanoid?.normalizedHumanBones || {};
    for (const name of Object.keys(normalizedBones)) {
      const bone = vrm.humanoid?.getNormalizedBoneNode(name);
      if (!bone) continue;
      this.bones[name] = bone;
      this._restQuats[name] = bone.quaternion.clone();
      bone.userData.restQuat = bone.quaternion.clone();
    }

    this.expressionNames = (vrm.expressionManager?.expressions || [])
      .map((e) => e.expressionName || e.name || '')
      .filter(Boolean);

    this.capabilities = {
      version: vrm.meta?.metaVersion ? `${vrm.meta.metaVersion}` : 'unknown',
      humanoidBones: Object.keys(this.bones),
      humanoidBoneCount: Object.keys(this.bones).length,
      expressions: this.expressionNames,
      springBones: this._springBoneCount(vrm),
      animations: gltf.animations?.length ?? 0,
      motion: this.motionPolicy,
    };
    this._applySpringBoneProfile(vrm);

    const lookTarget = new THREE.Object3D();
    lookTarget.position.copy(this.lookTargetPos);
    this.scene.add(lookTarget);
    this.lookTarget = lookTarget;
    if (vrm.lookAt) vrm.lookAt.target = lookTarget;

    if (this.shadow) {
      this.shadow.scale.set(
        Math.max(0.65, this.width * 1.35),
        Math.max(0.4, this.depth * 1.6),
        1,
      );
      this.shadow.position.y = 0.004;
    }

    this._buildAnimation();
    vrm.update(0);
    vrm.scene.updateMatrixWorld(true);
    this._cacheFootIk();
    const footIkActions = Object.entries(ACTION_RECIPES)
      .filter(([, recipe]) => recipe.footIk)
      .map(([id]) => id);
    this.capabilities = {
      ...(this.capabilities || {}),
      footIk: {
        enabled: Boolean(this._footIk.left && this._footIk.right),
        orientation: true,
        actions: footIkActions,
      },
    };

    console.log(
      `[VRM] capabilities: bones=${this.capabilities.humanoidBoneCount}, `
      + `expressions=${this.capabilities.expressions.length}, `
      + `springBones=${this.capabilities.springBones}, animations=${this.capabilities.animations}`,
    );
    console.log(`[VRM] humanoid: ${this.capabilities.humanoidBones.join(',')}`);
    return this;
  }

  _optimize(vrm) {
    // 官方性能工具：合并骨架/表情 morph/无用顶点；失败不影响加载。
    try {
      VRMUtils.removeUnnecessaryVertices?.(vrm.scene);
      VRMUtils.combineSkeletons?.(vrm.scene);
      VRMUtils.combineMorphs?.(vrm);
    } catch (err) {
      console.warn('[VRM] optimize skipped:', err?.message || err);
    }
  }

  _springBoneCount(vrm) {
    try {
      return vrm.springBoneManager?.joints?.size
        ?? vrm.springBoneManager?._joints?.size
        ?? 0;
    } catch (_) {
      return 0;
    }
  }

  /**
   * 按 profile 调 SpringBone 的阻尼/刚度。
   *
   * 模型原参数（redgirl）：
   *   Bust  drag=0.05；Skirt drag=0.05；CoatSkirt drag=0；Hair drag=0.4。
   * 裙摆/外套阻尼太低时会持续摆，头发阻尼低时又会显得飘；这里按骨名分组
   * 做温和覆盖，不改动模型的 joint 结构或 collider。
   */
  _applySpringBoneProfile(vrm) {
    const config = this.profile.springBone;
    if (!config) return;

    const joints = vrm.springBoneManager?.joints;
    if (!joints?.size) {
      console.warn('[VRM] springBone profile skipped: no joints');
      return;
    }

    const groups = config.groups || {};
    const groupNames = Object.keys(groups).sort((a, b) => b.length - a.length);
    let applied = 0;
    const appliedGroups = {};

    for (const joint of joints) {
      const boneName = joint.bone?.name || '';
      const groupName = groupNames.find((name) => boneName.includes(name));
      const rule = groupName ? groups[groupName] : (config.defaults || {});
      if (!rule) continue;

      if (Number.isFinite(rule.dragForce)) {
        joint.settings.dragForce = Math.max(0, Math.min(1, rule.dragForce));
      }
      if (Number.isFinite(rule.stiffnessScale)) {
        joint.settings.stiffness = Math.max(
          0.05, Math.min(2, joint.settings.stiffness * rule.stiffnessScale),
        );
      }
      if (Number.isFinite(rule.gravityPower)) {
        joint.settings.gravityPower = Math.max(0, rule.gravityPower);
      }
      applied += 1;
      const key = groupName || 'defaults';
      appliedGroups[key] = (appliedGroups[key] || 0) + 1;
    }

    this.capabilities = {
      ...(this.capabilities || {}),
      springBoneTuning: { enabled: true, joints: applied, groups: appliedGroups },
    };
    console.log(`[VRM] springBone tuning: joints=${applied}, groups=${JSON.stringify(appliedGroups)}`);
  }

  _cacheFootIk() {
    for (const side of ['left', 'right']) {
      const upper = this.bones[`${side}UpperLeg`];
      const lower = this.bones[`${side}LowerLeg`];
      const foot = this.bones[`${side}Foot`];
      if (!upper || !lower || !foot) continue;
      const hip = upper.getWorldPosition(new THREE.Vector3());
      const knee = lower.getWorldPosition(new THREE.Vector3());
      const ankle = foot.getWorldPosition(new THREE.Vector3());
      this._footIk[side] = {
        upper,
        lower,
        foot,
        hipRest: hip.clone(),
        footRest: ankle.clone(),
        footRestQuat: foot.getWorldQuaternion(new THREE.Quaternion()),
        thighLength: hip.distanceTo(knee),
        shinLength: knee.distanceTo(ankle),
      };
    }

    const hips = this.bones.hips;
    if (hips) {
      this._hipsRestWorld = hips.getWorldPosition(new THREE.Vector3());
    }
  }

  _setBoneWorldQuaternion(bone, worldQuat) {
    const parentWorld = new THREE.Quaternion();
    bone.parent.getWorldQuaternion(parentWorld);
    bone.quaternion.copy(parentWorld.invert().multiply(worldQuat.clone()));
  }

  _blendBoneWorldQuaternion(bone, worldQuat, alpha) {
    if (!bone || alpha <= 0) return;
    if (alpha >= 0.999) {
      this._setBoneWorldQuaternion(bone, worldQuat);
      return;
    }
    const parentWorld = new THREE.Quaternion();
    bone.parent.getWorldQuaternion(parentWorld);
    const desiredLocal = parentWorld.invert().multiply(worldQuat.clone());
    bone.quaternion.slerp(desiredLocal, alpha);
  }

  _footPoleForward() {
    const forward = new THREE.Vector3()
      .subVectors(this.camera.position, this.vrm.scene.position);
    forward.y = 0;
    if (forward.lengthSq() < 1e-6) forward.set(0, 0, 1);
    return forward.normalize();
  }

  _solveFootIkSide(side, data, target, forward, alpha = 1, lockOrientation = true) {
    if (!data || alpha <= 0) return;

    this.vrm.scene.updateMatrixWorld(true);
    const hip = data.upper.getWorldPosition(new THREE.Vector3());
    const delta = target.clone().sub(hip);
    const distance = delta.length();
    if (distance < 1e-5) return;
    delta.normalize();

    const minReach = Math.abs(data.thighLength - data.shinLength) + 0.002;
    const maxReach = data.thighLength + data.shinLength - 0.002;
    const reach = Math.max(minReach, Math.min(maxReach, distance));
    const clampedTarget = hip.clone().addScaledVector(delta, reach);

    // 膝盖朝相机方向弯，左右腿加一点外八，避免两条腿在正前方撞在一起。
    const pole = forward.clone();
    const sideOut = side === 'left' ? 0.18 : -0.18;
    pole.add(new THREE.Vector3(sideOut, 0, 0)).normalize();
    pole.addScaledVector(delta, -pole.dot(delta)).normalize();
    if (pole.lengthSq() < 1e-6) pole.set(side === 'left' ? 0.2 : -0.2, 0, 1).normalize();

    const along = (
      data.thighLength * data.thighLength
      - data.shinLength * data.shinLength
      + reach * reach
    ) / (2 * reach);
    const height = Math.sqrt(Math.max(0, data.thighLength ** 2 - along ** 2));
    const knee = hip.clone()
      .addScaledVector(delta, along)
      .addScaledVector(pole, height);

    const lower = data.lower.getWorldPosition(new THREE.Vector3());
    const currentThigh = lower.clone().sub(hip).normalize();
    const wantedThigh = knee.clone().sub(hip).normalize();
    const thighDelta = new THREE.Quaternion().setFromUnitVectors(currentThigh, wantedThigh);
    const upperWorld = data.upper.getWorldQuaternion(new THREE.Quaternion());
    this._blendBoneWorldQuaternion(
      data.upper,
      thighDelta.multiply(upperWorld),
      alpha,
    );

    this.vrm.scene.updateMatrixWorld(true);
    const newKnee = data.lower.getWorldPosition(new THREE.Vector3());
    const newAnkle = data.foot.getWorldPosition(new THREE.Vector3());
    const currentShin = newAnkle.clone().sub(newKnee).normalize();
    const wantedShin = clampedTarget.clone().sub(newKnee).normalize();
    const shinDelta = new THREE.Quaternion().setFromUnitVectors(currentShin, wantedShin);
    const lowerWorld = data.lower.getWorldQuaternion(new THREE.Quaternion());
    this._blendBoneWorldQuaternion(
      data.lower,
      shinDelta.multiply(lowerWorld),
      alpha,
    );

    if (lockOrientation && data.footRestQuat) {
      this._blendBoneWorldQuaternion(data.foot, data.footRestQuat.clone(), alpha);
    }
  }

  /**
   * 旧动作脚部 IK：只对 recipe 标记了 footIk 的动作全权重启用。
   * stomp / spin / faint 等需要主动抬脚或整只旋转的动作不启用。
   */
  _applyFootIk() {
    if (!this.action?.recipe?.footIk) return;
    const forward = this._footPoleForward();
    const lockOrientation = this.action.recipe.footOrientation !== false;
    for (const side of ['left', 'right']) {
      this._solveFootIkSide(
        side,
        this._footIk[side],
        this._footIk[side]?.footRest,
        forward,
        1,
        lockOrientation,
      );
    }
  }

  /**
   * 待机重心 IK：只在 hips 离开中立位后逐渐介入。
   * 回到中立位时权重淡出，避免在静止站姿上持续覆盖 VRoid 原始腿部旋转。
   */
  _applyIdleFootIk(delta) {
    const enabled = Boolean(this.motionPolicy?.idleFootIk)
      && !this.action
      && !this._currentAction
      && this._hipsRestWorld
      && this.bones.hips;

    if (!enabled) {
      this._idleFootIkWeight = 0;
      return;
    }

    this.vrm.scene.updateMatrixWorld(true);
    const hipsWorld = this.bones.hips.getWorldPosition(new THREE.Vector3());
    const shift = Math.hypot(
      hipsWorld.x - this._hipsRestWorld.x,
      hipsWorld.z - this._hipsRestWorld.z,
    );
    const enter = THREE.MathUtils.smoothstep(shift, 0.003, 0.012);
    const blendLambda = 1 - Math.exp(-8 * Math.max(0, delta));
    this._idleFootIkWeight += (enter - this._idleFootIkWeight) * blendLambda;

    if (this._idleFootIkWeight < 0.01) return;

    const forward = this._footPoleForward();
    const alpha = this._idleFootIkWeight * 0.9;
    for (const side of ['left', 'right']) {
      const data = this._footIk[side];
      this._solveFootIkSide(side, data, data?.footRest, forward, alpha, true);
    }
  }

  footDebug() {
    if (!this.vrm) return null;
    this.vrm.scene.updateMatrixWorld(true);
    const out = {};
    for (const side of ['left', 'right']) {
      const data = this._footIk[side];
      if (!data) {
        out[side] = null;
        continue;
      }
      const p = data.foot.getWorldPosition(new THREE.Vector3());
      const q = data.foot.getWorldQuaternion(new THREE.Quaternion());
      const orientationError = data.footRestQuat
        ? q.angleTo(data.footRestQuat) * 180 / Math.PI
        : null;
      out[side] = {
        x: Math.round(p.x * 1000) / 1000,
        y: Math.round(p.y * 1000) / 1000,
        z: Math.round(p.z * 1000) / 1000,
        restError: Math.round(p.distanceTo(data.footRest) * 1000) / 1000,
        orientationError: orientationError == null ? null : Math.round(orientationError * 10) / 10,
      };
    }

    let hipsShift = null;
    if (this._hipsRestWorld && this.bones.hips) {
      const hips = this.bones.hips.getWorldPosition(new THREE.Vector3());
      hipsShift = Math.round(Math.hypot(
        hips.x - this._hipsRestWorld.x,
        hips.z - this._hipsRestWorld.z,
      ) * 1000) / 1000;
    }

    out.idleIk = {
      enabled: Boolean(this.motionPolicy?.idleFootIk),
      weight: Math.round(this._idleFootIkWeight * 1000) / 1000,
      hipsShift,
    };
    return out;
  }

  /**
   * 播放只作用于模型根节点的短时反馈。
   * 这些曲线不操作 humanoid 骨骼，因此不会触发跨模型骨骼轴向/IK 问题。
   */
  playReactionMotion(kind) {
    if (!this.vrm || !this._rootBasePosition || !this._rootBaseScale) {
      return { ok: false, reason: 'model_not_ready' };
    }

    const presets = {
      // 戳头/手/身体：轻微“缩一下”。
      soft: { duration: 0.34, hop: 0, squash: 0.014, stretch: 0 },
      // 戳脸/连点/被拎起：很小的向上弹一下。
      pop: { duration: 0.42, hop: this.height * 0.012, squash: 0.01, stretch: 0.006 },
      // 放下：接地挤压回弹，不向下位移以免脚底穿地。
      land: { duration: 0.3, hop: 0, squash: 0.02, stretch: 0 },
    };
    const preset = presets[kind];
    if (!preset) return { ok: false, reason: 'unknown_motion', kind };

    this._reactionMotion = {
      kind,
      start: this.time,
      ...preset,
    };
    return { ok: true, kind, duration: preset.duration };
  }

  _resetReactionMotion() {
    if (!this.vrm || !this._rootBasePosition || !this._rootBaseScale) return;
    this.vrm.scene.position.copy(this._rootBasePosition);
    this.vrm.scene.scale.copy(this._rootBaseScale);
  }

  _applyReactionMotion() {
    const motion = this._reactionMotion;
    if (!motion || !this.vrm || !this._rootBasePosition || !this._rootBaseScale) return;

    const progress = (this.time - motion.start) / motion.duration;
    if (progress >= 1) {
      this._reactionMotion = null;
      this._resetReactionMotion();
      return;
    }

    const p = Math.max(0, progress);
    // 半波正弦：开始和结束都自然回到基准，不残留偏移。
    const envelope = Math.sin(Math.PI * p);
    const hop = motion.hop * envelope;
    const squash = motion.squash * envelope;
    const stretch = motion.stretch * envelope;

    this.vrm.scene.position.set(
      this._rootBasePosition.x,
      this._rootBasePosition.y + hop,
      this._rootBasePosition.z,
    );
    this.vrm.scene.scale.set(
      this._rootBaseScale.x * (1 + squash * 0.55 - stretch * 0.35),
      this._rootBaseScale.y * (1 - squash + stretch),
      this._rootBaseScale.z * (1 + squash * 0.55 - stretch * 0.35),
    );
  }

  reactionMotionDebug() {
    if (!this._reactionMotion) return { active: false };
    const progress = clamp01(
      (this.time - this._reactionMotion.start) / this._reactionMotion.duration,
    );
    return {
      active: progress < 1,
      kind: this._reactionMotion.kind,
      progress: Math.round(progress * 1000) / 1000,
    };
  }

  _buildAnimation() {
    this._mixer = new THREE.AnimationMixer(this.vrm.scene);

    const idleStyle = this.motionPolicy.idleStyle || 'legacy-v1';
    const isQuietIdle = idleStyle.startsWith('quiet-');
    const idleClip = buildIdleClip({
      duration: IDLE_DURATION,
      bones: this.bones,
      basePose: this.basePose,
      getRestQuat: (name) => this._restQuats[name],
      getRestPos: (name) => this.bones[name]?.position.clone(),
      positionMetrics: {
        // 约为目标身高的 1%，且只在策略允许脚部接地时生成位移。
        hipsShiftAmplitude: this.motionPolicy.idleFootIk ? this.height * 0.01 : 0,
      },
      // A 批 quiet 系列使用自己的小幅曲线，不继承旧 JK 服装的活泼放大。
      amplitudeScale: isQuietIdle ? 1 : (this.outfit?.idle?.amplitudeScale ?? 1),
      motionScale: this.motionPolicy.idleAmplitudeScale ?? 1,
      style: idleStyle,
    });
    this._idleAction = this._mixer.clipAction(idleClip);
    this._idleAction.setLoop(THREE.LoopRepeat, Infinity);
    this._idleAction.setEffectiveWeight(1);
    this._idleAction.play();
    this._idleMotion.resetSamples();

    for (const [id, recipe] of Object.entries(ACTION_RECIPES)) {
      this._buildRecipeEntries(id, recipe);
    }

    this._mixer.addEventListener('finished', (event) => {
      if (event.action !== this._currentAction) return;
      event.action.fadeOut(FADE_SECONDS);
      this._currentAction = null;
      this._currentActionId = null;
      this.action = null;
      this._returnToIdle();
      this._scheduleNextAutonomous();
    });

    this._vrma?.setRig({
      mixer: this._mixer,
      vrm: this.vrm,
      modelName: this._modelSource,
    });
    this._vrma?.loadManifest().catch(() => {});
  }

  /**
   * 手动播放清单中的 VRMA 小动作。
   * 当前不做随机自动调度：先按 ID 逐模型验收，避免未验证素材干扰待机。
   */
  async playIdleVrma(id, options = {}) {
    if (this.motionPolicy?.idleVrma !== true) {
      return { ok: false, reason: 'tier_disabled' };
    }
    if (this._speech?.active) {
      return { ok: false, reason: 'speech_active' };
    }
    this._vrmaUserRequest = false;
    this._idleMicro?.interrupt(this.time, 'vrma');
    this.noteInteraction();
    this._idleAction?.fadeOut(FADE_SECONDS);
    const result = await this._vrma.play(id, {
      fadeIn: FADE_SECONDS,
      fadeOut: FADE_SECONDS,
      tier: this.motionPolicy?.tier,
      modelName: this._modelSource,
      onFinish: (info = {}) => {
        options.onFinish?.(info);
        if (!info.interrupted) this._returnToIdle();
        this._vrmaIdle?.markFinished(this.time, { interrupted: Boolean(info.interrupted) });
      },
    });
    if (!result?.ok) {
      this._returnToIdle();
      this._vrmaIdle?.markFailed(this.time);
    }
    return result;
  }

  stopIdleVrma() {
    this._vrmaUserRequest = false;
    const result = this._vrma?.stop(FADE_SECONDS) || { ok: false };
    this._returnToIdle();
    return result;
  }

  /**
   * 用户/聊天明确命令的 VRMA 播放：与自主待机不同，
   * 说话开始时不打断（beginSpeech 只停自主待机），演完自然回 idle。
   */
  _playUserVrma(vrmaId, actionId, recipe, opts = {}) {
    this._idleMicro?.interrupt(this.time, 'user_vrma');
    this._idleAction?.fadeOut(FADE_SECONDS);
    this._currentAction?.fadeOut(FADE_SECONDS);
    this._currentAction = null;
    this._currentActionId = null;
    this._vrmaUserRequest = true;
    if (recipe.expression) {
      this._setActionExpression(
        recipe.expression,
        opts.expressionWeight ?? 0.7,
        recipe.duration || 2.0,
        actionId,
      );
    }
    this._vrma.play(vrmaId, {
      fadeIn: FADE_SECONDS,
      fadeOut: FADE_SECONDS,
      tier: this.motionPolicy?.tier,
      modelName: this._modelSource,
      onFinish: (info = {}) => {
        this._vrmaUserRequest = false;
        if (!info.interrupted) this._returnToIdle();
      },
    }).then((result) => {
      if (!result?.ok) {
        this._vrmaUserRequest = false;
        this._returnToIdle();
      }
    }).catch(() => {
      this._vrmaUserRequest = false;
      this._returnToIdle();
    });
  }

  /** 把一份 recipe 编译成可播放的 clip entries；内置和自定义共用。 */
  _buildRecipeEntries(id, recipe) {
    if (!recipe || !recipe.tracks?.length) return false;
    const variants = Array.isArray(recipe.variants) && recipe.variants.length
      ? recipe.variants
      : [{}];
    const entries = [];
    variants.forEach((variant, index) => {
      const scaledRecipe = this._scaleRecipe(recipe, variant);
      const clip = buildActionClip({
        id: `${id}@${index}`,
        recipe: scaledRecipe,
        bones: this.bones,
        basePose: this.basePose,
        getRestQuat: (name) => this._restQuats[name],
        getRestPos: (name) => this.bones[name]?.position.clone(),
      });
      const action = this._mixer.clipAction(clip);
      action.setLoop(THREE.LoopOnce, 1);
      action.clampWhenFinished = true;
      action.enabled = false;
      entries.push({
        action,
        variantIndex: index,
        duration: scaledRecipe.duration,
        timeScale: Number(variant.timeScale) || 1,
        amplitudeScale: Number(variant.amplitudeScale) || 1,
      });
    });
    this._actionActions.set(id, entries);
    return true;
  }

  _scaleRecipe(recipe, variant = {}) {
    const timeScale = Math.max(0.5, Math.min(2.0, Number(variant.timeScale) || 1));
    const amplitudeScale = Math.max(0.5, Math.min(1.5, Number(variant.amplitudeScale) || 1));
    return {
      ...recipe,
      duration: recipe.duration * timeScale,
      tracks: (recipe.tracks || []).map((track) => ({
        ...track,
        times: track.times.map((t) => t * timeScale),
        values: track.values.map((v) => v * amplitudeScale),
      })),
    };
  }

  _returnToIdle() {
    if (!this._idleAction) return;
    this._idleAction.enabled = true;
    this._idleAction.paused = false;
    this._idleAction.fadeIn(FADE_SECONDS);
  }

  /** 淡出并停止当前 clip，回到 idle 并恢复自主调度；用于无限循环动作的主动收尾。 */
  _fadeOutCurrentAction() {
    const clip = this._currentAction;
    const token = this._playToken || 0;
    if (clip) {
      clip.fadeOut(FADE_SECONDS);
      // fadeOut 只把权重降到 0，LoopRepeat 的 action 仍在 mixer 中推进；
      // 淡出结束后 stop 释放。token 防止期间切到新动作时误停复用的 clip。
      window.setTimeout(() => {
        if (token !== (this._playToken || 0)) return;
        try { clip.stop(); } catch (_) {}
      }, FADE_SECONDS * 1000 + 80);
    }
    this._currentAction = null;
    this._currentActionId = null;
    this.action = null;
    this._returnToIdle();
    this._scheduleNextAutonomous();
  }

  resolveExpression(name) {
    if (!name) return null;
    const wanted = String(name).toLowerCase();
    const exact = this.expressionNames.find((n) => n.toLowerCase() === wanted);
    if (exact) return exact;

    const candidates = this.expressionAliases[wanted] || [];
    for (const candidate of candidates) {
      const found = this.expressionNames.find((n) => n.toLowerCase() === candidate);
      if (found) return found;
    }
    return null;
  }

  setExpression(name, weight = 0.8, hold = 1.5) {
    if (!this.resolveExpression(name)) return false;
    this._idleMicro?.interrupt(this.time, 'manual_expression');
    this._manualExpression = {
      name,
      weight: clamp01(weight),
      until: this.time + Math.max(0.1, hold),
    };
    return true;
  }

  noteInteraction() {
    this._lastInteractionAt = this.time;
    this._idleMicro?.noteInteraction(this.time);
    if (this._vrma?.isPlaying?.()) this.stopIdleVrma();
    // 刚互动完先留一点“回神”时间，随后更快恢复自娱自乐。
    this._nextAutonomousAt = Math.max(
      this._nextAutonomousAt,
      this.time + 1.5 + Math.random() * 2,
    );
  }

  _scheduleNextAutonomous() {
    const hour = new Date().getHours();
    let min = 4;
    let max = 8;

    if (this._emotionName === 'happy') {
      min = 3;
      max = 7;
    } else if (this._emotionName === 'sad') {
      min = 6;
      max = 11;
    } else if (this._emotionName === 'angry') {
      min = 5;
      max = 9;
    }

    // 深夜也保留小动作，但比白天慢一些。
    if (hour >= 23 || hour < 6) {
      min = 7;
      max = 13;
    }

    this._nextAutonomousAt = this.time + min + Math.random() * (max - min);
  }

  _pickAutonomousAction() {
    const hour = new Date().getHours();
    const mood = this._emotionName;
    const pool = [];
    const add = (id, weight = 1) => {
      for (let i = 0; i < weight; i += 1) pool.push(id);
    };

    // 基础小动作：表情和头部为主，不用每次都抬整条手臂。
    add('smile', 2);
    add('nod', 2);
    add('confused', 1);
    // 用户点名的全身小表演：不互动时也经常自己来一遍。
    add('bow', 2);
    add('spin', 2);
    // 小活泼：偷看（探头）。
    // 注：原 march（原地踏步）因抬腿方向反了（大腿 +x 会向后摆）已整体移除。
    add('peek', 2);

    if (mood === 'happy') {
      add('smile', 1);
      add('wave', 1);
      add('greet', 1);
      add('blow_heart', 1);
    } else if (mood === 'sad') {
      add('sad', 2);
      add('shy', 1);
      add('nod', 1);
    } else if (mood === 'angry') {
      add('confused', 2);
      add('shake_head', 1);
    }

    // 时间段只改变“偏好”，不是硬编码固定动作。
    if (hour >= 6 && hour < 11) {
      add('greet', 2);
      add('nod', 1);
      add('smile', 1);
    } else if (hour >= 11 && hour < 18) {
      add('wave', 1);
      add('smile', 1);
    } else if (hour >= 18 && hour < 23) {
      add('shy', 1);
      add('blow_kiss', 1);
      add('smile', 1);
    } else {
      add('nod', 1);
      add('confused', 1);
      add('shy', 1);
    }

    // 服装档案提供的生活感/专属动作（outfits.js）；只加入真实存在的动作。
    for (const [id, weight] of (this.outfit?.autonomous || [])) {
      if (getRecipe(id)) add(id, weight);
    }

    const candidates = pool.filter(
      (id) => id !== this._lastAutonomous || pool.length < 2,
    );
    return candidates[Math.floor(Math.random() * candidates.length)] || 'smile';
  }

  _updateAutonomousIdle() {
    if (!this._autonomousEnabled || !this._idleAction) return;
    if (document.hidden) return;
    if (this.action || this._currentAction) return;
    if (this.time - this._lastInteractionAt < 2) return;
    if (this.time < this._nextAutonomousAt) return;

    const actionId = this._pickAutonomousAction();
    const result = this.playAction(actionId, {
      autonomous: true,
      expressionWeight: 0.55,
    });

    if (result?.ok) {
      this._lastAutonomous = actionId;
      this._autonomousCount += 1;
      this._scheduleNextAutonomous();
      console.log(
        `[VRM] autonomous idle: ${actionId} `
        + `(emotion=${this._emotionName}, hour=${new Date().getHours()})`,
      );
    } else {
      // 例如同优先级动作还没结束；稍后再试，不要每帧重试。
      this._nextAutonomousAt = this.time + 2;
    }
  }

  setEmotion(emotion, padP = 0, padA = 0) {
    this._rawEmotion = String(emotion || 'neutral');
    this._padP = Number(padP) || 0;
    this._padA = Number(padA) || 0;
    let name = 'neutral';
    if (padP > 0.3 && padA > 0.3) name = 'happy';
    else if (padP < -0.3 && padA > 0.3) name = 'angry';
    else if (padP < -0.3 && padA < -0.3) name = 'sad';
    else {
      const e = String(emotion || '').toLowerCase();
      if (e === 'happy' || e === 'excited') name = 'happy';
      else if (e === 'sad' || e === 'tired') name = 'sad';
      else if (e === 'angry' || e === 'annoyed') name = 'angry';
      else if (e === 'calm') name = 'neutral';
    }
    this._emotionName = name;
    this._emotionWeight = DEFAULT_EMOTION_WEIGHT;
  }

  _setActionExpression(name, weight, duration, actionId) {
    if (!this.resolveExpression(name)) return;
    this._actionExpression = {
      name,
      weight: clamp01(weight),
      until: this.time + Math.max(0.1, duration),
      actionId,
    };
  }

  _configureIdleMotion() {
    const outfitIdle = this.outfit?.idle || {};
    const profileIdle = this.profile?.idleMotion;
    const profileConfig = profileIdle && typeof profileIdle === 'object' ? profileIdle : {};
    const enabled = PROCEDURAL_BREATH_ENABLED
      && this.motionPolicy?.proceduralBreath === true
      && profileIdle !== false
      && profileConfig.breath !== false
      && outfitIdle.procedural !== false
      && outfitIdle.breath !== false;
    const breathScale = Number(
      profileConfig.breathScale
      ?? outfitIdle.breathScale
      ?? outfitIdle.amplitudeScale
      ?? 1,
    );
    const shoulderScale = Number(
      profileConfig.shoulderScale
      ?? outfitIdle.shoulderScale
      ?? 1,
    );

    this._idleMotion.configure({ enabled, breathScale, shoulderScale });
  }

  _configureIdleMicro() {
    const profileConfig = this.profile?.idleMicro && typeof this.profile.idleMicro === 'object'
      ? this.profile.idleMicro
      : {};
    const enabled = this.motionPolicy?.idleMicro === true
      && profileConfig.enabled !== false;
    this._idleMicro.configure({
      enabled,
      intervals: this.motionPolicy?.idleMicroInterval || {},
    });
    this._idleMicro.reset(this.time);
    this._microState = { active: false, weight: 0, gaze: { x: 0, y: 0 }, head: { x: 0, y: 0, z: 0 } };
    this._configureIdleVrma();
  }

  _configureIdleVrma() {
    const profileConfig = this.profile?.idleVrma && typeof this.profile.idleVrma === 'object'
      ? this.profile.idleVrma
      : {};
    const enabled = this.motionPolicy?.idleVrma === true
      && profileConfig.enabled !== false;
    this._vrmaIdle?.configure({
      enabled,
      ...(this.motionPolicy?.idleVrmaInterval || {}),
    });
    this._vrmaIdle?.reset(this.time);
  }

  /**
   * 记录鼠标基础视线；动作偏移和自主张望在 update 中合成。
   *
   * 只有「光标在角色身上移动」才算指针活跃（overCharacter=true）：
   * 用户在别的网页/桌面里动鼠标不算在跟桌宠互动，不应阻止待机动作。
   * 同时要求坐标真的变化——主进程每 30ms 会重发同一坐标，光标停在角色身上
   * 不动时不应持续刷新，否则 pointerIdleSeconds 永远≈0。
   */
  lookAt(nx, ny, { overCharacter = false } = {}) {
    const moved = Math.abs(nx - this._lookPointer.x) > 0.003
      || Math.abs(ny - this._lookPointer.y) > 0.003;
    this._lookPointer.x = nx;
    this._lookPointer.y = ny;
    if (moved && overCharacter) this._lastPointerAt = this.time;
  }

  /** 把某根骨骼投影成窗口像素坐标，用于粒子定位；缺骨/背后返回 null。 */
  _projectBoneScreen(boneName, yOffsetRatio = 0) {
    const bone = this.bones[boneName] || this.bones.head;
    if (!bone || !this.camera) return null;
    const p = new THREE.Vector3();
    bone.getWorldPosition(p);
    p.project(this.camera);
    if (p.z > 1) return null;
    return {
      x: (p.x * 0.5 + 0.5) * window.innerWidth,
      y: (-p.y * 0.5 + 0.5) * window.innerHeight
        + yOffsetRatio * window.innerHeight,
    };
  }

  /**
   * 更新 VRM LookAt 使用的虚拟目标。
   * 当前只让眼球跟随鼠标/动作偏移；头部跟随属于独立实验层，暂不在这里写骨骼。
   */
  _updateGazeTarget(delta) {
    const look = this.action?.recipe?.look;
    this._lookOffsetTarget.set(look?.x || 0, look?.y || 0);
    this._lookOffset.lerp(this._lookOffsetTarget, 1 - Math.exp(-8 * delta));

    // A 批原生模型在鼠标静止且没有动作时，让眼球做很小的无目的漂移。
    // 只驱动 VRM LookAt 眼球目标，不写头/颈骨骼；用户移动鼠标后平滑让出控制权。
    const pointerIdleFor = this.time - this._lastPointerAt;
    const canDrift = Boolean(
      this.motionPolicy?.gazeDrift
      && pointerIdleFor > 4
      && !this._currentAction,
    );
    this._idleGazeWeight ??= 0;
    const gazeEase = 1 - Math.exp(-1.6 * delta);
    this._idleGazeWeight += ((canDrift ? 1 : 0) - this._idleGazeWeight) * gazeEase;
    const gazeWeight = this._idleGazeWeight;
    const gazeX = gazeWeight * (
      0.04 * Math.sin(this.time * 0.21)
      + 0.016 * Math.sin(this.time * 0.43 + 1.7)
    );
    const gazeY = gazeWeight * (
      0.02 * Math.sin(this.time * 0.27 + 0.6)
      + 0.008 * Math.sin(this.time * 0.51)
    );

    const microWeight = this._microState?.weight || 0;
    const microGazeX = (this._microState?.gaze?.x || 0) * microWeight;
    const microGazeY = (this._microState?.gaze?.y || 0) * microWeight;

    const px = this._lookPointer.x + this._lookOffset.x + gazeX + microGazeX;
    const py = this._lookPointer.y + this._lookOffset.y + gazeY + microGazeY;
    this.lookTargetPos.set(px * 1.1, 1.2 + py * 0.45, 2.2);
    this.lookCurrent.lerp(this.lookTargetPos, 1 - Math.exp(-6 * delta));
    if (this.lookTarget) this.lookTarget.position.copy(this.lookCurrent);
  }

  /**
   * 在 AnimationMixer 写入当前姿势后叠加程序呼吸层。
   * 直接使用 idle action 的 effectiveWeight：动作淡出时呼吸层同步淡出，
   * 不再用 max(weight, 0.9) 之类的补偿值和动作 clip 抢骨骼。
   */
  _applyIdleMotion(delta) {
    if (!this.vrm) return;
    this._idleMotion.update({
      delta,
      time: this.time,
      bones: this.bones,
      idleWeight: this._idleAction?.getEffectiveWeight?.() ?? 1,
    });
  }

  _updateIdleMicro() {
    if (!this.vrm || !this._idleMicro) return;
    const blocked = Boolean(
      document.hidden
      || this.action
      || this._currentAction
      || this._reactionMotion
      || this._speech?.active
      || this._vrma?.isPlaying?.(),
    );
    this._microState = this._idleMicro.update(this.time, {
      blocked,
      reason: blocked ? 'higher_priority' : '',
      idleSeconds: this.time - this._lastInteractionAt,
      pointerIdleSeconds: this.time - this._lastPointerAt,
    });
  }

  _updateIdleVrma() {
    if (!this._vrmaIdle || this.motionPolicy?.idleVrma !== true) return;
    if (this._vrmaStarting || this._vrma?.isPlaying?.()) return;

    const blocked = Boolean(
      document.hidden
      || this.action
      || this._currentAction
      || this._reactionMotion
      || this._speech?.active,
    );
    const idleSeconds = this.time - this._lastInteractionAt;
    const pointerIdleSeconds = this.time - this._lastPointerAt;
    const id = this._vrmaIdle.update(this.time, {
      blocked,
      idleSeconds,
      pointerIdleSeconds,
      clips: this._vrma?.list?.() || [],
      canPlay: (clipId) => this._vrma.canPlay(clipId, {
        tier: this.motionPolicy?.tier,
        modelName: this._modelSource,
      }),
    });

    if (!id) return;
    this._vrmaStarting = true;
    this.playIdleVrma(id, { source: 'idle-director' })
      .catch(() => {
        this._vrmaIdle?.markFailed(this.time);
      })
      .finally(() => {
        this._vrmaStarting = false;
      });
  }

  /**
   * 在 AnimationMixer 写入 head 后做一次性小角度叠加。
   * 每帧 mixer 都会重写基础 quaternion，因此这里不会累积旋转；
   * 只允许 normalized head，且角度由调度器关键帧和权重限制。
   */
  _applyIdleMicroHead() {
    const state = this._microState;
    if (
      !this.vrm
      || this.motionPolicy?.idleMicroHead !== true
      || !state?.active
      || state.weight <= 0.01
    ) {
      return;
    }
    const head = this.bones.head;
    if (!head) return;

    const w = state.weight;
    this._microEuler.set(
      (state.head?.x || 0) * w,
      (state.head?.y || 0) * w,
      (state.head?.z || 0) * w,
      'XYZ',
    );
    this._microQuat.setFromEuler(this._microEuler);
    head.quaternion.multiply(this._microQuat);
  }

  idleMicroDebug() {
    return {
      ...(this._idleMicro?.debug() || { enabled: false }),
      headEnabled: this.motionPolicy?.idleMicroHead === true,
      weight: Math.round((this._microState?.weight || 0) * 1000) / 1000,
      gaze: this._microState?.gaze || { x: 0, y: 0 },
      head: this._microState?.head || { x: 0, y: 0, z: 0 },
    };
  }

  idleVrmaDebug() {
    return {
      ...(this._vrmaIdle?.debug() || { enabled: false }),
      starting: this._vrmaStarting === true,
      library: this._vrma?.debug?.() || { count: 0, current: null },
    };
  }

  _updateActionFx(action) {
    const fxList = action?.recipe?.fx;
    if (!Array.isArray(fxList) || !this.fxLayer) return;
    fxList.forEach((spec, index) => {
      const at = Number(spec?.at) || 0;
      if (action.time < at || this._fxFired.has(index)) return;
      this._fxFired.add(index);
      const pos = this._projectBoneScreen(spec.bone || 'head', spec.dy || 0);
      if (pos) this.fxLayer.burst(spec.kind, pos.x, pos.y, { count: spec.count });
    });
  }

  speak(text = '') {
    const duration = Math.max(1.0, Math.min(6.0, String(text).length * 0.09));
    this.mouthUntil = this.time + duration;
  }

  // 由 LipSyncPlayer 每帧推送；传 null 结束真口型，回落假嘴型。
  setLipFrame(weights) {
    this._lipWeights = weights || null;
  }

  clearLip() {
    this._lipWeights = null;
  }

  _resolveSpeechExpression(emotion) {
    const value = String(emotion || '').trim().toLowerCase();
    if (value === 'happy' || value === 'excited' || value === 'shy') return 'happy';
    if (value === 'sad' || value === 'tired') return 'sad';
    if (value === 'angry' || value === 'annoyed') return 'angry';
    if (value === 'surprised' || value === 'startled') return 'surprised';
    if (value === 'calm' || value === 'neutral') return 'neutral';
    return null;
  }

  beginSpeech({ emotion = null, source = 'audio', weight } = {}) {
    this._idleMicro?.interrupt(this.time, 'speech');
    // 用户点名要看的动作不被说话打断；只停自主待机播放。
    if (this._vrma?.isPlaying?.() && !this._vrmaUserRequest) this.stopIdleVrma();
    const expression = this._resolveSpeechExpression(emotion);
    const presetWeight = expression === 'sad'
      ? 0.7
      : expression === 'happy'
        ? 0.76
        : 0.62;
    this._speech = {
      active: true,
      emotion: expression,
      rawEmotion: emotion || null,
      source: String(source || 'audio').slice(0, 32),
      startedAt: this.time,
      endedAt: 0,
      endReason: null,
      level: 0,
      expressionWeight: clamp01(Number(weight) || presetWeight),
    };
    return this.speechDebug();
  }

  endSpeech(reason = 'ended') {
    if (!this._speech?.active) return this.speechDebug();
    this._speech.active = false;
    this._speech.level = 0;
    this._speech.endedAt = this.time;
    this._speech.endReason = String(reason || 'ended').slice(0, 32);
    return this.speechDebug();
  }

  speechDebug() {
    if (!this._speech) return { active: false };
    return {
      active: Boolean(this._speech.active),
      emotion: this._speech.emotion,
      rawEmotion: this._speech.rawEmotion || null,
      source: this._speech.source || null,
      level: Math.round((this._speech.level || 0) * 1000) / 1000,
      expressionWeight: this._speech.expressionWeight,
      endReason: this._speech.endReason,
      duration: this._speech.startedAt
        ? Math.max(0, this.time - this._speech.startedAt)
        : 0,
    };
  }

  playAction(actionId, opts = {}) {
    if (!opts.autonomous) this.noteInteraction();
    // 用户/聊天命令优先走已验收 VRMA；自主待机与表情动作不受影响。
    const userVrmaId = !opts.autonomous ? USER_ACTION_VRMA[actionId] : null;
    if (userVrmaId && this.motionPolicy?.idleVrma === true) {
      const check = this._vrma?.canPlay(userVrmaId, {
        tier: this.motionPolicy?.tier,
        modelName: this._modelSource,
      });
      if (check?.ok) {
        this._playUserVrma(userVrmaId, actionId, getRecipe(actionId) || {}, opts);
        return { ok: true, actionId, via: 'vrma', vrmaId: userVrmaId };
      }
    }
    const recipe = getRecipe(actionId);
    if (!recipe) {
      return { ok: false, reason: 'unknown_action', actionId };
    }
    const currentPriority = this.action?.priority ?? -1;
    // 用户/聊天触发的动作永远可以打断自主待机动作；反过来不行。
    const preemptsAutonomous = !opts.autonomous && Boolean(this.action?.autonomous);
    if (!preemptsAutonomous && recipe.priority < currentPriority) {
      return { ok: false, reason: 'lower_priority', actionId };
    }

    if (actionId === 'blink') {
      this.triggerBlink();
      return { ok: true, actionId };
    }

    const hasSkeletalTracks = Array.isArray(recipe.tracks)
      && recipe.tracks.some((track) => track?.bone || track?.type === 'position' || track?.type === 'rotation');
    if (!SKELETAL_ACTIONS_ENABLED && hasSkeletalTracks && !opts.forceSkeletal) {
      if (recipe.expression) {
        this._setActionExpression(
          recipe.expression,
          opts.expressionWeight ?? 0.7,
          recipe.duration || 1.2,
          actionId,
        );
      }
      return {
        ok: true,
        skipped: true,
        reason: 'skeletal_actions_disabled',
        actionId,
        expressionOnly: Boolean(recipe.expression),
      };
    }

    const entries = this._actionActions.get(actionId) || [];
    const selected = entries.length
      ? entries[Math.floor(Math.random() * entries.length)]
      : null;
    const clipAction = selected?.action || null;
    const selectedDuration = selected?.duration ?? recipe.duration;

    // 循环策略：音乐以 hold 拉起时无限循环直到 release；recipe.loop 的动作按
    // loops（或调用方 opts.loops）播放有限遍数；普通动作始终一遍。
    const hold = Boolean(opts.hold);
    const loopClip = Boolean(recipe.loop) || hold;
    const repeatCount = hold
      ? Infinity
      : recipe.loop
        ? Math.max(1, Number(opts.loops) || Number(recipe.loops) || 1)
        : 1;
    const actionDuration = Number.isFinite(repeatCount)
      ? selectedDuration * repeatCount
      : selectedDuration;
    const source = opts.source || (opts.autonomous ? 'autonomous' : 'user');

    this.action = {
      id: actionId,
      recipe,
      priority: recipe.priority ?? 1,
      time: 0,
      duration: actionDuration,
      variant: selected?.variantIndex ?? null,
      bones: new Set((recipe.tracks || []).map((t) => t.bone)),
      autonomous: Boolean(opts.autonomous),
      source,
      hold,
    };
    this._fxFired = new Set();

    if (clipAction) {
      this._playToken = (this._playToken || 0) + 1;
      this._currentAction?.fadeOut(FADE_SECONDS);
      clipAction.reset();
      clipAction.setLoop(
        loopClip ? THREE.LoopRepeat : THREE.LoopOnce,
        repeatCount,
      );
      clipAction.clampWhenFinished = true;
      clipAction.setEffectiveWeight(1);
      clipAction.fadeIn(FADE_SECONDS).play();
      this._currentAction = clipAction;
      this._currentActionId = actionId;
      this._idleAction?.fadeOut(FADE_SECONDS);
    } else {
      // 只有表情的 action（例如 smile）：不占骨骼，idle 继续跑。
      this._currentAction?.fadeOut(FADE_SECONDS);
      this._currentAction = null;
      this._currentActionId = null;
    }

    if (recipe.expression) {
      this._setActionExpression(
        recipe.expression,
        opts.expressionWeight ?? 0.8,
        selectedDuration,
        actionId,
      );
    } else {
      // 新动作没有表情时，不要继承上一个动作的表情直到它自然过期。
      this._actionExpression = null;
    }
    return {
      ok: true,
      actionId,
      expressionOnly: !clipAction,
      variant: selected?.variantIndex ?? null,
      duration: selectedDuration,
    };
  }

  triggerBlink() {
    this._startBlink(false);
  }

  _startBlink(natural = true) {
    this.blink.active = true;
    this.blink.time = 0;
    this.blink.weight = 0;
    this.blink.duration = 0.15 + Math.random() * 0.07;
    if (!natural) this.blink.doublePending = false;
  }

  setVisible(visible) {
    const v = Boolean(visible);
    if (this.vrm) this.vrm.scene.visible = v;
    if (this.shadow) this.shadow.visible = v;
  }

  _updateBlink(delta) {
    if (!this.blink.active) {
      this.blink.time += delta;
      if (this.blink.time >= this.blink.wait) {
        this.blink.time = 0;
        this._startBlink(true);
      } else {
        this.blink.weight = 0;
      }
      return;
    }

    this.blink.time += delta;
    const t = clamp01(this.blink.time / this.blink.duration);
    // 闭眼略快、睁眼略慢，避免对称三角波带来的机械感。
    if (t < 0.42) {
      this.blink.weight = smoothStep01(t / 0.42);
    } else {
      this.blink.weight = 1 - smoothStep01((t - 0.42) / 0.58);
    }

    if (t >= 1) {
      const wasDouble = this.blink.doublePending;
      this.blink.active = false;
      this.blink.time = 0;
      this.blink.weight = 0;
      this.blink.doublePending = false;

      if (wasDouble) {
        this.blink.wait = 2.6 + Math.random() * 3.0;
      } else if (Math.random() < 0.16) {
        // 偶尔的自然双眨：第一次结束后很短时间再眨一次。
        this.blink.doublePending = true;
        this.blink.wait = 0.1 + Math.random() * 0.07;
      } else {
        this.blink.wait = 2.3 + Math.random() * 3.1;
      }
    }
  }

  _applyFace(delta = 0.016) {
    const em = this.vrm?.expressionManager;
    if (!em) return;

    // 表情是独立层：先清空，再按“动作 > 手动 > 情绪”的优先级确定目标主表情。
    for (const name of this.expressionNames) em.setValue(name, 0);

    if (this._actionExpression && this.time > this._actionExpression.until) {
      this._actionExpression = null;
    }
    if (this._manualExpression && this.time > this._manualExpression.until) {
      this._manualExpression = null;
    }

    let primary = null;
    if (this._actionExpression) {
      primary = { name: this._actionExpression.name, weight: this._actionExpression.weight };
    } else if (this._manualExpression) {
      primary = { name: this._manualExpression.name, weight: this._manualExpression.weight };
    } else if (this._speech?.active && this._speech.emotion) {
      primary = {
        name: this._speech.emotion,
        weight: this._speech.expressionWeight || 0.7,
      };
    } else if (
      this._microState?.active
      && this._microState.weight > 0.02
      && this._microState.expression?.name
    ) {
      primary = {
        name: this._microState.expression.name,
        // director 的 expression.weight 已包含淡入淡出包络，不能再乘总权重。
        weight: clamp01(this._microState.expression.weight),
      };
    } else {
      primary = { name: this._emotionName, weight: this._emotionWeight };
    }

    const targetName = primary ? this.resolveExpression(primary.name) : null;
    const targetWeight = primary ? clamp01(primary.weight) : 0;

    // 主表情交叉淡变：名字切换时旧表情淡出、新表情淡入，避免瞬间硬切。
    if (!this._faceLayers) {
      this._faceLayers = {
        fromName: null, fromW: 0, toName: targetName, toW: targetWeight,
        t: 1, dur: 0.16,
      };
    }
    const layer = this._faceLayers;

    if (targetName !== layer.toName) {
      // 若上一次过渡还没结束，取当前权重较大的一侧作为新起点，避免叠加跳变。
      let startName = layer.toName;
      let startW = layer.toW;
      if (layer.t < layer.dur && layer.fromName) {
        const e0 = clamp01(layer.t / layer.dur);
        const wFrom = layer.fromW * (1 - e0);
        const wTo = layer.toW * e0;
        if (wFrom > wTo) {
          startName = layer.fromName;
          startW = wFrom;
        } else {
          startW = wTo;
        }
      }
      layer.fromName = startName;
      layer.fromW = startW;
      layer.toName = targetName;
      layer.toW = targetWeight;
      layer.t = 0;
    } else {
      // 同名表情的目标权重变化（如动作 expressionWeight 不同）平滑跟随。
      layer.toW += (targetWeight - layer.toW) * Math.min(1, delta * 14);
    }

    // 说话时把主表情（happy/sad 等 Fcl_ALL_* 全脸 morph）压淡：
    // 这些预设有自己的笑/撇嘴嘴型，和口型 aa/ih/ou 叠加会把嘴撑得过大、露出红色口腔。
    const lipSum = this._lipWeights
      ? VISEMES.reduce((s, v) => s + (Number(this._lipWeights[v]) || 0), 0)
      : 0;
    const mouthLevel = clamp01(lipSum / 0.55);
    const speakingMouth = lipSum > 0.02 || this._mouthWeight > 0.02;

    // 说话期间不能让 Fcl_ALL_* 整脸 morph 与元音 morph 同时大幅叠加。
    // 有声段压到约 0.32；句中停顿/轻声时放宽到约 0.58，让情绪表情回来。
    // 非语音的假嘴型仍沿用旧的固定安全值。
    let speakTarget = 1;
    if (this._speech?.active) {
      speakTarget = 0.58 - 0.26 * mouthLevel;
      this._speech.level += (mouthLevel - this._speech.level) * Math.min(1, delta * 14);
    } else {
      speakTarget = speakingMouth ? 0.35 : 1;
      if (this._speech) {
        this._speech.level += (0 - this._speech.level) * Math.min(1, delta * 10);
      }
    }

    this._speakMul ??= 1;
    this._speakMul += (speakTarget - this._speakMul) * Math.min(1, delta * 12);
    const exprMul = this._speakMul;

    if (layer.t < layer.dur) {
      layer.t += delta;
      const k = clamp01(layer.t / layer.dur);
      const e = k * k * (3 - 2 * k); // smoothstep
      if (layer.fromName) {
        const fromExpr = this.resolveExpression(layer.fromName);
        if (fromExpr) em.setValue(fromExpr, layer.fromW * (1 - e) * exprMul);
      }
      if (layer.toName) {
        const toExpr = this.resolveExpression(layer.toName);
        if (toExpr) em.setValue(toExpr, layer.toW * e * exprMul);
      }
    } else if (layer.toName) {
      const toExpr = this.resolveExpression(layer.toName);
      if (toExpr) em.setValue(toExpr, layer.toW * exprMul);
    }

    const blink = this.resolveExpression('blink');
    if (blink && this.blink.weight > 0) em.setValue(blink, this.blink.weight);

    if (this._lipWeights) {
      // 真音频口型：五元音分别写入（清零已在上面完成）。
      for (const viseme of ['aa', 'ih', 'ou', 'ee', 'oh']) {
        const w = Number(this._lipWeights[viseme]) || 0;
        if (w > 0.001) {
          const expr = this.resolveExpression(viseme);
          if (expr) em.setValue(expr, clamp01(w));
        }
      }
    } else {
      const mouth = this.resolveExpression('aa');
      if (mouth && this._mouthWeight > 0) em.setValue(mouth, this._mouthWeight);
    }
  }

  update(delta) {
    if (!this.vrm) return;
    this.time += delta;

    this._updateAutonomousIdle();
    this._updateIdleMicro();
    this._updateIdleVrma();
    this._mixer?.update(delta);
    this._updateGazeTarget(delta);
    this._applyIdleMotion(delta);
    this._applyIdleMicroHead();
    this._applyFootIk();
    this._applyIdleFootIk(delta);
    this._applyReactionMotion();

    if (this.action) {
      this.action.time += delta;
      this._updateActionFx(this.action);
      const clipActions = this._actionActions.get(this.action.id);
      if (!clipActions?.length && this.action.time >= this.action.duration) {
        this.action = null;
        this._scheduleNextAutonomous();
      }
    }

    this._updateBlink(delta);

    const mouthOn = this.time < this.mouthUntil;
    this._mouthWeight = mouthOn
      ? 0.35 + 0.3 * Math.max(0, Math.sin(this.time * 16))
      : 0;

    this._applyFace(delta);

    this.vrm.update(delta);
  }

  hitTest(clientX, clientY) {
    if (!this.vrm) return null;
    this.vrm.scene.updateMatrixWorld(true);

    const project = (boneName) => {
      const bone = this.bones[boneName];
      if (!bone) return null;
      const p = new THREE.Vector3();
      bone.getWorldPosition(p);
      p.project(this.camera);
      return {
        x: (p.x * 0.5 + 0.5) * window.innerWidth,
        y: (-p.y * 0.5 + 0.5) * window.innerHeight,
      };
    };

    const head = project('head');
    if (head) {
      const r = window.innerHeight * 0.14;
      if (Math.hypot(clientX - head.x, clientY - head.y) <= r) return 'head';
    }

    const body = project('chest') || project('spine');
    if (body) {
      const r = window.innerHeight * 0.2;
      if (Math.hypot(clientX - body.x, clientY - body.y) <= r) return 'body';
    }

    return null;
  }

  dispose() {
    if (this._mixer) {
      this._mixer.stopAllAction();
      this._mixer.uncacheRoot(this.vrm?.scene);
      this._mixer = null;
    }
    if (this.vrm) {
      this.scene.remove(this.vrm.scene);
      try {
        VRMUtils.deepDispose?.(this.vrm.scene);
      } catch (_) {}
      this.vrm = null;
    }
    if (this.lookTarget) {
      this.scene.remove(this.lookTarget);
      this.lookTarget = null;
    }
  }
}
