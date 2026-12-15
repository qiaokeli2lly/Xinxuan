import math
import re
from .easing import Easing
from .tracks import Keyframe, ParamTrack
from .primitives import ParamPrimitive, CompositePrimitive, ProceduralPrimitive, ChildLink
from .specs import STANDARD_PARAMS

# 常见中文动作名 → 库内英文 ID，方便"挥手"直接落成 wave 这种可复用动作
_NAME_TO_ID = {
    "挥手": "wave",
    "招手": "wave",
    "点头": "nod",
    "害羞": "shy",
    "打招呼": "greet",
    "问好": "greet",
    "下蹲": "squat",
    "蹲下": "squat",
    "高抬腿": "high_knee",
    "抬腿": "high_knee",
    "弯腰": "bow",
    "鞠躬": "bow",
    "转身": "spin",
    "转个身": "spin",
}


def custom_motion_id(name: str) -> str:
    """把动作名转成稳定的库 ID（英文名直接用，中文查表/加 custom_ 前缀）。"""
    raw = (name or "").strip()
    if not raw:
        return "custom_action"
    if raw in _NAME_TO_ID:
        return _NAME_TO_ID[raw]
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", raw):
        return raw.lower()
    safe = re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff]", "", raw)
    return f"custom_{safe or 'action'}"


def primitive_from_config(motion_id: str, config: dict):
    """把 LLM 画的动作图纸反序列化为 ParamPrimitive。

    config 兼容两种格式（向后兼容旧图纸）：

    旧格式（values 直接是数组，默认 override）：
        {"name": "挥手", "duration": 1.5,
         "curves": {"ParamAngleZ": [0, 15, -15, 0]}}

    新格式（每个轨道可指定 blend 混合模式）：
        {"name": "挥手", "duration": 1.5,
         "curves": {"ParamAngleZ": {"values": [0,15,-15,0], "blend": "add"},
                    "ParamCheek": {"values": [0,1,0], "blend": "override"}}}

    缓动由这里默认套 ease_in_out_cubic，大模型不需要懂数学。
    非法/空数据返回 None，绝不抛异常。
    """
    if not isinstance(config, dict):
        return None
    curves = config.get("curves")
    if not isinstance(curves, dict) or not curves:
        return None
    try:
        duration = float(config.get("duration", 1.5))
    except (TypeError, ValueError):
        duration = 1.5
    duration = max(0.3, min(5.0, duration))

    tracks = []
    for param, raw in curves.items():
        spec = STANDARD_PARAMS.get(param)
        if spec is None:
            continue  # 只接受标准参数，避免写出模型不认识的通道
        # 兼容旧格式（list）与新格式（dict 带 values + blend）
        if isinstance(raw, dict):
            values = raw.get("values")
            blend = raw.get("blend", "override")
        elif isinstance(raw, list):
            values = raw
            blend = "override"
        else:
            continue
        if not isinstance(values, list) or len(values) < 2:
            continue
        if blend not in ("override", "add", "multiply"):
            blend = "override"
        nums = []
        for v in values:
            try:
                nums.append(float(v))
            except (TypeError, ValueError):
                nums = []
                break
        if len(nums) < 2:
            continue
        nums = [max(spec.min, min(spec.max, v)) for v in nums]
        # 均分时间：首帧 0.0，末帧 duration；缓动内置 ease_in_out_cubic
        last = len(nums) - 1
        keys = [Keyframe(round(i / last * duration, 4), nums[i],
                         Easing.ease_in_out_cubic)
                for i in range(len(nums))]
        tracks.append(ParamTrack(param, keys, blend))

    if not tracks:
        return None
    # priority 略高于基础基元，保证现场动作盖得住 idle 微动
    return ParamPrimitive(motion_id, duration, priority=30, tracks=tracks)


def _load_custom_motions(lib: dict) -> None:
    """从数据库加载已保存的自定义动作，注册进库。失败静默。"""
    try:
        try:
            from .. import db as _db
        except ImportError:
            import db as _db
        rows = _db.list_custom_motions()
    except Exception:
        return
    for row in rows:
        prim = primitive_from_config(row["motion_id"], row["config"])
        if prim is not None:
            lib[row["motion_id"]] = prim


def build_library():
    lib = {}
    lib["p_nod_pitch"] = ParamPrimitive("p_nod_pitch", 1.0, priority=10, tracks=[ParamTrack("ParamAngleY", [Keyframe(0.0, 0.0, Easing.ease_in_out_cubic), Keyframe(0.3, -18.0, Easing.ease_out_quad), Keyframe(0.7, 6.0, Easing.ease_in_out_cubic), Keyframe(1.0, 0.0)], "add")])
    lib["p_shy_pitch"] = ParamPrimitive("p_shy_pitch", 2.0, priority=5, tracks=[ParamTrack("ParamAngleY", [Keyframe(0.0, 0.0), Keyframe(0.4, -10.0), Keyframe(0.7, -8.0), Keyframe(1.0, 0.0)], "add")])
    lib["p_shy_roll"] = ParamPrimitive("p_shy_roll", 2.0, priority=5, tracks=[ParamTrack("ParamAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.4, 15.0), Keyframe(0.7, 12.0), Keyframe(1.0, 0.0)], "add")])
    lib["p_blush"] = ParamPrimitive("p_blush", 2.0, priority=5, tracks=[ParamTrack("ParamCheek", [Keyframe(0.0, 0.0), Keyframe(0.5, 1.0), Keyframe(1.0, 0.0)], "override")])
    lib["p_blink"] = ParamPrimitive("p_blink", 0.3, priority=20, tracks=[ParamTrack("ParamEyeLOpen", [Keyframe(0.0, 1.0), Keyframe(0.5, 0.1), Keyframe(1.0, 1.0)], "override"), ParamTrack("ParamEyeROpen", [Keyframe(0.0, 1.0), Keyframe(0.5, 0.1), Keyframe(1.0, 1.0)], "override")])
    lib["shy"] = CompositePrimitive("shy", [ChildLink(lib["p_shy_pitch"]), ChildLink(lib["p_shy_roll"]), ChildLink(lib["p_blush"], offset=0.2)])
    lib["nod"] = CompositePrimitive("nod", [ChildLink(lib["p_nod_pitch"])])
    lib["greet"] = CompositePrimitive("greet", [ChildLink(lib["nod"]), ChildLink(lib["p_blink"], offset=0.5), ChildLink(lib["p_shy_roll"], offset=0.2, weight=0.4)])
    # blink（眨眼）：关键词"眨眼/wink"的直接落点。此前只有 p_blink 基元，
    # 关键词命中后既不在库也不在 VALID_ACTIONS，必然失败；这里补上独立动作实现。
    lib["blink"] = CompositePrimitive("blink", [ChildLink(lib["p_blink"])])
    # wave（挥手）：半身模型没有手臂参数，用头部 + 身体的左右摆动模拟招手节奏
    lib["p_wave_roll"] = ParamPrimitive("p_wave_roll", 1.2, priority=6, tracks=[ParamTrack("ParamAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.2, 12.0), Keyframe(0.45, -8.0), Keyframe(0.7, 10.0), Keyframe(1.0, 0.0)], "add")])
    lib["p_wave_body"] = ParamPrimitive("p_wave_body", 1.2, priority=6, tracks=[ParamTrack("ParamBodyAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.3, 5.0), Keyframe(0.65, -4.0), Keyframe(1.0, 0.0)], "add")])
    lib["wave"] = CompositePrimitive("wave", [ChildLink(lib["p_nod_pitch"], weight=0.35), ChildLink(lib["p_wave_roll"]), ChildLink(lib["p_wave_body"]), ChildLink(lib["p_blink"], offset=0.6)])
    lib["breath"] = ProceduralPrimitive("breath", 3.0, priority=1, is_secondary=True).add_channel("ParamBreath", lambda t: math.sin(t * 2 * math.pi) * 0.5 + 0.5)
    lib["sway"] = ProceduralPrimitive("sway", 2.0, priority=2, is_secondary=True).add_channel("ParamBodyAngleZ", lambda t: math.sin(t * 2 * math.pi) * 5.0, "add")
    lib["extreme"] = ParamPrimitive("extreme", 1.0, priority=100, tracks=[ParamTrack("ParamAngleY", [Keyframe(0.0, 0.0), Keyframe(0.5, -60.0), Keyframe(1.0, 0.0)], "add")])
    # 情绪动作：微笑（眼睛微笑参数拉满）、难过（低头 + 眉毛下垂）。
    # 这些参数来自薇薇安模型的 .cdi3.json（ParamEyeLSmile/RSmile / ParamBrowLY/RY）。
    lib["smile"] = ParamPrimitive("smile", 1.5, priority=8, tracks=[
        ParamTrack("ParamEyeLSmile", [Keyframe(0.0, 0.0), Keyframe(0.3, 1.0), Keyframe(0.8, 0.8), Keyframe(1.5, 0.0)], "override"),
        ParamTrack("ParamEyeRSmile", [Keyframe(0.0, 0.0), Keyframe(0.3, 1.0), Keyframe(0.8, 0.8), Keyframe(1.5, 0.0)], "override"),
    ])
    lib["sad"] = ParamPrimitive("sad", 2.0, priority=8, tracks=[
        ParamTrack("ParamAngleY", [Keyframe(0.0, 0.0), Keyframe(0.5, -10.0), Keyframe(1.2, -8.0), Keyframe(2.0, 0.0)], "add"),
        ParamTrack("ParamBrowLY", [Keyframe(0.0, 0.0), Keyframe(0.5, -0.6), Keyframe(2.0, 0.0)], "override"),
        ParamTrack("ParamBrowRY", [Keyframe(0.0, 0.0), Keyframe(0.5, -0.6), Keyframe(2.0, 0.0)], "override"),
    ])
    # 摇头（否定）：头部左右快速摆动
    lib["shake_head"] = ParamPrimitive("shake_head", 1.0, priority=10, tracks=[
        ParamTrack("ParamAngleZ", [
            Keyframe(0.0, 0.0), Keyframe(0.1, -18.0), Keyframe(0.25, 18.0),
            Keyframe(0.4, -18.0), Keyframe(0.55, 18.0), Keyframe(0.7, -12.0),
            Keyframe(1.0, 0.0),
        ], "add"),
    ])
    # ============ 语义模板库：常见动作预定义，走零 LLM 关键词快路径 ============
    # 比心：身体前倾 + 脸颊泛红 + 头部微倾（半身模型用身体语言模拟爱心）
    lib["blow_heart"] = CompositePrimitive("blow_heart", [
        ChildLink(ParamPrimitive("p_heart_lean", 1.5, priority=8, tracks=[
            ParamTrack("ParamBodyAngleX", [Keyframe(0.0, 0.0), Keyframe(0.3, 8.0), Keyframe(0.9, 6.0), Keyframe(1.5, 0.0)], "add"),
        ])),
        ChildLink(ParamPrimitive("p_heart_blush", 1.5, priority=8, tracks=[
            ParamTrack("ParamCheek", [Keyframe(0.0, 0.0), Keyframe(0.3, 1.0), Keyframe(1.2, 0.6), Keyframe(1.5, 0.0)], "override"),
        ]), offset=0.1),
        ChildLink(ParamPrimitive("p_heart_tilt", 1.5, priority=8, tracks=[
            ParamTrack("ParamAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.4, 10.0), Keyframe(1.5, 0.0)], "add"),
        ])),
    ])
    # 鞠躬：身体深深前倾
    lib["bow"] = ParamPrimitive("bow", 1.8, priority=10, tracks=[
        ParamTrack("ParamBodyAngleX", [Keyframe(0.0, 0.0), Keyframe(0.4, 20.0), Keyframe(1.1, 20.0), Keyframe(1.6, 6.0), Keyframe(1.8, 0.0)], "add"),
    ])
    # 下蹲：Live2D 半身没有腿部骨骼，用身体下沉 + 前倾 + 头部补一点；
    # 3D 主实现由 pet_char 的 squat 动作负责，这里只保证语义链路能合成。
    lib["squat"] = ParamPrimitive("squat", 1.6, priority=10, tracks=[
        ParamTrack("ParamBodyAngleX", [Keyframe(0.0, 0.0), Keyframe(0.35, 8.0), Keyframe(1.1, 8.0), Keyframe(1.6, 0.0)], "add"),
        ParamTrack("ParamAngleX", [Keyframe(0.0, 0.0), Keyframe(0.35, -6.0), Keyframe(1.1, -6.0), Keyframe(1.6, 0.0)], "add"),
    ])
    # 高抬腿：半身回退通道用身体侧倾 + 头部摆动示意；3D 由 high_knee 负责。
    lib["high_knee"] = ParamPrimitive("high_knee", 1.4, priority=10, tracks=[
        ParamTrack("ParamBodyAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.3, 6.0), Keyframe(0.8, -6.0), Keyframe(1.4, 0.0)], "add"),
        ParamTrack("ParamAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.3, -5.0), Keyframe(0.8, 5.0), Keyframe(1.4, 0.0)], "add"),
    ])
    # 飞吻：眨眼 + 歪头 + 撅嘴
    lib["blow_kiss"] = CompositePrimitive("blow_kiss", [
        ChildLink(lib["p_blink"]),
        ChildLink(ParamPrimitive("p_kiss_tilt", 1.4, priority=8, tracks=[
            ParamTrack("ParamAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.4, 12.0), Keyframe(1.4, 0.0)], "add"),
        ])),
        ChildLink(ParamPrimitive("p_kiss_mouth", 1.4, priority=8, tracks=[
            ParamTrack("ParamMouthForm", [Keyframe(0.0, 0.0), Keyframe(0.3, 0.8), Keyframe(0.7, 0.6), Keyframe(1.4, 0.0)], "override"),
        ])),
    ])
    # 举手：身体侧转 + 微抬头（半身模型用身体语言模拟抬手）
    lib["raise_hand"] = ParamPrimitive("raise_hand", 1.5, priority=10, tracks=[
        ParamTrack("ParamBodyAngleY", [Keyframe(0.0, 0.0), Keyframe(0.3, 10.0), Keyframe(0.9, 8.0), Keyframe(1.5, 0.0)], "add"),
        ParamTrack("ParamAngleX", [Keyframe(0.0, 0.0), Keyframe(0.3, -8.0), Keyframe(1.5, 0.0)], "add"),
    ])
    # 拥抱：身体前倾 + 脸颊泛红（双手环抱的肢体语言）
    lib["hug"] = CompositePrimitive("hug", [
        ChildLink(ParamPrimitive("p_hug_lean", 1.6, priority=8, tracks=[
            ParamTrack("ParamBodyAngleX", [Keyframe(0.0, 0.0), Keyframe(0.4, 10.0), Keyframe(1.2, 8.0), Keyframe(1.6, 0.0)], "add"),
        ])),
        ChildLink(ParamPrimitive("p_hug_blush", 1.6, priority=8, tracks=[
            ParamTrack("ParamCheek", [Keyframe(0.0, 0.0), Keyframe(0.5, 0.8), Keyframe(1.6, 0.0)], "override"),
        ]), offset=0.1),
    ])
    # 敬礼：微抬头 + 挺胸（身体挺直）
    lib["salute"] = ParamPrimitive("salute", 1.2, priority=10, tracks=[
        ParamTrack("ParamAngleY", [Keyframe(0.0, 0.0), Keyframe(0.3, -8.0), Keyframe(1.2, 0.0)], "add"),
        ParamTrack("ParamBodyAngleX", [Keyframe(0.0, 0.0), Keyframe(0.3, -5.0), Keyframe(1.2, 0.0)], "add"),
    ])
    # 转圈：身体旋转一周
    lib["spin"] = ParamPrimitive("spin", 2.0, priority=10, tracks=[
        ParamTrack("ParamBodyAngleY", [Keyframe(0.0, 0.0), Keyframe(0.5, 20.0), Keyframe(1.0, -20.0), Keyframe(1.5, 20.0), Keyframe(2.0, 0.0)], "add"),
    ])
    # 跳舞：身体左右摇摆 + 头部配合（节奏感）
    lib["dance"] = CompositePrimitive("dance", [
        ChildLink(ParamPrimitive("p_dance_body", 2.0, priority=8, tracks=[
            ParamTrack("ParamBodyAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.3, 10.0), Keyframe(0.6, -10.0), Keyframe(0.9, 10.0), Keyframe(1.2, -8.0), Keyframe(2.0, 0.0)], "add"),
        ])),
        ChildLink(ParamPrimitive("p_dance_head", 2.0, priority=8, tracks=[
            ParamTrack("ParamAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.3, 14.0), Keyframe(0.6, -14.0), Keyframe(0.9, 14.0), Keyframe(1.2, -10.0), Keyframe(2.0, 0.0)], "add"),
        ])),
    ])
    # ============ Phase B 滑稽动作（3D 是主实现；这里保留 Live2D 回滚通道） ============
    # 困惑：左右歪头 + 身体轻微摇摆，做出“听不懂”的摊手感
    lib["confused"] = ParamPrimitive("confused", 2.2, priority=10, tracks=[
        ParamTrack("ParamAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.25, 16.0), Keyframe(0.55, -12.0), Keyframe(1.4, 8.0), Keyframe(2.2, 0.0)], "add"),
        ParamTrack("ParamAngleY", [Keyframe(0.0, 0.0), Keyframe(0.4, 6.0), Keyframe(1.4, -4.0), Keyframe(2.2, 0.0)], "add"),
        ParamTrack("ParamBodyAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.5, 5.0), Keyframe(2.2, 0.0)], "add"),
    ])
    # 受惊：整个人后仰、眼睛睁大
    lib["startle"] = ParamPrimitive("startle", 1.5, priority=12, tracks=[
        ParamTrack("ParamBodyAngleX", [Keyframe(0.0, 0.0), Keyframe(0.12, -14.0), Keyframe(0.4, -10.0), Keyframe(1.0, -6.0), Keyframe(1.5, 0.0)], "add"),
        ParamTrack("ParamAngleX", [Keyframe(0.0, 0.0), Keyframe(0.12, -12.0), Keyframe(0.4, -8.0), Keyframe(1.5, 0.0)], "add"),
        ParamTrack("ParamEyeLOpen", [Keyframe(0.0, 1.0), Keyframe(0.12, 1.0), Keyframe(1.2, 1.0)], "override"),
        ParamTrack("ParamEyeROpen", [Keyframe(0.0, 1.0), Keyframe(0.12, 1.0), Keyframe(1.2, 1.0)], "override"),
    ])
    # 假装晕倒：身体歪向一侧再回正
    lib["faint"] = ParamPrimitive("faint", 2.4, priority=8, tracks=[
        ParamTrack("ParamBodyAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.4, 18.0), Keyframe(1.2, 22.0), Keyframe(2.0, 10.0), Keyframe(2.4, 0.0)], "add"),
        ParamTrack("ParamAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.5, 18.0), Keyframe(1.2, 26.0), Keyframe(2.4, 0.0)], "add"),
        ParamTrack("ParamBodyAngleX", [Keyframe(0.0, 0.0), Keyframe(0.5, 6.0), Keyframe(1.4, 8.0), Keyframe(2.4, 0.0)], "add"),
        ParamTrack("ParamEyeLOpen", [Keyframe(0.0, 1.0), Keyframe(0.5, 0.5), Keyframe(1.4, 0.45), Keyframe(2.2, 1.0)], "override"),
        ParamTrack("ParamEyeROpen", [Keyframe(0.0, 1.0), Keyframe(0.5, 0.5), Keyframe(1.4, 0.45), Keyframe(2.2, 1.0)], "override"),
    ])
    # 跺脚：身体左右快速晃 + 头部配合
    lib["stomp"] = ParamPrimitive("stomp", 1.5, priority=12, tracks=[
        ParamTrack("ParamBodyAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.15, -8.0), Keyframe(0.3, 8.0), Keyframe(0.45, -6.0), Keyframe(0.6, 6.0), Keyframe(0.9, -4.0), Keyframe(1.5, 0.0)], "add"),
        ParamTrack("ParamAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.15, -10.0), Keyframe(0.3, 10.0), Keyframe(0.9, -6.0), Keyframe(1.5, 0.0)], "add"),
    ])
    # 猫爪扑：身体前倾 + 双臂前置的替代语言（Live2D 半身没有手臂通道）
    lib["pounce"] = ParamPrimitive("pounce", 1.3, priority=12, tracks=[
        ParamTrack("ParamBodyAngleX", [Keyframe(0.0, 0.0), Keyframe(0.2, 10.0), Keyframe(0.5, 14.0), Keyframe(0.8, 8.0), Keyframe(1.3, 0.0)], "add"),
        ParamTrack("ParamAngleX", [Keyframe(0.0, 0.0), Keyframe(0.2, -12.0), Keyframe(0.5, -18.0), Keyframe(1.3, 0.0)], "add"),
        ParamTrack("ParamBodyAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.3, 6.0), Keyframe(0.7, -6.0), Keyframe(1.3, 0.0)], "add"),
    ])
    # 晕乎乎：头部画圈 + 身体跟着晃
    lib["dizzy"] = ParamPrimitive("dizzy", 2.2, priority=12, tracks=[
        ParamTrack("ParamAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.3, 12.0), Keyframe(0.6, -12.0), Keyframe(0.9, 12.0), Keyframe(1.2, -12.0), Keyframe(1.5, 12.0), Keyframe(1.8, -8.0), Keyframe(2.2, 0.0)], "add"),
        ParamTrack("ParamAngleY", [Keyframe(0.0, 0.0), Keyframe(0.3, -8.0), Keyframe(0.6, 8.0), Keyframe(0.9, -8.0), Keyframe(1.2, 8.0), Keyframe(1.5, -8.0), Keyframe(1.8, 6.0), Keyframe(2.2, 0.0)], "add"),
        ParamTrack("ParamBodyAngleZ", [Keyframe(0.0, 0.0), Keyframe(0.4, 8.0), Keyframe(1.6, -8.0), Keyframe(2.2, 0.0)], "add"),
    ])
    # 自学习动作：把数据库里保存过的图纸一并注册进库
    _load_custom_motions(lib)
    return lib