"""把「偷看」3D 动作写进 renderer/actions.json。

可重跑：已存在同名动作时整段替换，不产生重复。
注：原「原地踏步」（march）因腿部旋转方向写反（大腿 +x 会向后摆）曾让人形
倒着抬腿，已从动作库和本脚本移除，不要再恢复旧参数。
"""
import json
from pathlib import Path

ACTIONS_PATH = Path(__file__).resolve().parents[1] / "renderer" / "actions.json"
    "duration": 3.2,
    "priority": 3,
    "expression": "happy",
    "footIk": True,
    "variants": [
        {"timeScale": 0.96, "amplitudeScale": 1.03},
        {"timeScale": 1.04, "amplitudeScale": 0.97},
    ],
    "tracks": [
        {"bone": "hips", "axis": "y", "times": [0, 0.35, 0.8, 2.4, 3.0, 3.2],
         "values": [0, 0.10, 0.12, 0.12, 0.03, 0]},
        {"bone": "spine", "axis": "y", "times": [0, 0.35, 0.8, 2.4, 3.0, 3.2],
         "values": [0, 0.10, 0.12, 0.12, 0.03, 0]},
        {"bone": "spine", "axis": "z", "times": [0, 0.35, 0.8, 2.4, 3.0, 3.2],
         "values": [0, 0.04, 0.05, 0.05, 0.02, 0]},
        {"bone": "chest", "axis": "y", "times": [0, 0.35, 0.8, 2.4, 3.0, 3.2],
         "values": [0, 0.06, 0.08, 0.08, 0.02, 0]},
        {"bone": "head", "axis": "y",
         "times": [0, 0.3, 0.6, 1.1, 1.5, 1.9, 2.4, 3.0, 3.2],
         "values": [0, 0.25, 0.34, 0.10, 0.36, 0.12, 0.30, 0.05, 0]},
        {"bone": "head", "axis": "z", "times": [0, 0.3, 0.6, 2.4, 3.0, 3.2],
         "values": [0, -0.10, -0.14, -0.12, -0.03, 0]},
        {"bone": "head", "axis": "x", "times": [0, 0.3, 2.4, 3.0, 3.2],
         "values": [0, 0.05, 0.05, 0.02, 0]},
        # 右手抬到脸侧：上臂抬高 + 屈肘（base pose 已把手臂放下，数值是叠加量）
        {"bone": "rightUpperArm", "axis": "z",
         "times": [0, 0.35, 0.8, 2.4, 3.0, 3.2],
         "values": [0, -1.20, -1.35, -1.30, -0.42, 0]},
        {"bone": "rightUpperArm", "axis": "x",
         "times": [0, 0.35, 0.8, 2.4, 3.0, 3.2],
         "values": [0, -0.18, -0.22, -0.20, -0.06, 0]},
        {"bone": "rightLowerArm", "axis": "z",
         "times": [0, 0.35, 0.8, 2.4, 3.0, 3.2],
         "values": [0, -1.30, -1.55, -1.48, -0.48, 0]},
        {"bone": "rightHand", "axis": "z", "times": [0, 0.5, 2.4, 3.0, 3.2],
         "values": [0, -0.15, -0.15, -0.05, 0]},
        # 左手自然放松，稍微背在身后
        {"bone": "leftUpperArm", "axis": "z", "times": [0, 0.4, 2.4, 3.0, 3.2],
         "values": [0, 0.16, 0.15, 0.05, 0]},
        {"bone": "leftLowerArm", "axis": "z", "times": [0, 0.4, 2.4, 3.0, 3.2],
         "values": [0, 0.30, 0.28, 0.08, 0]},
        # 重心轻微侧移
        {"bone": "rightUpperLeg", "axis": "z", "times": [0, 0.4, 2.4, 3.0, 3.2],
         "values": [0, -0.02, -0.02, -0.01, 0]},
        {"bone": "leftUpperLeg", "axis": "z", "times": [0, 0.4, 2.4, 3.0, 3.2],
         "values": [0, 0.02, 0.02, 0.01, 0]},
    ],
}


def main():
    data = json.loads(ACTIONS_PATH.read_text(encoding="utf-8"))
    data["peek"] = PEEK
    ACTIONS_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"actions={len(data)} ids={list(data)[-4:]}")


if __name__ == "__main__":
    main()
