# 心玄（Xinxuan）本地运行说明

一套 Windows 桌面宠物：**FastAPI 后端（8010）+ Electron/three.js 3D 角色窗（8011）+ Flutter 聊天壳**。
全部服务只监听 `127.0.0.1`，不需要公网部署。

---

## 1. 环境要求

| 组件 | 版本（开发机实测） | 用途 |
|---|---|---|
| Windows | 10/11 | 桌面透明窗口、系统 API |
| Python | 3.14.0（建议 3.11+，以锁文件为准） | 后端 |
| Node.js / npm | Node 22（18+ 即可） | 角色窗依赖与便携打包 |
| Flutter | 3.47.9 / Dart 3.13 | 聊天壳 |
| DeepSeek API Key | — | 对话/记忆/动作生成（必需） |

> 向量模型 `BAAI/bge-small-zh-v1.5` 首次需要下载；已缓存到 `data/models/` 后可离线加载。

---

## 2. 快速启动（推荐）

1. 配置密钥（二选一）：
   - 环境变量：`setx DEEPSEEK_API_KEY "sk-..."` 后重开终端；
   - 或复制 `core/.env.example` 为 `core/.env.local`，填写真实值（不要提交 `.env.local`）。
   
   各变量用途：

   | 变量 | 是否必需 | 用途 |
   |---|---|---|
   | `DEEPSEEK_API_KEY` | 必需 | 对话 / 记忆 / 动作规划 |
   | `DOUBAO_SPEECH_API_KEY`（或系统环境变量 `Speech-API-KEY`） | 可选 | 火山引擎豆包语音 2.0；不填则只用 edge-tts |
   | `DASHSCOPE_API_KEY` 或 `ALIYUN_API_KEY` | 可选 | 阿里云百炼识图（qwen3-vl-plus）；不填则尝试本机 Ollama |
   | `TTS_VOICE` / `TTS_RATE` / `TTS_PITCH` | 可选 | 默认音色、语速、音调 |
2. 双击根目录 **`start_pet.bat`**。

脚本会按顺序启动后端、角色窗、聊天壳，已在运行的部分自动跳过；日志在 `tmp/start_pet.log`。
关闭用 **`stop_pet.bat`**（或聊天窗 ☰ 菜单里的退出）。

> `start_pet.bat` 使用脚本自身相对路径，整个项目文件夹移动/改名后仍可用；
> Flutter 仅在没有已构建 exe 且需要 `flutter run` 时才需要，可用环境变量 `FLUTTER_BIN` 指定 `flutter.bat`。

---

## 3. 从源码分别构建

### 3.1 后端（8010）

```powershell
cd core
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
# 或只装直接依赖：pip install -r requirements.txt

.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8010
```

- 接口文档：<http://127.0.0.1:8010/docs>
- 数据都在根目录 `data/`：`pet.db`、`vectors.db`、素材、TTS 缓存等。

### 3.2 3D 角色窗（8011）

```powershell
cd pet_char
npm install
npm start          # 开发运行（会先 esbuild 打包 renderer）
```

生成免安装便携版：

```powershell
# 先关闭正在运行的 XinxuanPetChar，避免 dist 文件被占用
npm run pack
# 产物：dist\XinxuanPetChar\XinxuanPetChar.exe
```

### 3.3 Flutter 聊天壳

```powershell
cd shell
flutter pub get
flutter run -d windows
# 或构建：
flutter build windows --debug
# 产物：build\windows\x64\runner\Debug\xinxuan_pet.exe
```

---

## 4. 数据备份

双击 **`backup_data.bat`**，或：

```powershell
# 仅数据库 + 向量索引（约几 MB）
core\.venv\Scripts\python.exe core\backup_data.py
# 连同表情/图片素材一起备份
core\.venv\Scripts\python.exe core\backup_data.py --media
```

- 备份位置：`data/backups/YYYYMMDD_HHMMSS_原因/`，默认保留最近 7 份。
- 后端每天首次启动会在后台自动备份一次；也可 `POST http://127.0.0.1:8010/system/backup`。
- 备份使用 SQLite `VACUUM INTO` 一致性快照，WAL 模式下不要只复制单个 `pet.db`。

---

## 5. 用户素材与模型目录

打包版（Electron `userData`）目录：

```
%AppData%\xinxuan-pet-char\
├─ models\             # ☰ → 形象选择 导入的 .vrm/.glb
├─ music\              # 聊天音乐面板“添加本地音乐”复制导入的音频
├─ music-sources.json  # 直接引用的外部音乐目录，例如 E:\music
└─ active-model.json
```

- 外部目录只建立索引和流式播放，不会复制原文件；可在 `music-sources.json` 的 `sources` 中增删目录，也可用环境变量 `PET_MUSIC_DIRS` 传入多个目录（Windows 用 `;` 分隔）。
- 音乐面板的“删除文件”会把音频移入系统回收站；删除外部目录中的歌曲时，删除的是该目录里的原始文件。

- 源码初始模型/音乐在 `pet_char/assets/vrm/`、`pet_char/music/`；便携包按打包脚本只带当前默认模型与兜底模型。
- 新模型没有同名 profile 时标记“未校准”：可用默认身高加载，但点击区域、站姿、弹簧骨参数可能需要单独配置。

---

## 6. 常见问题

| 现象 | 排查 |
|---|---|
| 点 start 后没有角色窗 | 看 `tmp/start_pet.log`；直接运行 `pet_char\dist\XinxuanPetChar\XinxuanPetChar.exe` 看报错 |
| 后端起不来、提示缺 Key | 配置 `DEEPSEEK_API_KEY` 后重开终端，或检查 `core/.env.local` |
| 8010/8011 端口被占 | `stop_pet.bat`，或按端口结束占用进程 |
| 改了 Electron 代码不生效 | 需重新 `npm run pack` 并重启便携 exe；`npm start` 走源码 |
| 改了 Dart 不生效 | 重新 `flutter build windows --debug` 或 `flutter run` |
| 打包报 `ENOTEMPTY/EBUSY` | 角色窗还在运行，先关闭 `XinxuanPetChar` 再 `npm run pack` |
| 换机器 Flutter 找不到 | 设 `FLUTTER_BIN` 为 `flutter.bat` 完整路径，或把 Flutter 加入 PATH |
| 音乐面板只有内置 3 首 | 检查 `music-sources.json` 路径是否存在；打包版需确认 `resources/app/music-library.js` 存在，旧包缺该模块时重新 `npm run pack` |
| 感觉音乐偏小/发闷 | 先把音乐面板音量拉到 100%；当前 WebAudio 分析器不改变音色。若仍异常，用同一首文件在系统播放器 A/B，并检查蓝牙/空间音效/音源码率 |

---

## 7. 自检

提交或排查前可运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\check.ps1
```

包含 Python 编译、Electron JS 语法、`flutter analyze`（`-SkipFlutter` 可跳过）。

---

## 8. 许可与分发提醒

- `redgirl.vrm` 等模型可能为**个人非商用、禁止修改/再分发**许可；公开源码包、作业运行包或商用发布前必须替换为授权清晰的模型，并不要携带 `data/`、`.env.local`、`node_modules/`、构建产物与 `.git/`。
- 本项目仅用于个人学习与比赛演示。

---

## 9. 运行包专用：模型准备与数据库恢复

对外分发的源码包**不含任何 `.vrm` 模型**（许可限制），首次运行前需自备模型；数据库以 SQL 导出形式随包提供。

### 9.1 准备角色模型（必需，二选一）

- **方式 A：VRoid Studio 免费导出（推荐）**
  1. 从官网 <https://vroid.com/studio> 下载安装 VRoid Studio（免费）；
  2. 新建或打开示例角色，导出为 **VRM 1.0**；
  3. 将导出的文件放到 `pet_char/assets/vrm/xuanbao.vrm`（`models.json` 默认指向该文件名）。
- **方式 B：任意自有授权 VRM**
  1. 把模型放到 `pet_char/assets/vrm/` 下任意文件名，并同步修改 `pet_char/assets/vrm/models.json` 的 `defaultModel` 与 `models` 列表；
  2. 或先按方式 A 启动，再在角色窗 ☰ → 形象选择 中导入 `.vrm` 热切换。

> 没有模型文件时角色窗会启动失败或空白，这是预期行为，不是代码故障。

### 9.2 恢复数据库（可选）

运行包 `数据库备份/` 内是真实运行库的完整 SQL 导出：

| 文件 | 内容 | 不恢复的后果 |
|---|---|---|
| `pet_db.sql` | 对话、记忆、情绪、设置等全部业务数据 | 首次启动自动建空库，功能正常但无历史数据 |
| `vectors_db.sql` | 记忆向量索引 | 自动重建，首次启动会对记忆重新嵌入 |

恢复方法（在项目根目录，先建 `data/` 目录，且后端未运行）：

```powershell
New-Item -ItemType Directory -Force -Path data | Out-Null
core\.venv\Scripts\python.exe -c "import sqlite3; con=sqlite3.connect('data/pet.db'); con.executescript(open(r'数据库备份\pet_db.sql',encoding='utf-8').read()); con.commit(); con.close()"
core\.venv\Scripts\python.exe -c "import sqlite3; con=sqlite3.connect('data/vectors.db'); con.executescript(open(r'数据库备份\vectors_db.sql',encoding='utf-8').read()); con.commit(); con.close()"
```

> 路径按 SQL 文件实际位置调整；恢复后再启动后端。
