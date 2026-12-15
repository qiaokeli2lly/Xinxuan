# Xinxuan Pet · 赛博桌面具身智能体

一个 Windows 桌面宠物 Agent：Live2D 角色常驻桌面，背后是 FastAPI 驱动的对话、情绪与动作系统。不是"套壳聊天框"——对话之外，角色有自己的情绪状态、记忆检索和可执行的动作库。

![Live2D 桌面形象](docs/screenshots/live2d.png)

![网页原型](docs/screenshots/prototype.png)

## 功能亮点

| 模块 | 做了什么 |
|---|---|
| 对话 | 流式输出（SSE），有界队列做背压，弱网下不丢消息；多轮上下文自动压缩 |
| 情绪 | OCC 认知模型 + PAD 三维情绪空间，根据用户发言实时更新角色情绪与好感度 |
| 动作 | 语义意图 → 参数图纸 → 校验落库 → 引擎合成关键帧时间轴 → 前端播放 |
| 记忆 | 短期上下文 + 长期摘要（SQLite），支持向量库（Qdrant / simplevecdb）语义召回 |
| 桌面交互 | Flutter 透明无边框窗口、滚轮缩放、拖拽导入 txt、聊天抽屉布局 |
| 高可用 | 大模型调用超时熔断、降级返回、异步非阻塞，单点故障不影响主链路 |

## 系统架构

```mermaid
flowchart LR
    A[Flutter 桌面端] -->|HTTP / SSE| B[FastAPI 网关]
    B --> C[chat_service 对话编排]
    C --> D[psyche_engine 心理引擎]
    C --> E[记忆检索 context]
    C --> F[action_service 动作编排]
    F --> G[motion.engine 关键帧合成]
    C --> H[DeepSeek API]
    E --> I[(SQLite / 向量库)]
    F --> J[(动作库 + 模型参数清单)]
    A --> K[Live2D WebView]
    G -->|action_timeline| A
```

## 技术栈

- **后端**：Python 3.10、FastAPI、Pydantic v2、httpx（AsyncClient）、APScheduler
- **前端**：Flutter（Windows 桌面）、Live2D Cubism SDK
- **数据**：SQLite（WAL 模式）、sentence-transformers（bge-small-zh）、Qdrant / simplevecdb
- **模型**：DeepSeek Chat API（可切换本地 Ollama）

## 目录结构

```
core/                 后端
├── routers/          接口层（chat / memory / action / save / misc）
├── services/         业务编排（对话、动作、记忆）
├── motion/           动作引擎：语义标准、参数探测、合成、降级规则
├── engines/          预留能力引擎
├── psyche_engine.py  OCC + PAD 情绪计算
├── embedder.py       向量化（本地缓存 bge 模型）
├── db.py             SQLite 数据访问
└── main.py           应用入口与生命周期
shell/                Flutter 桌面端
├── lib/pet_window.dart   主窗口：Live2D、聊天、拖拽、滚轮交互
└── assets/live2d/        Live2D 模型资源（不入库，见下）
docs/screenshots/     项目截图
```

## 快速开始

### 后端

```bash
cd core
python -m venv .venv
.venv\Scripts\activate            # Windows
pip install -r requirements.txt
set DEEPSEEK_API_KEY=sk-xxxx      # 必须；也可写入 core/.env.local
python -m uvicorn main:app --host 127.0.0.1 --port 8010
```

启动后：

- 接口文档：http://127.0.0.1:8010/docs
- 状态查询：`GET /state`
- 对话示例：

```bash
curl -X POST http://127.0.0.1:8010/chat \
  -H "Content-Type: application/json" \
  -d "{\"message\":\"你好\"}"
```

### 前端

```bash
cd shell
flutter pub get
flutter run -d windows
```

> Live2D 模型资源（约 169MB）和运行期数据（数据库、头像、贴纸）未纳入仓库，需自行放到 `shell/assets/live2d/` 与 `data/`。

## 主要接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/chat` | 单轮对话，返回回复、情绪、动作时间轴 |
| POST | `/chat/stream` | SSE 流式对话 |
| GET | `/state` | 角色状态（情绪、好感度、策略） |
| GET/POST | `/memory/*` | 记忆状态、检索、导入、写入 |
| GET/POST | `/action/*` | 自定义动作的查询与保存 |
| GET/POST | `/save/*` | 多存档的创建、切换、更新 |
| GET | `/avatar/{emotion}` | 按情绪取角色形象 |

## 工程实践

- **动作管线**：Pydantic v2 严格模式校验 + `motion_id` 白名单，非法图纸直接拦截并记录结构化日志，不落库
- **参数能力对齐**：模型参数以静态清单为唯一真相源，缺失参数由本地规则确定性补轨，不交给大模型"猜"
- **流式稳定性**：生产者-消费者队列 + 心跳保活 + 断开时非阻塞投递，修复弱网下的死锁
- **并发写入**：SQLite 使用 `BEGIN IMMEDIATE`，配合低频 WAL checkpoint
- **测试**：`core/test_*.py` 覆盖动作链路、情绪契约、数据库并发、非阻塞调用等关键路径

## 说明

本项目为个人独立开发，模型资源与用户数据均不入库。如需复现，请自行准备 Live2D 模型与 `DEEPSEEK_API_KEY`。
