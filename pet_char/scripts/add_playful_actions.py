"""把「偷看」「原地踏步」两个 3D 动作写进 renderer/actions.json。

可重跑：已存在同名动作时整段替换，不产生重复。
踏步用参数化采样生成曲线（0.1s 一拍），动作时长 4 秒、120BPM 小碎步。
"""
import json
import math
from pathlib import Path

ACTIONS_PATH = Path(__file__).resolve().parents[1] / "renderer" / "actions.json"


def _samples(fn, duration=4.0, step=0.1):
    times, values = [], []
    n = int(round(duration / step))
    for i in range(n + 1):
        t = round(i * step, 2)
        times.append(t)
        values.append(round(fn(t), 4))
    values[-1] = 0.0
    return {"times": times, "values": values}


def _track(bone, axis, fn, **kw):
    data = _samples(fn, **kw)
    data.update({"bone": bone, "axis": axis})
    return data


def _leg_lift(t, offset):
    phase = (t - offset) % 1.0
    if phase >= 0.55:
        return 0.0
    return math.sin(math.pi * phase / 0.55)


def build_march():
    tracks = [
        _track("hips", "position", lambda t: 0.015 * math.sin(4 * math.pi * t),
               ),
        _track("hips", "y", lambda t: 0.05 * math.sin(2 * math.pi * t)),
        _track("spine", "z", lambda t: -0.04 * math.sin(2 * math.pi * t)),
        _track("head", "z", lambda t: 0.045 * math.sin(2 * math.pi * t)),
        _track("head", "x", lambda t: 0.03 + 0.02 * math.sin(4 * math.pi * t)),
        _track("rightUpperLeg", "x", lambda t: 0.92 * _leg_lift(t, 0.0)),
        _track("rightLowerLeg", "x", lambda t: -1.15 * _leg_lift(t, 0.0)),
        _track("rightFoot", "x", lambda t: 0.32 * _leg_lift(t, 0.0)),
        _track("leftUpperLeg", "x", lambda t: 0.92 * _leg_lift(t, 0.5)),
        _track("leftLowerLeg", "x", lambda t: -1.15 * _leg_lift(t, 0.5)),
        _track("leftFoot", "x", lambda t: 0.32 * _leg_lift(t, 0.5)),
        # 双手举到耳侧、屈肘，像开心地原地踏步
        _track("rightUpperArm", "z", lambda t: -1.05 + 0.05 * math.sin(4 * math.pi * t)),
        _track("rightUpperArm", "x", lambda t: 0.20 * math.sin(2 * math.pi * t)),
        _track("rightLowerArm", "z", lambda t: -1.55 + 0.06 * math.sin(4 * math.pi * t)),
        _track("leftUpperArm", "z", lambda t: 1.05 - 0.05 * math.sin(4 * math.pi * t)),
        _track("leftUpperArm", "x", lambda t: -0.20 * math.sin(2 * math.pi * t)),
        _track("leftLowerArm", "z", lambda t: 1.55 - 0.06 * math.sin(4 * math.pi * t)),
        _track("rightShoulder", "z", lambda t: -0.06),
        _track("leftShoulder", "z", lambda t: 0.06),
    ]
    # hips 的 position 轨道只降不升，避免脚离地；统一压到 [-0.005, 0.025]
    for tr in tracks:
        if tr["bone"] == "hips" and tr["axis"] == "position":
            tr["values"] = [round(0.01 + v, 4) for v in tr["values"]]
    return {
        "duration": 4.0,
        "priority": 3,
        "expression": "happy",
        "variants": [
            {"timeScale": 0.95, "amplitudeScale": 1.0},
            {"timeScale": 1.05, "amplitudeScale": 0.95},
        ],
        "tracks": tracks,
    }


PEEK = {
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
    data["march"] = build_march()
    ACTIONS_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"actions={len(data)} ids={list(data)[-4:]}")


if __name__ == "__main__":
    main()
