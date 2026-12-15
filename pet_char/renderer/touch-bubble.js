// 点击互动的头顶短气泡：轻量毛玻璃 + 弹性淡入，不使用厚重投影，
// 避免看起来像一张贴上去的图片。纯展示、不拦截鼠标。

const SHOW_MS = 2600;

export class TouchBubble {
  constructor(element) {
    this.el = element || null;
    this._hideAt = 0;
    this._visible = false;
  }

  show(text) {
    if (!this.el || !text) return;
    this.el.textContent = text;
    this._visible = true;
    this._hideAt = performance.now() + SHOW_MS;

    this.el.classList.remove('is-hidden');
    // 强制重排后重启动画，保证连续点击也有反馈。
    this.el.classList.remove('pop');
    void this.el.offsetWidth;
    this.el.classList.add('pop');
  }

  /** 每帧调用，anchor 为头顶屏幕坐标 {x,y}（气泡下沿中点）。 */
  update(anchor) {
    if (!this.el || !anchor) return;

    if (this._visible && performance.now() >= this._hideAt) {
      this._visible = false;
      this.el.classList.add('is-hidden');
      return;
    }
    if (!this._visible) return;

    const marginX = 96;
    const x = Math.min(Math.max(anchor.x, marginX), window.innerWidth - marginX);
    const y = Math.max(anchor.y, 58);
    this.el.style.left = `${x}px`;
    this.el.style.top = `${y}px`;
  }
}
