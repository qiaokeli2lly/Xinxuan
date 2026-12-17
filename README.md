# 心玄 · 3D 桌面具身智能体

一个 Windows 桌面宠物 Agent：**Electron 3D 角色窗 + Flutter 聊天壳 + FastAPI 后端**。角色常驻桌面，聊天、情绪、记忆和动作分别由独立层驱动；不是单个聊天窗口。

角色层是 **Electron + three.js + @pixiv/three-vrm + VRM**。2026-12-10 起 Live2D（WebView2 + Live2D 模型 + 情绪立绘）整条链路已退役，源码与资源归档到 docs/archive_2026-12-10/live2d/。

## 现在能做什么

- **3D 角色窗**：480×720 透明、无边框、置顶、逐像素鼠标穿透、可拖动
- **VRM 动作层**：23 个内置语义动作（含「偷看」）+ 8 个 DSL 生成的生活感动作 + 聊天里现编的 `custom_vrm_*` 动作（运行时热装，不重启角色窗）；动作之间 0.24 秒 crossfade；`dance / wave / greet / spin` 及 6 个滑稽动作带变体
- **文字动作工坊**：聊天说「帮我编一个 XX」→ DeepSeek 生成 VRM 骨骼 recipe → 后端严格校验 → 装进 3D 预览；说「记住这个动作」落库，说「重做」换一版，说「算了」丢弃并卸载
- **待机自主行为**：没有点击/聊天时，按“情绪 + 时段 + 随机间隔”从 `smile / nod / confused / greet / wave / shy / blow_heart / bow / spin / dance / peek` 里挑动作；普通状态约 4–8 秒轮一次，刚互动完约 1.5–3.5 秒后恢复，基础 idle 也提高了呼吸、摆胯和头部幅度，避免站着不动
- **主动消息**：用户安静 8 分钟后开始积累说话欲望，约 20–30 分钟达到阈值；两次主动至少隔 35 分钟，0–7 点静默，避免刷屏。开口时会顺带做一个小动作（`peek / wave / smile / raise_hand`）
- **动作质量**：54 根 humanoid 骨骼全量缓存；16 个站立动作带两骨脚部 IK + 脚掌朝向锁定；SpringBone 按 `Bust / Skirt / CoatSkirt / Hair / RabbitTail` 分组调参
- **聊天壳**：Flutter 只保留聊天面板；3D 模式下默认收成 64×64 圆气泡（透明窗口、无矩形系统投影），点击展开 360×520 面板，气泡和面板都可独立拖动、位置持久化；气泡有呼吸漂浮、周期弹跳、悬停抬升和渐变流动动画
- **表情包/图片素材库**：聊天输入栏「+」打开素材库；用户发出的图片自动存进 `data/media/images`，上传的表情包存进 `data/media/stickers`，可反复发送；图片仍走原有识图链路，最近保存的自定义表情名也会注入角色提示词，供她主动使用
- **音乐点歌**：聊天面板的音乐按钮打开多源曲库（随机/选曲/停止/音量/删除文件/本地导入），也可在聊天里说「放首歌」「放首 霓虹泡泡」「我想听晚风电台」。内置曲库在 `pet_char/music/`，用户导入目录为 `%AppData%\xinxuan-pet-char\music`；外部目录（如 `E:\music`）通过 `music-sources.json` 或 `PET_MUSIC_DIRS` 直接引用，不复制原文件。删除歌曲会移入系统回收站。
- **形象选择**：聊天窗 ☰ →「🧍 形象选择」，可添加/拖拽导入 `.vrm/.glb`、切换后自动重载、打开模型目录、恢复默认；用户模型在 `%AppData%\xinxuan-pet-char\models`
- **语音韵律**：TTS 前自动做分句、句末语气标点、舞台提示清理与长句停顿整理；音色/语速/音调可在 ☰ →「音色工坊」调整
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

需要环境变量 `DEEPSEEK_API_KEY`；也可写入 `core/.env.local`。

角色层只有 3D 一条链路，没有 2D 回滚开关。

## 架构

```mermaid
flowchart LR
    F[Flutter 聊天壳] -->|HTTP / SSE| B[FastAPI 后端]
    B --> C[chat_service]
    C --> D[psyche_engine]
    C --> E[记忆 / 摘要]
    C --> G[action_service]
    G --> H[motion 引擎]
    F -->|语义动作 ID| P[Electron 3D 角色窗]
    P --> V[three.js + three-vrm]
```

## 目录

```
core/                  Python 后端（FastAPI、SQLite、记忆、情绪、动作）
shell/                 Flutter 聊天壳（3D 模式不加载 WebView）
pet_char/              Electron 3D 角色窗（three.js + VRM）
  renderer/            动作 recipe、动画 clip、VRM 适配、音乐特效
  profiles/            模型身高、basePose、SpringBone、表情别名
  assets/vrm/          VRM 模型
  music/               内置曲库（3 首自制循环；外部音乐目录由 music-sources.json 配置）
docs/                  文档、截图、历史归档（archive_YYYY-MM-DD）
scripts/               自检与计划任务脚本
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
Invoke-RestMethod http://127.0.0.1:8011/screenshot   # 把当前画面存到 pet_char/tmp/pet-shot.png
Invoke-RestMethod http://127.0.0.1:8011/window/position -Method Post -Body '{"x":650,"y":10}' -ContentType application/json
Invoke-RestMethod http://127.0.0.1:8011/music/list
Invoke-RestMethod http://127.0.0.1:8011/music/play -Method Post -Body '{"track":"霓虹泡泡"}' -ContentType application/json
Invoke-RestMethod http://127.0.0.1:8011/music/stop -Method Post
Invoke-RestMethod http://127.0.0.1:8011/vrm/list
```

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

## 性能基线（2026-12-10）

480×720 / DPR 1.5：

- 启动到 `model_ready` 约 **1330ms**；渲染层 `bootMs` 296–337ms
- idle 与 `dance` 均 **60fps**，平滑帧耗 **16.7ms**
- draw calls **26**，三角形 **71,041**，纹理 **35**
- Electron 合计约 **1096MB Working Set / 881MB private**，GPU 进程约 **612MB**
- 结论：帧率达标，内存尚未压缩

## 当前限制

- `redgirl.vrm` 是 VRoid 模板，许可为 `personalNonProfit / modification: prohibited / allowRedistribution: false`，只能本地测试；发布前必须换成自制或授权清晰的模型
- 手部 IK、脚掌主动 roll、真正重心转移、TTS 音频口型仍未完成；缩放已有 `/zoom` 接口，但滚轮/菜单入口尚未补齐
- TTS 目前是“文本韵律整理”，尚不能逐字变速；逐句拼接停顿（B 档）与情感 TTS 引擎（C 档）待评估
- 旧 Live2D 资产/代码只存在于 `docs/archive_2026-12-10/`，运行链路不再引用
- `pet_char` 便携版未包含正式模型许可 UI

运行与构建见 [RUN.md](RUN.md)；历史技术方案见 `docs/archive_2026-12-15/`，历次实施记录与审查方案见 `docs/`。
