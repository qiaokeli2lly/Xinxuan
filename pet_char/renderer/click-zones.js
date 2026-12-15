// 点击部位判定：把 humanoid 骨骼投影到屏幕，按“手 → 脸 → 头 → 身体”
// 的优先级返回部位。用骨骼而不是网格射线，长裙/长发遮挡也能识别。
//
// 部位反应（动作 + 本地台词）全部在前端完成，不调用 LLM、不写聊天库。

import * as THREE from 'three';

// 命中半径（相对窗口高度的比例）
const R_HAND = 0.085;
const R_FACE = 0.105;
const R_HEAD = 0.125;
const R_BODY = 0.17;

// 相对 head 骨骼投影的垂直偏移（屏幕坐标，向下为正）
const FACE_OFFSET_Y = 0.045;
const HEAD_OFFSET_Y = -0.02;

export const TOUCH_REACTIONS = {
  head: {
    action: 'shy',
    lines: [
      '唔…别摸啦，头发要乱了。',
      '嘿嘿，有点痒。',
      '再摸我就长不高啦。',
      '头可断，发型不能乱～',
    ],
  },
  face: {
    action: 'startle',
    lines: [
      '呀！戳我干嘛。',
      '脸都被你戳红了。',
      '别戳啦别戳啦。',
      '哼，就知道欺负我。',
    ],
  },
  hand: {
    action: 'wave',
    lines: [
      '牵手吗？那我抓紧咯。',
      '在呢在呢。',
      '你的手好暖。',
      '要牵多久都可以哦。',
    ],
  },
  body: {
    action: 'hug',
    lines: [
      '抱一下，好啦好啦。',
      '抱抱充电完成。',
      '嘿嘿，怀里最安心了。',
      '再抱我就要赖着不走了。',
    ],
  },
};

// 同一部位在该时间内尽量不重复同一句台词。
const LINE_REPEAT_MS = 10_000;

export class ClickZones {
  constructor(adapter) {
    this.adapter = adapter;
    this._recentLines = {};
  }

  _project(boneName, offsetYRatio = 0) {
    const adapter = this.adapter;
    const bone = adapter.bones && adapter.bones[boneName];
    if (!bone || !adapter.camera) return null;

    const p = new THREE.Vector3();
    bone.getWorldPosition(p);
    p.project(adapter.camera);
    // z>1 表示点在相机裁剪面之外（背后）。
    if (p.z > 1) return null;

    return {
      x: (p.x * 0.5 + 0.5) * window.innerWidth,
      y: (-p.y * 0.5 + 0.5) * window.innerHeight
        + offsetYRatio * window.innerHeight,
    };
  }

  /** 头顶锚点，用于气泡跟随；取不到时返回窗口上方居中。 */
  headAnchor() {
    const top = this._project('head', -0.12);
    if (top) return top;
    return { x: window.innerWidth / 2, y: window.innerHeight * 0.12 };
  }

  /**
   * @returns {{zone:'head'|'face'|'hand'|'body', x:number, y:number}|null}
   */
  pick(clientX, clientY) {
    const adapter = this.adapter;
    if (!adapter.vrm) return null;
    adapter.vrm.scene.updateMatrixWorld(true);

    const H = window.innerHeight;
    const hit = (point, radiusRatio) =>
      Boolean(point)
      && Math.hypot(clientX - point.x, clientY - point.y) <= H * radiusRatio;

    // 手区域小且常贴近身体，优先判定，避免被身体大圈吞掉。
    for (const side of ['leftHand', 'rightHand']) {
      const hand = this._project(side);
      if (hit(hand, R_HAND)) return { zone: 'hand', x: clientX, y: clientY };
    }

    const face = this._project('head', FACE_OFFSET_Y);
    if (hit(face, R_FACE)) return { zone: 'face', x: clientX, y: clientY };

    const head = this._project('head', HEAD_OFFSET_Y);
    if (hit(head, R_HEAD)) return { zone: 'head', x: clientX, y: clientY };

    const body = this._project('chest') || this._project('spine');
    if (hit(body, R_BODY)) return { zone: 'body', x: clientX, y: clientY };

    return null;
  }

  /** 选一句该部位的本地台词，10 秒内避免重复同一句。 */
  pickLine(zone) {
    const reaction = TOUCH_REACTIONS[zone];
    if (!reaction || !reaction.lines.length) return '';

    const pool = reaction.lines;
    const rec = this._recentLines[zone];
    const now = Date.now();

    let candidates = pool;
    if (
      rec
      && now - rec.at < LINE_REPEAT_MS
      && pool.length > 1
    ) {
      const filtered = pool.filter((line) => line !== rec.text);
      if (filtered.length) candidates = filtered;
    }

    const text = candidates[Math.floor(Math.random() * candidates.length)];
    this._recentLines[zone] = { text, at: now };
    return text;
  }
}
