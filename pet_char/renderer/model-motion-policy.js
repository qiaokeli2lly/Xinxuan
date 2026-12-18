// 模型动作兼容性分批策略。
//
// 分批依据来自 tools/vrm_audit/audit_vrm.py 的只读审计和历史转换记录：
// - vroid-native：VRoid Studio 直接导出的标准 VRM1，54 根 Humanoid 骨；
// - vroid-derived：在 VRoid 基础上经 Blender/改模链路美化的模型，部件和辅助骨可能变化；
// - pmx-converted：模之屋 PMX 经 Blender/VRM Add-on 转换，常见 53 骨、IK/约束/袖骨迁移不完整；
// - unknown：尚未审计或来源不明，保持旧行为/保守策略。
//
// 这里只决定待机层和动作闸门，不存储模型二进制，也不改变模型文件。

const NATIVE_VROID_STEMS = new Set([
  'jkxiaof',
  'jk',
  'changqun',
  'qipao',
  'nupu',
  'zisexinqing',
  '模特',
  '模特1',
  'redgirl',
]);

// A 批内部分批灰度：JKxiaof 完成运行时采样和截图验收后，再逐个开放给其他原生模型。
const QUIET_IDLE_ROLLOUT_STEMS = new Set([
  'jkxiaof',
]);
const QUIET_IDLE_STYLE = 'quiet-v3';

const DERIVED_PATTERNS = [
  /jkxiaof[\s_-]*navy/i,
];

const PMX_PATTERNS = [
  /changfeng|长风/i,
  /ganyu|甘雨/i,
  /youxiang|优香/i,
  /chenqianyu|陈千语/i,
  /aglaia|阿格莱雅/i,
  /kanteleila|坎特蕾拉/i,
  /xitela?li|茜特拉莉/i,
  /tingyun|停云/i,
  /yiningjing|意凝晶/i,
  /lisa|丽莎/i,
  /weilinna|维琳娜/i,
];

function stemOf(modelName, modelUrl, file) {
  const raw = String(modelName || file || modelUrl || '')
    .split(/[\\/]/)
    .pop()
    .replace(/\.vrm$/i, '');
  try {
    return decodeURIComponent(raw).toLowerCase();
  } catch (_) {
    return raw.toLowerCase();
  }
}

function matchesAny(stem, patterns) {
  return patterns.some((pattern) => pattern.test(stem));
}

export function resolveMotionPolicy(input = {}) {
  const stem = stemOf(input.modelName, input.modelUrl, input.file);
  const profileMotion = input.profile?.motion && typeof input.profile.motion === 'object'
    ? input.profile.motion
    : {};

  let tier = profileMotion.tier;
  if (!['vroid-native', 'vroid-derived', 'pmx-converted', 'unknown'].includes(tier)) {
    if (NATIVE_VROID_STEMS.has(stem)) {
      tier = 'vroid-native';
    } else if (matchesAny(stem, DERIVED_PATTERNS)) {
      tier = 'vroid-derived';
    } else if (
      matchesAny(stem, PMX_PATTERNS)
      || input.profile?.sourceTool === 'pmx_to_vrm'
      || /本地转换|pmx/i.test(JSON.stringify(input.profile || {}))
    ) {
      tier = 'pmx-converted';
    } else {
      tier = 'unknown';
    }
  }

  const quietIdleEnabled = tier === 'vroid-native'
    && QUIET_IDLE_ROLLOUT_STEMS.has(stem);
  const idleStyle = profileMotion.idleStyle
    || (quietIdleEnabled ? QUIET_IDLE_STYLE : 'legacy-v1');

  return {
    tier,
    idleStyle,
    // quiet-v1 的幅度已经很小；保留 profile 覆盖能力，但不允许服装配置无意放大。
    idleAmplitudeScale: Number.isFinite(Number(profileMotion.idleAmplitudeScale))
      ? Number(profileMotion.idleAmplitudeScale)
      : 1,
    gazeDrift: profileMotion.gazeDrift ?? quietIdleEnabled,
    // quiet-v3 的重心转移需要待机脚部接地；其他风格不启用。
    idleFootIk: profileMotion.idleFootIk
      ?? (quietIdleEnabled && idleStyle === 'quiet-v3'),
    // 程序呼吸叠加层先保持关闭：quiet 系列已由 AnimationMixer 单一写入胸腔曲线，
    // 避免 mixer 后追加四元数造成双倍呼吸或权重竞争。
    proceduralBreath: false,
    // 旧 actions.json 全身 clip 仍未通过逐模型验收，继续由 adapter 总闸门拦截。
    skeletalActions: false,
    autonomousIdle: false,
    // 低风险待机微表演：视线/表情为主，头部仅小角度叠加。
    // PMX 转换骨和 IK 不完整模型默认关闭，避免在未验收模型上引入偏移。
    idleMicro: profileMotion.idleMicro
      ?? (tier === 'vroid-native' || tier === 'vroid-derived'),
    idleMicroHead: profileMotion.idleMicroHead
      ?? (tier === 'vroid-native' || tier === 'vroid-derived'),
    // VRMA 片段也先只对标准/美化 VRoid 链路开放；清单内还可按片段二次限制。
    idleVrma: profileMotion.idleVrma
      ?? (tier === 'vroid-native' || tier === 'vroid-derived'),
    idleMicroInterval: {
      firstMin: Number(profileMotion.idleMicroFirstMin) || 2.5,
      firstMax: Number(profileMotion.idleMicroFirstMax) || 5,
      min: Number(profileMotion.idleMicroMinInterval) || 4.5,
      max: Number(profileMotion.idleMicroMaxInterval) || 9,
    },
    idleVrmaInterval: {
      firstMin: Number(profileMotion.idleVrmaFirstMin) || 6,
      firstMax: Number(profileMotion.idleVrmaFirstMax) || 10,
      min: Number(profileMotion.idleVrmaMinInterval) || 12,
      max: Number(profileMotion.idleVrmaMaxInterval) || 24,
      minIdleSeconds: Number(profileMotion.idleVrmaMinIdleSeconds) || 6,
      minPointerIdleSeconds: Number(profileMotion.idleVrmaMinPointerIdleSeconds) || 4,
    },
  };
}
