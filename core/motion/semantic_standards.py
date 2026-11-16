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

VALID_ACTIONS = [
    "nod", "shake", "shy", "wave", "dance", "kick_leg", "blush", "greet",
]

ACTION_TO_PARAMS = {
    "nod": ["head_pitch"],
    "shake": ["head_yaw"],
    "shy": ["head_pitch", "head_roll", "blush", "eye_open"],
    "wave": ["arm_raise_r", "head_roll"],
    "dance": ["body_roll", "arm_raise_l", "arm_raise_r"],
    "kick_leg": ["leg_move_r", "body_roll"],
    "blush": ["blush"],
    "greet": ["arm_raise_r", "mouth_smile"],
}
