// 点击互动台词的语音播放：调用后端 /tts/synthesize（固定台词会被后端
// 按文本缓存），拿到 URL 后交给播放回调（口型 + 音乐压低）。
// 连点时用独立语音冷却避免一句接一句；失败静默，不影响气泡和动作。

const COOLDOWN_MS = 1800;
const PREWARM_DELAY_MS = 4000;

export class TouchVoice {
  constructor({ baseUrl, play, cooldownMs = COOLDOWN_MS, enabled = true }) {
    this.baseUrl = (baseUrl || 'http://127.0.0.1:8010').replace(/\/$/, '');
    this.play = typeof play === 'function' ? play : () => {};
    this.cooldownMs = cooldownMs;
    this.enabled = enabled;
    this._lastAt = 0;
    this._warmed = false;
  }

  setEnabled(on) {
    this.enabled = Boolean(on);
  }

  async speak(text, emotion) {
    const line = String(text || '').trim();
    if (!this.enabled || !line) return;

    const now = performance.now();
    if (now - this._lastAt < this.cooldownMs) return;
    this._lastAt = now;

    try {
      const res = await fetch(`${this.baseUrl}/tts/synthesize`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          text: line,
          ...(emotion ? { emotion } : {}),
        }),
      });
      if (!res.ok) return;
      const data = await res.json();
      if (data && data.ok && data.url) {
        await this.play(data.url, { emotion: emotion || null, source: 'touch' });
      }
    } catch (_) {
      // 后端未启动 / 网络异常时，气泡仍在，只是不发声。
    }
  }

  // 启动后空闲预热全部固定台词，串行小流量，避免和启动/聊天抢合成。
  // items 可为字符串数组，或 { text, emotion } 对象数组（缓存键含情绪）。
  prewarm(items) {
    if (this._warmed || !Array.isArray(items) || !items.length) return;
    this._warmed = true;
    const normalized = items
      .map((it) => (typeof it === 'string' ? { text: it } : it))
      .filter((it) => it && String(it.text || '').trim());
    const seen = new Set();
    const unique = [];
    for (const it of normalized) {
      const key = `${it.emotion || ''}|${it.text}`;
      if (!seen.has(key)) {
        seen.add(key);
        unique.push(it);
      }
    }

    const run = async () => {
      await new Promise((r) => setTimeout(r, PREWARM_DELAY_MS));
      for (const item of unique) {
        try {
          await fetch(`${this.baseUrl}/tts/synthesize`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              text: item.text,
              ...(item.emotion ? { emotion: item.emotion } : {}),
            }),
          });
        } catch (_) {
          // 预热失败忽略，点击时仍会按需重试。
        }
        await new Promise((r) => setTimeout(r, 250));
      }
    };
    run();
  }
}
