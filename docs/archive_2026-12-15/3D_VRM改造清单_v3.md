# 3D VRM 改造清单 v3

> 版本：v3.6（2026-12-10，脚掌朝向锁定与 Phase C 性能基线已落地）
> 关系：v2《技术复核与选型_v2.md》的“Electron 壳、透明窗、逐像素穿透、打包”继续有效；
> 本文**取代 v2 的角色层选型**：Live2D + easy-live2d → three.js + @pixiv/three-vrm + VRM。
> 目标：0 元、2–4 天出可看的 3D 角色窗 MVP；正式模型到位后再换皮。

---

## 0.1 已落地状态（2026-12-10）

`D:\Xinxuan\xinxuan\pet_char` 已从空目录跑到可启动、可截图、可打包：

- Electron **45.6.2**（不是早期口径的 43；以 `pet_char/package.json` 为准）
- three **0.187.0** + `@pixiv/three-vrm` **3.6.1**
- 窗口 **480×720**，透明、无边框、置顶、`showInactive`、跳过任务栏
- 占位 VRM 已加载：`assets/vrm/placeholder.vrm`（three-vrm 官方样例，仅本地测试）
- 已实现：脚部两骨 IK 对 16 个站立动作生效（`wave / raise_hand / nod / shake_head / shy / greet / dance / sad / blow_heart / bow / blow_kiss / hug / salute / confused / startle / pounce`）；`spin / stomp / faint / dizzy` 不锁脚；脚掌世界朝向也锁回站立姿态；`/debug` 可读左右脚 `restError` 与 `orientationError`
- 已实现：SpringBone 分组调参（Bust / Skirt / CoatSkirt / Hair / RabbitTail），运行时按骨骼名覆盖 drag/stiffness；`/debug` 可读 `springBoneTuning`
- 已实现：性能观测 `/perf`（FPS、平滑帧耗、最大帧耗、启动耗时、draw calls、三角形、纹理/程序数、GPU 名称、各 Electron 进程 CPU/内存）
- 已实现：未知动作返回 400，不再静默回退 `greet`；便携版打包包含 `profiles/`
- 已实现：待机呼吸/摆胯、自动眨眼、看向鼠标、手臂自然下垂基础姿势
- 已实现：逐像素穿透（主进程 30ms 光标采样 → `pet-cursor` → `gl.readPixels` → `pet-opaque` → `setIgnoreMouseEvents`）
- 已实现：拖动窗口、头/身体 hitTest、托盘、`Ctrl+Alt+X` 热键、开机自启
- 已实现：轮询 `/state` 切表情
- 已实现：本地控制服务 `127.0.0.1:8011`（`/action`、`/speak`、`/emotion`、`/health`、`/debug`、`/perf`）
- 已实现：聊天动作桥接——Flutter 收到 `/chat` 的 `action_timeline` 后，只取 `action_id` 发到 `8011/action`；模型未就绪时队列补播；Flutter 的 `supportedActions` 已同步 22 个动作
- 已实现：Flutter 默认切成 3D 聊天窗（不加载 WebView/Live2D），窗口放在 3D 角色窗左侧；`XINXUAN_CHARACTER_BACKEND=live2d` 可回滚旧 2D
- 已实现：3D 聊天窗运行时验收——1920×1200 / DPR 1.5 下，角色窗实际 720×1080 在右，聊天窗实际 540×780 在左，间隔 18px；聊天面板铺满窗口，不再只占下半截
- 已实现：按 Windows 工作区 + DPR 计算位置，修复高缩放下聊天窗跑到屏幕外的问题
- 已实现：3D 窗不可用时聊天里只提示一次“动作没有播放”，不偷偷回退 2D
- 已实现：便携版打包 `npm run pack` → `dist/XinxuanPetChar/XinxuanPetChar.exe`（已按最新 `main.js` 重建）
- 冒烟验收：`smoke.png` 透明角落 alpha=0；衣服 alpha=255；`hitTest` 头顶返回 `head`

尚未做：16 个基础动作逐一加作者级细节/重心转移、手部 IK、VRMA 重点动作、Phase D 人物滚轮缩放/聊天框拖动、正式“玄宝”VRM、TTS 音频口型、About/许可 UI、彻底删除旧 2D 代码；Phase C 已量出基线，但内存压缩还没做。

---

## 0. 锁定路线

- **角色层**：Electron 45.6.2 + three.js 0.187.0 + `@pixiv/three-vrm` 3.6.1 + VRM（1.0 优先，0.0 兼容）。
- **后端**：MVP 不改。继续用 `/chat`、`/chat/proactive`、`/state`。
- **Flutter**：最终只做聊天窗；角色交给 Electron。
- **旧 2D**：不立刻删，保留 feature flag 回滚；3D 验收后再退役。
- **模型**：先用占位 VRM 跑通，再换你捏的“玄宝”。

一句话：**现在能改 80%，不需要等模型；模型到位后只做“换皮 + 调参”。**

---

## 1. 架构变化

```
Flutter 聊天窗  ──HTTP──> FastAPI（chat / proactive / state）
Electron 角色窗 ──HTTP──> FastAPI
   main.js        窗口/托盘/热键/穿透/拖动/自启
   renderer/      three.js + three-vrm + VRMAdapter
   assets/vrm/    玄宝.vrm
```

关键点：

- 后端仍返回 `action_timeline`，里面已经有 `action_id`、`action_name`（`core/services/action_service.py:compose_action`）。
- 3D 适配器**只读 `action_id`**，忽略 2D 的 `timeline` / `params`（那些是 `ParamAngleY` 之类的 Live2D 参数）。
- 语义层不变：动作名字、情绪、PAD 数值都沿用；换的只是“怎么演”。

---

## 2. 角色适配器接口

先定接口，再写实现；以后 2D/3D 可互换。

```ts
export interface CharacterAdapter {
  load(url: string, opts?: { scale?: number; offset?: [number, number, number] }): Promise<void>;
  playAction(actionId: string, opts?: { intensity?: number; loop?: boolean }): Promise<void>;
  setExpression(name: string, weight?: number): void;
  setEmotion(emotion: string, padP: number, padA: number): void;
  lookAt(x: number, y: number): void;
  speak(audioUrl?: string, text?: string): Promise<void>;
  hitTest(x: number, y: number): 'head' | 'body' | null;
  setVisible(visible: boolean): void;
  dispose(): void;
}
```

- `VRMAdapter`：本文实现。
- `Live2DAdapter`：旧路径保留，包一层即可。
- UI 只调用接口，不直接碰 three.js / easy-live2d。

---

## 3. 现在就能改（不依赖正式模型）

### 3.1 P0：独立 Electron 角色窗（1–1.5 天）

先**不改** Flutter、不改后端；新建 `pet_char/` 独立跑。

```
pet_char/
├─ package.json
├─ main.js
├─ preload.js
├─ renderer/
│  ├─ index.html
│  ├─ app.js
│  ├─ vrm-adapter.js
│  └─ actions.js
├─ assets/
│  ├─ vrm/placeholder.vrm
│  └─ shadow.png
└─ models.json
```

任务：

- [ ] `BrowserWindow`：`frame:false`、`transparent:true`、`backgroundColor:'#00000000'`、`hasShadow:false`、`resizable:false`、`skipTaskbar:true`、`alwaysOnTop:true`、`show:false`。
- [ ] `setAlwaysOnTop(true,'screen-saver')`、`showInactive()`。
- [ ] 托盘：显示/隐藏、退出。
- [ ] 全局热键：`Ctrl+Alt+X` 显示/隐藏。
- [ ] 开机自启（可选，先做开关）。
- [ ] 位置：右下角，记忆上次位置。

验收：白/黑/灰底上无矩形底；托盘退出无残留进程。

### 3.2 P0：three.js + three-vrm 骨架（1 天）

- [ ] `renderer`：`new THREE.WebGLRenderer({ alpha:true, antialias:true, preserveDrawingBuffer:true })`。
- [ ] `renderer.setClearColor(0x000000, 0)`；`scene.background = null`。
- [ ] `GLTFLoader` + `VRMLoaderPlugin` 载入 `placeholder.vrm`。
- [ ] 相机：透视 30°，初始 `(0, 1.35, 2.2)` 看向 `(0, 1.1, 0)`；模型缩放/偏移可配。
- [ ] `vrm.update(delta)` 每帧调用（spring bone / look-at / 表情）。
- [ ] 软阴影：脚下 `shadow.png` 平面，不用实时阴影。
- [ ] `PIXI` 不需要；Three 的 ticker 自己写 `requestAnimationFrame`。

验收：模型可见、60fps、背景透明、头发会随呼吸轻晃。

### 3.3 P0：VRMAdapter + 16 动作映射（1 天）

先把 `VRMAdapter` 写出来，动作表先用占位模型调。

动作映射起始值（按模型再微调）：

| action_id | 中文 | 3D 表现（起始） |
|---|---|---|
| `wave` | 挥手 | 右大臂 z -70°，右小臂 z -20°，来回 2 次；微笑 |
| `raise_hand` | 举手 | 右大臂 z -90°，保持 0.8s |
| `nod` | 点头 | 头 x +15° → 0，2 次 |
| `shake_head` | 摇头 | 头 y ±15°，2 次 |
| `shy` | 害羞 | 低头 10°，眼神下移，脸颊/happy 0.5，双手胸前 |
| `greet` | 打招呼 | wave + happy |
| `dance` | 跳舞 | 胯 y ±15°，脊柱 z ±8°，手臂摆动，4s 循环 |
| `spin` | 转圈 | 胯 y 0→360°，1.2s，回正 |
| `blink` | 眨眼 | `blink` 0→1→0，0.2s |
| `smile` | 微笑 | `happy` 0.8，1.5s |
| `sad` | 难过 | `sad` 0.8，低头 10°，2s |
| `blow_heart` | 比心 | 双手胸前，heart 粒子，happy |
| `bow` | 鞠躬 | 脊柱 x +25°，头 x +10°，1.2s |
| `blow_kiss` | 飞吻 | 手到嘴边，kiss 表情，heart 粒子 |
| `hug` | 拥抱 | 双臂前伸，happy |
| `salute` | 敬礼 | 右手到额前，保持 1s |

- [ ] `playAction(actionId)`：从 `actions.js` 取 recipe；`THREE.AnimationMixer` 或手写关键帧。
- [ ] 动作优先级：`blink` 最低、`idle` 低、`tap` 中、`greet` 高；高优先级打断低优先级。
- [ ] 动作结束回 `idle`，不僵在最后一帧。
- [ ] `setEmotion(emotion, padP, padA)`：
  - `p>0.3 && a>0.3` → happy
  - `p<-0.3 && a>0.3` → angry/surprised
  - `p<-0.3 && a<-0.3` → sad
  - 否则 neutral
- [ ] 表情名以 `vrm.expressionManager.expressions` 实际为准；没有就退回 neutral。

验收：`wave/nod/shake_head/shy/blink/smile/sad` 7 个先跑；其余接表。

### 3.4 P0：待机 + 看向鼠标（0.5 天）

- [ ] 呼吸：`chest` 骨骼 x 轴 ±1.5°，0.15Hz。
- [ ] 轻微摆：`hips` y 轴 ±2°，0.1Hz。
- [ ] 眨眼：每 3–6s 一次，20% 概率连眨两下。
- [ ] 看向鼠标：把鼠标坐标投到角色前方 2m 的点，设 `vrm.lookAt.target`；阻尼 0.15。
- [ ] 限制：头 yaw ±25°、pitch ±15°；别让脖子拧断。
- [ ] 鼠标离开窗口时回正。

验收：鼠标绕角色移动，头和眼睛跟随自然，不抽搐。

### 3.5 P0：口型管线（0.5 天）

- [ ] `speak(audioUrl)`：`WebAudio` 解码 → `AnalyserNode` → 取 RMS。
- [ ] 音量映射：`aa` 权重 = RMS；`ih/ou/ee/oh` 按文本元音粗分（没有就只动 `aa`）。
- [ ] 没有 TTS 时，按文字长度做“假口型”：每字 80–120ms，权重 0.3–0.8。
- [ ] 说话结束 200ms 内闭嘴。

验收：播放测试音频，嘴动；静音闭嘴。

### 3.6 P0：逐像素穿透 + 拖动 + 命中（0.5 天）

- [ ] `readPixels`：取鼠标位置 alpha，阈值 8–16；节流 20–30Hz。
- [ ] `setIgnoreMouseEvents(true, { forward:true })` / `false`。
- [ ] 拖动：`mousedown` 在人物上 → `screenX/screenY` → `win.setPosition`。
- [ ] `hitTest`：头/身骨骼投影到屏幕，半径判定；头 → `shy`，身 → `surprised`。
- [ ] 透明区域点击穿透到桌面图标。

验收：透明区能点桌面；人物能拖；摸头/戳身反馈不同。

### 3.7 P0：性能 + 打包（1 天）

- [ ] `pixelRatio = min(devicePixelRatio, 2)`。
- [ ] 模型 15k–30k 三角面、2–4 材质、贴图 2048。
- [ ] 关实时阴影、关后处理；需要描边用 MToon 自带 outline。
- [ ] FPS/CPU/RAM/VRAM 采样面板（开发期）。
- [x] 便携版 `npm run pack`（复制 Electron 运行时 + `resources/app`，不依赖 NSIS）；`assets/vrm` 在 app 内，换模型直接替换文件。
- [ ] 只保留 `zh-CN`、`en-US` locale。

验收：启动 <3s；待机 CPU <5%；RAM <300MB；VRAM <200MB；安装包 <120MB。

### 3.8 P0：Flutter 3D-only 聊天窗（已落地）

当前形态：

- Flutter 默认只做聊天窗：`PetWindow` 启动时 `showChat=true`，不初始化 `_webview` / `Live2DController`。
- 聊天窗初始位置在 Electron 角色窗左侧（角色 480 宽 + 24 边距 + 12 间隙），底部对齐。
- 位置按 Windows 工作区计算并除以显示器 DPR；实测 1920×1200 / 150% 缩放下聊天窗为 540×780 物理像素，左边距角色窗 18px。
- 3D 模式聊天面板铺满窗口（10px 外边距），消息气泡最大宽度 240，避免旧 350 高悬浮面板留下大块空白。
- Electron 角色窗独立在右下角；两窗用同一后端，不直接互相依赖。
- 旧 `_buildAvatarArea`、`_webview`、`Live2DController` 仍保留为 `XINXUAN_CHARACTER_BACKEND=live2d` 回滚路径，默认不加载，后续再彻底删。

### 3.9 P0：回滚开关

- [x] `XINXUAN_CHARACTER_BACKEND: "vrm" | "live2d"`（环境变量）。
- [x] 默认 `vrm`；出问题设 `live2d`，旧窗口还能用（黑框但能跑）。
- [x] 旧 `shell/assets/live2d/`、`live2d_controller.dart` 先保留，不默认初始化。

---

## 4. 等正式模型到位后改

| 项 | 具体动作 | 验收 |
|---|---|---|
| 换模型 | 把 `xuanbao.vrm` 放 `assets/vrm/`，改 `models.json` | 2s 内加载，无报错 |
| 构图 | 调相机、`scale`、`offset`，让角色占窗口 70–85% | 头顶/脚底不裁切 |
| 表情 | 打印 `vrm.expressionManager.expressions`，按实际名映射 | 6 个表情可用 |
| 动作 | 按模型骨骼长度/比例微调 16 个 recipe | 不穿模、不扭断 |
| 看向 | 调 head/eye 范围、阻尼 | 自然，不翻白眼 |
| 头发/衣服 | 调 spring bone stiffness/drag；必要时取消“防过度摇晃” | 不抖、不穿模 |
| 命中 | 头/身半径按模型比例调 | 摸头/戳身准确 |
| 阴影 | 调大小/透明度/位置 | 脚底接地 |
| 材质 | MToon 描边/阴影/色偏；检查 sRGB | 不发灰/不发黑 |
| 优化 | 面数/贴图/材质按实测降 | 60fps、VRAM <200MB |
| 许可 | 模型名/作者/许可写进 About | 可查 |
| 打包 | 正式 VRM 进安装包，测首启 | 安装包 <120MB |

---

## 5. 不需要改

- 后端 `chat_service`、`summarizer`、`scheduler`、`db`、`save_router`、`memory_router`。
- SQLite / 向量库 / 摘要 / 存档 / 情绪 / PAD。
- Flutter 聊天 API、消息模型、面板逻辑（拆分时只搬位置）。
- `core/motion/library.py`：2D 参数动作保留给 fallback；3D 不读它。
- `action_timeline` 的 `params/timeline` 字段：3D 忽略即可，不必删。

---

## 6. 旧代码退役顺序

1. 3D 独立窗验收（P0 全过）。
2. 切默认 `XINXUAN_CHARACTER_BACKEND=vrm`，Flutter 默认只做聊天窗。
3. Flutter 聊天窗拆分（已完成：默认不初始化 WebView/Live2D；旧代码保留给 `live2d` 回滚）。
4. 观察 1–2 周，确认 3D 稳定。
5. 再删 `shell/assets/live2d/`、`shell/lib/core/live2d_controller.dart`、`webview_windows` 依赖。
6. 更新 v2/v3 文档，标注 2D 退役。

**不要反过来**：先删 2D，再调 3D；一旦 3D 卡住，你连回滚都没有。

---

## 7. 时间表（最紧凑）

| 天 | 内容 | 产出 |
|---|---|---|
| Day 1 | Electron 壳 + 透明 + 占位 VRM | 能看见透明角色 |
| Day 2 | VRMAdapter + 7 动作 + look-at/blink | 会看鼠标、会挥手 |
| Day 3 | 口型 + 穿透 + 拖动 + hitTest | 能互动 |
| Day 4 | 性能 + 打包 + fallback | 可安装 MVP |
| 模型到位后 0.5–1 天 | 换皮 + 调参 | 正式“玄宝” |

---

## 8. 风险

| 风险 | 概率 | 应对 |
|---|---|---|
| VRM 0.0 朝向反了 | 中 | `VRMUtils.rotateVRM0(vrm)` |
| MToon 发黑/发灰 | 中 | `renderer.outputColorSpace = SRGBColorSpace`；`NoToneMapping`；检查材质 |
| 透明窗 + WebGL 读像素拿不到 alpha | 中 | `preserveDrawingBuffer:true`；渲染后读；必要时离屏 canvas |
| 头发/衣服 spring bone 抖 | 中 | 调 stiffness/drag；取消“防过度摇晃” |
| 双窗抢焦点 | 中 | 角色窗 `showInactive()`；聊天窗正常聚焦 |
| 模型许可 | 中 | 自建 VRM 最稳；下载模型逐条看许可 |
| 3D 风格不如 2D 好看 | 中 | 保留 2D fallback；先看占位模型效果再决定 |
| Electron 包体大 | 低 | 90–120MB 可接受；不行再考虑 Tauri |

---

## 9. 验收清单

- [x] 白/黑/灰底无矩形、无黑边（已用 Chromium 桌面捕获验证，背景透出）。
- [x] 60fps；CPU 约 0–3%（已采样，未达“RAM <300MB / VRAM <200MB”）。
- [ ] RAM/VRAM 目标：当前 480×720 实测约 1096MB Working Set / 881MB private，GPU 进程约 612MB；需专项压缩。
- [x] 头/眼跟随鼠标，阻尼自然。
- [x] 眨眼 3–6s；占位模型 18 个表情名可切。
- [x] 22 个动作都能播；`wave` / `bow` / `dance` / `spin` / 6 个滑稽动作已截图验证，其余为起始 recipe。
- [ ] 每个动作都达到作者级全身动画（16 个基础动作已补全身参与，但 IK/重心细节未完成）。
- [ ] 口型跟音频/文字（当前只做文字节奏假口型，未接 TTS）。
- [x] 透明区点击穿透；人物可拖；摸头/戳身有反馈（已用真实光标/鼠标事件验证）。
- [x] 换 VRM 不改代码（改 `models.json` 即可）。
- [x] 设置 `XINXUAN_CHARACTER_BACKEND=live2d` 可回滚（旧 2D 代码仍在，但默认不初始化）。
- [ ] About 里有模型作者/许可。

---

## 10. Phase B 验收记录（2026-12-09）

- 动作：`actions.json` 22 个；新增 6 个滑稽动作与 `wave / greet / dance / spin` 各 3 个变体；16 个基础动作补了 hips / spine / chest / legs 全身参与；`vrm-adapter` 随机选 variant，`/debug` 已验证变体数量。
- 骨骼：动画 clip 对 54 根骨骼全量写 base pose；全身动作覆盖 hips / spine / chest / neck / head / arms / legs / feet 中的多组骨骼。
- 后端：`VALID_ACTIONS` / `ACTION_TO_PARAMS` / `ACTION_KEYWORDS` / `ACTION_NAMES` / `library.py` / Flutter `supportedActions` 六处同步 22 个动作。
- 测试：`core\test_action_consistency.py` 9/9 通过；`core\motion\test_inspector.py` 0 问题；6 个新动作 `compose_action` 全部返回 timeline；22 个动作端点全部 200；`/action?name=pounce` 200，未知动作 400。
- 未完成：16 个基础动作的作者级重心转移、手部 IK、VRMA、正式模型与许可替换。
- 质量补丁（v3.5）：SpringBone 按 `Bust / Skirt / CoatSkirt / Hair / RabbitTail` 分组调 drag/stiffness；16 个站立动作启用两骨脚部 IK，`/debug` 显示 `footIk.actions` 与左右脚 `restError`。
- 脚部 IK 验证：`dance` 全程 4 个采样点左右脚最大 5mm，`bow` 2mm，`pounce` 截图脚未滑；`spin / stomp / faint / dizzy` 保留主动抬脚/转身，不锁脚。
- 构建/打包：`npm run build`、`npm run pack` 通过；便携版 `/health` 正常、`footIk.enabled=true`，退出无 8011 残留。
- 回归：22 个动作端点全部 200，未知动作 400；`core\test_action_consistency.py` 9/9；`core\motion\test_inspector.py` 0 问题；`flutter analyze` 仅 15 条 info（备份文件），0 error/warning。
- 脚掌朝向（v3.6）：`_cacheFootIk()` 缓存 `footRestQuat`，`_applyFootIk()` 在脚踝锁定后把脚骨世界朝向拉回站立姿态；16 个 `footIk` 动作逐个验证，`restError` 最大 6mm、`orientationError` 最大 0°。
- 性能基线（v3.6）：新增 `/perf`；启动到 `model_ready` 约 1330ms，渲染层 `bootMs` 296–337ms；idle/dance 均 60fps、平滑 16.7ms；draw calls 26、三角形 71,041、纹理 35；合计约 1096MB WS / 881MB private，GPU 进程约 612MB。帧率达标，内存未达标。
