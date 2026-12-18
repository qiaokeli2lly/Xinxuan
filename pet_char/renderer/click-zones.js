// 点击部位判定：把 humanoid 骨骼投影到屏幕，按“手 → 脸 → 头 → 身体”
// 的优先级返回部位。用骨骼而不是网格射线，长裙/长发遮挡也能识别。
//
// 本模块只负责几何命中；台词、表情、语音和微动由 ReactionDirector 调度。

import * as THREE from 'three';

// 命中半径（相对窗口高度的比例）
const R_HAND = 0.085;
const R_FACE = 0.105;
const R_HEAD = 0.125;
const R_BODY = 0.17;

// 相对 head 骨骼投影的垂直偏移（屏幕坐标，向下为正）
const FACE_OFFSET_Y = 0.045;
const HEAD_OFFSET_Y = -0.02;

export class ClickZones {
  constructor(adapter) {
    this.adapter = adapter;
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
}
