import sys
from datetime import date, timedelta

import httpx

try:
    from . import db
    from .config import settings
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    from config import settings
    import db

_SUMMARY_PROMPT = (
    "下面是一个用户和桌面助手在某一天的对话记录。\n"
    "请输出 3-8 条独立短句，每条一行，不加编号，不加任何前缀。\n"
    "只保留值得长期记住的用户偏好、事实、边界、约定。\n"
    "丢弃寒暄和一次性信息。不确定的信息不要写。\n"
    "涉及名字时，只记录用户最终给助手起的名字；"
    "不要记录模型资源名、素材名这类技术细节。\n"
    "如果没有任何值得记住的内容，输出空。"
)


def _llm_summarize(text: str) -> str:
    """独立 httpx 调 DeepSeek，避免从 main 导入造成循环依赖。

   使用同步 httpx.Client 是 P1-1 阻塞源：最长 60s 的网络等待会卡死事件循环。
     → 已由 _llm_summarize_async 取代，本函数保留仅为向后兼容（不再被内部调用）。
    """
    resp = httpx.post(
        "https://api.deepseek.com/chat/completions",
        headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
        json={
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": _SUMMARY_PROMPT},
                {"role": "user", "content": text},
            ],
        },
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


async def _llm_summarize_async(text: str) -> str:
    """异步版 DeepSeek 摘要（P1-1 根治）：httpx.AsyncClient + trust_env=False。

   不再用同步 httpx.Client 阻塞事件循环。
    """
    async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
        resp = await client.post(
            "https://api.deepseek.com/chat/completions",
            headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
            json={
                "model": "deepseek-chat",
                "messages": [
                    {"role": "system", "content": _SUMMARY_PROMPT},
                    {"role": "user", "content": text},
                ],
            },
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]


def _messages_of_date(target_date: str) -> dict[str, list[dict]]:
    """取该日期全部 user/assistant 消息，按 session_id 分组。"""
    conn = db.get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM messages"
            " WHERE substr(create_time, 1, 10) = ?"
            " AND role IN ('user', 'assistant')"
            " ORDER BY session_id, create_time ASC",
            (target_date,),
        ).fetchall()
    finally:
        conn.close()
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(r["session_id"], []).append(dict(r))
    return grouped


def _has_summary_message(session_id: str, target_date: str) -> bool:
    """该 session 该日期是否已有 system_summary 消息（幂等判据）。"""
    conn = db.get_conn()
    try:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM messages"
            " WHERE role = 'system_summary' AND session_id = ?"
            " AND substr(create_time, 1, 10) = ?",
            (session_id, target_date),
        ).fetchone()["c"]
    finally:
        conn.close()
    return n > 0


async def summarize_date(target_date: str | None = None) -> dict:
    """把一天内的原文消息压缩成摘要记忆，写入 memories 表。幂等。

    P1-1：改为 async，网络请求走 _llm_summarize_async，不再阻塞事件循环。
    函数名与参数签名不变（仅 def→async def，调用方改为 await）。
    """
    if target_date is None:
        target_date = (date.today() - timedelta(days=1)).isoformat()

    grouped = _messages_of_date(target_date)
    processed = created = skipped = 0

    for session_id, msgs in grouped.items():
        if _has_summary_message(session_id, target_date):
            skipped += 1
            continue
        if len(msgs) < 2:
            continue  # 太少不值得摘要
        text = "\n".join(f"{m['role']}: {m['content']}" for m in msgs)
        try:
            raw = await _llm_summarize_async(text)
            lines = [ln.strip() for ln in raw.splitlines() if ln.strip()][:8]
            # 模型资源名不属于角色记忆，哪怕模型写了也不落库
            _meta = ("模型自带", "模型资源", "底层模型", "素材名", "资源名")
            lines = [ln for ln in lines if not any(m in ln for m in _meta)]
            if not lines:
                raise ValueError("LLM 返回为空")
        except Exception as e:
            print(f"[summarizer] session {session_id} 摘要失败: {e}",
                  file=sys.stderr)
            continue  # 单个失败不阻塞其他 session
        mids = []
        for line in lines:
            mids.append(db.add_memory(content=line, session_id=session_id,
                                      source="summary", tag="daily_summary"))
            created += 1
        # 摘要记忆的 create_time 归到被摘要的日期，
        # 使「该 session + 该日期已有摘要」的幂等判断成立
        conn = db.get_conn()
        try:
            with conn:
                for mid in mids:
                    conn.execute(
                        "UPDATE memories SET create_time = ? WHERE memory_id = ?",
                        (f"{target_date}T23:59:59", mid),
                    )
        finally:
            conn.close()
        # 追加 system_summary 消息，refs 记录摘要记忆与原文消息的对应关系
        message_content = (
            f"【{target_date} 摘要】\n"
            + "\n".join("- " + line for line in lines)
        )
        refs = {
            "memory_ids": mids,
            "source_message_ids": [m["message_id"] for m in msgs],
        }
        smid = db.add_message(session_id, "system_summary",
                              message_content, refs=refs)
        # 消息的 create_time 同样归到被摘要日期，幂等查询按它过滤
        conn = db.get_conn()
        try:
            with conn:
                conn.execute(
                    "UPDATE messages SET create_time = ? WHERE message_id = ?",
                    (f"{target_date}T23:59:59", smid),
                )
        finally:
            conn.close()
        processed += 1

    return {
        "date": target_date,
        "sessions_processed": processed,
        "summaries_created": created,
        "skipped_existing": skipped,
    }
