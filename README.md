# 心玄（小名：玄宝） · 3D 桌面具身智能体

一个 Windows 桌面宠物 Agent：**Electron 3D 角色窗 + Flutter 聊天壳 + FastAPI 后端**。角色常驻桌面，聊天、语音、情绪、触摸反应和待机表演分别由独立模块驱动；不是单个聊天窗口。

角色层是 **Electron + three.js + @pixiv/three-vrm + VRM**。Live2D 旧链路已退役并归档到 `docs/archive_2026-12-10/`。当前动作策略以“标准 VRM/VRMA + 安全微表演 + 可打断反应”为主，不再让未按模型验证的手写全身骨骼曲线自主轮播。

## 当前版本截图（2026-12-29 本机实测）

| 待机 | VRMA 闲置动作（V 字手势） | 情绪表情（happy） |
|---|---|---|
| ![3D 待机](docs/screenshots/3d_idle.png) | ![VRMA V 字手势](docs/screenshots/3d_vrma_peace.png) | ![happy 表情](docs/screenshots/3d_emotion_happy.png) |

> 演示录屏/GIF 由项目作者另行补充；测试与性能记录见 [测试与性能记录_2026-12-29](docs/测试与性能记录_2026-12-29.md)。

## 现在能做什么

- **3D 角色窗**：480×720 透明、无边框、置顶、逐像素鼠标穿透、可拖动，支持鼠标移动调整观察角度
- **模型分批策略**：A 批为 VRoid 原生标准 VRM，B 批为 PMX→Blender→VRM 转换模型，C 批为 VRoid 基础美化/衍生模型；不同批次默认开放不同动作能力，避免转换模型的 Humanoid、IK、约束和追加骨差异导致变形
- **安全待机生命感**：`idle-micro-director` 只调度视线、极小头部角度和表情等低风险层；`model-motion-policy` 按模型批次决定是否启用，避免重蹈手写全身骨骼动作膝盖反向、头身分离的问题
- **VRMA 真动作库**：支持标准 `.vrma` 片段导入、清单授权、加载缓存、crossfade 播放和停止；官方 VRoid 七连包通过本机导入脚本放入 `%AppData%\xinxuan-pet-char\motions\idle`，不把受版权约束的动作二进制提交 Git
- **闲置自动表演**：`vrma-idle-director` 在长时间未与桌宠互动时，从已验收且标记 `idleEligible` 的片段中按权重和冷却选择动作；说话、点击、拖拽、页面隐藏或高优先级反应会阻止/打断播放，结束后平滑回到待机
- **触摸反应编排**：头顶、脸、身体等分区点击/拖拽有独立反应预设，统一经过反应编排器、表情层、语音和动作优先级管理，避免多个动画层抢骨骼
- **逐句语音与口型**：TTS 按句进入语音队列，Flutter 文字高亮与播放进度对齐；聊天情绪可驱动表情，播放时使用单主元音口型并压制情绪整脸 morph，避免张口过大和下巴穿帮
- **主动消息**：用户安静一段时间后积累说话欲望，按阈值和免打扰时段主动开口；主动消息与语音队列、反应动作共用打断和优先级规则
- **弹簧骨与表情**：缓存 humanoid 骨骼，SpringBone 按头发、裙子、胸部等部位分组调参；表情、眨眼、视线和口型按优先级叠加
- **聊天壳**：Flutter 只保留聊天面板；3D 模式下默认收成 64×64 圆气泡（透明窗口、无矩形系统投影），点击展开 360×520 面板，气泡和面板都可独立拖动、位置持久化；气泡有呼吸漂浮、周期弹跳、悬停抬升和渐变流动动画
- **表情包/图片素材库**：聊天输入栏「+」打开素材库；用户发出的图片自动存进 `data/media/images`，上传的表情包存进 `data/media/stickers`，可反复发送；图片仍走原有识图链路，最近保存的自定义表情名也会注入角色提示词，供她主动使用
- **音乐点歌**：聊天面板的音乐按钮打开多源曲库（随机/选曲/停止/音量/删除文件/本地导入），也可在聊天里说「放首歌」「放首 霓虹泡泡」「我想听晚风电台」。内置曲库在 `pet_char/music/`，用户导入目录为 `%AppData%\xinxuan-pet-char\music`；外部目录（如 `E:\music`）通过 `music-sources.json` 或 `PET_MUSIC_DIRS` 直接引用，不复制原文件。删除歌曲会移入系统回收站。
- **形象选择**：聊天窗 ☰ →「🧍 形象选择」，可添加/拖拽导入 `.vrm/.glb`、切换后自动重载、打开模型目录、恢复默认；用户模型在 `%AppData%\xinxuan-pet-char\models`
- **语音韵律与音色**：TTS 前自动分句、清理舞台提示、整理句末语气和长句停顿；支持 edge-tts 与火山引擎豆包语音，音色/语速/音调可在 ☰ →「音色工坊」调整，逐句播放队列支持打断
- **桌面情境感知**：可选采样前台进程/窗口标题（敏感程序脱敏）与空闲状态，作为主动消息与聊天上下文，纯本机内存
- **数据安全**：启动每日自动备份，也可运行 `backup_data.bat` 或 `POST /system/backup`，快照在 `data/backups/`
- **后端**：FastAPI + SQLite/WAL + 记忆检索 + OCC/PAD 情绪 + 动作时间轴；支持流式对话
- **性能观测**：`/debug` 看 FPS、帧耗、脚部误差和 `autonomousIdle` 调度状态；`/perf` 看 Electron 进程 CPU/内存

## 快速启动

```powershell
# 在项目根目录执行；脚本按自身位置定位，整个文件夹移动/改名后仍可用
.\start_pet.bat
```

`start_pet.bat` 会依次启动：

1. 后端 `127.0.0.1:8010`
2. 3D 角色窗 `127.0.0.1:8011`（优先用便携版，缺失时用 `npm start`）
3. Flutter 聊天壳

启动日志写在 `tmp/start_pet.log`，如果没看到角色窗，先看这个文件。

需要环境变量 `DEEPSEEK_API_KEY`；也可复制 `core/.env.example` 为 `core/.env.local` 填真实值（不要提交 `.env.local`）。豆包语音 / DashScope 识图密钥可选，详见 `RUN.md`。

角色层只有 3D 一条链路，没有 2D 回滚开关。

改动角色调度器后可运行纯逻辑自测与构建：

```powershell
npm --prefix .\pet_char run check:idle-micro
npm --prefix .\pet_char run check:vrma-idle
npm --prefix .\pet_char run build
```

## 架构

```mermaid
flowchart LR
    F[Flutter 聊天壳] -->|HTTP / SSE| B[FastAPI 后端]
    B --> C[chat_service]
    C --> D[psyche_engine]
    C --> E[记忆 / 摘要]
    C --> G[action_service]
    C --> T[TTS / 分句语音队列]
    G --> H[动作时间轴]
    F -->|动作/语音/表情事件| P[Electron 3D 角色窗]
    T -->|音频与 speech-event| P
    P --> R[反应编排 / 微表演 / VRMA 调度]
    P --> V[three.js + three-vrm + VRMA]
```

## 目录

```
core/                  Python 后端（FastAPI、SQLite、记忆、情绪、动作）
shell/                 Flutter 聊天壳（3D 模式不加载 WebView）
pet_char/              Electron 3D 角色窗（three.js + VRM/VRMA）
  renderer/            VRM 适配、反应编排、微表演、VRMA 库与闲置调度、语音队列
  motion-presets/      可复用动作包元数据（不含受版权限制的 VRMA 二进制）
  motions/idle/        仓库内空清单与接入说明；本机动作素材在 AppData 用户目录
  profiles/            模型身高、basePose、SpringBone、表情别名
  assets/vrm/          仓库仅保留占位模型；用户模型在 AppData 模型目录
  music/               内置曲库；外部音乐目录由 music-sources.json 或环境变量配置
docs/                  实施记录、文档索引、截图和历史归档
tools/                 VRM/PMX 检查、转换与审计工具
scripts/               自检与导入脚本
start_pet.bat          一键启动
stop_pet.bat           一键关闭
backup_data.bat        数据库/素材备份
RUN.md                 环境、构建、备份与常见问题
```

## 控制接口

3D 角色窗只监听本机 `127.0.0.1:8011`：

```powershell
Invoke-RestMethod http://127.0.0.1:8011/health
Invoke-RestMethod http://127.0.0.1:8011/debug
Invoke-RestMethod http://127.0.0.1:8011/perf
Invoke-RestMethod "http://127.0.0.1:8011/action?name=wave"
Invoke-RestMethod http://127.0.0.1:8011/screenshot   # 返回 JSON 里的 path 才是实际截图路径（源码运行在 pet_char/tmp/，便携版在 dist/.../resources/app/tmp/）
Invoke-RestMethod http://127.0.0.1:8011/window/position -Method Post -Body '{"x":650,"y":10}' -ContentType application/json
Invoke-RestMethod http://127.0.0.1:8011/music/list
Invoke-RestMethod http://127.0.0.1:8011/music/play -Method Post -Body '{"track":"霓虹泡泡"}' -ContentType application/json
Invoke-RestMethod http://127.0.0.1:8011/music/stop -Method Post
Invoke-RestMethod http://127.0.0.1:8011/vrm/list
Invoke-RestMethod http://127.0.0.1:8011/vrma/list
Invoke-RestMethod -Method Post "http://127.0.0.1:8011/vrma/play?id=official_pose"
Invoke-RestMethod -Method Post http://127.0.0.1:8011/vrma/stop
```

VRMA 素材、用户模型和音乐均位于本机用户目录或外部素材目录，不随公开仓库分发。

后端接口：

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/chat` | 单轮对话（可带 `image_base64` 识图） |
| GET | `/chat/proactive` | 主动消息判定；会说话时返回 `reply / emotion / action` |
| POST | `/vision/describe` | 图片理解（qwen3-vl-plus，失败回退本机 gemma3） |
| POST | `/chat/stream` | SSE 流式对话 |
| GET | `/state` | 情绪、好感度、策略 |
| GET/POST | `/memory/*` | 记忆检索与写入 |
| GET/POST | `/action/*` | 动作查询与保存 |
| GET | `/action/vrm_custom_list` | 已保存的 3D 文字动作（角色窗启动时拉取） |
| DELETE | `/action/vrm/{motion_id}` | 删除一条 3D 文字动作 |
| GET/POST | `/save/*` | 多存档 |
| GET | `/media/library` | 表情包/图片素材库（内置 + 用户保存） |
| POST | `/media/upload` | 保存表情包或图片到本地素材库 |
| DELETE | `/media/{kind}/{filename}` | 删除用户上传的素材 |
| GET | `/static/media/*` | 用户素材静态访问 |
| POST | `/tts/synthesize` | 文本转语音（合成前做韵律整理） |
| POST | `/system/backup` | 立即备份数据库与向量库（仅本机） |

## 性能基线（2026-12-29）

测试条件：Windows 本机、Intel UHD 核显（ANGLE/D3D11）、480×720 窗口 / DPR 1.5（实际绘制缓冲 432×648）、当前活动模型为 VRoid 衍生 `JKxiaof_navy_gold_v2.vrm`（54 根 humanoid 骨、67 组弹簧骨）、`npm run pack` 便携版运行。

- 渲染层 `bootMs` 约 **459ms**（角色窗启动到渲染层就绪）
- 稳定运行后 **60fps**，平滑帧耗 **16.7ms**；`maxFrameMs` 283.3ms 为启动期单次峰值
- draw calls **25**，三角形 **69,130**，纹理 **37**，几何体 **18**
- 闲置调度实测：约 5 分钟内微表演触发 23–25 次、VRMA 自动播放 7 次且全部正常结束，手写全身骨骼 clip 保持停用（`skeletalActionsEnabled=false`）
- Electron 各进程合计约 **955MB Working Set**（Browser 148 / GPU 438 / Tab 255 / Utility 51+93）
- 结论：帧率达标；内存仍偏高（GPU 进程占大头），是后续优化项

完整测试命令与结果见 [测试与性能记录_2026-12-29](docs/测试与性能记录_2026-12-29.md)。历史基线（2026-12-10，Electron 合计约 1096MB）保留在实施记录中作对照。

## 当前限制

- 模型和第三方动作素材仅可按各自许可本机使用；VRoid 模板、模之屋模型、官方 VRMA 等不进入公开 Git 或公开安装包，发布前必须逐项确认再分发权限与署名要求。
- 早期手写全身骨骼动作曾在部分模型上出现膝盖反向、抬腿方向错误和头身分离；当前带骨骼 tracks 的自写动作仍处于安全停用状态，优先使用标准 VRMA 或经模型验证的轻量程序层。
- VRMA 可复用 VRM Humanoid 轨道，但不能保证 PMX 转换模型的 IK、约束、追加骨和服装物理完全一致；因此 B 批转换模型默认不开放闲置 VRMA 自动池。
- Electron 渲染层只能感知鼠标位于桌宠窗口内的事件，不能直接读取用户在其他应用中的全局点击；当前“闲置”指没有与桌宠窗口互动。系统级输入空闲或前台应用感知需要额外原生能力。
- 语音已支持逐句队列、情绪表情和音量/音色参数，但还不是音素级口型；逐字时长模型、更强情绪韵律和克隆音色仍需按平台能力与授权评估。
- 旧 Live2D 资产/代码只存在于 `docs/archive_2026-12-10/`，运行链路不再引用。
- `pet_char` 便携版不包含用户模型、用户音乐、AppData VRMA 和正式素材许可 UI。

运行与构建见 [RUN.md](RUN.md)；历史技术方案见 `docs/archive_2026-12-15/`，历次实施记录与审查方案见 `docs/`。
