# 心玄 / 玄宝 3D 角色窗（pet_char）

独立于 Flutter 聊天窗的 Electron 透明角色窗。当前使用 **three.js + @pixiv/three-vrm** 渲染 VRM，并通过 `@pixiv/three-vrm-animation` 播放标准 VRMA；已完成透明窗去黑框，并把角色层从 2D Live2D 切到 3D。

## 当前动作链路（2026-12-18）

当前运行时优先使用以下模块：

- `renderer/model-motion-policy.js`：按 `vroid-native`、`vroid-derived`、`pmx-converted`、`unknown` 模型批次决定微表演、头部联动和 VRMA 权限。
- `renderer/idle-micro-director.js`：低频视线、极小头部角度和表情微表演，不直接写大幅全身骨骼曲线。
- `renderer/vrma-library.js`：加载、retarget、缓存、播放和停止 `.vrma` 片段。
- `renderer/vrma-idle-director.js`：长时间未与桌宠互动时，从标记为 `idleEligible` 的 VRMA 中按权重、冷却和避免连续重复规则选片。
- `renderer/reaction-director.js`、`reaction-presets.js`、`click-zones.js`：触摸分区反应和打断/恢复编排。
- `renderer/speech-queue.js`、`lip-sync.js`：逐句语音队列、播放状态和口型。
- `motion-library.js`、`scripts/import-vrma-pack.js`：用户动作目录、manifest 合并、路径安全和动作包导入。

当前自动 VRMA 节奏为首次约 6–10 秒、片段结束后约 12–24 秒；说话、点击、拖拽、旧动作或高优先级反应会阻止/打断自动播放。PMX 转换模型默认不开放 VRMA 自动池。

本机 VRMA 素材位于：

```text
%APPDATA%\xinxuan-pet-char\motions\idle
```

仓库的 `motions/idle/` 只保留空 manifest、说明和导入约定，不提交受版权或许可限制的 `.vrma` 二进制。

调试接口：

```powershell
Invoke-RestMethod http://127.0.0.1:8011/vrma/list
Invoke-RestMethod -Method Post "http://127.0.0.1:8011/vrma/play?id=official_pose"
Invoke-RestMethod -Method Post http://127.0.0.1:8011/vrma/stop
```

调度器自测：

```powershell
npm run check:idle-micro
npm run check:vrma-idle
npm run build
```

下面的早期能力清单保留了动作系统演进记录；其中手写全身动作、自主轮播和文字动作工坊播放链路在出现跨模型骨骼问题后已加入安全开关，不能视为当前默认开启能力。

## 早期能力清单（部分自写动作已安全停用）

- 480×720 透明、无边框、置顶、跳过任务栏的角色窗
- 加载 VRM 0.0 / 1.0，自动缩放到目标身高、居中、脚底贴地
- 54 根 humanoid 骨骼全量缓存；`AnimationMixer` 驱动 12 秒无缝 idle（呼吸、摆胯、头部微动），基础幅度已调高到肉眼可见
- 待机自主行为：没有点击/聊天时，按“情绪 + 时段 + 随机间隔”从 `smile / nod / confused / greet / wave / shy / blow_heart / bow / spin / dance` 里挑动作；普通状态约 4–8 秒轮一次，刚互动完约 1.5–3.5 秒后恢复，不打断聊天动作
- 动作播放器：每个动作是独立 clip，动作之间 0.24s crossfade，动作结束自动淡回 idle，不再硬切/逐段归零
- 脚部两骨 IK：16 个站立动作把脚踝锁在站立位置，膝盖朝相机弯；脚掌世界朝向也锁回站立姿态，避免鞋尖随膝盖上下翘；`dance / spin / stomp / faint / dizzy` 保留主动抬脚/转身，不锁脚
- 性能观测：`/debug` 暴露 FPS、平滑帧耗、最大帧耗、启动耗时、draw calls、三角形、纹理数和 GPU 名称；`/perf` 额外给出 Electron 各进程 CPU 与内存
- SpringBone 分组调参：Bust / Skirt / CoatSkirt / Hair / RabbitTail 各自覆盖 drag/stiffness；`/debug` 可读 `springBoneTuning` 和左右脚 `restError`
- 表情层：14 个 preset 统一清空后按“动作表情 > 手动表情 > 情绪”优先级叠加，支持眨眼与口型
- 当前 33 个内置动作 = 手写 `renderer/actions.json` 25 个 + DSL 生成 `renderer/generated-actions.json` 8 个；常用语义动作包括 `wave`、`raise_hand`、`nod`、`shake_head`、`shy`、`greet`、`dance`、`spin`、`blink`、`smile`、`sad`、`blow_heart`、`bow`、`squat`、`high_knee`、`blow_kiss`、`hug`、`salute`、`confused`、`startle`、`faint`、`stomp`、`pounce`、`dizzy`、`peek`、`march` 等，完整 id 以两份 JSON 为准
- 6 个滑稽动作各有 3 个 timing/幅度变体，`wave / greet / spin` 也各有变体；播放时随机选一个，避免每次完全一样。`dance` 已迁移为 `scripts/build-generated-actions.mjs` 生成的 8s 循环手势舞（`loop`，不锁脚）：音乐播放时由 `music.js` 以 hold 方式连续循环，暂停/停止/切歌或被高优先级动作打断后按状态释放或续跳；自主/聊天触发按 `loops` 播放有限遍数
- 逐像素鼠标穿透：人物像素可点，透明像素穿透到下层窗口
  - 主进程每 30ms 读一次系统光标位置，发给渲染层
  - 渲染层 `gl.readPixels` 取该点 alpha，再通过 IPC 让主进程切换 `setIgnoreMouseEvents`
  - 不依赖 WebView2 的 windowed hosting，也不需要 `--disable-gpu`
- 拖动人物移动窗口；点头顶/身体有命中反馈
- 托盘（显示/隐藏、开机自启、退出角色窗）、人物右键菜单（显示大小、显示/隐藏、退出整个桌宠）、全局热键 `Ctrl+Alt+X`
- “退出整个桌宠”与聊天壳一致：确认后调用后端 `POST /system/quit` 统一结束 8010/8011、角色窗与聊天壳；后端不可达时兜底 `app.exit()` 只退出角色窗
- 轮询后端 `GET /state`，按 `emotion / pad_p / pad_a` 切换表情
- 聊天动作桥接：Flutter 收到 `/chat` 的 `action_timeline` 后，把其中的语义动作 ID 发到本地 `8011/action`；未知动作返回 400，不再静默回退成 `greet`
- 本地控制接口，供 Flutter 聊天窗或脚本触发动嘴/动作/表情
- 便携版打包：`dist/XinxuanPetChar/XinxuanPetChar.exe`；`npm run pack` 只带 `models.json` 当前模型和 `placeholder.vrm`，不会把其他实验模型塞进包体

## 快速启动

```powershell
cd D:\Xinxuan\xinxuan\pet_char
npm install
npm start
```

也可以直接双击 `pet_char\start.bat`（会先检查 Electron 二进制，再 `npm start`）。

如果 `npx electron` 提示 `Electron failed to install correctly`，说明 Electron 二进制没下下来。用国内镜像补装：

```powershell
cd D:\Xinxuan\xinxuan\pet_char
$env:ELECTRON_MIRROR='https://npmmirror.com/mirrors/electron/'
node node_modules\electron\install.js
```

后端不是必须的：不启动 `core` 时角色窗仍能独立待机；启动后会自动轮询 `http://127.0.0.1:8010/state`。

## 替换正式模型

> 当前 `models.json` 临时指向 `assets/vrm/redgirl.vrm`（VRoid 模板，约 17.9MB）做实测；正式模型放好后把 `model` 改成 `xuanbao.vrm`，并同步准备 `profiles/xuanbao.json`。

1. 用 VRoid Studio 导出 `VRM 1.0`，建议减面、贴图 2048、不要实时阴影。
2. 放到：

```text
pet_char/assets/vrm/xuanbao.vrm
```

3. 改 `pet_char/models.json`：

```json
{
  "model": "../assets/vrm/xuanbao.vrm",
  "targetHeight": 1.55,
  "profile": "profiles/xuanbao.json"
}
```

4. 复制一份 profile：

```json
{
  "name": "xuanbao",
  "targetHeight": 1.55,
  "basePose": {
    "rightUpperArm": [{ "axis": "z", "value": 1.08 }],
    "leftUpperArm": [{ "axis": "z", "value": -1.08 }],
    "rightLowerArm": [{ "axis": "z", "value": 0.12 }],
    "leftLowerArm": [{ "axis": "z", "value": -0.12 }]
  }
}
```

`targetHeight` 是角色在场景中的身高（米），按窗口构图调 1.45–1.65 即可。模型比例、面相、发型不影响代码；缺骨骼、缺表情时会按 profile 和实际能力降级，不会整只崩掉。

### 模型到位后需要微调的参数

- `profiles/<model>.json` 的 `basePose`：手臂自然下垂角度（当前右 +1.08 / 左 -1.08 弧度）
- `renderer/actions.json` 里 24 个动作的骨骼角度、时长和可选 variants
- 相机距离：`renderer/app.js` 的 `h * 3.0`
- 表情名：启动日志会打印 `expressions=...`，profile 可用 `expressionAliases` 映射；代码默认优先找同名 preset
- 阴影大小：`vrm-adapter.js` 里按包围盒自动算，不再写死

## 控制接口（本地 8011）

角色窗启动后监听 `127.0.0.1:8011`，只绑定本机，不对外网开放。Flutter 聊天窗收到 `/chat` 的 `action_timeline.action_id` 后，会优先调用这里；默认 3D 模式下 3D 窗未启动只提示，不会自动回退旧 Live2D。显式设置 `XINXUAN_CHARACTER_BACKEND=live2d` 才走旧链路。

```powershell
# 健康检查
Invoke-RestMethod http://127.0.0.1:8011/health

# 调试：光标采样次数、当前 alpha、命中/动作状态、脚部误差、FPS/帧耗/渲染统计、autonomousIdle 调度状态
Invoke-RestMethod http://127.0.0.1:8011/debug

# 性能快照：渲染器 FPS/帧耗 + Electron 各进程 CPU/内存
Invoke-RestMethod http://127.0.0.1:8011/perf

# 触发动嘴（不接 TTS 时按文字长度做口型）
Invoke-RestMethod -Method Post http://127.0.0.1:8011/speak `
  -ContentType 'application/json' `
  -Body '{"text":"今天过得怎么样？"}'

# 触发动作
Invoke-RestMethod "http://127.0.0.1:8011/action?name=wave"

# 切表情
Invoke-RestMethod -Method Post http://127.0.0.1:8011/emotion `
  -ContentType 'application/json' `
  -Body '{"emotion":"happy","padP":0.6,"padA":0.5}'
```

端口可用环境变量 `PET_CONTROL_PORT` 改。

## 冒烟测试 / 自检

```powershell
cd D:\Xinxuan\xinxuan\pet_char
npm run build
npx electron . --smoke
npx electron . --smoke --smoke-action=wave
npx electron . --smoke --smoke-action=wave --smoke-delay=1800
```

会输出：

- `[control] listening ...`
- `[VRM] capabilities: bones=54, expressions=14, ...`
- `[VRM] loaded ...`
- `[smoke] diag=[...]`：透明角落 alpha=0、衣服 alpha=255、头顶命中 `head`
- 截图 `pet_char/smoke.png`；透明区域 alpha 为 0，可直接检查“只有人物”
- `--smoke-delay` 用于检查动作结束后是否回到待机（默认 500ms）

## 便携版打包

```powershell
cd D:\Xinxuan\xinxuan\pet_char
npm run pack
```

产物：

```text
pet_char/dist/XinxuanPetChar/XinxuanPetChar.exe
```

这是“复制 Electron 运行时 + resources/app”的便携目录，不依赖 NSIS、不需要安装器，也不会联网下载打包工具。整个目录可以压缩后拷贝到别的 Windows 机器。`npm run dist` 与 `npm run pack` 等价。

## 目录

```text
pet_char/
  main.js                 Electron 主进程：窗口/托盘/热键/穿透/拖动/控制服务
  preload.js              contextBridge API
  renderer/
    index.html            透明画布
    app.js                场景、相机、灯光、鼠标、状态订阅
    vrm-adapter.js        VRM 加载、骨骼缓存、AnimationMixer、表情层、look-at、hitTest
    animation-clips.js    idle + action clip 构建、Catmull-Rom 采样
    actions.json          24 个动作的骨骼/表情 recipe（主进程与渲染层共用；6 个滑稽动作和 wave/greet/dance/spin/squat/high_knee 带变体）
    actions.js            动作数据入口与 getRecipe
    bundle.js             esbuild 产物
  profiles/
    redgirl.json          模型 profile：basePose / 表情别名 / 身高
  assets/
    icon.png              256×256 托盘/应用图标
    vrm/placeholder.vrm   three-vrm 官方占位模型（仅本地测试）
  models.json             模型路径、目标身高、profile
  scripts/pack-portable.js
  dist/XinxuanPetChar/    便携版
```

## 已知限制

- 当前 `redgirl.vrm` 是 VRoid 模板，许可证为 `personalNonProfit`、`modification: prohibited`、`allowRedistribution: false`；只用于本地实测，正式分发前必须换成自己制作、许可清晰的 `xuanbao.vrm`。
- 54 根骨骼已经全量缓存；Phase B 已给 16 个基础动作补 hips / spine / chest / legs 等全身参与，并给 `wave`、`greet`、`dance`、`spin` 和 6 个滑稽动作配了变体。脚部 IK 和 SpringBone 第一轮调参已落地，但仍是手工关键帧级动画；手部 IK、脚掌朝向锁定、重心转移和作者级细节未完成。
- 口型现在是“文字节奏”，不是真实 TTS 音素；后续接 CosyVoice2 时，把音频振幅或音素时间传给 `speak`/适配器即可。
- 3D 窗固定 480×720、`resizable:false`；人物滚轮缩放、聊天框拖动、聊天框滚轮误改大小属于 Phase D，尚未实现。
- 性能基线：480×720 / DPR 1.5 下 idle 与 dance 均 60fps、平滑 16.7ms、draw calls 26、三角形 71,041；但 Electron 合计约 1096MB Working Set / 881MB private（GPU 进程约 612MB），帧率达标、内存尚未压缩。
- 逐像素穿透依赖 `preserveDrawingBuffer` + `gl.readPixels`，会多一次 GPU 回读；当前 480×720、单模型可接受。若以后上 4K 或高帧率，再改成按包围盒/掩码纹理判定。
- 仍是 Electron 45.6.2；v3 文档中写的 Electron 43 是早期口径，以本目录 `package.json` 为准。
- Flutter 默认已切成 3D 聊天窗（不加载 WebView/Live2D，窗口在角色窗左侧）；设置 `XINXUAN_CHARACTER_BACKEND=live2d` 可回滚旧 2D。旧 2D 代码尚未彻底删除，作为回滚路径保留。

## 与旧 2D 的关系

- 3D 角色窗是新增独立进程，不改后端、记忆、摘要、存档。
- 旧 `shell/assets/live2d`、`live2d_controller.dart`、`webview_windows` 暂不删除。
- 验收顺序：3D 角色窗稳定 → Flutter 只保留聊天窗 → 默认 `character_backend=vrm` → 观察 1–2 周 → 再退役 2D。
