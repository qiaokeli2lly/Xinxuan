# 心玄 / 玄宝 3D 角色窗（pet_char）

独立于 Flutter 聊天窗的 Electron 透明角色窗。当前使用 **three.js + @pixiv/three-vrm** 渲染 VRM，并通过 `@pixiv/three-vrm-animation` 播放标准 VRMA；角色层为 **纯 3D（VRM）单链路**，旧 Live2D 链路的代码与素材只存在于 `docs/archive_2026-12-10/`，运行链路不再引用。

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

早期手写全身 clip 曾因跨模型膝盖反向、抬腿方向错误、头身分离等问题被安全停用；当前不再让未按模型验证的手写全身骨骼曲线自主轮播。旧版动作清单和实验记录见 `docs/` 归档，不是当前默认能力。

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

## 桌面窗与渲染能力

- 480×720 透明、无边框、置顶、跳过任务栏的角色窗。
- VRM 0.0 / 1.0 加载，自动按 profile 缩放到目标身高、居中、脚底贴地；缺骨骼或表情时按能力降级。
- 54 根 humanoid 骨骼缓存，AnimationMixer 驱动基础待机；SpringBone 按头发、裙子、胸部等部位分组调参。
- 表情层 14 个 preset 统一清空后按优先级叠加，支持眨眼、视线、情绪表情与口型；口型使用单主元音，避免多母音叠加导致张口过大。
- 逐像素鼠标穿透：主进程每 30ms 读系统光标位置，渲染层用 `gl.readPixels` 取该点 alpha，再经 IPC 切换 `setIgnoreMouseEvents`；人物像素可点，透明像素穿透到下层窗口。
- 拖动人物移动窗口；托盘（显示/隐藏、开机自启、退出角色窗）；人物右键菜单（显示大小、显示/隐藏、退出整个桌宠）；全局热键 `Ctrl+Alt+X`。
- “退出整个桌宠”复用后端 `POST /system/quit` 统一收尾；后端不可达时兜底退出角色窗。
- 轮询后端 `GET /state` 获取情绪状态；Flutter 聊天壳通过本地 `8011` 接口触发表情、语音与动作；`/debug`、`/perf` 提供 FPS、帧耗、渲染统计和 Electron 进程资源。
- 便携版打包：`dist/XinxuanPetChar/XinxuanPetChar.exe`；`npm run pack` 只带 `models.json` 当前模型和 `placeholder.vrm`，不会把 AppData 里的用户模型和 VRMA 塞进包体。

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

> 当前 `models.json` 指向 `assets/vrm/redgirl.vrm`（VRoid 模板）做本地实测；正式模型放好后把 `model` 改成 `xuanbao.vrm`，并同步准备 `profiles/xuanbao.json`。

1. 用 VRoid Studio 导出 `VRM 1.0`，建议减面、贴图 2048、不要实时阴影。
2. 放到 `pet_char/assets/vrm/xuanbao.vrm`。
3. 改 `pet_char/models.json`：

```json
{
  "model": "../assets/vrm/xuanbao.vrm",
  "targetHeight": 1.55,
  "profile": "profiles/xuanbao.json"
}
```

4. 复制一份 profile；至少包含 `targetHeight` 和 `basePose`，可再按需加 `motion` 策略覆盖、`expressionAliases`、SpringBone 分组参数。

`targetHeight` 是角色在场景中的身高（米），按窗口构图调 1.45–1.65 即可。模型比例、面相、发型不影响代码；缺骨骼、缺表情时会按 profile 和实际能力降级，不会整只崩掉。

### 模型到位后需要微调的参数

- `profiles/<model>.json` 的 `basePose`：手臂自然下垂角度。
- 相机距离：`renderer/app.js` 的 `h * 3.0`。
- 表情名：启动日志会打印 `expressions=...`，profile 可用 `expressionAliases` 映射。
- 阴影大小：`vrm-adapter.js` 按包围盒自动算，不写死。

## 控制接口（本地 8011）

角色窗启动后监听 `127.0.0.1:8011`，只绑定本机，不对外网开放。Flutter 聊天窗收到 `/chat` 的 `action_timeline.action_id` 后调用这里；3D 窗未启动时不会回退旧 2D 链路。

```powershell
# 健康检查
Invoke-RestMethod http://127.0.0.1:8011/health

# 调试：光标采样、alpha、命中/动作状态、脚部误差、FPS/帧耗、自主闲置调度状态
Invoke-RestMethod http://127.0.0.1:8011/debug

# 性能快照：渲染器 FPS/帧耗 + Electron 各进程 CPU/内存
Invoke-RestMethod http://127.0.0.1:8011/perf

# 触发口型（不接 TTS 时按文字长度驱动）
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

会输出 `[control] listening ...`、`[VRM] loaded ...`、`[smoke] diag=[...]`（透明角落 alpha=0、衣服 alpha=255、头顶命中 `head`），并在 `pet_char/smoke.png` 生成透明底截图。`--smoke-delay` 用于检查动作结束后是否回到待机。

## 便携版打包

```powershell
cd D:\Xinxuan\xinxuan\pet_char
npm run pack
```

产物：`pet_char/dist/XinxuanPetChar/XinxuanPetChar.exe`。这是“复制 Electron 运行时 + resources/app”的便携目录，不依赖 NSIS，也不需要安装器。

## 目录

```text
pet_char/
  main.js                 Electron 主进程：窗口/托盘/热键/穿透/拖动/控制服务
  preload.js              contextBridge API
  model-library.js        用户模型库与切换
  motion-library.js       VRMA 动作库与 manifest 合并
  music-library.js        多源音乐库（内置/AppData/外部目录）
  renderer/
    app.js                场景、相机、灯光、鼠标、状态订阅
    vrm-adapter.js        VRM 加载、骨骼缓存、AnimationMixer、表情层、look-at、hitTest
    animation-clips.js    基础 idle / clip 构建
    model-motion-policy.js 模型分批动作策略
    idle-micro-director.js 安全微表演调度
    vrma-library.js       VRMA 加载/retarget/cache
    vrma-idle-director.js 闲置 VRMA 调度
    reaction-director.js / reaction-presets.js / click-zones.js 触摸反应编排
    speech-queue.js / lip-sync.js 逐句语音与口型
    music.js             音乐播放
    index.html           透明画布
  profiles/              模型 profile（当前仓库内为 redgirl.json）
  assets/vrm/            占位模型与本地默认模型（受许可约束的文件不入公开 Git）
  motions/idle/          空 manifest 与导入说明（本机 VRMA 在 AppData）
  scripts/               打包、VRMA 导入与本机校验脚本
  dist/XinxuanPetChar/   便携版（本地构建产物，不入 Git）
```

## 已知限制

- 当前 `redgirl.vrm` 是 VRoid 模板，许可证为 `personalNonProfit`、`modification: prohibited`、`allowRedistribution: false`；只用于本地实测，正式分发前必须换成自己制作、许可清晰的模型。
- VRMA 可复用 VRM Humanoid 轨道，但不能保证 PMX 转换模型的 IK、约束、追加骨和服装物理完全一致；因此 B 批转换模型默认不开放闲置 VRMA 自动池。
- 口型现在是单主元音 + 逐句语音驱动的简化口型，不是音素级对齐；逐字时长模型、更强情绪韵律和克隆音色仍需按平台能力与授权评估。
- 3D 窗固定 480×720、`resizable:false`；人物滚轮缩放尚未实现。
- 性能基线见根目录 `README.md`；当前仍存在 Electron 内存占用偏高的问题，后续可继续压缩。
- 逐像素穿透依赖 `preserveDrawingBuffer` + `gl.readPixels`，会多一次 GPU 回读；当前 480×720 单模型可接受。
- 依赖版本以本目录 `package.json` 为准（当前 Electron 45.6.2 / three 0.187.0 / `@pixiv/three-vrm` 3.6.1）。