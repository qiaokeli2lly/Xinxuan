import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';
import { ACTION_RECIPES, getRecipe, registerRecipe, unregisterRecipe } from './actions.js';
import { buildActionClip, buildIdleClip } from './animation-clips.js';

const FADE_SECONDS = 0.24;
const IDLE_DURATION = 12;
const DEFAULT_EMOTION_WEIGHT = 0.85;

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

    this.time = 0;
    this.action = null; // 对外调试状态：{ id, recipe, priority, time }
    this._mixer = null;
    this._idleAction = null;
    this._actionActions = new Map();
    this._currentAction = null;
    this._currentActionId = null;
    this._actionExpression = null;
    this._manualExpression = null;
    this._emotionName = 'neutral';
    this._emotionWeight = DEFAULT_EMOTION_WEIGHT;
    this._rawEmotion = 'neutral';
    this._padP = 0;
    this._padA = 0;

    // 待机自主行为：不依赖用户操作，也不依赖后端持续推送。
    // 只在一段时间没有互动、当前没有动作时，挑一个低优先级小动作或表情。
    this._autonomousEnabled = true;
    this._autonomousCount = 0;
    this._lastAutonomous = null;
    this._lastInteractionAt = 0;
    this._nextAutonomousAt = 2 + Math.random() * 3;

    this.blink = {
      active: false,
      time: 0,
      duration: 0.22,
      wait: 3.2,
      weight: 0,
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
  }

  async load(url, opts = {}) {
    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));
    const gltf = await loader.loadAsync(url);
    const vrm = gltf.userData.vrm;
    if (!vrm) throw new Error('VRM not found in gltf.userData');

    this.profile = opts.profile || {};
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
  }

  _setBoneWorldQuaternion(bone, worldQuat) {
    const parentWorld = new THREE.Quaternion();
    bone.parent.getWorldQuaternion(parentWorld);
    bone.quaternion.copy(parentWorld.invert().multiply(worldQuat.clone()));
  }

  /**
   * 极简两骨 IK：把脚踝钉在站立时的世界位置。
   *
   * 只对 recipe 标记了 footIk 的动作启用（当前是 dance）：髋部摆动时让膝盖
   * 弯曲吸收位移，避免整个人像圆规一样带着脚滑。stomp / spin / faint 等
   * 需要主动抬脚或整只旋转的动作不启用，保留作者意图。
   */
  _applyFootIk() {
    if (!this.action?.recipe?.footIk) return;
    const sides = ['left', 'right'];
    const forward = new THREE.Vector3()
      .subVectors(this.camera.position, this.vrm.scene.position);
    forward.y = 0;
    if (forward.lengthSq() < 1e-6) forward.set(0, 0, 1);
    forward.normalize();

    for (const side of sides) {
      const data = this._footIk[side];
      if (!data) continue;

      this.vrm.scene.updateMatrixWorld(true);
      const hip = data.upper.getWorldPosition(new THREE.Vector3());
      const target = data.footRest.clone();
      const delta = target.clone().sub(hip);
      const distance = delta.length();
      if (distance < 1e-5) continue;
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
      this._setBoneWorldQuaternion(data.upper, thighDelta.multiply(upperWorld));

      this.vrm.scene.updateMatrixWorld(true);
      const newKnee = data.lower.getWorldPosition(new THREE.Vector3());
      const newAnkle = data.foot.getWorldPosition(new THREE.Vector3());
      const currentShin = newAnkle.clone().sub(newKnee).normalize();
      const wantedShin = clampedTarget.clone().sub(newKnee).normalize();
      const shinDelta = new THREE.Quaternion().setFromUnitVectors(currentShin, wantedShin);
      const lowerWorld = data.lower.getWorldQuaternion(new THREE.Quaternion());
      this._setBoneWorldQuaternion(data.lower, shinDelta.multiply(lowerWorld));

      // 脚踝位置锁住后，再把脚掌世界朝向拉回站立时的朝向。
      // 不做这一步时，膝盖弯曲会带着鞋尖上下翘；默认对所有 footIk 动作生效，
      // 单个 recipe 可用 footOrientation:false 关闭。
      if (this.action?.recipe?.footOrientation !== false && data.footRestQuat) {
        this._setBoneWorldQuaternion(data.foot, data.footRestQuat.clone());
      }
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
    return out;
  }

  _buildAnimation() {
    this._mixer = new THREE.AnimationMixer(this.vrm.scene);

    const idleClip = buildIdleClip({
      duration: IDLE_DURATION,
      bones: this.bones,
      basePose: this.basePose,
      getRestQuat: (name) => this._restQuats[name],
    });
    this._idleAction = this._mixer.clipAction(idleClip);
    this._idleAction.setLoop(THREE.LoopRepeat, Infinity);
    this._idleAction.setEffectiveWeight(1);
    this._idleAction.play();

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

  /** 运行时安装自定义动作；不重启角色窗。 */
  installRecipe(recipe) {
    const id = String(recipe?.motion_id || '').trim();
    if (!id || !this._mixer) return { ok: false, reason: 'not_ready' };
    if (!registerRecipe(id, recipe)) {
      return { ok: false, reason: 'invalid_or_builtin', actionId: id };
    }
    if (!this._buildRecipeEntries(id, recipe)) {
      unregisterRecipe(id);
      this._actionActions.delete(id);
      return { ok: false, reason: 'empty_tracks', actionId: id };
    }
    return { ok: true, actionId: id };
  }

  /** 从内存移除自定义动作；内置动作不可删。 */
  removeRecipe(actionId) {
    const id = String(actionId || '').trim();
    if (!id || !this._actionActions.has(id)) {
      return { ok: false, reason: 'unknown_action', actionId: id };
    }
    if (!unregisterRecipe(id)) {
      return { ok: false, reason: 'builtin_action', actionId: id };
    }
    if (this._currentActionId === id) {
      this._currentAction?.fadeOut(FADE_SECONDS);
      this._currentAction = null;
      this._currentActionId = null;
      this.action = null;
      this._returnToIdle();
    }
    for (const entry of this._actionActions.get(id) || []) {
      entry.action.stop();
      this._mixer.uncacheAction(entry.action.getClip());
    }
    this._actionActions.delete(id);
    return { ok: true, actionId: id };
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
    this._manualExpression = {
      name,
      weight: clamp01(weight),
      until: this.time + Math.max(0.1, hold),
    };
    return true;
  }

  noteInteraction() {
    this._lastInteractionAt = this.time;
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
    add('dance', 3);
    // 新增的两种“小活泼”：偷看（探头）与原地踏步
    add('peek', 2);
    add('march', 1);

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

  lookAt(nx, ny) {
    this.lookTargetPos.set(nx * 1.1, 1.2 + ny * 0.45, 2.2);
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

  playAction(actionId, opts = {}) {
    if (!opts.autonomous) this.noteInteraction();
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

    const entries = this._actionActions.get(actionId) || [];
    const selected = entries.length
      ? entries[Math.floor(Math.random() * entries.length)]
      : null;
    const clipAction = selected?.action || null;
    const selectedDuration = selected?.duration ?? recipe.duration;

    this.action = {
      id: actionId,
      recipe,
      priority: recipe.priority ?? 1,
      time: 0,
      duration: selectedDuration,
      variant: selected?.variantIndex ?? null,
      bones: new Set((recipe.tracks || []).map((t) => t.bone)),
      autonomous: Boolean(opts.autonomous),
    };

    if (clipAction) {
      this._currentAction?.fadeOut(FADE_SECONDS);
      clipAction.reset();
      clipAction.setLoop(THREE.LoopOnce, 1);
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
    this.blink.active = true;
    this.blink.time = 0;
    this.blink.weight = 0;
  }

  setVisible(visible) {
    const v = Boolean(visible);
    if (this.vrm) this.vrm.scene.visible = v;
    if (this.shadow) this.shadow.visible = v;
  }

  _updateBlink(delta) {
    if (!this.blink.active) {
      this.blink.time += delta;
      if (this.blink.time > this.blink.wait) {
        this.blink.time = 0;
        this.blink.wait = 2.6 + Math.random() * 2.2;
        this.triggerBlink();
      }
      this.blink.weight = 0;
      return;
    }

    const t = this.blink.time / this.blink.duration;
    this.blink.weight = t < 0.5 ? t * 2 : (1 - t) * 2;
    this.blink.weight = clamp01(this.blink.weight);
    if (t >= 1) {
      this.blink.active = false;
      this.blink.weight = 0;
    }
  }

  _applyFace() {
    const em = this.vrm?.expressionManager;
    if (!em) return;

    // 表情是独立层：先清空，再按“动作 > 手动 > 情绪”的优先级写一个主表情。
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
    } else {
      primary = { name: this._emotionName, weight: this._emotionWeight };
    }

    const resolved = this.resolveExpression(primary.name);
    if (resolved) em.setValue(resolved, clamp01(primary.weight));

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
    this._mixer?.update(delta);
    this._applyFootIk();

    if (this.action) {
      this.action.time += delta;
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

    this._applyFace();

    // 看向鼠标（阻尼）
    const k = 1 - Math.exp(-6 * delta);
    this.lookCurrent.lerp(this.lookTargetPos, k);
    if (this.lookTarget) this.lookTarget.position.copy(this.lookCurrent);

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
