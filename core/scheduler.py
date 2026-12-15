import asyncio
import re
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

# 上下文归档阈值：**未归档的 user/assistant 消息**超过 50 条才触发；
# 一次触发把最早的一批压成摘要，直到只剩最近 20 条未归档。
ARCHIVE_THRESHOLD = 50
ARCHIVE_KEEP_RECENT = 20
# 单批最多压缩 40 条，避免一次输入过长、摘要颗粒度太粗。
ARCHIVE_BATCH_SIZE = 40
# 单条消息进入摘要输入时的字符上限，40 条 × 300 字 ≈ 12000 字，控制成本。
ARCHIVE_ITEM_CHARS = 300

_ARCHIVE_PROMPT = (
    "下面是同一条会话里最早的一批对话，已按时间编号，每条形如 [3] user: ...\n"
    "请输出 1-5 条值得长期记住的摘要，每条独占一行，格式严格为：\n"
    "- 摘要内容 [3,7]\n"
    "规则：\n"
    "1. 每条摘要只能依据所标注编号的原文，不得推断、不得补充原文没有的信息。\n"
    "2. 只保留用户偏好、重要事实、双方约定、关系与情绪变化；寒暄、一次性玩笑、"
    "被后续消息纠正或推翻的说法不要记录。\n"
    "3. 用第三人称，每条 20-40 字，不加前缀，不写“摘要：”。\n"
    "4. 涉及名字/身份时，只记录最后确认的结论；不记录中间的错误自称，"
    "也不记录模型资源名、素材名这类技术细节。\n"
    "5. 没有值得长期记住的内容就留空，绝对不要硬写。\n"
)

# 模型资源名不属于角色记忆：即使模型写了，也不允许进入长期摘要。
_META_LINE_MARKERS = ("模型自带", "模型资源", "底层模型", "素材名", "资源名")

# 行格式：- 摘要正文 [3,7] / 1. 摘要正文【3，7】；允许连续多个引用组 [3,4][6,8]
_LINE_RE = re.compile(
    r"^(?:[-*•]|\d+[.、])\s*(.+?)((?:\s*[\[【][\d\s,，]+[\]】])+)\s*$"
)

# 同一 session 的归档串行化：/chat 与 /chat/stream 都会投递后台任务，
# 并发进来时不能让两个任务同时压缩同一段消息。
_archive_locks: dict[str, asyncio.Lock] = {}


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


def _number_messages(messages: list[dict]) -> tuple[str, dict[int, str]]:
    """把一批消息编号成 [1] user: ... 的形式，并给出行号 → message_id 映射。"""
    lines: list[str] = []
    index_map: dict[int, str] = {}
    for i, m in enumerate(messages, 1):
        index_map[i] = m["message_id"]
        content = (m.get("content") or "").replace("\n", " ").strip()
        if len(content) > ARCHIVE_ITEM_CHARS:
            content = content[:ARCHIVE_ITEM_CHARS] + "…"
        lines.append(f"[{i}] {m.get('role')}: {content}")
    return "\n".join(lines), index_map


def _parse_summary_lines(raw: str, index_map: dict[int, str]) -> list[dict]:
    """解析带引用编号的摘要行；没有合法引用的行直接丢弃。

    返回 [{"text": str, "source_message_ids": [mid, ...]}, ...]
    这是“摘要必须能指回原文”的硬约束：只要模型没给编号，就不落库。
    """
    items: list[dict] = []
    seen: set[str] = set()
    for raw_line in (raw or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = _LINE_RE.match(line)
        if not m:
            continue
        text = m.group(1).strip().strip("\"'")
        if len(text) < 4 or len(text) > 120:
            continue
        if any(marker in text for marker in _META_LINE_MARKERS):
            continue
        ids: list[str] = []
        for group in re.findall(r"[\[【]([\d\s,，]+)[\]】]", m.group(2)):
            for token in re.split(r"[,，\s]+", group):
                if not token.isdigit():
                    continue
                n = int(token)
                if n in index_map:
                    ids.append(index_map[n])
        # 去重但保持出现顺序
        ids = list(dict.fromkeys(ids))
        if not ids:
            continue
        if text in seen:
            continue
        seen.add(text)
        items.append({"text": text, "source_message_ids": ids})
        if len(items) >= 5:
            break
    return items


def _unarchived_dialogue(session_id: str) -> list[dict]:
    history = db.list_messages(
        session_id, limit=100000, order="asc", include_archived=False)
    return [m for m in history if m.get("role") in ("user", "assistant")]


async def archive_session_messages(session_id: str,
                                   threshold: int = ARCHIVE_THRESHOLD,
                                   keep_recent: int = ARCHIVE_KEEP_RECENT) -> None:
    """把过量的未归档对话压成“可溯源”的长期摘要。

    触发条件只看**未归档的 user/assistant 条数**，不看历史总数：
    这样超过阈值后不会每一轮都重复摘要（旧实现的核心 bug）。

    每条摘要末尾必须带来源编号，解析后写入 refs.line_sources；
    没有合法编号的摘要行一律丢弃，整批都不合法就放弃本次归档（不落假摘要）。
    """
    lock = _archive_locks.setdefault(session_id, asyncio.Lock())
    async with lock:
        try:
            while True:
                pending = await asyncio.to_thread(
                    _unarchived_dialogue, session_id)
                if len(pending) <= threshold:
                    return

                to_archive = len(pending) - keep_recent
                batch_size = min(ARCHIVE_BATCH_SIZE, to_archive)
                batch = pending[:batch_size]
                if not batch:
                    return

                transcript, index_map = _number_messages(batch)
                raw = await _summarize_transcript(transcript)
                items = _parse_summary_lines(raw, index_map)
                if not items:
                    print(
                        f"[context_guard] 摘要没有合法来源编号，放弃本次归档 "
                        f"session={session_id} batch={len(batch)}",
                        file=sys.stderr,
                    )
                    return

                memory_ids: list[str] = []
                for item in items:
                    mid = await asyncio.to_thread(
                        db.add_memory, item["text"], session_id,
                        "context_archive", "summary")
                    item["memory_id"] = mid
                    memory_ids.append(mid)

                ctx = f"（{batch[0]['create_time'][:10]} ~ {batch[-1]['create_time'][:10]}）"
                summary_message = (
                    f"【长期摘要】{ctx}\n"
                    + "\n".join(f"- {item['text']}" for item in items)
                )
                refs = {
                    "archived_message_ids": [m["message_id"] for m in batch],
                    "memory_ids": memory_ids,
                    # 逐条摘要 → 原文消息，UI/接口据此回溯
                    "line_sources": items,
                }
                await asyncio.to_thread(
                    db.add_message, session_id, "system_summary",
                    summary_message, refs)
                archived = await asyncio.to_thread(
                    db.archive_messages, [m["message_id"] for m in batch])
                print(
                    f"[context_guard] session={session_id} 归档 {archived} 条，"
                    f"摘要 {len(items)} 条（全部带来源编号）",
                    file=sys.stderr,
                )
        except Exception as e:
            # 任何失败都不影响前台聊天，也不留下“半截摘要”
            print(f"[context_guard] 归档失败（已忽略）: {e}", file=sys.stderr)