"""检索层：身份准则、用户画像、近期消息与记忆召回（SQLite / Qdrant 双路径）。"""

import json
import os

import db
import vector_store
import qdrant_manager
from config import settings
from services.memory_hit import make_hit


_MEMORY_PROFILE_PATH = os.path.join(settings.pet_data_dir, "memory_profile.json")


def get_active_novel() -> dict | None:
    """读取当前激活的小说焦点（书名 + 角色名），未激活返回 None。

    兼容两种字段命名：`source_work/character`（本模块写入）与
    `active_work/active_character`（/切换 指令写入）。
    """
    try:
        with open(_MEMORY_PROFILE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    work = data.get("source_work") or data.get("active_work") or ""
    character = data.get("character") or data.get("active_character") or ""
    if not work:
        return None
    return {"source_work": work, "character": character}


def set_active_novel(source_work: str | None, character: str | None) -> None:
    """切换记忆焦点：传 None 关闭小说记忆，走回 SQLite。"""
    if source_work:
        profile = {
            "active": True,
            "source_work": source_work,
            "character": character or "",
        }
    else:
        profile = {"active": False}
    os.makedirs(settings.pet_data_dir, exist_ok=True)
    with open(_MEMORY_PROFILE_PATH, "w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2)


def _apply_mood_congruence(memories: list[dict]) -> list[dict]:
    """心境一致性召回：按当前 PAD 愉悦度调整记忆的取舍与排序。"""
    state = db.get_agent_state()
    pad_p = float(state.get("pad_p") or 0.0)
    if pad_p < -0.3:
        # 难过时不要被存储时的开心记忆敷衍，保留低谷或平缓的记忆
        return [m for m in memories
                if float(m.get("pad_p") or 0.0) <= 0.3]
    if pad_p > 0.3:
        # 心情好时，优先回忆当时也开心的记忆
        return sorted(memories,
                      key=lambda m: float(m.get("pad_p") or 0.0),
                      reverse=True)
    return memories


_NEGATIVE_MEMORY_HINT = "难过 伤心 低落 孤独 委屈"


def _emotion_query_hint(pad_p: float) -> str:
    """P < -0.2 时把检索 query 向"用户以前难过时的记忆"偏移。"""
    return _NEGATIVE_MEMORY_HINT if float(pad_p) < -0.2 else ""


def _search_novel_memories(user_input: str, k: int) -> list[dict]:
    """激活小说时走 Qdrant：语义 + 当前 PAD 情绪向量联合检索。

    任何异常（Qdrant 服务挂了 / 网络不通 / 超时）都返回空列表，
    上层不用等，直接让大模型生成回复，绝不能让检索卡住整个对话。
    """
    state = db.get_agent_state()
    current_pad = (
        float(state.get("pad_p") or 0.0),
        float(state.get("pad_a") or 0.0),
        float(state.get("pad_d") or 0.0),
    )
    hint = _emotion_query_hint(current_pad[0])
    query_text = f"{user_input} {hint}".strip()
    active = get_active_novel()
    try:
        hits = qdrant_manager.search_memory(
            query_text=query_text,
            current_pad=current_pad,
            source_work=active["source_work"],
            character=active.get("character"),
            k=k,
        )
    except Exception as e:
        print(f"[context] Qdrant 检索异常，跳过记忆召回: {e}")
        return []
    return [make_hit(
        memory_id=h["memory_id"],
        content=h["text"],
        source=f"novel:{h['source_work']}",
        # 小说库不存原文引句：显式给空串，而不是让这个键消失
        source_quote="",
        pad_p=h.get("pad", [0, 0, 0])[0] if h.get("pad") else 0.0,
        is_valid=1,
    ) for h in hits if h.get("text")]


def retrieve_context(session_id: str, user_input: str,
                     skip_memories: bool = False) -> dict:
    """检索层：激活小说时走 Qdrant（语义+PAD），否则走 SQLite 简单记忆。

    skip_memories=True 时跳过记忆向量检索（分级召回的寒暄短路场景），
    但仍保留 identity_nodes / profile_facts / recent_messages ——
    因为这三者要么是固定准则，要么是轻量 DB 查询，几乎不耗时。
    """
    identity_nodes = db.get_identity_top(3)
    profile_facts = db.get_profile_relevant(scope=session_id, limit=5)

    recent_messages = db.list_messages(session_id, limit=10, order="desc",
                                       include_archived=False)
    recent_messages.reverse()  # 反转为 asc

    if skip_memories:
        # 分级召回：寒暄/短句场景，直接跳过向量检索（省 200-500ms）
        memories = []
    else:
        active_novel = get_active_novel()
        if active_novel:
            # 小说模式：Qdrant 检索
            try:
                memories = _search_novel_memories(user_input, k=5)
            except Exception as e:
                print(f"[context] Qdrant 检索失败，回退 SQLite: {e}")
                memories = _search_sqlite(user_input, session_id)
        else:
            memories = _search_sqlite(user_input, session_id)

    return {
        "identity_nodes": identity_nodes,
        "profile_facts": profile_facts,
        "recent_messages": recent_messages,
        "memories": memories,
    }


def _search_sqlite(user_input: str, session_id: str) -> list[dict]:
    """原有的 SQLite / SimpleVecDB 检索（负向情绪时查询向难过记忆偏移）。"""
    vector_store.ensure_synced()
    state = db.get_agent_state()
    pad_p = float(state.get("pad_p") or 0.0) if state else 0.0
    query = f"{user_input} {_emotion_query_hint(pad_p)}".strip()
    hits = vector_store.search(query, k=10, session_id=session_id)
    candidates = []
    for h in hits:
        m = db.get_memory(h["memory_id"])
        if m is not None and m["is_valid"] == 1:
            # 只取契约字段：整行里的 embedding BLOB 和审计列不该流进提示词
            candidates.append(make_hit(
                memory_id=m["memory_id"],
                content=m["content"],
                source=m.get("source") or "",
                source_quote=m.get("source_quote") or "",
                pad_p=m.get("pad_p") or 0.0,
                is_valid=1,
            ))
        if len(candidates) >= 10:
            break
    return _apply_mood_congruence(candidates)[:5]
