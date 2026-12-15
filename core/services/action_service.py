"""动作意图路由与确定性动作管线。

不再依赖大模型在聊天文本里附带 [ACTION] 标签：
1. detect_action_intent() 用系统级关键词规则识别"用户想让她做动作"；
2. 库里已有 → 直接合成；
3. 库里没有 → 单独问一次大模型要"动作图纸 JSON"，落库后合成；
4. 动作分支使用独立本地垫场话，普通聊天才进入 RAG 与聊天大模型。
"""

from __future__ import annotations

import asyncio
import collections
import json
import logging
import re
import time
from enum import Enum
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

try:
    from .. import db
    from ..llm_provider import chat as llm_chat
    from ..motion.library import (
        build_library, custom_motion_id, primitive_from_config)
    from ..motion.engine import LayeredMotionEngine
    from ..motion.fallback_rules import (
        active_model_path, apply_silent_fallback, build_model_profile)
    from ..motion.model_inspector import extract_model_parameters
    from ..motion.semantic_standards import VALID_ACTIONS
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db
    from llm_provider import chat as llm_chat
    from motion.library import (
        build_library, custom_motion_id, primitive_from_config)
    from motion.engine import LayeredMotionEngine
    from motion.fallback_rules import (
        active_model_path, apply_silent_fallback, build_model_profile)
    from motion.model_inspector import extract_model_parameters
    from motion.semantic_standards import VALID_ACTIONS


# 封闭的动作语义枚举：不在标准里的动作名一律拦截。
ActionName = Enum("ActionName", {name: name for name in VALID_ACTIONS}, type=str)

# 语义标准的只读快照：入口闸门与关键词表都以它为准
VALID_ACTION_SET = frozenset(VALID_ACTIONS)


class ActionIntent(BaseModel):
    """LLM 动作意图的唯一合法结构。"""

    action: ActionName
    intensity: float = Field(default=0.8, ge=0.0, le=1.0)


def parse_action_intent(payload: dict) -> ActionIntent:
    """严格校验动作意图；动作名越界直接抛 ValueError。"""
    if not isinstance(payload, dict):
        raise ValueError("动作意图必须是 JSON 对象")
    try:
        return ActionIntent.model_validate(payload)
    except ValidationError as e:
        first = e.errors()[0] if e.errors() else {}
        raise ValueError(
            f"动作语义校验失败: {first.get('msg', '非法结构')}") from e


# =====================================================================
# 大模型动作图纸：严格结构校验（Pydantic v2 严格模式）
# =====================================================================

_log = logging.getLogger(__name__)

# 降级计数：任何一次降级都必须留痕（结构化日志 + 计数），不允许无声跳过。
_design_degrade_stats: dict[str, int] = {}

# 降级总次数：每次进入 _record_design_degrade 都会 +1（分因计数见 _design_degrade_stats）
fallback_total = 0

# 结构化日志里原始 payload 的最大长度
_PAYLOAD_LOG_LIMIT = 200


def _truncate_payload(raw: str, limit: int = _PAYLOAD_LOG_LIMIT) -> str:
    """截断原始输出，避免把整段大模型回复灌进日志。"""
    text = raw or ""
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...(+{len(text) - limit})"


def _record_design_degrade(reason: str, **fields) -> None:
    """记录一次动作设计降级：累计计数 + 一行结构化 JSON 日志。"""
    global fallback_total
    fallback_total += 1
    _design_degrade_stats[reason] = _design_degrade_stats.get(reason, 0) + 1
    record = {
        "event": "action_design_degraded",
        "reason": reason,
        "count": _design_degrade_stats[reason],
        "fallback_total": fallback_total,
        **fields,
    }
    _log.warning(json.dumps(record, ensure_ascii=False, default=str))


class CurveTrack(BaseModel):
    """单条参数轨道：至少 2 帧，混合模式只允许三种。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    values: list[float] = Field(min_length=2, max_length=12)
    blend: Literal["add", "override", "multiply"] = "override"


class ActionBlueprint(BaseModel):
    """大模型动作图纸的唯一合法结构。

    extra="forbid" 拒绝未声明字段（防止 LLM 夹带任意内容直接落库），
    strict=True 拒绝类型强转（"0.8" 这类字符串不再被悄悄转成 float）。
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    motion_id: str = Field(min_length=1, max_length=64)
    name: str = Field(default="", max_length=64)
    duration: float = Field(default=1.5, ge=0.3, le=5.0)
    intensity: float = Field(default=0.8, ge=0.0, le=1.0)
    curves: dict[str, CurveTrack] = Field(min_length=1)


# 动作名 → 中文名（仅补展示文案，动作名归属仍由 VALID_ACTIONS 决定）
_DISPLAY_NAMES = {
    "wave": "挥手",
    "raise_hand": "举手",
    "nod": "点头",
    "shake_head": "摇头",
    "shy": "害羞",
    "greet": "打招呼",
    "dance": "跳舞",
    "spin": "转身",
    "blink": "眨眼",
    "smile": "微笑",
    "sad": "难过",
    "blow_heart": "比心",
    "bow": "鞠躬",
    "squat": "下蹲",
    "high_knee": "高抬腿",
    "blow_kiss": "飞吻",
    "hug": "拥抱",
    "salute": "敬礼",
    "confused": "困惑",
    "startle": "受惊",
    "faint": "假装晕倒",
    "stomp": "跺脚",
    "pounce": "猫爪扑",
    "dizzy": "晕乎乎",
}

# 动作名 → 触发词（顺序有意义：先匹配更具体的）。
# 动作名不允许手写野值：加载期先断言表内名字都在 VALID_ACTIONS 里，
# 再按 VALID_ACTIONS 顺序派生 ACTION_KEYWORDS，保证值域只有一个来源。
_TRIGGER_WORDS = {
    "wave": ("挥手", "挥挥手", "挥一下", "招手", "拜拜", "再见"),
    "raise_hand": ("举手", "抬手", "抬起手"),
    "nod": ("点头", "点个头", "点点头"),
    "shake_head": ("摇头", "摇摇头", "摇一摇", "摇摇"),
    "shy": ("害羞", "脸红", "不好意思", "想你", "想你了", "想你啦"),
    "greet": ("打招呼", "问好", "招呼"),
    "dance": ("跳舞", "跳个舞", "跳一段", "起舞"),
    "spin": ("转身", "转个身", "转圈", "转个圈", "旋转"),
    "blink": ("眨眼", "wink"),
    "sad": ("难过", "伤心", "委屈", "不开心", "想哭"),
    "smile": ("开心", "高兴", "笑一个", "微笑"),
    "blow_heart": ("比心", "比个心", "比心心", "爱心"),
    "bow": ("鞠躬", "鞠个躬", "弯腰"),
    "squat": ("下蹲", "蹲下", "蹲一蹲", "蹲个"),
    "high_knee": ("高抬腿", "抬腿", "高抬", "抬个腿"),
    "blow_kiss": ("飞吻", "飞个吻", "亲一个", "么么哒"),
    "hug": ("拥抱", "抱抱", "抱一个", "要抱抱"),
    "salute": ("敬礼", "敬个礼", "立正"),
    "confused": ("困惑", "疑惑", "不懂", "啊这", "歪头"),
    "startle": ("吓一跳", "吓我", "吓人", "吃惊", "受惊", "吓到", "被吓"),
    "faint": ("晕倒", "装死", "倒下", "昏倒", "假装晕"),
    "stomp": ("跺脚", "生气跺脚", "踩一脚", "跺跺脚"),
    "pounce": ("猫爪", "扑过来", "扑一下", "扑上去", "嗷呜"),
    "dizzy": ("头晕", "晕乎乎", "转晕", "好晕"),
}

assert set(_DISPLAY_NAMES) <= VALID_ACTION_SET, (
    f"ACTION_NAMES 出现未登记动作名: {set(_DISPLAY_NAMES) - VALID_ACTION_SET}")
assert set(_TRIGGER_WORDS) <= VALID_ACTION_SET, (
    f"ACTION_KEYWORDS 出现未登记动作名: {set(_TRIGGER_WORDS) - VALID_ACTION_SET}")

# 值域从 VALID_ACTIONS 派生（按标准顺序遍历），不再手写独立字符串集合
ACTION_NAMES: dict[str, str] = {
    name: _DISPLAY_NAMES[name]
    for name in VALID_ACTIONS
    if name in _DISPLAY_NAMES
}
ACTION_KEYWORDS: dict[str, tuple[str, ...]] = {
    name: _TRIGGER_WORDS[name]
    for name in VALID_ACTIONS
    if name in _TRIGGER_WORDS
}

assert set(ACTION_KEYWORDS) <= VALID_ACTION_SET, (
    f"ACTION_KEYWORDS 值域越界: {set(ACTION_KEYWORDS) - VALID_ACTION_SET}")
# 反向检查：标准里的动作必须有触发词与展示名，否则标准与关键词表再次漂移
assert VALID_ACTION_SET == set(ACTION_KEYWORDS), (
    f"VALID_ACTIONS 缺少触发词: {VALID_ACTION_SET - set(ACTION_KEYWORDS)}")
assert VALID_ACTION_SET == set(ACTION_NAMES), (
    f"VALID_ACTIONS 缺少展示名: {VALID_ACTION_SET - set(ACTION_NAMES)}")

# 情绪（emotion_from_pad 返回值）→ 动作 ID：情绪驱动自然动作，零 LLM 成本。
# 只保留 emotion_from_pad 真实会产出的情绪：happy / sad / excited / tired / calm。
# 已删除 "caring": "shy"（方案 B）：emotion_from_pad 永远不会返回 caring，
# 前端也没有 supporting 的 caring 表情，保留它只会是无法触发的死映射。
EMOTION_ACTION = {
    "happy": "smile",    # 开心 → 微笑
    "sad": "sad",        # 难过 → 低头
}

# 明确"命令"的说法：即使带问号也执行
_COMMAND_HINTS = ("给我", "帮我", "来一个", "来一个", "来个", "做个", "做一个",
                  "表演", "跳个", "来段", "试试")
# 纯提问语气（如"你会挥手吗"）：不当成动作指令
_QUESTION_HINTS = ("会不会", "能不能", "可不可以", "怎么", "什么")
_QUESTION_TAIL = ("吗", "么", "呢")

# 允许 LLM 使用的参数白名单（从薇薇安 .cdi3.json 提取的真实可用参数，
# 补充微笑/身体/肩膀，让 LLM 能生成"抬手"这类更丰富的动作）。
PARAM_HINT = (
    "ParamAngleX, ParamAngleY, ParamAngleZ, ParamBodyAngleX, ParamBodyAngleY, "
    "ParamBodyAngleZ, ParamEyeLOpen, ParamEyeROpen, ParamEyeBallX, ParamEyeBallY, "
    "ParamEyeLSmile, ParamEyeRSmile, ParamCheek, ParamMouthForm, ParamMouthOpenY, "
    "ParamBrowLY, ParamBrowRY"
)

_DESIGN_SYSTEM = (
    "你是桌面角色的动作编排器。只输出一个 JSON 对象，不要解释、不要 markdown 代码块。"
    '格式：{"motion_id":"<原样回填用户给出的 motion_id>","intensity":0.8,'
    '"name":"动作名","duration":1.5,'
    '"curves":{"参数名":{"values":[0,15,-15,0],"blend":"add"}}}。'
    "motion_id 必须与用户消息里的 motion_id 完全一致，不许改写、不许编造；"
    "intensity 是 0~1 的强度；duration 是 0.3~5 秒。"
    "curves 里每个参数给 3~6 个数字，首尾必须是 0（回到原位）。"
    "blend 只允许 add（叠加，如摆动）或 override（覆盖，如脸红），不写默认 override。"
    f"只允许使用这些参数：{PARAM_HINT}。"
    "绝对不要输出多余的字！"
)

# 动作图纸生成的强制熔断时间：超过即降级，绝不拖住事件循环。
DESIGN_TIMEOUT = 3.0

# 动作库与合成引擎（库变化后整体重建）
_library = build_library()
_engine = LayeredMotionEngine(_library, idle_ids=["breath", "sway"], fps=30)


def reload_library() -> None:
    """重新从数据库加载动作库（保存/删除自定义动作后调用）。"""
    global _library, _engine
    _library = build_library()
    _engine = LayeredMotionEngine(_library, idle_ids=["breath", "sway"], fps=30)
    print(f"[motion] 动作库已重载，可用动作: {sorted(_library.keys())}")


def available_action_ids() -> list[str]:
    """库内可被直接调用的动作 ID（调试/展示用）。"""
    return [
        k for k in _library
        if not k.startswith("p_") and k not in ("breath", "sway", "extreme")
    ]


def _registered_custom_ids() -> set[str]:
    """库内由图纸生成并落库的自定义动作 ID（排除标准动作、基元与 idle）。

    自定义动作的 ID 是运行时新建的，不可能预先写进 VALID_ACTIONS；
    落库后它就是"已声明"的运行时动作，和静态标准一样只有一个归属。
    """
    return {
        k for k in _library
        if k not in VALID_ACTION_SET
        and not k.startswith("p_")
        and k not in ("breath", "sway", "extreme")
    }


def _guard_composable_name(action_id: str, source: str) -> str | None:
    """关键词命中 / 进入 compose 前的强制闸门。

    等价于 assert action_id in VALID_ACTIONS and action_id in <library 动作名集合>。
    这里不直接抛 AssertionError（避免请求 500）：失败先记录结构化日志，
    再返回显式错误码，绝不静默继续。
    """
    declared = action_id in VALID_ACTION_SET or action_id in _registered_custom_ids()
    implemented = action_id in _library
    if declared and implemented:
        return None
    _log.warning(json.dumps({
        "event": "action_rejected",
        "action_id": action_id,
        "source": source,
        "in_valid_actions": action_id in VALID_ACTION_SET,
        "in_library": implemented,
        "error": "action_invalid",
    }, ensure_ascii=False))
    return "action_invalid"


# 只有 3D 角色窗实现的动作：不进入 Live2D 的 VALID_ACTIONS（后者要求参数曲线实现），
# 由 3D 渲染层直接播放同名配方。名字与触发词在这里单列，避免污染语义标准。
VRM_ONLY_ACTIONS: dict[str, str] = {
    "peek": "偷看",
    "march": "原地踏步",
}
VRM_ONLY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "peek": ("偷看", "偷偷看", "瞄一眼", "瞄一下", "探头"),
    "march": ("原地踏步", "踏步", "踏步走", "踏步走两步"),
}


def is_vrm_only(action_id: str | None) -> bool:
    return bool(action_id) and action_id in VRM_ONLY_ACTIONS


def vrm_only_timeline(action_id: str) -> dict:
    """3D 专属动作只需要 action_id（曲线在渲染层 actions.json 里）。"""
    return {
        "action_id": action_id,
        "action_name": VRM_ONLY_ACTIONS.get(action_id, action_id),
        "duration": 4.0 if action_id == "march" else 3.0,
    }


def detect_action_intent(user_input: str) -> str | None:
    """识别用户是否在要求做动作，返回动作 ID；无意图返回 None。

    纯规则实现，零延迟、零成本。提问语气（"你会挥手吗"）不算指令。
    """
    text = (user_input or "").strip()
    if not text:
        return None

    matched: str | None = None
    for action_id, words in VRM_ONLY_KEYWORDS.items():
        if any(w in text for w in words):
            matched = action_id
            break
    if matched is None:
        for action_id, words in ACTION_KEYWORDS.items():
            if any(w in text for w in words):
                matched = action_id
                break
    if matched is None:
        return None

    # 关键词命中后立刻过闸门：未声明或未实现的名字不允许继续流向 compose
    # 3D 专属动作不经过 Live2D 动作库，由渲染层直接播放
    if not is_vrm_only(matched) and _guard_composable_name(matched, "keyword_rule") is not None:
        return None

    is_command = any(h in text for h in _COMMAND_HINTS)
    # "吗" 出现在句中或句尾都算提问（"你会挥手吗？"）
    is_question = (any(h in text for h in _QUESTION_HINTS)
                   or "吗" in text or text.endswith(_QUESTION_TAIL))
    if is_question and not is_command:
        print(f"[动作] 命中 {matched} 但判为提问，忽略: {text!r}")
        return None
    print(f"[动作] 明确命令命中: {text!r} -> {matched}")
    return matched


# 自然动作冷却：普通聊天里角色随情绪/内容自然做动作，15 秒内不重复，
# 避免「每句都动一下」的机械感。
_NATURAL_ACTION_COOLDOWN = 15.0
_last_natural_action_time = 0.0


def detect_action_in_reply(reply_text: str) -> str | None:
    """从大模型回复文本里识别「自然动作」（角色自己说到害羞就害羞）。

    与 detect_action_intent 的区别：
      - detect_action_intent 面向「用户明确命令」（有提问语气判断）；
      - 本函数面向「回复文本」，只做关键词命中 + 库里存在 + 冷却窗口，
        零 LLM 成本、零延迟，绝不额外请求大模型。
    """
    global _last_natural_action_time
    now = time.time()
    if now - _last_natural_action_time < _NATURAL_ACTION_COOLDOWN:
        return None  # 冷却期

    text = (reply_text or "").strip()
    if not text:
        return None
    for action_id, words in ACTION_KEYWORDS.items():
        if any(w in text for w in words):
            if _guard_composable_name(action_id, "reply_keyword") is None:
                _last_natural_action_time = now
                return action_id
    return None


def emotion_to_action(emotion: str) -> str | None:
    """情绪 → 动作：开心自动微笑、难过自动低头。

    纯映射 + 库里存在判断，零 LLM 成本。情绪驱动不占自然动作的冷却窗口
    （情绪是持续状态，跟"文本关键词命中"是两回事），但这里也复用同一个
    冷却，避免连续多轮都因同一情绪重复动作。
    """
    global _last_natural_action_time
    action_id = EMOTION_ACTION.get((emotion or "").strip())
    if not action_id:
        return None
    if _guard_composable_name(action_id, "emotion_map") is not None:
        return None
    now = time.time()
    if now - _last_natural_action_time < _NATURAL_ACTION_COOLDOWN:
        return None
    _last_natural_action_time = now
    return action_id


# =====================================================================
# 自由动作生成：库里没有的动作，先询问用户，确认后由 LLM 生成图纸并落库。
# =====================================================================

# 待确认动作：session_id -> {"action_id", "action_name", "is_free"}
# 有界队列：前端不回应确认时旧会话不能无限堆积（上限 50，超限淘汰最旧）
_PENDING_ACTIONS_LIMIT = 50
_pending_actions: collections.OrderedDict[str, dict] = collections.OrderedDict()


def has_action(action_id: str) -> bool:
    """动作是否已在库中。"""
    return action_id in _library


def detect_action_request(user_input: str) -> dict | None:
    """识别「用户要求做动作」，返回动作意图 dict 或 None。

    返回 dict：{"action_id", "action_name", "is_free"}
      - is_free=False：命中预设动作关键词（库内或库外预设动作）
      - is_free=True：命令语气 + 任意动作描述（"帮我比个心"→ 比个心），
        走 LLM 自由生成图纸。

    这是动作引擎的核心：不局限于预设动作，用户说任意动作都能尝试生成。
    """
    text = (user_input or "").strip()
    if not text:
        return None

    # 1) 先查预设关键词（点头/摇头/挥手/害羞/...）
    preset = detect_action_intent(text)
    if preset:
        return {
            "action_id": preset,
            "action_name": ACTION_NAMES.get(preset, preset),
            "is_free": False,
        }

    # 2) 命令语气 + 自由动作描述（"帮我比个心"/"给我飞个吻"）
    if any(h in text for h in _COMMAND_HINTS):
        desc = text
        for h in _COMMAND_HINTS:
            if h in text:
                desc = text.split(h, 1)[1].strip()
                break
        desc = desc.strip("吧呢啊哦呀哟！。，~～ ")
        if len(desc) >= 1:
            return {
                "action_id": custom_motion_id(desc),
                "action_name": desc,
                "is_free": True,
            }
    return None


def set_pending_action(session_id: str, intent: dict) -> None:
    """记录待确认动作（库里没有，等用户肯定后生成），超限淘汰最旧条目。"""
    _pending_actions[session_id] = intent
    _pending_actions.move_to_end(session_id)
    while len(_pending_actions) > _PENDING_ACTIONS_LIMIT:
        oldest_session, _ = _pending_actions.popitem(last=False)
        _log.warning(
            "待确认动作队列超过上限 %d，淘汰最旧条目: session=%s",
            _PENDING_ACTIONS_LIMIT, oldest_session)


def get_pending_action(session_id: str) -> dict | None:
    return _pending_actions.get(session_id)


def clear_pending_action(session_id: str) -> dict | None:
    return _pending_actions.pop(session_id, None)


def is_confirmation(text: str) -> bool | None:
    """识别用户对「要不要学这个动作」的回复。

    True=肯定（生成），False=否定（不生成），None=没表态（正常聊天）。
    """
    t = (text or "").strip()
    if not t:
        return None
    # 否定优先（"不要"里也含"要"，必须先判否定）
    if any(w in t for w in ("不要", "不了", "不用", "算了", "别", "不学",
                            "不做", "不试", "没", "不")):
        return False
    # 肯定
    if any(w in t for w in ("好", "要", "学", "可以", "行", "嗯", "生成",
                            "做", "试", "来", "当然", "ok", "OK", "Ok")):
        return True
    return None


def _parse_json_object(raw: str) -> dict | None:
    """从大模型输出里抠出第一个完整 JSON 对象（容忍 ```json 包裹）。"""
    if not raw:
        return None
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            obj = json.loads(text[start:end + 1])
        except (json.JSONDecodeError, ValueError):
            return None
    return obj if isinstance(obj, dict) else None


def _run_coroutine_sync(coro_factory):
    """在子线程的独立事件循环里执行协程。

    即便底层 HTTP 客户端退化成同步阻塞实现，也只会卡住这个子线程，
    不会冻结 FastAPI 的主事件循环。
    """
    return asyncio.run(coro_factory())


def _build_action_blueprint(data: dict, requested_id: str) -> ActionBlueprint:
    """严格构造动作图纸并做 motion_id 白名单校验。

    这里刻意不做 try/except：ValidationError / ValueError 一律抛给 _design_action
    的外层统一记录（motion_id、错误类型、截断后的原始 payload），
    绝不静默回落到任何默认图纸。
    """
    blueprint = ActionBlueprint(**data)
    # 允许集合 = 动作库现有 ID + 本次请求的 ID（新动作落库前天然不在库里）
    allowed = set(_library.keys()) | {requested_id}
    # 等价于 assert blueprint.motion_id in allowed，但避免 assert 被 -O 优化掉
    if blueprint.motion_id not in allowed:
        raise ValueError(
            f"motion_id 不在动作库/本次请求内: {blueprint.motion_id!r}")
    return blueprint


async def _design_action(action_id: str, action_name: str | None = None) -> dict | None:
    """库里没有该动作时，单独让大模型输出一份动作图纸。

    超时直接抛 TimeoutError，由 resolve_action 统一降级；其余任何失败都
    记录结构化日志 + 计数后返回 None（降级但绝不无声）。
    """
    name = action_name or ACTION_NAMES.get(action_id, action_id)
    try:
        raw = await asyncio.wait_for(
            asyncio.to_thread(
                _run_coroutine_sync,
                lambda: llm_chat(
                    [
                        {"role": "system", "content": _DESIGN_SYSTEM},
                        {"role": "user", "content": (
                            f"请生成动作 {name}（motion_id = {action_id}）"
                            "的 Live2D 参数图纸，时长 1.5 秒。"
                            "只能输出 JSON，绝对不要输出多余的字！"
                        )},
                    ],
                    timeout=DESIGN_TIMEOUT,
                    # 强制 JSON Mode：DeepSeek 保证输出合法 JSON，不再靠正则祈祷
                    response_format={"type": "json_object"},
                ),
            ),
            timeout=DESIGN_TIMEOUT,
        )
    except asyncio.TimeoutError:
        raise
    except Exception as e:
        _record_design_degrade(
            "llm_request_failed",
            requested_motion_id=action_id,
            motion_id=None,
            error_type=type(e).__name__,
            error=str(e),
        )
        return None

    spec = _parse_json_object(raw)
    if spec is None:
        _record_design_degrade(
            "non_json_payload",
            requested_motion_id=action_id,
            motion_id=None,
            error_type="JSONDecodeError",
            payload=_truncate_payload(raw),
        )
        return None

    # 严格构造 + 白名单校验：只有两步都通过，图纸才允许流向 db.save_custom_motion
    try:
        blueprint = _build_action_blueprint(spec, action_id)
    except ValidationError as e:
        _record_design_degrade(
            "blueprint_invalid",
            requested_motion_id=action_id,
            motion_id=spec.get("motion_id"),
            error_type=type(e).__name__,
            error_count=e.error_count(),
            errors=[
                {
                    "loc": ".".join(str(p) for p in err["loc"]),
                    "type": err["type"],
                    "msg": err["msg"],
                }
                for err in e.errors()[:5]
            ],
            payload=_truncate_payload(raw),
        )
        return None
    except ValueError as e:
        _record_design_degrade(
            "motion_id_not_allowed",
            requested_motion_id=action_id,
            motion_id=spec.get("motion_id"),
            error_type=type(e).__name__,
            error=str(e),
            payload=_truncate_payload(raw),
        )
        return None

    designed = blueprint.model_dump()
    if not designed.get("name"):
        designed["name"] = name
    print(f"[motion] 大模型设计了新动作: {json.dumps(designed, ensure_ascii=False)}")
    return designed


async def _ensure_action(action_id: str, action_name: str | None = None) -> bool:
    """确保动作在库里：没有则设计 + 落库 + 重载。"""
    if action_id in _library:
        return True

    spec = await _design_action(action_id, action_name)
    if spec is None:
        return False
    # 校验图纸能否反序列化成基元
    if primitive_from_config(action_id, spec) is None:
        print(f"[motion] 图纸非法（无有效 curves），放弃动作 {action_id}")
        return False

    name = str(spec.get("name") or action_name or ACTION_NAMES.get(action_id, action_id))
    if not db.save_custom_motion(action_id, name, spec):
        print(f"[motion] 动作图纸落库失败: {action_id}")
        return False
    reload_library()
    print(f"[motion] 已固化新动作: {name} -> {action_id}")
    return True


@lru_cache(maxsize=8)
def _scan_model_params(model_path: str, mtime: float) -> frozenset[str]:
    """体检结果：模型 .cdi3/.model3 里真实存在的参数 ID（按 mtime 缓存）。"""
    try:
        return frozenset(extract_model_parameters(model_path))
    except Exception as e:
        print(f"[motion] 模型参数体检失败，本次不做白名单过滤: {e}")
        return frozenset()


def current_param_whitelist() -> set[str] | None:
    """当前激活模型可用的参数白名单；无法确定时返回 None（不过滤）。

    来源与 profiles.json 对齐：
      1. profiles.json 里为当前模型声明的真实参数 ID（人工覆盖，优先生效）；
      2. 体检结果（.cdi3/.model3 实际参数），覆盖 profiles 未登记的画师自定义参数。
    profiles.json 目前不存在时，等价于只用体检结果；1-D 补齐后自动并入。
    """
    model_path = active_model_path()
    if model_path is None:
        return None
    ids = _scan_model_params(str(model_path), model_path.stat().st_mtime)
    # build_model_profile 已合并 profiles.json 覆盖与体检结果
    declared = {p for p in build_model_profile().values() if p}
    whitelist = set(ids) | declared
    if not ids:
        # 体检失败时 declared 只是默认映射，按它过滤会误删画师自定义参数
        return None
    return whitelist


def _filter_timeline_params(timeline: dict, whitelist: set[str]) -> dict:
    """删掉白名单外的参数（含 fallback 补进来的轨道），再返回给调用方。"""
    tracks = timeline.get("timeline")
    params_block = timeline.get("params")
    if not isinstance(tracks, dict):
        return timeline
    dropped = sorted(p for p in tracks if p not in whitelist)
    for param in dropped:
        tracks.pop(param, None)
        if isinstance(params_block, dict):
            params_block.pop(param, None)
    if dropped:
        print(f"[motion] 白名单外参数已过滤: {', '.join(dropped)}")
    return timeline


def compose_action(action_id: str) -> dict | None:
    """把动作 ID 交给 LayeredMotionEngine 合成 timeline（带 idle 呼吸层）。"""
    if action_id not in _library:
        return None
    whitelist = current_param_whitelist()
    try:
        timeline = _engine.compose(
            [{"id": action_id, "weight": 1.0}], model_whitelist=whitelist)
        # 本地静默代偿：模型缺参数时由规则表换通道，不经过大模型
        timeline = apply_silent_fallback(
            timeline, action_id, build_model_profile())
    except Exception as e:
        print(f"[motion] 动作合成失败 {action_id}: {e}")
        return None
    # compose 内部已按白名单筛过，但 fallback 补轨发生在之后，这里必须再筛一次
    if whitelist is not None:
        timeline = _filter_timeline_params(timeline, whitelist)
    timeline.update({
        "action_id": action_id,
        "action_name": ACTION_NAMES.get(action_id, action_id),
        # 后端已自动固化，前端无需再询问"要不要记住"
        "auto_saved": True,
    })
    print(f"[motion] 动作合成成功: {action_id} "
          f"{len(timeline['timeline'])} 个参数 duration={timeline['duration']}s")
    return timeline


async def resolve_action(action_id: str | None,
                         action_name: str | None = None,
                         timeout: float = DESIGN_TIMEOUT
                         ) -> tuple[dict | None, str | None]:
    """完整动作管线：查库 →（缺失）设计并落库 → 合成 timeline。

    返回 (timeline, error)。任何失败都降级为 (None, 错误码)，绝不向路由层抛异常。
    错误码：action_timeout（3 秒熔断）/ action_failed（生成或落库失败）
            / action_invalid（名字未通过 VALID_ACTIONS + 动作库闸门）。
    """
    if not action_id:
        return None, None
    try:
        ok = await asyncio.wait_for(
            _ensure_action(action_id, action_name), timeout=timeout)
    except asyncio.TimeoutError:
        print("[动作] 生成新动作失败，已降级: 超时")
        return None, "action_timeout"
    except Exception as e:
        print(f"[动作] 生成新动作失败，已降级: {e}")
        return None, "action_failed"
    if not ok:
        print("[动作] 生成新动作失败，已降级")
        return None, "action_failed"
    # 入口闸门：进入 compose 前必须"已声明 + 已实现"，失败返回显式错误码
    guard_error = _guard_composable_name(action_id, "resolve_action")
    if guard_error is not None:
        return None, guard_error
    timeline = compose_action(action_id)
    if timeline is None:
        print("[动作] 生成新动作失败，已降级: 合成失败")
        return None, "action_failed"
    return timeline, None
