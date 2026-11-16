"""动作意图路由与确定性动作管线。

不再依赖大模型在聊天文本里附带 [ACTION] 标签：
1. detect_action_intent() 用系统级关键词规则识别"用户想让她做动作"；
2. 库里已有 → 直接合成；
3. 库里没有 → 单独问一次大模型要"动作图纸 JSON"，落库后合成；
4. 动作分支使用独立本地垫场话，普通聊天才进入 RAG 与聊天大模型。
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from enum import Enum

from pydantic import BaseModel, Field, ValidationError

try:
    from .. import db
    from ..llm_provider import chat as llm_chat
    from ..motion.library import (
        build_library, custom_motion_id, primitive_from_config)
    from ..motion.engine import LayeredMotionEngine
    from ..motion.fallback_rules import (
        apply_silent_fallback, build_model_profile)
    from ..motion.semantic_standards import VALID_ACTIONS
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db
    from llm_provider import chat as llm_chat
    from motion.library import (
        build_library, custom_motion_id, primitive_from_config)
    from motion.engine import LayeredMotionEngine
    from motion.fallback_rules import (
        apply_silent_fallback, build_model_profile)
    from motion.semantic_standards import VALID_ACTIONS


# 封闭的动作语义枚举：不在标准里的动作名一律拦截。
ActionName = Enum("ActionName", {name: name for name in VALID_ACTIONS}, type=str)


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


# 动作 ID → 中文名（用于 Prompt 展示和日志）
ACTION_NAMES = {
    "wave": "挥手",
    "raise_hand": "举手",
    "nod": "点头",
    "shake_head": "摇头",
    "shy": "害羞",
    "greet": "打招呼",
    "dance": "跳舞",
    "spin": "转圈",
    "blink": "眨眼",
    "smile": "微笑",
    "sad": "难过",
    "blow_heart": "比心",
    "bow": "鞠躬",
    "blow_kiss": "飞吻",
    "hug": "拥抱",
    "salute": "敬礼",
}

# 关键词 → 动作 ID（顺序有意义：先匹配更具体的）
ACTION_KEYWORDS = {
    "wave": ("挥手", "挥挥手", "挥一下", "招手", "拜拜", "再见"),
    "raise_hand": ("举手", "抬手", "抬起手"),
    "nod": ("点头", "点个头", "点点头"),
    "shake_head": ("摇头", "摇摇头", "摇一摇", "摇摇"),
    "shy": ("害羞", "脸红", "不好意思", "想你", "想你了", "想你啦"),
    "greet": ("打招呼", "问好", "招呼"),
    "dance": ("跳舞", "跳个舞", "跳一段", "起舞"),
    "spin": ("转圈", "转个圈", "旋转"),
    "blink": ("眨眼", "wink"),
    "sad": ("难过", "伤心", "委屈", "不开心", "想哭"),
    "smile": ("开心", "高兴", "笑一个", "微笑"),
    "blow_heart": ("比心", "比个心", "比心心", "爱心"),
    "bow": ("鞠躬", "鞠个躬", "弯腰"),
    "blow_kiss": ("飞吻", "飞个吻", "亲一个", "么么哒"),
    "hug": ("拥抱", "抱抱", "抱一个", "要抱抱"),
    "salute": ("敬礼", "敬个礼", "立正"),
}

# 情绪（emotion_from_pad 返回值）→ 动作 ID：情绪驱动自然动作，零 LLM 成本。
# 只映射「正向/负向」两类最明显情绪，其余（calm/tired 等）不做，避免机械。
EMOTION_ACTION = {
    "happy": "smile",    # 开心 → 微笑
    "sad": "sad",        # 难过 → 低头
    "caring": "shy",     # 关心/害羞 → 害羞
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
    '格式：{"action":"nod","intensity":0.8,"name":"动作名","duration":1.5,'
    '"curves":{"参数名":{"values":[0,15,-15,0],"blend":"add"}}}。'
    f"action 只能从这些值中选择：{', '.join(VALID_ACTIONS)}；"
    "intensity 是 0~1 的强度。"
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


def detect_action_intent(user_input: str) -> str | None:
    """识别用户是否在要求做动作，返回动作 ID；无意图返回 None。

    纯规则实现，零延迟、零成本。提问语气（"你会挥手吗"）不算指令。
    """
    text = (user_input or "").strip()
    if not text:
        return None

    matched: str | None = None
    for action_id, words in ACTION_KEYWORDS.items():
        if any(w in text for w in words):
            matched = action_id
            break
    if matched is None:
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
            if action_id in _library:
                _last_natural_action_time = now
                return action_id
    return None


def emotion_to_action(emotion: str) -> str | None:
    """情绪 → 动作：开心自动微笑、难过自动低头、关心自动害羞。

    纯映射 + 库里存在判断，零 LLM 成本。情绪驱动不占自然动作的冷却窗口
    （情绪是持续状态，跟"文本关键词命中"是两回事），但这里也复用同一个
    冷却，避免连续多轮都因同一情绪重复动作。
    """
    global _last_natural_action_time
    action_id = EMOTION_ACTION.get((emotion or "").strip())
    if not action_id:
        return None
    if action_id not in _library:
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
_pending_actions: dict[str, dict] = {}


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
    """记录待确认动作（库里没有，等用户肯定后生成）。"""
    _pending_actions[session_id] = intent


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


async def _design_action(action_id: str, action_name: str | None = None) -> dict | None:
    """库里没有该动作时，单独让大模型输出一份动作图纸。

    超时直接抛 TimeoutError，由 resolve_action 统一降级。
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
                            f"请生成动作 {name} 的 Live2D 参数图纸，时长 1.5 秒。"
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
        print(f"[motion] 动作设计请求失败: {e}")
        return None

    spec = _parse_json_object(raw)
    if spec is None:
        print(f"[motion] 动作设计返回非 JSON，已忽略: {raw[:120]}")
        return None

    # 封闭语义校验：action 必须在 VALID_ACTIONS 内，缺省时回落到本次请求的动作 ID
    spec.setdefault("action", action_id)
    try:
        intent = parse_action_intent(spec)
    except ValueError as e:
        print(f"[动作] 语义校验失败，已拦截: {e}")
        return None
    spec["action"] = intent.action.value
    spec["intensity"] = intent.intensity

    spec.setdefault("name", name)
    print(f"[motion] 大模型设计了新动作: {json.dumps(spec, ensure_ascii=False)}")
    return spec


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


def compose_action(action_id: str) -> dict | None:
    """把动作 ID 交给 LayeredMotionEngine 合成 timeline（带 idle 呼吸层）。"""
    if action_id not in _library:
        return None
    try:
        timeline = _engine.compose([{"id": action_id, "weight": 1.0}])
        # 本地静默代偿：模型缺参数时由规则表换通道，不经过大模型
        timeline = apply_silent_fallback(
            timeline, action_id, build_model_profile())
    except Exception as e:
        print(f"[motion] 动作合成失败 {action_id}: {e}")
        return None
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
    错误码：action_timeout（3 秒熔断）/ action_failed（生成或落库失败）。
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
    timeline = compose_action(action_id)
    if timeline is None:
        print("[动作] 生成新动作失败，已降级: 合成失败")
        return None, "action_failed"
    return timeline, None
