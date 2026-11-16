"""杂项路由：状态 / 模型 / 摘要 / 档案 / 头像 / 小说注入。

这些路由不属于 chat/memory/save/action 四类核心，统一放在这里。
"""

from __future__ import annotations

import asyncio
import base64
import os
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

try:
    from .. import db, context, novel_injector, scan_models, vector_store
    from ..config import settings
    from ..motion.fallback_rules import capability_state
    from ..services import memory_service
    from ..services.chat_service import emotion_from_pad, get_state_panel
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db
    import context
    import novel_injector
    import scan_models
    import vector_store
    from config import settings
    from motion.fallback_rules import capability_state
    from services import memory_service
    from services.chat_service import emotion_from_pad, get_state_panel

router = APIRouter()


class DeleteRequest(BaseModel):
    confirm: bool = False
    reason: str = ""


class NovelInjectRequest(BaseModel):
    novel_path: str
    source_work: str
    character: str


class NovelSwitchRequest(BaseModel):
    source_work: str | None = None
    character: str | None = None


@router.post("/novel/upload")
async def novel_upload(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    book_name: str = Form(""),
    character: str = Form(""),
):
    """接收拖拽上传的文本文件，保存后交给 LangGraph 管线后台注入。"""
    from datetime import datetime

    if not file.filename:
        raise HTTPException(400, "缺少文件名")

    raw = await file.read()
    if not raw:
        raise HTTPException(400, "文件内容为空")
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(413, "文件过大（上限 20MB）")

    upload_dir = memory_service._uploads_dir()
    upload_dir.mkdir(parents=True, exist_ok=True)

    safe_name = Path(file.filename).name
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = upload_dir / f"{stamp}_{safe_name}"
    dest.write_bytes(raw)

    book = book_name.strip() or Path(safe_name).stem
    role = character.strip() or book

    sid = memory_service._current_session_id()
    memory_service._mark_brain_ingesting()
    background_tasks.add_task(memory_service.run_inject_task, str(dest), book,
                              role, sid, "agent_lore", safe_name)

    return {
        "status": "success",
        "message": "正在后台提取记忆...",
        "file": str(dest),
        "book_name": book,
        "character": role,
    }


@router.get("/state")
def get_state():
    """调试用：返回人格基线与动态状态的全部数值。"""
    state = db.get_agent_state()
    return {
        "personality": db.get_personality(),
        "agent_state": state,
        "emotion": emotion_from_pad(state),
        # 参数能力可观测性：体检失败会进入全支持降级模式，这里必须能看见
        "motion_capability": capability_state(),
    }


@router.get("/state/panel")
def state_panel():
    """桌面面板：聚合角色状态 + 用户画像，一次返回。"""
    return get_state_panel()


@router.get("/models/scan")
def scan_live2d_models():
    return scan_models.run_scan()


@router.get("/models/list")
def list_live2d_models():
    result = scan_models.run_scan()
    cfg = scan_models.load_config()
    models = [m for m in cfg.get("models", [])
              if scan_models.model_exists(m.get("path"))]
    return {"models": models,
            "active_model": cfg.get("active_model", ""),
            "scan": result}


@router.get("/summary/list")
def summary_list(session_id: str | None = None, limit: int = 20):
    return {"items": db.list_summary_messages(session_id=session_id,
                                              limit=limit)}


@router.get("/summary/{message_id}")
def summary_detail(message_id: str):
    msg = db.get_message_by_id(message_id)
    if msg is None or msg["role"] != "system_summary":
        raise HTTPException(404, "summary 不存在")
    refs = msg["refs"] if isinstance(msg["refs"], dict) else {}
    source_messages = []
    for mid in refs.get("source_message_ids", []):
        m = db.get_message_by_id(mid)
        if m is not None:
            source_messages.append({
                "message_id": m["message_id"],
                "role": m["role"],
                "content": m["content"],
                "create_time": m["create_time"],
            })
    summary_memories = []
    for mid in refs.get("memory_ids", []):
        mem = db.get_memory(mid)
        if mem is not None:
            summary_memories.append({
                "memory_id": mem["memory_id"],
                "content": mem["content"],
                "is_valid": mem["is_valid"],
                "create_time": mem["create_time"],
            })
    return {
        "message_id": msg["message_id"],
        "session_id": msg["session_id"],
        "content": msg["content"],
        "create_time": msg["create_time"],
        "refs": refs,
        "source_messages": source_messages,
        "summary_memories": summary_memories,
    }


@router.post("/summary/{message_id}/invalidate")
def summary_invalidate(message_id: str):
    msg = db.get_message_by_id(message_id)
    if msg is None or msg["role"] != "system_summary":
        raise HTTPException(404, "summary 不存在")
    refs = msg["refs"] if isinstance(msg["refs"], dict) else {}
    n = 0
    for mid in refs.get("memory_ids", []):
        db.invalidate_memory(mid)
        vector_store.remove_from_index(mid)
        n += 1
    return {"invalidated_count": n}


@router.post("/profile/{fact_id}/delete")
def profile_delete(fact_id: str, req: DeleteRequest):
    try:
        return db.delete_profile_fact(fact_id, confirm=req.confirm,
                                      reason=req.reason)
    except ValueError as e:
        raise HTTPException(400, detail=str(e))


@router.get("/audit/list")
def audit_list(target_type: str | None = None, limit: int = 50):
    return {"items": db.list_audit(target_type=target_type, limit=limit)}


@router.get("/avatar/list")
def avatar_list():
    return {"items": db.list_avatars()}


@router.get("/avatar/{emotion_tag}")
def avatar_by_emotion(emotion_tag: str):
    avatar = db.get_avatar_by_emotion(emotion_tag)
    if avatar is None:
        raise HTTPException(404, "avatar 不存在")
    image_path = os.path.join(settings.pet_data_dir, avatar["image_path"])
    if not os.path.exists(image_path):
        raise HTTPException(404, "avatar 文件不存在")
    with open(image_path, "rb") as f:
        image_b64 = base64.b64encode(f.read()).decode()
    return {
        "avatar_id": avatar["avatar_id"],
        "emotion_tag": avatar["emotion_tag"],
        "image_base64": image_b64,
        "version": avatar["version"],
    }


@router.post("/novel/inject")
async def novel_inject(req: NovelInjectRequest):
    """后台启动 LangGraph 管线，把小说记忆注入 Qdrant。"""
    if not os.path.exists(req.novel_path):
        raise HTTPException(404, detail=f"小说文件不存在：{req.novel_path}")
    asyncio.create_task(
        novel_injector.inject_novel(
            req.novel_path, req.source_work, req.character)
    )
    return {
        "ok": True,
        "message": "注入任务已启动，正在后台处理。",
        "source_work": req.source_work,
        "character": req.character,
    }


@router.post("/novel/switch")
def novel_switch(req: NovelSwitchRequest):
    """切换当前记忆焦点；source_work 为空则关闭小说记忆。"""
    context.set_active_novel(req.source_work, req.character)
    if req.source_work:
        return {
            "ok": True,
            "active": True,
            "source_work": req.source_work,
            "character": req.character or "",
        }
    return {"ok": True, "active": False}
