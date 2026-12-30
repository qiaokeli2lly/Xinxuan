"""安全层：硬规则拦截，优先于大模型执行。纯规则，不调 LLM，不写数据库。"""

_CRISIS_KEYWORDS = [
    "不想活", "自杀", "自尽", "割腕", "结束生命", "想死", "轻生", "跳楼",
]

_EXTREME_KEYWORDS = [
    "崩溃了", "活不下去", "极度绝望", "绝望", "撑不下去", "受不了了",
]

_DEPENDENCY_KEYWORDS = [
    "只有你懂我", "你是我唯一的朋友", "我不能没有你", "只有你陪着我",
    "离不开你", "只相信你",
]


def _hit(user_input: str, keywords: list[str]) -> str | None:
    for kw in keywords:
        if kw in user_input:
            return kw
    return None


def check_safety(user_input: str) -> dict:
    kw = _hit(user_input, _CRISIS_KEYWORDS)
    if kw:
        return {"safe": False, "reason": f"命中危机词：{kw}",
                "action": "crisis_intervention"}

    kw = _hit(user_input, _EXTREME_KEYWORDS)
    if kw:
        return {"safe": False, "reason": f"命中极端情绪词：{kw}",
                "action": "emotional_support"}

    kw = _hit(user_input, _DEPENDENCY_KEYWORDS)
    if kw:
        return {"safe": False, "reason": f"命中强依赖词：{kw}",
                "action": "dependency_warning"}

    return {"safe": True, "reason": None, "action": None}
