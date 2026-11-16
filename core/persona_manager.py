"""人格管理器：预设人设切换 + 剧本解析（纯 Python，无第三方插件）。

剧本解析会调用现有配置中的 DeepSeek API 提取大五人格，写回 agent_personality，
并把 agent_state 的 PAD 归零（重置换心情）。
"""

import json
import re
from datetime import datetime

import httpx

try:
    from .config import settings
    from . import db
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    from config import settings
    import db

# 预设人设：大五人格 OCEAN 基线
PRESETS = {
    "傲娇": {"openness": 0.5, "conscientiousness": 0.6, "extraversion": 0.7,
             "agreeableness": 0.2, "neuroticism": 0.6},
    "温柔": {"openness": 0.6, "conscientiousness": 0.8, "extraversion": 0.5,
             "agreeableness": 0.9, "neuroticism": 0.2},
    "高冷": {"openness": 0.7, "conscientiousness": 0.9, "extraversion": 0.2,
             "agreeableness": 0.3, "neuroticism": 0.1},
    "活泼": {"openness": 0.8, "conscientiousness": 0.4, "extraversion": 0.9,
             "agreeableness": 0.8, "neuroticism": 0.4},
}

_PRESET_HINT = "、".join(PRESETS)

# 模型可能用缩写键名，这里统一映射
_KEY_ALIASES = {
    "o": "openness", "openness": "openness",
    "c": "conscientiousness", "conscientiousness": "conscientiousness",
    "e": "extraversion", "extraversion": "extraversion",
    "a": "agreeableness", "agreeableness": "agreeableness",
    "n": "neuroticism", "neuroticism": "neuroticism",
}

_SCRIPT_PROMPT = (
    "阅读以下剧本，提取角色大五人格（O, C, E, A, N），直接输出 JSON，不要任何解释文字。"
    "每个维度取值 0 到 1 之间的小数，键名使用 openness、conscientiousness、"
    "extraversion、agreeableness、neuroticism。\n\n剧本：\n{script}"
)


def _reset_pad() -> None:
    """切换人设后清空心情，避免旧情绪带到新人设里。"""
    db.update_agent_state(
        pad_p=0.0, pad_a=0.0, pad_d=0.0,
        last_update_time=datetime.now().isoformat(),
    )


def apply_preset(preset_name: str) -> str:
    """按名字切换预设人设，成功返回提示语。"""
    name = (preset_name or "").strip()
    preset = PRESETS.get(name)
    if preset is None:
        return f"【系统】没有这个预设。可选人设：{_PRESET_HINT}。发送 /人设 名字 切换"
    db.update_personality(**preset)
    _reset_pad()
    return f"【系统】已切换为【{name}】人设。"


def _call_llm(prompt: str) -> str:
    resp = httpx.post(
        "https://api.deepseek.com/chat/completions",
        headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
        json={
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "response_format": {"type": "json_object"},
        },
        timeout=60,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"DeepSeek {resp.status_code}: {resp.text}")
    return resp.json()["choices"][0]["message"]["content"] or ""


def _extract_json(text: str) -> dict:
    """从模型输出里抠出 JSON 对象（容忍 ```json 包裹）。"""
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    match = re.search(r"\{.*\}", cleaned, re.S)
    if not match:
        raise ValueError("模型返回中没有 JSON")
    return json.loads(match.group(0))


def parse_script_to_personality(script: str) -> str:
    """解析剧本文字，提取大五人格并写入数据库。"""
    content = (script or "").strip()
    if not content:
        return "【系统】剧本内容为空，请用 /剧本 后面接故事文本。"

    raw = _call_llm(_SCRIPT_PROMPT.format(script=content))
    data = _extract_json(raw)

    values = {}
    for key, value in data.items():
        field = _KEY_ALIASES.get(str(key).strip().lower())
        if field is not None:
            try:
                values[field] = max(0.0, min(1.0, float(value)))
            except (TypeError, ValueError):
                continue
    if not values:
        return "【系统】剧本解析失败：没有识别到有效的人格数值。"

    db.update_personality(**values)
    _reset_pad()
    return "【系统】剧本已解析！当前性格基线已更新。"
