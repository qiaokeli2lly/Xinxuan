"""FastAPI 应用入口：lifespan 初始化、路由注册、中间件与异常处理。"""

import os

# 屏蔽 HuggingFace / Transformers 的联网检测（embedder 离线加载，无网也能启动）
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import asyncio
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

# 项目内导入统一为绝对导入：core 必须在 sys.path 上
# （启动方式：cd core && uvicorn main:app；自测：core/tests 下脚本自举 sys.path）
from config import settings
import db
from services import chat_service
from motion.fallback_rules import build_model_profile, capability_state, load_profiles
from routers import save_router, memory_router, chat_router, misc_router, vision_router, media_router, tts_router, system_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not settings.deepseek_api_key:
        raise RuntimeError(
            '缺少 DEEPSEEK_API_KEY，请执行：setx DEEPSEEK_API_KEY "sk-..." 后重开终端'
        )
    db.init_db()
    # 每日首次启动在后台做一次数据库一致性备份（失败只告警，不阻断启动）
    from integrations.backup_service import maybe_daily_backup
    # 所有后台任务都登记在这里：关闭时统一取消并等它们收尾，不留悬空任务
    background_tasks: list[asyncio.Task] = [
        asyncio.create_task(asyncio.to_thread(maybe_daily_backup)),
    ]
    # 参数能力清单（静态真相源）：启动即读一次，缺失会在启动日志里 WARN + 计数
    load_profiles()
    # 启动时确定一次参数能力：体检失败会进入"全支持降级模式"，日志与 /state 都能看见
    build_model_profile()
    print(f"[startup] 动作参数能力: {capability_state()}")
    # 崩溃恢复：上次进程可能停在 ingesting，启动时复位为 idle
    chat_service.reset_brain_state()
    # ---------- 冷启动默认存档 ----------
    try:
        chat_service._ensure_default_save()
    except Exception as e:
        print(f"[warn] 冷启动存档逻辑失败（不阻断启动）: {e}")
    from services.scheduler import init_scheduler, shutdown_scheduler
    init_scheduler()
    # 桌面情境感知：后台采样前台窗口/空闲时间，纯本机内存，失败不影响启动
    try:
        if settings.context_enabled and settings.context_level != "off":
            from integrations.context_awareness import monitor as context_monitor
            context_monitor.start(level=settings.context_level)
            print(f"[startup] 桌面情境感知已开启（level={settings.context_level}）")
    except Exception as e:
        print(f"[warn] 情境感知启动失败（不影响启动）: {e}")
    # 启动补跑：后台检查昨天是否需要补摘要，不阻塞 /chat
    background_tasks.append(asyncio.create_task(_startup_catchup()))
    # 耗时重活全部移到后台，绝不阻塞启动 accept 请求：
    #   - Live2D 模型扫描（os.walk 17 个模型）
    #   - embedder 预热（bge 模型懒加载，预热后第一次聊天不再 +3 秒）
    background_tasks.append(asyncio.create_task(_startup_background_work()))
    # WAL 低频检查点：防止长跑后 wal 文件膨胀（每 5 分钟 TRUNCATE 一次）
    background_tasks.append(asyncio.create_task(_wal_checkpoint_loop()))
    try:
        yield
    finally:
        for task in background_tasks:
            task.cancel()
        await asyncio.gather(*background_tasks, return_exceptions=True)
        shutdown_scheduler()


# WAL 检查点间隔（秒）
WAL_CHECKPOINT_INTERVAL = 300


async def _wal_checkpoint_loop():
    """低频把 WAL 落主库并截断；失败只告警，不影响服务。"""
    while True:
        await asyncio.sleep(WAL_CHECKPOINT_INTERVAL)
        try:
            await asyncio.to_thread(db.wal_checkpoint, "TRUNCATE")
        except Exception as e:
            print(f"[warn] WAL 检查点失败: {e}")


async def _startup_background_work():
    """启动后的后台重活：embedder 预热，互不阻塞、失败不影响服务。"""
    import embedder
    try:
        await asyncio.to_thread(embedder.encode, "预热")
        print("[startup] embedder 预热完成，第一次聊天不再背模型加载")
    except Exception as e:
        print(f"[warn] embedder 预热失败（不影响启动，首次聊天时懒加载）: {e}")


async def _startup_catchup():
    from datetime import date, timedelta
    from services.last_summary import get_last_summary_date, set_last_summary_date
    from services.summarizer import summarize_date
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    last = get_last_summary_date()
    if last is None or last < yesterday:
        # 有缺口，从 last 的次日补到昨天（最多补 7 天，防止首次启动扫全历史）
        start = (date.fromisoformat(last) + timedelta(days=1)
                 if last else date.today() - timedelta(days=7))
        end = date.fromisoformat(yesterday)
        d = start
        while d <= end:
            # P1-1：summarize_date 已改 async（内部 httpx.AsyncClient），
            # 这里直接 await，不再用同步调用阻塞事件循环。
            await summarize_date(d.isoformat())
            set_last_summary_date(d.isoformat())
            d += timedelta(days=1)


app = FastAPI(
    lifespan=lifespan,
    title="Xinxuan Pet Agent API",
    version="0.10.0",
    description="桌面宠物 Agent 后端 API。前端通过 HTTP 调用，不依赖 Python 环境。",
)

# CORS：默认只允许本机页面与 Electron 自定义协议；需要局域网调试时设 CORS_ALLOW_ALL=1。
# 显式不放行 "null" 来源：沙箱 iframe / data: / file: 页面的 Origin 都是 null，不能当成本机可信。
_ALLOWED_ORIGIN_PATTERN = r"^(https?://(127\.0\.0\.1|localhost)(:\d+)?|pet://[^\s/]+)$"
_ALLOWED_ORIGIN_RE = re.compile(_ALLOWED_ORIGIN_PATTERN)
_cors_allow_all = os.getenv("CORS_ALLOW_ALL", "").strip().lower() in ("1", "true", "yes")
if _cors_allow_all:
    # 放开来源（*）时按规范不能再带凭证，否则浏览器会直接拒绝这条响应
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=_ALLOWED_ORIGIN_PATTERN,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


# 本机 CSRF 防护：服务只监听 127.0.0.1，但任意网页都能用 fetch 向 127.0.0.1 发"简单请求"。
# 浏览器的跨站请求一定会带 Origin（页面脚本改不了），这里按来源白名单拦状态变更请求；
# 没有 Origin 的客户端（curl / Flutter / Electron 主进程）不是浏览器跨站场景，放行。
_STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@app.middleware("http")
async def csrf_origin_guard(request: Request, call_next):
    if request.method in _STATE_CHANGING_METHODS:
        origin = request.headers.get("origin")
        if origin is not None and not _ALLOWED_ORIGIN_RE.fullmatch(origin):
            return JSONResponse(
                status_code=403,
                content={"error": "forbidden_origin",
                         "detail": "拒绝来自非本机页面的请求"},
            )
        # 无 Origin 但被浏览器标成跨站（沙箱 iframe 的 null 来源、表单直发等）同样拒绝
        if origin is None and request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse(
                status_code=403,
                content={"error": "forbidden_origin",
                         "detail": "拒绝来自跨站页面的请求"},
            )
    return await call_next(request)

# Host 白名单：防 DNS rebinding（恶意网页把域名解析到 127.0.0.1 时 Host 不匹配）。
# 中间件后添加 => 位于更外层，先于 CORS/路由拒绝非法 Host。
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["127.0.0.1", "localhost", "testserver"],
    www_redirect=False,
)

# 只暴露表情包目录，避免把 data/ 下的 pet.db、vectors.db 等私人数据一起挂到 HTTP。
# 前端路径仍是 /static/stickers/xxx.png。
for _static_dir in (
    os.path.join(settings.pet_data_dir, "stickers"),
    os.path.join(settings.pet_data_dir, "media"),
    os.path.join(settings.pet_data_dir, "media", "stickers"),
    os.path.join(settings.pet_data_dir, "media", "images"),
    os.path.join(settings.pet_data_dir, "tts"),
):
    os.makedirs(_static_dir, exist_ok=True)

app.mount(
    "/static/stickers",
    StaticFiles(directory=os.path.join(settings.pet_data_dir, "stickers")),
    name="stickers",
)
app.mount(
    "/static/media",
    StaticFiles(directory=os.path.join(settings.pet_data_dir, "media")),
    name="media",
)
app.mount(
    "/static/tts",
    StaticFiles(directory=os.path.join(settings.pet_data_dir, "tts")),
    name="tts",
)

# 音色工坊等内置网页（随源码发布，不含用户数据）。
_STUDIO_DIR = os.path.join(os.path.dirname(__file__), "static")
os.makedirs(_STUDIO_DIR, exist_ok=True)
app.mount("/studio", StaticFiles(directory=_STUDIO_DIR), name="studio")


@app.exception_handler(HTTPException)
async def http_exc_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": "http_error", "detail": exc.detail,
                 "code": str(exc.status_code)},
    )


@app.exception_handler(ValueError)
async def value_exc_handler(request: Request, exc: ValueError):
    return JSONResponse(
        status_code=400,
        content={"error": "validation_error", "detail": str(exc),
                 "code": "400"},
    )


# 路由未匹配的 404 抛的是 Starlette HTTPException，需一并接管
app.add_exception_handler(StarletteHTTPException, http_exc_handler)

# 挂载各模块路由（路径与原 main.py 完全一致）
app.include_router(save_router.router)
app.include_router(memory_router.router)
app.include_router(chat_router.router)
app.include_router(misc_router.router)
app.include_router(vision_router.router)
app.include_router(media_router.router)
app.include_router(tts_router.router)
app.include_router(system_router.router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=settings.pet_core_port)
