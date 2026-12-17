// 轻量符号粒子层：爱心 / 音符 / 闪光 / 汗滴 / Zzz。
// 纯 DOM + CSS 动画，不引特效库；不拦截鼠标，动画结束自动移除节点。
// 坐标由 VRMAdapter 按骨骼投影给出（屏幕像素），粒子只在生成瞬间定位，
// 随后自行上浮淡出，不跟随骨骼，避免每帧回写 DOM。

const GLYPH = {
  heart: '♥',
  note: '♪',
  spark: '✦',
  sweat: '💧',
  zzz: 'Z',
};

const DEFAULT_SIZE = {
  heart: 22,
  note: 20,
  spark: 22,
  sweat: 20,
  zzz: 18,
};

export class FxLayer {
  constructor(element) {
    this.el = element || null;
  }

  /**
   * @param {string} kind heart|note|spark|sweat|zzz
   * @param {number} x 屏幕 x（px）
   * @param {number} y 屏幕 y（px）
   * @param {{count?:number,size?:number}} [opts]
   */
  burst(kind, x, y, opts = {}) {
    if (!this.el || !Number.isFinite(x) || !Number.isFinite(y)) return;
    const count = Math.max(1, Math.min(6, opts.count || 1));
    const glyph = GLYPH[kind] || kind;

    for (let i = 0; i < count; i += 1) {
      const node = document.createElement('span');
      node.className = `fx-item fx-${kind}`;
      node.textContent = glyph;

      const jitterX = (Math.random() - 0.5) * 36;
      const driftX = (Math.random() - 0.5) * 72;
      const duration = 900 + Math.random() * 520;
      const size = opts.size || DEFAULT_SIZE[kind] || 20;

      node.style.left = `${Math.round(x + jitterX)}px`;
      node.style.top = `${Math.round(y)}px`;
      node.style.fontSize = `${size + Math.round(Math.random() * 4)}px`;
      node.style.setProperty('--dx', `${Math.round(driftX)}px`);
      node.style.animationDuration = `${Math.round(duration)}ms`;

      this.el.appendChild(node);
      window.setTimeout(() => node.remove(), duration + 120);
    }
  }
}
