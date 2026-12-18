// 心玄/玄宝的即时反应配置。
//
// 这里只描述“事件发生后给什么反馈”，不直接操作骨骼动作。
// 身体反馈优先使用表情、语音、气泡和 adapter 的根节点短时微动；
// 已停用的旧全身骨骼 clip 不应在这里重新引用。

export const REACTION_EVENTS = Object.freeze({
  TOUCH_HEAD: 'touch.head',
  TOUCH_FACE: 'touch.face',
  TOUCH_HAND: 'touch.hand',
  TOUCH_BODY: 'touch.body',
  TOUCH_COMBO: 'touch.combo',
  DRAG_START: 'drag.start',
  DRAG_END: 'drag.end',
});

export const REACTION_PRESETS = Object.freeze({
  [REACTION_EVENTS.TOUCH_HEAD]: {
    expression: 'happy',
    expressionWeight: 0.72,
    expressionHoldMs: 1500,
    voiceEmotion: 'shy',
    motion: 'soft',
    lines: [
      '唔……头发要乱啦。',
      '嘿嘿，有点痒呢。',
      '再摸，玄宝就要赖着你了哦。',
      '头可断，发型不能乱……好吧，让你摸一下。',
    ],
  },

  [REACTION_EVENTS.TOUCH_FACE]: {
    expression: 'surprised',
    expressionWeight: 0.78,
    expressionHoldMs: 1200,
    voiceEmotion: 'shy',
    motion: 'pop',
    lines: [
      '呀！突然戳脸会吓一跳的。',
      '脸都被你戳热了啦。',
      '别戳啦，玄宝在认真陪你呢。',
      '哼，就知道欺负我。',
    ],
  },

  [REACTION_EVENTS.TOUCH_HAND]: {
    expression: 'happy',
    expressionWeight: 0.7,
    expressionHoldMs: 1500,
    voiceEmotion: 'happy',
    motion: 'soft',
    lines: [
      '牵手吗？那我抓紧咯。',
      '在呢，玄宝一直都在。',
      '你的手好暖呀。',
      '要牵多久都可以哦。',
    ],
  },

  [REACTION_EVENTS.TOUCH_BODY]: {
    expression: 'happy',
    expressionWeight: 0.68,
    expressionHoldMs: 1600,
    voiceEmotion: 'happy',
    motion: 'soft',
    lines: [
      '抱一下，好啦，电量充满。',
      '嘿嘿，怀里最安心了。',
      '再抱一会儿，就一小会儿嘛。',
      '玄宝在这里哦。',
    ],
  },

  [REACTION_EVENTS.TOUCH_COMBO]: {
    expression: 'surprised',
    expressionWeight: 0.82,
    expressionHoldMs: 1300,
    voiceEmotion: 'shy',
    motion: 'pop',
    // 连点由 ReactionDirector 在短时间内达到阈值后选择。
    comboThreshold: 3,
    comboWindowMs: 2600,
    lines: [
      '连续戳这么多次，是想引起玄宝注意吗？',
      '好啦好啦，我看到你啦。',
      '再戳我就要……就一直看着你哦。',
      '玄宝认输了，别戳啦。',
    ],
  },

  [REACTION_EVENTS.DRAG_START]: {
    expression: 'surprised',
    expressionWeight: 0.8,
    expressionHoldMs: 1100,
    voiceEmotion: 'shy',
    motion: 'pop',
    // 挪窗口可能很频繁；语音/气泡按事件冷却，表情和微动仍可即时播放。
    announceCooldownMs: 8000,
    lines: [
      '哇——慢一点呀。',
      '要带玄宝去哪里呢？',
      '突然飞起来了啦。',
    ],
  },

  [REACTION_EVENTS.DRAG_END]: {
    // 放下时只保留很轻的落地反馈，默认不说话，避免拖拽结束太吵。
    expression: 'happy',
    expressionWeight: 0.45,
    expressionHoldMs: 700,
    motion: 'land',
    lines: [],
  },
});

export function getTouchEvent(zone) {
  const normalized = String(zone || '').trim().toLowerCase();
  if (['head', 'face', 'hand', 'body'].includes(normalized)) {
    return `touch.${normalized}`;
  }
  return null;
}
