"""OCC 认知评价 + ALMA 情绪动力学引擎（纯标准库 + SQLite）。"""

import asyncio
import json
import math
from datetime import datetime

try:
    from . import db
    from .motion.emotion_policy import build_policy_payload
except ImportError:
    import db
    from motion.emotion_policy import build_policy_payload

# OCC 情绪 → PAD 中心的映射（Mehrabian 量表区间 [-1, 1]）
OCC_PAD_MAP = {
    "joy": [0.4, 0.2, 0.1],
    "distress": [-0.4, -0.2, -0.5],
    "anger": [-0.51, 0.59, 0.25],
    "fear": [-0.64, 0.60, -0.43],
    "hope": [0.2, 0.2, -0.1],
    "disappointment": [-0.3, 0.1, -0.4],
    "pride": [0.4, 0.3, 0.3],
    "shame": [-0.3, 0.1, -0.6],
    "gratitude": [0.4, 0.2, -0.3],
    "love": [0.3, 0.1, 0.2],
    "neutral": [0.0, 0.0, 0.0],
}

_POSITIVE_OCC = {"joy", "hope", "pride", "gratitude", "love"}
_NEGATIVE_OCC = {"distress", "anger", "fear", "disappointment", "shame"}

# 孤独感每小时增长量
_SOCIAL_GROWTH_PER_HOUR = 2.0
# 被正向回应的社交缓解量
_PRAISE_SOCIAL_RELIEF = 10.0

# 主动消息节奏（分钟）：用户安静 8 分钟后开始想说话，两次主动至少隔 35 分钟
PROACTIVE_MIN_IDLE_MIN = 8.0
PROACTIVE_COOLDOWN_MIN = 35.0
# 0 点到 7 点不主动打扰
QUIET_HOURS_END = 7

# 关键词 → OCC 标签
_OCC_KEYWORDS = (
    ("anger", ("滚", "生气", "气死", "气炸", "愤怒", "恨你", "闭嘴")),
    ("gratitude", ("谢谢", "感谢", "多亏", "谢啦")),
    ("love", ("喜欢你", "爱你", "想你", "心动")),
    ("joy", ("开心", "高兴", "哈哈", "太好了", "好棒", "舒服", "爽")),
    ("fear", ("害怕", "恐怖", "吓死", "担心", "焦虑", "紧张")),
    ("disappointment", ("失望", "白费", "算了", "没用")),
    ("shame", ("丢人", "羞愧", "不好意思")),
    ("pride", ("骄傲", "厉害", "牛逼", "成功", "赢了")),
    ("hope", ("希望", "期待", "想要", "梦想")),
    ("distress", ("难过", "伤心", "烦", "好累", "孤独", "想哭", "讨厌")),
)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _clamp_pad(pad: list[float]) -> list[float]:
    return [_clamp(float(v), -1.0, 1.0) for v in pad]


def _hours_since(last_time: str) -> float:
    try:
        last = datetime.fromisoformat(last_time)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, (datetime.now() - last).total_seconds() / 3600.0)


# ---------------- 核心数学：OCC / ALMA ----------------

def compute_mood_baseline(o: float, c: float, e: float, a: float, n: float) -> list[float]:
    p0 = 0.21 * e + 0.59 * a + 0.19 * n
    a0 = 0.15 * o + 0.30 * a - 0.57 * n
    d0 = 0.25 * o + 0.17 * c + 0.60 * e - 0.32 * a
    return [p0, a0, d0]


def apply_occ_pulse(occ_label: str, intensity: float, personality: dict) -> list[float]:
    base_pad = OCC_PAD_MAP.get(occ_label, OCC_PAD_MAP["neutral"])
    gain = float(intensity)
    n = float(personality.get("neuroticism", 0.5))
    a = float(personality.get("agreeableness", 0.5))
    if occ_label in _NEGATIVE_OCC and n > 0.6: gain *= 1.2
    if occ_label in _POSITIVE_OCC and a > 0.6: gain *= 1.2
    return [base_pad[i] * gain for i in range(3)]


def alma_mood_update(current_pad: list[float], emotion_center: list[float], baseline_pad: list[float], alpha: float = 0.1) -> list[float]:
    return [current_pad[i] + alpha * (emotion_center[i] - current_pad[i]) for i in range(3)]


def decay_mood(current_pad: list[float], baseline_pad: list[float], hours_passed: float, neuroticism: float) -> list[float]:
    beta = 0.08 - 0.06 * float(neuroticism)
    factor = 1.0 - math.exp(-beta * max(0.0, hours_passed))
    return [current_pad[i] + (baseline_pad[i] - current_pad[i]) * factor for i in range(3)]


def apply_memory_influence(current_pad: list[float], memory_pads: list[list[float]] | list[tuple], eta: float = 0.1) -> list[float]:
    valid = [m for m in (memory_pads or []) if len(m) >= 2]
    if not valid: return list(current_pad)
    avg_p = sum(float(m[0]) for m in valid) / len(valid)
    avg_a = sum(float(m[1]) for m in valid) / len(valid)
    result = list(current_pad)
    result[0] = current_pad[0] + eta * (avg_p - current_pad[0])
    result[1] = current_pad[1] + eta * (avg_a - current_pad[1])
    return result


def classify_occ(user_input: str) -> tuple[str, float]:
    text = user_input or ""
    for label, words in _OCC_KEYWORDS:
        if any(w in text for w in words):
            return label, 1.0
    return "neutral", 1.0


# ---------------- 情绪 → 决策变量 ----------------

async def update_dynamic_state(user_input: str, bot_reply: str = "", memory_pads: list | None = None) -> dict:
    """更新心理状态，并将策略直接存入数据库与返回体。

    P1-3：改为 async，SQLite 读写统一走 asyncio.to_thread 卸载到线程池，
    避免在 /chat 路由的异步事件循环里同步等待阻塞。
    """
    state = await asyncio.to_thread(db.get_agent_state)
    if not state:
        await asyncio.to_thread(db.init_db)
        state = await asyncio.to_thread(db.get_agent_state)
    p = await asyncio.to_thread(db.get_personality)

    o, c, e, a, n = (float(p.get(k, 0.5)) for k in ("openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism"))
    baseline = compute_mood_baseline(o, c, e, a, n)
    current = [float(state.get("pad_p") or 0.0), float(state.get("pad_a") or 0.0), float(state.get("pad_d") or 0.0)]

    # 时间衰减
    hours = _hours_since(state.get("last_update_time", ""))
    if hours > 0:
        current = decay_mood(current, baseline, hours, n)

    # OCC 评价冲量
    occ_label, intensity = classify_occ(user_input)
    pulse = apply_occ_pulse(occ_label, intensity, {"neuroticism": n, "agreeableness": a})
    emotion_center = _clamp_pad([current[i] + pulse[i] for i in range(3)])

    # ALMA 靠拢
    current = _clamp_pad(alma_mood_update(current, emotion_center, baseline, alpha=0.1))

    # 记忆反作用
    if memory_pads:
        current = _clamp_pad(apply_memory_influence(current, memory_pads, eta=0.1))

    # 需求值
    need_social = float(state.get("need_social") or 0.0)
    need_energy = float(state.get("need_energy") or 100.0)
    if hours > 0:
        need_social += _SOCIAL_GROWTH_PER_HOUR * hours
    if occ_label in _POSITIVE_OCC:
        need_social -= _PRAISE_SOCIAL_RELIEF
    need_social = _clamp(need_social, 0.0, 100.0)
    need_energy = _clamp(need_energy, 0.0, 100.0)

    # 计算纯数学策略
    pad_dict = {"p": current[0], "a": current[1], "d": current[2]}
    needs_dict = {"social_need": need_social, "energy": need_energy}
    policy_data = build_policy_payload(pad_dict, occ_label, needs_dict, p)

    updated = await asyncio.to_thread(
        db.update_agent_state,
        pad_p=round(current[0], 4),
        pad_a=round(current[1], 4),
        pad_d=round(current[2], 4),
        need_social=round(need_social, 2),
        need_energy=round(need_energy, 2),
        last_update_time=datetime.now().isoformat(),
        last_policy=json.dumps(policy_data, ensure_ascii=False),
    )
    
    if isinstance(updated, dict):
        updated["policy"] = policy_data["policy"]
        updated["policy_data"] = policy_data
    return updated


def get_state_summary_text() -> str:
    """给大模型的极简结构化指令，替代长段自然语言描述。"""
    state = db.get_agent_state()
    if not state:
        return "【响应策略】{\"policy\":\"neutral_chat\"}"

    try:
        policy_data = json.loads(state.get("last_policy") or "{}")
        if not policy_data:
            # 兜底：如果数据库为空，当场算一遍
            pad_dict = {"p": state.get("pad_p", 0), "a": state.get("pad_a", 0), "d": state.get("pad_d", 0)}
            needs_dict = {"social_need": state.get("need_social", 0), "energy": state.get("need_energy", 100)}
            policy_data = build_policy_payload(pad_dict, "neutral", needs_dict, db.get_personality())
    except Exception:
        policy_data = {"policy": "neutral_chat"}

    policy_str = json.dumps(policy_data, ensure_ascii=False)
    
    return (
        f"【响应策略】{policy_str}\n"
        "策略含义：\n"
        "- hold：简短回应，不追问，给用户空间\n"
        "- verbosity：1（极短）~5（展开）\n"
        "- warmth：-1（冷淡）~1（温暖）\n"
        "- directness：0（试探）~1（直接）\n"
        "- initiative：0（被动）~1（主动开启话题）\n"
        "请严格按照上述参数约束你的回复长度、语气和主动性。绝对不要自行发散情绪。"
    )


def compute_speak_desire(last_user_time_str: str, current_time: datetime | None = None, current_state: dict | None = None, personality: dict | None = None, last_proactive_time_str: str | None = None) -> tuple[bool, str]:
    """主动说话的欲望打分。

    规则（可解释、可测试，不靠玄学）：
    - 用户刚说过话（< 8 分钟）不打扰；
    - 上次主动开口后 35 分钟内不再开口（冷却）；
    - 凌晨 0–7 点安静；
    - 之后随“多久没说话”线性升温，再叠加社交需求和外向性。
    """
    now = current_time or datetime.now()
    state = current_state if current_state is not None else db.get_agent_state()
    p = personality if personality is not None else db.get_personality()
    if not state: return (False, "silent")

    minutes = _minutes_between(last_user_time_str, now)
    if minutes is None:
        minutes = 24 * 60.0  # 没有历史：当作很久没说话

    last_pro = _minutes_between(last_proactive_time_str, now) \
        if last_proactive_time_str else None
    if last_pro is not None and last_pro < PROACTIVE_COOLDOWN_MIN:
        return (False, "cooldown")

    if minutes < PROACTIVE_MIN_IDLE_MIN:
        return (False, "user_active")

    if 0 <= now.hour < QUIET_HOURS_END:
        return (False, "quiet_hours")

    need_social = float(state.get("need_social") or 0.0)
    extraversion = float(p.get("extraversion", 0.5))

    # 空闲 8 分钟起算，30 分钟左右拉满
    ramp = min(1.0, max(0.0, (minutes - PROACTIVE_MIN_IDLE_MIN) / 22.0))
    need_term = min(1.0, need_social / 60.0) * 0.15
    score = 0.38 + 0.42 * ramp + need_term + 0.10 * extraversion

    if score >= 0.68:
        return (True, "speak")
    if score >= 0.45:
        return (False, "think")
    return (False, "silent")


def _minutes_between(time_str: str, current_time: datetime) -> float | None:
    if not time_str: return None
    try:
        last = datetime.fromisoformat(time_str)
    except (TypeError, ValueError): return None
    return max(0.0, (current_time - last).total_seconds() / 60.0)