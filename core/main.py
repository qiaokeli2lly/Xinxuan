import os

# 屏蔽 HuggingFace / Transformers 的联网检测（embedder 离线加载，无网也能启动）
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

# 项目内导入：包模式（python -m core.main）与脚本模式（cd core && uvicorn main:app）双兼容
try:
    from .config import settings
    from . import db
    from . import scan_models
    from .services import chat_service
    from .motion.fallback_rules import (
        build_model_profile, capability_state, load_profiles)
    from .routers import save_router, memory_router, chat_router, misc_router, \
        action_router
except ImportError:
    from config import settings
    import db
    import scan_models
    from services import chat_service
    from motion.fallback_rules import (
        build_model_profile, capability_state, load_profiles)
    from routers import save_router, memory_router, chat_router, misc_router, \
        action_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not settings.deepseek_api_key:
        raise RuntimeError(
            '缺少 DEEPSEEK_API_KEY，请执行：setx DEEPSEEK_API_KEY "sk-..." 后重开终端'
        )
    db.init_db()
    # 参数能力清单（静态真相源）：启动即读一次，缺失会在启动日志里 WARN + 计数
    load_profiles()
    # 启动时确定一次参数能力：体检失败会进入"全支持降级模式"，日志与 /state 都能看见
    build_model_profile()
    print(f"[startup] 动作参数能力: {capability_state()}")
    # 崩溃恢复：上次进程可能停在 ingesting，启动时复位为 idle
    chat_service._reset_brain_state()
    # ---------- 冷启动默认存档 ----------
    try:
        chat_service._ensure_default_save()
    except Exception as e:
        print(f"[warn] 冷启动存档逻辑失败（不阻断启动）: {e}")
    try:
        from .scheduler import init_scheduler, shutdown_scheduler
    except ImportError:
        from scheduler import init_scheduler, shutdown_scheduler
    init_scheduler()
    # 启动补跑：后台检查昨天是否需要补摘要，不阻塞 /chat
    asyncio.create_task(_startup_catchup())
    # 耗时重活全部移到后台，绝不阻塞启动 accept 请求：
    #   - Live2D 模型扫描（os.walk 17 个模型）
    #   - embedder 预热（bge 模型懒加载，预热后第一次聊天不再 +3 秒）
    asyncio.create_task(_startup_background_work())
    # WAL 低频检查点：防止长跑后 wal 文件膨胀（每 5 分钟 TRUNCATE 一次）
    wal_task = asyncio.create_task(_wal_checkpoint_loop())
    try:
        yield
    finally:
        wal_task.cancel()
        try:
            await wal_task
        except asyncio.CancelledError:
            pass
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
    """启动后的后台重活：模型扫描 + embedder 预热，互不阻塞、失败不影响服务。"""
    try:
        scan_models.sync_live2d_models()
    except Exception as e:
        print(f"[warn] Live2D 模型扫描失败（后台）: {e}")

    try:
        from . import embedder
    except ImportError:
        import embedder
    try:
        await asyncio.to_thread(embedder.encode, "预热")
        print("[startup] embedder 预热完成，第一次聊天不再背模型加载")
    except Exception as e:
        print(f"[warn] embedder 预热失败（不影响启动，首次聊天时懒加载）: {e}")


async def _startup_catchup():
    from datetime import date, timedelta
    try:
        from .last_summary import get_last_summary_date, set_last_summary_date
        from .summarizer import summarize_date
    except ImportError:
        from last_summary import get_last_summary_date, set_last_summary_date
        from summarizer import summarize_date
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

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 本地开发阶段放开，阶段十一收窄
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 静态资源（表情包等）由后端直接提供：/static/stickers/xxx.png
app.mount("/static", StaticFiles(directory=settings.pet_data_dir), name="static")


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
app.include_router(action_router.router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=settings.pet_core_port)
