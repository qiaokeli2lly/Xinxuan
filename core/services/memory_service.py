"""记忆注入业务逻辑：LangGraph 管线调度、上传/解析/摘要、状态标记。

从 main.py 抽离，供 memory_router 与 chat 路由的 /注入 /切换 指令复用。
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

try:
    from .. import db, novel_injector, universal_parser, llm_provider
    from ..config import settings
    from .chat_service import _mark_brain_ingesting, _reset_brain_state
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db
    import novel_injector
    import universal_parser
    import llm_provider
    from config import settings
    from services.chat_service import _mark_brain_ingesting, _reset_brain_state


class MemoryImportRequest(BaseModel):
    type: str = "file"      # file | clipboard
    content: str            # 文件绝对路径 或 纯文本
    mode: str = "full"      # full | summary
    import_type: str = "agent_lore"  # user_history | agent_lore | knowledge


_VALID_IMPORT_TYPES = {"user_history", "agent_lore", "knowledge"}


async def run_inject_task(file_path: str, book_name: str, character: str,
                          session_id: str,
                          import_type: str = "agent_lore",
                          file_name: str | None = None) -> None:
    """后台任务：跑 LangGraph 注入管线，完成后把结果写回 messages 表。

    import_type 控制差异化行为：
      - user_history → memory_origin=user，更新 affinity
      - agent_lore   → memory_origin=agent，覆盖 personality
      - knowledge    → memory_origin=knowledge，不碰 SQLite
    任何失败都必须落一条消息，避免前端一直等不到通知。
    无论成功失败，finally 都会把内在状态复位为 idle 并通知用户。
    """
    try:
        await _run_inject_pipeline(
            file_path, book_name, character, session_id, import_type,
            file_name)
    finally:
        _reset_brain_state()
        db.add_message(
            session_id, "system_summary",
            "【系统】记忆消化完毕，感觉头脑清醒多了。")


async def _run_inject_pipeline(file_path: str, book_name: str, character: str,
                               session_id: str, import_type: str,
                               file_name: str | None = None) -> None:
    try:
        result = await novel_injector.inject_novel(
            file_path, book_name, character, import_type=import_type,
            file_name=file_name)
    except Exception as e:
        db.add_message(
            session_id, "system_summary",
            f"【系统】《{book_name}》记忆注入失败：{e}")
        return

    if not result.get("ok"):
        reason = result.get("error") or "未知错误"
        db.add_message(
            session_id, "system_summary",
            f"【系统】《{book_name}》记忆注入失败：{reason}")
        return

    origin_label = {"user_history": "用户画像", "agent_lore": "角色人设",
                    "knowledge": "知识库"}.get(import_type, "记忆")
    extra = ""
    if result.get("affinity") is not None:
        extra = f"（关系亲密度 {result['affinity']:.1f}）"
    db.add_message(
        session_id, "system_summary",
        f"【系统】《{book_name}》{origin_label}注入完成。"
        f"（片段 {result.get('chunks', 0)} 条，记忆 {result.get('extracted', 0)} 条）{extra}")


def _uploads_dir() -> Path:
    return Path(settings.pet_data_dir) / "uploads"


def _latest_upload() -> Path | None:
    """返回 data/uploads 下最新的 .txt 文件（按修改时间倒序）。"""
    d = _uploads_dir()
    if not d.is_dir():
        return None
    files = [f for f in d.glob("*.txt") if f.is_file()]
    if not files:
        return None
    return max(files, key=lambda f: f.stat().st_mtime)


def _current_session_id() -> str:
    """取最近一个会话用于写入后台结果；没有则新建。"""
    sessions = db.list_sessions(limit=1)
    if sessions:
        return sessions[0]["session_id"]
    return db.create_session("小说注入")


def _clean_history_text(path: str) -> str:
    """用 universal_parser 解析 + 脱敏，返回统一格式的对话文本。"""
    messages = universal_parser.parse_file(path)
    blacklist = universal_parser.load_blacklist()
    cleaned = []
    for role, text in messages:
        clean, _ = universal_parser.sanitize(text, blacklist)
        cleaned.append((role, clean))
    body, _ = universal_parser.build_output(cleaned)
    return body


async def _summarize_memory(text: str) -> str:
    """summary 模式：只保留摘要，不保留原文。"""
    excerpt = text[:12000]
    messages = [
        {"role": "system",
         "content": "你是记忆压缩器。把下面的聊天记录/文本压缩成不超过 600 字"
                    "的摘要，保留人物、事件、情绪与关键事实，不要编造，不要分行过多。"},
        {"role": "user", "content": excerpt},
    ]
    try:
        summary = await asyncio.wait_for(
            llm_provider.chat(messages), timeout=30.0)
    except asyncio.TimeoutError:
        print("[memory] 摘要大模型超时（30s），用原文前 2000 字兜底")
        return excerpt[:2000]
    summary = (summary or "").strip()
    return summary or excerpt[:2000]


async def run_memory_import(text: str, mode: str, session_id: str,
                            import_type: str = "agent_lore",
                            file_name: str = "") -> None:
    """后台任务：按 mode 处理文本后交给 LangGraph 注入管线。"""
    try:
        if mode == "summary":
            text = await _summarize_memory(text)
        upload_dir = _uploads_dir()
        upload_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = upload_dir / f"memory_{stamp}.txt"
        dest.write_text(text, encoding="utf-8")
    except Exception as e:
        _reset_brain_state()
        db.add_message(session_id, "system_summary",
                       f"【系统】导入失败：{e}")
        return
    # 复用现有注入任务：跑 LangGraph、写完成/失败通知
    origin_label = {"user_history": "用户画像", "agent_lore": "角色人设",
                    "knowledge": "知识库"}.get(import_type, "记忆")
    await run_inject_task(str(dest), f"外部{origin_label}", "主人",
                          session_id, import_type=import_type,
                          file_name=file_name or dest.name)
