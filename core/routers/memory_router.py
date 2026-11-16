"""记忆相关路由：导入 / 状态 / 台账 / 写入 / 删除。"""

from __future__ import annotations

import json

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel

try:
    from .. import db, conflict, vector_store, universal_parser
    from ..services import memory_service
    from ..services.chat_service import BRAIN_IDLE
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db
    import conflict
    import vector_store
    import universal_parser
    from services import memory_service
    from services.chat_service import BRAIN_IDLE

router = APIRouter()


class MemoryWriteRequest(BaseModel):
    content: str
    session_id: str | None = None
    source: str = "user_explicit"
    conflict_type: str | None = None
    conflict_reason: str = ""


class DeleteRequest(BaseModel):
    confirm: bool = False
    reason: str = ""


@router.get("/memory/status")
def memory_import_status():
    """前端进度条轮询：当前是否正在后台导入记忆。"""
    flag = (db.get_app_state("is_importing", "false") or "").lower()
    importing = flag in ("1", "true", "yes", "on")
    return {
        "is_importing": importing,
        "progress": "正在提取中..." if importing else "",
        "brain_state": db.get_app_state("agent_brain_state", BRAIN_IDLE),
        "hint": db.get_app_state("agent_brain_hint", "") or "",
    }


@router.get("/memory/ledger")
def memory_import_ledger(limit: int = 100):
    """记忆档案馆：按时间倒序返回历史导入记录及其影响。"""
    items = []
    for row in db.list_memory_ledger(limit=max(1, min(limit, 500))):
        try:
            impact = json.loads(row.get("changes_json") or "[]")
        except (json.JSONDecodeError, TypeError):
            impact = []
        items.append({
            "id": row.get("ledger_id"),
            "file_name": row.get("file_name") or "",
            "import_type": row.get("import_type") or "",
            "origin_tag": row.get("origin_tag") or "",
            "created_at": row.get("create_time") or "",
            "impact_json": impact,
        })
    return {"items": items}


@router.post("/memory/import")
async def memory_import(req: memory_service.MemoryImportRequest,
                        background_tasks: BackgroundTasks):
    """导入外部聊天记录：解析 → 脱敏 →（可选摘要）→ 后台注入。

    type 三种：
      - file：     单个聊天记录文件路径 (.json/.txt/.md)
      - folder：   一个文件夹路径，跳过 user 目录，只解析 conversation 子目录下的对话文件
      - clipboard：用户直接贴进来的纯文本
    """
    import os

    # === 绝对详细的入口日志 ===
    print(f"[/memory/import] === 收到请求 ===")
    print(f"  type        = {req.type!r}")
    print(f"  import_type = {req.import_type!r}")
    print(f"  mode        = {req.mode!r}")
    print(f"  content 原始值 = {req.content!r}")
    print(f"  content 长度   = {len(req.content)}")

    if req.type not in ("file", "clipboard", "folder"):
        raise HTTPException(400, f"type 仅支持 file / clipboard / folder，"
                            f"收到: {req.type!r}")
    if req.mode not in ("full", "summary"):
        raise HTTPException(400, f"mode 仅支持 full / summary，收到: {req.mode!r}")
    if req.import_type not in memory_service._VALID_IMPORT_TYPES:
        raise HTTPException(400, f"import_type 仅支持 "
                            f"{sorted(memory_service._VALID_IMPORT_TYPES)}，收到: {req.import_type!r}")
    if not req.content.strip():
        raise HTTPException(400, "content 不能为空字符串")

    content = req.content.strip()

    # === 路径专用清洗：去掉前后可能的双引号/单引号 ===
    if req.type in ("file", "folder"):
        if (content.startswith('"') and content.endswith('"')) or \
           (content.startswith("'") and content.endswith("'")):
            content = content[1:-1].strip()
            print(f"[/memory/import] 去掉引号后路径: {content!r}")

        content = content.replace("\\", os.sep).replace("/", os.sep)

    if req.type == "file":
        print(f"[/memory/import] 检查文件路径: {content!r}")
        if not os.path.isfile(content):
            raise HTTPException(
                404, f"文件不存在或不是文件：{content}\n"
                     f"请确认路径正确（注意：这是在后端运行环境的文件系统，"
                     f"如果前后端不在同一台机器，需要用绝对路径）")
        try:
            text = memory_service._clean_history_text(content)
        except Exception as e:
            import traceback
            traceback.print_exc()
            raise HTTPException(400, f"文件解析失败：{e}")
    elif req.type == "folder":
        print(f"[/memory/import] 检查目录路径: {content!r}")
        if not os.path.isdir(content):
            raise HTTPException(
                404, f"目录不存在或不是目录：{content}\n"
                     f"请确认路径正确（注意：这是在后端运行环境的文件系统）")
        try:
            text = universal_parser.parse_directory(content)
        except Exception as e:
            import traceback
            traceback.print_exc()
            raise HTTPException(400, f"目录解析失败：{e}")
    else:  # clipboard
        blacklist = universal_parser.load_blacklist()
        text = universal_parser.sanitize(content, blacklist)[0]

    if not text.strip():
        raise HTTPException(
            400, "未从内容中解析出有效文本。"
                 "可能原因：文件是空的、格式完全不支持、"
                 "或者 conversation 目录下根本没有 .json/.txt/.md 文件。"
                 "请检查后端控制台的 [严重警告] 日志。")

    # 原始文件名写入 memory_ledger，档案馆里展示用户熟悉的文件名
    source_name = (os.path.basename(content)
                   if req.type in ("file", "folder") else "剪贴板导入")
    sid = memory_service._current_session_id()
    memory_service._mark_brain_ingesting()
    background_tasks.add_task(memory_service.run_memory_import, text, req.mode, sid,
                              req.import_type, source_name)
    origin_label = {"user_history": "用户画像", "agent_lore": "角色人设",
                    "knowledge": "知识库"}.get(req.import_type, "记忆")
    print(f"[/memory/import] ✅ 成功，后台正在提取{origin_label}... "
          f"(最终文本长度 {len(text)} chars)")
    return {"status": "success",
            "message": f"后台正在提取{origin_label}...",
            "mode": req.mode, "import_type": req.import_type}


@router.post("/memory/write")
def memory_write(req: MemoryWriteRequest):
    return conflict.write_memory_with_conflict_check(
        content=req.content,
        session_id=req.session_id,
        source=req.source,
        conflict_type=req.conflict_type,
        conflict_reason=req.conflict_reason,
    )


@router.post("/memory/{memory_id}/delete")
def memory_delete(memory_id: str, req: DeleteRequest):
    try:
        return db.delete_memory(memory_id, confirm=req.confirm,
                                reason=req.reason)
    except ValueError as e:
        raise HTTPException(400, detail=str(e))
