"""文本情绪 -> emotion_tag。阶段十只用规则，不调用模型。"""

RULES = [
    (["开心", "高兴", "哈哈", "太好了", "棒"], "happy"),
    (["难过", "伤心", "失落", "唉"], "caring"),
    (["疑惑", "困惑", "不懂", "为什么", "什么"], "confused"),
    (["累", "困", "疲惫", "休息"], "tired"),
    (["认真", "重要", "注意", "严肃"], "focused"),
]


def classify(text: str) -> str:
    for keywords, tag in RULES:
        if any(kw in text for kw in keywords):
            return tag
    return "calm"
