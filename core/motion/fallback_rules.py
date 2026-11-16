"""动作参数缺失时的本地静默代偿规则。

大模型只负责“选动作、定强度”，绝不负责降级：
模型缺哪个语义参数，就由这里确定性地换成等效通道，且不修改任何 LLM 文本。
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

from .model_inspector import extract_model_parameters
from .semantic_standards import ACTION_TO_PARAMS
from .specs import STANDARD_PARAMS

# 语义参数缺失 → 替代语义（按顺序取第一个可用的）
FALLBACK_RULES = {
    "arm_raise_l": ["body_roll", "head_roll"],
    "arm_raise_r": ["body_roll", "head_roll"],
    "leg_move_l": ["body_pitch"],
    "leg_move_r": ["body_pitch"],
    "blush": ["eye_open"],  # 没脸红，就闭眼/眨眼
}

# 语义 → Cubism 官方通用参数（profiles.json 缺省时的默认映射）
DEFAULT_SEMANTIC_TO_PARAM = {
    "head_pitch": "ParamAngleY",
    "head_yaw": "ParamAngleX",
    "head_roll": "ParamAngleZ",
    "eye_open": "ParamEyeLOpen",
    "mouth_smile": "ParamMouthForm",
    "blush": "ParamCheek",
    "body_roll": "ParamBodyAngleZ",
    "body_pitch": "ParamBodyAngleX",
    "arm_raise_l": "ParamArmLA",
    "arm_raise_r": "ParamArmRA",
    "leg_move_l": "ParamLegL",
    "leg_move_r": "ParamLegR",
}

# 代偿轨道的摆动幅度（会被参数上下限再次裁剪）
_AMPLITUDE = {
    "head_pitch": 8.0,
    "head_yaw": 8.0,
    "head_roll": 10.0,
    "eye_open": 1.0,
    "mouth_smile": 0.6,
    "blush": 0.8,
    "body_roll": 8.0,
    "body_pitch": 5.0,
    "arm_raise_l": 20.0,
    "arm_raise_r": 20.0,
    "leg_move_l": 15.0,
    "leg_move_r": 15.0,
}

# 代偿轨道相对原始轨道的权重放大
FALLBACK_WEIGHT = 1.2

_MOTION_DIR = Path(__file__).resolve().parent
_PROFILE_PATH = _MOTION_DIR / "profiles.json"
_MODELS_CONFIG = _MOTION_DIR.parents[1] / "shell" / "assets" / "live2d" / "models_config.json"
_MODELS_DIR = _MODELS_CONFIG.parent


def _read_json(path: Path):
    try:
        with path.open("r", encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def active_model_path() -> Path | None:
    """读取前端当前激活的模型（models_config.json 的 active_model）。"""
    config = _read_json(_MODELS_CONFIG)
    if not isinstance(config, dict):
        return None
    rel = str(config.get("active_model") or "").strip()
    if not rel:
        return None
    path = (_MODELS_DIR / rel).resolve()
    return path if path.is_file() else None


def load_profiles() -> dict:
    """读取手写的 profiles.json；不存在时返回空字典。

    结构：{"模型名": {"语义名": "真实参数ID 或 null"}}
    """
    data = _read_json(_PROFILE_PATH)
    if not isinstance(data, dict):
        return {}
    models = data.get("models")
    return models if isinstance(models, dict) else data


def _profile_names(model_path: Path | None) -> list[str]:
    if model_path is None:
        return []
    name = model_path.name.replace(".model3.json", "")
    return [name, model_path.stem.replace(".model3", "")]


@lru_cache(maxsize=8)
def _model_param_ids(model_path: str, mtime: float) -> frozenset:
    try:
        return frozenset(extract_model_parameters(model_path))
    except Exception:
        return frozenset()


def build_model_profile() -> dict:
    """生成 {语义: 真实参数ID | None}，用于判断当前模型是否支持。"""
    model_path = active_model_path()
    overrides: dict = {}
    profiles = load_profiles()
    for name in _profile_names(model_path):
        entry = profiles.get(name)
        if isinstance(entry, dict):
            overrides = entry
            break

    param_ids = None
    if model_path is not None:
        ids = _model_param_ids(str(model_path), model_path.stat().st_mtime)
        param_ids = ids if ids else None

    profile: dict = {}
    for semantic, default_id in DEFAULT_SEMANTIC_TO_PARAM.items():
        if semantic in overrides:
            profile[semantic] = overrides[semantic]
        elif param_ids is not None:
            profile[semantic] = default_id if default_id in param_ids else None
        else:
            profile[semantic] = default_id
    return profile


def silent_fallback_plan(action_id: str, profile: dict) -> list[dict]:
    """动作需要的语义 → 实际要写入的轨道（已去重、带权重）。"""
    required = ACTION_TO_PARAMS.get(action_id)
    if not required:
        return []

    plan, seen = [], set()
    for semantic in required:
        param = profile.get(semantic)
        if param:
            if param not in seen:
                seen.add(param)
                plan.append({"semantic": semantic, "param": param,
                             "weight": 1.0})
            continue
        # 当前模型不支持该语义 → 静默换成替代语义
        for fallback in FALLBACK_RULES.get(semantic, []):
            fb_param = profile.get(fallback)
            if not fb_param or fb_param in seen:
                continue
            seen.add(fb_param)
            plan.append({"semantic": fallback, "param": fb_param,
                         "weight": FALLBACK_WEIGHT})
    return plan


def _samples(semantic: str, param: str, spec, duration: float,
             weight: float, fps: int = 30) -> list[dict]:
    n = max(2, int(round(duration * fps)) + 1)
    amp = _AMPLITUDE.get(semantic, 5.0) * weight
    out = []
    for i in range(n):
        progress = i / (n - 1)
        if semantic == "eye_open":
            # 闭眼再睁开
            v = spec.default * (1.0 - 0.85 * math.sin(math.pi * progress) ** 4)
        elif semantic in ("mouth_smile", "blush"):
            v = spec.default + amp * math.sin(math.pi * progress)
        else:
            v = spec.default + amp * math.sin(2.0 * math.pi * progress)
        v = max(spec.min, min(spec.max, v))
        out.append({"t": round(i / fps, 4), "v": round(v, 4)})
    return out


def apply_silent_fallback(timeline: dict, action_id: str,
                          profile: dict | None = None) -> dict:
    """在已合成的 Timeline 上补齐缺失语义轨道，全程静默、无 LLM 参与。"""
    if not isinstance(timeline, dict):
        return timeline
    profile = profile if profile is not None else build_model_profile()
    plan = silent_fallback_plan(action_id, profile)
    if not plan:
        return timeline

    tracks = timeline.get("timeline")
    params_block = timeline.get("params")
    if not isinstance(tracks, dict) or not isinstance(params_block, dict):
        return timeline

    duration = float(timeline.get("duration") or 1.5)
    added = 0
    for item in plan:
        param = item["param"]
        if param in tracks:
            continue  # 已有轨道，去重
        spec = STANDARD_PARAMS.get(param)
        if spec is None:
            continue  # 画师自定义参数无法按标准范围合成，静默跳过
        tracks[param] = _samples(item["semantic"], param, spec,
                                 duration, item["weight"])
        params_block[param] = {
            "min": spec.min, "max": spec.max, "default": spec.default}
        added += 1

    if added:
        timeline["fallback_tracks"] = added
    return timeline
