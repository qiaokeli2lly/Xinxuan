import asyncio
import sys

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

try:
    from . import db
    from . import last_summary
    from . import local_llm
    from .summarizer import summarize_date
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db
    import last_summary
    import local_llm
    from summarizer import summarize_date

_scheduler: AsyncIOScheduler | None = None

# 上下文归档阈值：会话消息超过 50 条时触发，保留最近 20 条不归档
ARCHIVE_THRESHOLD = 50
ARCHIVE_KEEP_RECENT = 20

_ARCHIVE_PROMPT = (
    "你是对话压缩器。请把下面的早期对话压缩成一段约 100 字的中文长期摘要。\n"
    "只保留对后续对话有用的事实：用户偏好、重要事件、双方约定、人物关系与情绪变化。\n"
    "不要编造，不要分点，不要加前缀，直接输出摘要正文。"
)


def init_scheduler() -> AsyncIOScheduler:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return _scheduler
    _scheduler = AsyncIOScheduler()
    _scheduler.add_job(
        run_daily_summary_job,
        CronTrigger(hour=9, minute=0),
        id="daily_summary",
        replace_existing=True,
    )
    _scheduler.start()
    return _scheduler


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=True)
    _scheduler = None


async def run_daily_summary_job() -> None:
    """每日摘要 job：捕获异常不抛出，避免调度器停触发。"""
    try:
        # P1-1：summarize_date 已改 async（内部 httpx.AsyncClient），直接 await。
        result = await summarize_date(None)
        last_summary.set_last_summary_date(result["date"])
        print(f"[scheduler] 每日摘要完成: {result}", file=sys.stderr)
    except Exception as e:
        print(f"[scheduler] 每日摘要失败: {e}", file=sys.stderr)


# ---------------- 上下文归档（后台静默摘要） ----------------

async def _summarize_transcript(transcript: str) -> str:
    """优先本地 Ollama，失败降级到云端便宜模型；都不可用返回空串。"""
    messages = [
        {"role": "system", "content": _ARCHIVE_PROMPT},
        {"role": "user", "content": transcript},
    ]
    try:
        text = await local_llm.call_ollama(messages, temperature=0.3)
    except Exception as e:
        print(f"[context_guard] Ollama 摘要失败: {e}", file=sys.stderr)
        text = ""
    if not text:
        try:
            text = await local_llm.call_deepseek_fallback(
                messages, temperature=0.3)
        except Exception as e:
            print(f"[context_guard] 云端摘要失败: {e}", file=sys.stderr)
            text = ""
    return (text or "").strip()


async def archive_session_messages(session_id: str,
                                   threshold: int = ARCHIVE_THRESHOLD,
                                   keep_recent: int = ARCHIVE_KEEP_RECENT) -> None:
    """对话结束后后台执行：消息过多时把最老的一批压成长期摘要并归档。

    流程：统计消息数 → 超过阈值则总结最老的未归档消息 → 摘要写入 memories
    与 system_summary 消息 → 原文标记 is_archived=1。
    任何失败都只打印日志，绝不影响前台聊天。
    """
    try:
        total = await asyncio.to_thread(db.count_messages, session_id)
        if total <= threshold:
            return

        history = await asyncio.to_thread(
            db.list_messages, session_id, limit=100000, order="asc",
            include_archived=False)
        pending = [m for m in history
                   if m.get("role") in ("user", "assistant")]
        if len(pending) <= keep_recent:
            return

        old_messages = pending[:-keep_recent]
        transcript = "\n".join(
            f"{m['role']}: {m['content']}" for m in old_messages)
        # 二次保护：单次摘要输入不超过约 12000 字符
        transcript = transcript[-12000:]

        summary = await _summarize_transcript(transcript)
        if not summary:
            print(f"[context_guard] 摘要模型不可用，session={session_id} 暂不归档",
                  file=sys.stderr)
            return

        await asyncio.to_thread(
            db.add_memory, summary, session_id,
            tag="context_archive", source="summary")
        await asyncio.to_thread(
            db.add_message, session_id, "system_summary",
            f"【长期摘要】{summary}",
            refs={"archived_message_ids":
                  [m["message_id"] for m in old_messages]})
        archived = await asyncio.to_thread(
            db.archive_messages, [m["message_id"] for m in old_messages])
        print(f"[context_guard] session={session_id} 归档 {archived} 条消息，"
              f"摘要 {len(summary)} 字", file=sys.stderr)
    except Exception as e:
        print(f"[context_guard] 归档失败（已忽略）: {e}", file=sys.stderr)
