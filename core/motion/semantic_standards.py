"""动作语义的权威标准（封闭集合）。

命名面向“语义”，不绑定某个具体模型的参数 ID。
模型适配层负责把这里的语义项映射成画师模型里的真实参数（profiles.json）。
"""

VALID_SEMANTIC_PARAMS = {
    "head_pitch": "低头/抬头",
    "head_yaw": "左右转头",
    "head_roll": "歪头",
    "eye_open": "眼睛开合",
    "mouth_smile": "嘴角弧度",
    "blush": "脸红",
    "body_roll": "身体左右倾斜",
    "arm_raise_l": "抬左臂",
    "arm_raise_r": "抬右臂",
    "leg_move_l": "迈左腿",
    "leg_move_r": "迈右腿",
}

# 动作名的唯一真相源（阶段 0-B 差集逐项决策：每个名字只有一个归属）
#
# 保留（原本就在标准里，且 library 有实现、关键词可达）：
#   nod / shy / wave / dance / greet
# 保留（原本只在 library / 关键词里，现提升为标准动作）：
#   shake_head —— nod 的否定对应动作，库内已实现，关键词"摇头"可达
#   smile / sad —— 情绪驱动的直接落点（EMOTION_ACTION），库内已实现
#   blow_heart / bow / blow_kiss / raise_hand / hug / salute / spin
#               —— 关键词可达且库内已实现，收敛进标准，避免被入口闸门误拦
#   blink       —— 关键词"眨眼 / wink"可达；原先只有 p_blink 基元，
#                  已在 library 补 blink 组合实现，否则命中后必然失败
# 删除：
#   shake     —— 与 shake_head 语义重复、库内无实现、关键词从未产出，归属 shake_head
#   blush     —— 只有 p_blush 基元被 shy / blow_heart 复用，无独立动作实现与关键词入口
#   kick_leg  —— 半身 Live2D 模型没有腿部参数，库内无实现，compose 必然返回 None
VALID_ACTIONS = [
    "nod", "shake_head", "shy", "wave", "dance", "greet",
    "smile", "sad", "blink", "blow_heart", "bow", "blow_kiss",
    "raise_hand", "hug", "salute", "spin",
    "squat", "high_knee",
    "confused", "startle", "faint", "stomp", "pounce", "dizzy",
]

# 与 VALID_ACTIONS 严格一一对应（motion/test_inspector.py 会双向断言）
ACTION_TO_PARAMS = {
    "nod": ["head_pitch"],
    "shake_head": ["head_yaw"],
    "shy": ["head_pitch", "head_roll", "blush", "eye_open"],
    "wave": ["arm_raise_r", "head_roll"],
    "dance": ["body_roll", "arm_raise_l", "arm_raise_r"],
    "greet": ["arm_raise_r", "mouth_smile"],
    "smile": ["mouth_smile"],
    "sad": ["head_pitch", "eye_open"],
    "blink": ["eye_open"],
    "blow_heart": ["blush", "arm_raise_l", "arm_raise_r"],
    "bow": ["head_pitch", "body_roll"],
    "squat": ["leg_move_l", "leg_move_r", "head_pitch"],
    "high_knee": ["leg_move_r", "body_roll", "head_roll"],
    "blow_kiss": ["head_roll", "mouth_smile", "eye_open"],
    "raise_hand": ["arm_raise_r", "head_pitch"],
    "hug": ["body_roll", "blush"],
    "salute": ["head_pitch", "arm_raise_r"],
    "spin": ["body_roll", "head_yaw"],
    "confused": ["head_yaw", "head_roll", "arm_raise_l", "arm_raise_r"],
    "startle": ["eye_open", "head_pitch", "arm_raise_l", "arm_raise_r"],
    "faint": ["body_roll", "head_roll", "eye_open", "leg_move_l", "leg_move_r"],
    "stomp": ["leg_move_r", "body_roll", "head_roll", "arm_raise_l", "arm_raise_r"],
    "pounce": ["arm_raise_l", "arm_raise_r", "head_pitch", "body_roll"],
    "dizzy": ["head_yaw", "head_roll", "body_roll"],
}
