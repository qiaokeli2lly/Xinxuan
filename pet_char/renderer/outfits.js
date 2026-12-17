// 服装/风格档案：按当前模型文件名匹配，决定 idle 幅度与自主行为池。
// 匹配不到时使用 generic（通用动作），不影响任何模型运行。
//
// 新服装批次（长裙兽耳/旗袍/女仆）在 OUTFITS 中追加即可，动作 id 需真实存在；
// 调度时会用 getRecipe 再过滤一次，拼错或未生成的 id 不会导致报错。

// 自设计生活感动作已整体移除；后续重新设计并验收后，再在这里配置加权池。
export const COMMON_AUTONOMOUS = [];

const OUTFITS = [
  {
    id: 'jk',
    label: 'JK 学院',
    // 匹配 modelName（不含扩展名）或模型 URL；全部转小写后 includes。
    match: ['jkxiaof', 'jk', 'seifuku', '制服', '学院'],
    idle: {
      // 比默认站姿略活泼：呼吸/重心/张望幅度整体放大一点。
      amplitudeScale: 1.12,
    },
    // 服装专属动作待重新设计后启用。
    autonomous: [],
  },
  // 后续批次示例（动作落地后再启用）：
  // { id:'long_skirt', label:'长裙兽耳', match:['changqun','cat','耳'], autonomous:[...] },
  // { id:'qipao', label:'旗袍', match:['qipao'], autonomous:[...] },
  // { id:'maid', label:'女仆', match:['nupu','maid'], autonomous:[...] },
];

/**
 * @param {{modelName?:string, modelUrl?:string}} info
 * @returns {{id:string,label:string,idle:object,autonomous:Array<[string,number]>}}
 */
export function resolveOutfit(info = {}) {
  const hay = `${info.modelName || ''} ${info.modelUrl || ''}`.toLowerCase();
  const found = OUTFITS.find((o) => o.match.some((m) => hay.includes(String(m).toLowerCase())));

  if (!found) {
    return {
      id: 'generic',
      label: '通用',
      idle: {},
      autonomous: [...COMMON_AUTONOMOUS],
    };
  }

  return {
    id: found.id,
    label: found.label,
    idle: found.idle || {},
    autonomous: [...COMMON_AUTONOMOUS, ...(found.autonomous || [])],
  };
}
