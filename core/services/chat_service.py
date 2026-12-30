"""聊天业务逻辑：System Prompt 拼接、指令识别、状态管理。"""

from __future__ import annotations

import hashlib
import json
import os
import re as _re
from datetime import datetime
from pathlib import Path

import db
from services import context, context_guard, prompt_builder, psyche_engine, safety, tools as agent_tools
from config import settings


SAFETY_REPLIES = {
    "crisis_intervention": (
        "听到你这么说我很担心。如果你现在很难受，请立刻拨打心理援助热线："
        "400-161-9995。我在这里陪着你，但请先保护好自己。"
    ),
    "emotional_support": (
        "听起来你现在承受了很大的压力。深呼吸，如果你愿意，"
        "可以慢慢跟我说说发生了什么。"
    ),
    "dependency_warning": (
        "谢谢你的信任。但我是一个 AI，真实的陪伴和连接对你更重要。"
        "多和身边的朋友、家人聊聊，好吗？"
    ),
}


AGENT_RULES = (
    "【你的能力】你拥有记待办(add_todo)的工具，请按需调用。\n"
    "【表情包规则】你可以使用表情包。可用表情有：[大眼睛看着, 偷偷看着你, 微笑, "
    "无奈的笑, 着急的跺脚, 不是故意的]。如需使用，请在回复最末尾加上 "
    "[sticker:表情名]（例如 [sticker:偷偷看着你]），不要频繁使用。\n"
    "【身体动作规则】你身体真正能做的动作只有：挥手/打招呼、鞠躬、转身/转圈、"
    "跳舞（转圈展示）、下蹲/屈伸、展示全身、V字手势、射击手势、模特姿势，"
    "以及微笑、眨眼、害羞、难过等脸部表情。用户让你做动作时自然答应即可；"
    "不要承诺清单以外的身体动作（比如坐下、伸懒腰、摸头、后空翻），"
    "被问到就诚实说还没学会。表情包名字不是身体动作，不要混为一谈。"
)

REPLY_FORMAT_RULES = (
    "【回复格式】你是一个真实的聊天伴侣，不是客服，也不要写小作文。"
    "用 1~4 个短句表达，用 `|||` 隔开；"
    "如果用户在讲具体的事，可以有一句稍微展开（不超过 60 字），"
    "但不要分点、不要罗列。每次最多问一个后续问题，不要连环追问。"
)


def emotion_from_pad(state: dict) -> str:
    """把当前 PAD 映射成前端可用的表情标签。"""
    pad_p = float(state.get("pad_p") or 0.0)
    pad_a = float(state.get("pad_a") or 0.0)
    if pad_p > 0.3: return "happy"
    if pad_p < -0.3: return "sad"
    if pad_a > 0.4: return "excited"
    if pad_a < -0.3: return "tired"
    return "calm"


def _ensure_short_sentences(reply: str) -> str:
    """切分兜底：确保回复以 `|||` 分隔成短句，最多 4 段。"""
    if not reply: return reply
    if "|||" in reply:
        parts = [p.strip() for p in reply.split("|||") if p.strip()]
        return "|||".join(parts[:4])

    sentences = [s.strip() for s in _re.split(r"(?<=[。！？!?…])", reply) if s.strip()]
    if not sentences: return reply
    if len(sentences) == 1 and len(sentences[0]) <= 60: return sentences[0]
    return "|||".join(sentences[:4])


BRAIN_IDLE = "idle"
BRAIN_INGESTING = "ingesting"
BRAIN_INGEST_HINT = "正在阅读大量记忆，觉得有些头晕或兴奋"


def _brain_state_prompt() -> str:
    """读取内在状态；后台消化记忆时返回强指令。"""
    state = db.get_app_state("agent_brain_state", BRAIN_IDLE)
    if state != BRAIN_INGESTING: return ""
    hint = db.get_app_state("agent_brain_hint", "") or BRAIN_INGEST_HINT
    return (
        "【当前特殊状态】你正在后台阅读并消化大量历史记录或小说设定，"
        "你的大脑此刻非常忙碌，甚至有些发胀"
        f"（{hint}）。如果用户找你聊天，请结合你当前的人设，"
        "用一两句话表达你现在的状态。"
    )


def _build_static_prefix() -> str:
    return (
        "你是一个简洁、有边界感的桌面陪伴助手。\n"
        + AGENT_RULES + "\n"
        + REPLY_FORMAT_RULES + "\n"
        + prompt_builder.HONESTY_RULES
    )


_STATIC_PREFIX = _build_static_prefix()
_STATIC_PREFIX_HASH = hashlib.sha256(_STATIC_PREFIX.encode("utf-8")).hexdigest()


def verify_static_prefix() -> bool:
    current = _build_static_prefix()
    return hashlib.sha256(current.encode("utf-8")).hexdigest() == _STATIC_PREFIX_HASH


def _build_system_prompt_static() -> str:
    return _STATIC_PREFIX


def _context_prompt() -> str:
    """桌面情境（前台窗口/空闲）；关闭或采样失败时返回空串。"""
    try:
        from integrations.context_awareness import monitor
        text = monitor.summary()
        if not text:
            return ""
        return (
            "【主人此刻的电脑情境】" + text
            + "这只是帮助你接话的背景，不要逐条复述，"
              "也不要透露你在监控窗口标题；不确定时不要硬猜。"
        )
    except Exception:
        return ""


def _build_system_prompt_dynamic(brain_prompt: str) -> str:
    state_summary = psyche_engine.get_state_summary_text()
    parts = []
    if brain_prompt: parts.append(brain_prompt)
    context_text = _context_prompt()
    if context_text: parts.append(context_text)
    if state_summary: parts.append(state_summary)
    return "\n".join(parts)


# 记忆注入时是否附带"用户原话引句"（默认关闭）。
# 依据：抽取时保留原文、生成时把原始对话一起喂回去，比只给改写后的结论更不容易跑偏；
# 代价：提示词变长、会削弱前缀缓存命中，需要回归集验证后再考虑默认开启。
_INJECT_QUOTE = os.getenv("MEMORY_INJECT_QUOTE", "0").lower() in (
    "1", "true", "on", "yes")
_QUOTE_MAX_CHARS = int(os.getenv("MEMORY_INJECT_QUOTE_MAX_CHARS", "40"))


def _quote_suffix(row: dict) -> str:
    """按开关给注入行追加"（原话:…）"；没有引句或开关关闭时返回空串。"""
    if not _INJECT_QUOTE:
        return ""
    quote = (row.get("source_quote") or "").strip()
    if not quote:
        return ""
    return f"（原话:{quote[:_QUOTE_MAX_CHARS]}）"


def _build_system_prompt_rag(session_id: str | None, ctx: dict | None = None) -> str:
    rag_parts = []
    if session_id is None and ctx is None: return ""

    if ctx is not None:
        # 只取真正的摘要：排除“记忆消化完毕”“注入失败”这类系统通知，
        # 否则它们会被当成长期摘要塞进提示词。
        raw_summaries = db.list_summary_messages(session_id=session_id, limit=10)
        summaries = [
            s for s in raw_summaries
            if not (s.get("content") or "").lstrip().startswith("【系统】")
        ][:3]
        if summaries:
            rag_parts.append("【长期摘要】")
            for s in reversed(summaries):
                content = (s["content"] or "").strip()
                # 去掉每段自带的标题，避免提示词里出现四层“【长期摘要】”
                if content.startswith("【长期摘要】"):
                    content = content[len("【长期摘要】"):].strip()
                rag_parts.append(" - " + content)
        if ctx.get("identity_nodes"):
            rag_parts.append("【你的行为准则】")
            for node in ctx["identity_nodes"]:
                rag_parts.append(" - " + node["content"])
        if ctx.get("profile_facts"):
            rag_parts.append("【你对用户的了解】")
            for fact in ctx["profile_facts"]:
                rag_parts.append(" - " + fact["content"]
                                 + f"（来源:{fact['source']}）"
                                 + _quote_suffix(fact))
        if ctx.get("memories"):
            rag_parts.append("【相关记忆】")
            for m in ctx["memories"]:
                rag_parts.append(" - " + m["content"] + _quote_suffix(m))
    return "\n".join(rag_parts)


_GREETING_PATTERNS = [
    _re.compile(r"^(你好|您好|哈喽|哈啰|hi|hello|在吗|在不在|在么|嗯|嗨|早上好|早安|晚安|下午好|晚上好|吃了吗|吃饭了吗|哈哈|hhh|嘿嘿|嗯哼|哼唧|喵|汪|啵)$", _re.IGNORECASE),
    _re.compile(r"^(哦|噢|o|ok|好的|好啊|好哒|好呀|行|可以|嗯呢|嗯嗯|好的呢)$", _re.IGNORECASE),
]


def _is_casual_greeting(text: str) -> bool:
    """分级召回：判断用户输入是否为简短的纯寒暄（绝对不跳过疑问和回忆）。"""
    s = (text or "").strip()
    if not s: return False
    
    # 只要带问号、疑问词、回忆词，绝对不跳过记忆检索！
    if any(kw in s for kw in ("？", "?", "吗", "谁", "什么", "哪", "怎么", "为什么", "记得", "上次", "以前", "曾经")):
        return False
    
    if len(s) > 10: return False
    
    # 只有极短的纯打招呼才返回 True
    for pat in _GREETING_PATTERNS:
        if pat.match(s): return True
    return False


def _custom_sticker_prompt() -> str:
    """把用户素材库里最近的表情包名字注入提示词，让她也能主动使用。

    只读目录，不碰数据库；名字去重、截断，避免提示词无限增长。
    """
    directory = Path(settings.pet_data_dir) / "media" / "stickers"
    if not directory.is_dir():
        return ""
    names: list[str] = []
    try:
        files = sorted(
            (p for p in directory.iterdir()
             if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return ""
    for path in files:
        name = _re.sub(r"^[0-9a-f]{12}_", "", path.name)
        name = _re.sub(r"\.(png|jpe?g|gif|webp|bmp)$", "", name, flags=_re.IGNORECASE)
        name = name.replace("\n", " ").strip()
        if name and name not in names:
            names.append(name)
        if len(names) >= 12:
            break
    if not names:
        return ""
    return (
        "【用户素材库表情】除内置表情外，你还可以使用用户保存的这些表情："
        + "、".join(names)
        + "。需要时同样在回复末尾写 [sticker:表情名]，不要编造不存在的名字。"
    )


def build_messages(session_id: str | None, user_input: str, skip_rag: bool = False) -> list[dict]:
    """拼装 messages。加入动态身份识别与强制记忆召回。"""
    brain_prompt = _brain_state_prompt()
    static = _build_system_prompt_static()
    dynamic = _build_system_prompt_dynamic(brain_prompt)

    # 【关键修复1】角色名唯一真相源：当前激活存档的 save_name
    role_name = "玄宝"
    try:
        active_save = db.get_active_save()
        if active_save and active_save.get("save_name"):
            role_name = str(active_save["save_name"]).replace("\n", " ").strip()[:20]
    except Exception:
        pass

    # 【关键修复2】只注入存档名；模型自带名（saves.model_name）是资源元信息，
    # 不进提示词，避免“薇薇安 / 玄宝”两套名字互相打架。
    identity_prompt = (
        f"你的名字是【{role_name}】。这是唯一有效的名字，任何情况下都用它自称和介绍自己。\n"
        "模型文件、角色素材自带的命名只是技术资源名，不是你的名字；"
        "不要用它自称，也不要用它解释自己的身份。\n"
        f"【核心记忆底线】你是一个有长期记忆的智能体，必须依赖下方的【相关记忆】回答用户。"
        f"如果用户问你是谁，你就是{role_name}。\n"
    )

    if not verify_static_prefix():
        print("[warn] 静态前缀与快照不一致，前缀缓存将失效，请检查是否有动态内容混入")

    sticker_prompt = _custom_sticker_prompt()

    if session_id is None:
        system_parts = [p for p in (identity_prompt, static, dynamic, sticker_prompt) if p]
        return context_guard.trim_messages([
            {"role": "system", "content": "\n".join(system_parts)},
            {"role": "user", "content": user_input},
        ])

    # 【关键修复3】提问必须查记忆
    greet_hit = _is_casual_greeting(user_input)
    skip_memories = greet_hit or skip_rag
    
    # 去查向量库和短期对话
    ctx = context.retrieve_context(session_id, user_input, skip_memories=skip_memories)

    rag = ""
    if not skip_rag:
        rag = _build_system_prompt_rag(session_id, ctx)

    # 组装：身份 + 规则 + 情绪策略 + 记忆
    system_parts = [p for p in (identity_prompt, static, dynamic, sticker_prompt, rag) if p]
    system_prompt = "\n".join(system_parts)

    messages = [{"role": "system", "content": system_prompt}]
    for m in ctx["recent_messages"]:
        if m["role"] not in ("user", "assistant"): continue
        messages.append({"role": m["role"], "content": m["content"]})
        
    messages.append({"role": "user", "content": user_input})
    return context_guard.trim_messages(messages)


# ---------------- 小说/自传注入：本地画像状态 ----------------

def _profile_file() -> Path:
    return Path(settings.pet_data_dir) / "memory_profile.json"


def load_memory_profile() -> dict:
    try:
        data = json.loads(_profile_file().read_text(encoding="utf-8"))
        if isinstance(data, dict): return data
    except (OSError, json.JSONDecodeError): pass
    return {"active_work": "", "active_character": ""}


def save_memory_profile(work: str, character: str) -> dict:
    data = {
        "active": True, "source_work": work, "character": character,
        "active_work": work, "active_character": character,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    try:
        f = _profile_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as e:
        print(f"[warn] 写入 memory_profile.json 失败: {e}")
    return data


def mark_brain_ingesting() -> None:
    db.set_app_state("agent_brain_state", BRAIN_INGESTING)
    db.set_app_state("agent_brain_hint", BRAIN_INGEST_HINT)
    db.set_app_state("is_importing", "true")


def reset_brain_state() -> None:
    db.set_app_state("agent_brain_state", BRAIN_IDLE)
    db.set_app_state("agent_brain_hint", "")
    db.set_app_state("is_importing", "false")


# 兼容旧调用名；跨模块统一用上面的公开名（不带下划线）。
_mark_brain_ingesting = mark_brain_ingesting
_reset_brain_state = reset_brain_state


def _ensure_default_save() -> None:
    saves = db.list_saves()
    active = db.get_active_save()

    if not saves:
        db.update_personality(
            openness=0.5, conscientiousness=0.5, extraversion=0.5,
            agreeableness=0.5, neuroticism=0.5)
        db_conn = db.get_conn()
        try:
            now = db._now()
            db_conn.execute("UPDATE agent_state SET pad_p = 0.0, pad_a = 0.0, pad_d = 0.0, last_update_time = ? WHERE id = 1", (now,))
            db_conn.commit()
        finally: db_conn.close()

        # 默认名使用用户确定的小名“玄宝”，不再使用模型素材自带名（避免 IP 名变成角色自称）。
        save = db.create_save("玄宝", model_name="")
        print(f"[startup] 首次启动，已创建默认存档 玄宝 ({save['save_id']})")
        return

    if active is None:
        first = saves[0]
        db.switch_save(first["save_id"])
        print(f"[startup] 存档存在但无激活项，已激活 {first['save_name']}")
        return

    db.switch_save(active["save_id"])
    print(f"[startup] 已激活存档 {active['save_name']}，全局值已同步")


# ---------------- OpenAI 兼容 tools 定义（DeepSeek 支持） ----------------

TOOLS = [
    {"type": "function", "function": {"name": "add_todo", "description": "帮用户记录一条待办事项。", "parameters": {"type": "object", "properties": {"content": {"type": "string", "description": "待办事项的具体内容"}}, "required": ["content"]}}},
]

TOOL_FUNCS = {
    "add_todo": agent_tools.add_todo,
}


def get_state_panel() -> dict:
    """桌面面板专用：聚合角色状态 + 用户画像。"""
    personality = db.get_personality()
    state = db.get_agent_state()
    relationship = db.get_relationship()
    user_memories = db.search_user_memories(limit=5)
    active_save = db.get_active_save() or {}
    role_name = str(active_save.get("save_name") or "玄宝").strip()[:20]

    ocean = {k: round(float(personality.get(k, 0.5)), 3) for k in ("openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism")}
    pad = {"P": round(float(state.get("pad_p", 0.0)), 3), "A": round(float(state.get("pad_a", 0.0)), 3), "D": round(float(state.get("pad_d", 0.0)), 3)}
    needs = {"social": round(float(state.get("need_social", 0.0)), 3), "energy": round(float(state.get("need_energy", 100.0)), 1)}
    affinity = round(float(relationship.get("affinity", 0.5)), 3)

    return {
        "role": {"name": role_name, "ocean": ocean, "pad": pad, "needs": needs, "affinity": affinity, "interactions": int(relationship.get("interactions", 0))},
        "user": {
            "tags": [m["text"] for m in user_memories if m.get("text")],
            "anchors": [{"text": m["text"], "importance": m.get("importance", 0.5), "source": m.get("source", "unknown")} for m in user_memories if m.get("text")],
        },
    }