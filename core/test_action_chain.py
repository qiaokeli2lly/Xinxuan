"""动作链路终端测试：不依赖前端 UI，直接验证后端动作生成。

模拟大模型返回带 [ACTION: ...] 标签的回复，走
「标签提取 → 意图解析 → LayeredMotionEngine 合成 timeline」完整链路，
打印回复文本与 timeline 前 10 个数据。
"""

import sys
import io
import os
import json

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, r'D:\Xinxuan\xinxuan\core')
os.chdir(r'D:\Xinxuan\xinxuan\core')

from services import chat_service


def main():
    user_text = "帮我点点头，然后害羞一下"
    print("=" * 72)
    print(f"用户输入: {user_text}")
    print("=" * 72)

    # 模拟大模型的原始回复（带动作标签）。
    # 真实链路里这一步是 call_deepseek 的返回值，这里用固定文本替代，
    # 从而在终端即可复现动作链路，不依赖网络与 API Key。
    mock_reply = (
        "好呀，我点个头。|||再害羞一下给你看～"
        '[ACTION: [{"id": "nod", "weight": 1.0}, {"id": "shy", "weight": 0.8}]]'
    )

    print()
    print("[大模型回复文本]:")
    print(f"  {mock_reply}")

    # 1) 剥离标签 → 纯文本 + 动作意图
    cleaned, intents, custom_spec = chat_service.extract_action_intents(mock_reply)
    print()
    print(f"[纯净回复文本]: {cleaned}")
    print(f"[动作意图列表]: {json.dumps(intents, ensure_ascii=False)}")
    print(f"[自定义动作图纸]: {custom_spec}")

    # 2) 合成 timeline
    timeline = chat_service.build_action_timeline(intents)
    if timeline is None:
        print()
        print("[结果] 动作时间轴合成失败（无有效意图）")
        return

    print()
    print("[timeline 元信息]:")
    print(f"  duration = {timeline.get('duration')}s")
    print(f"  fps      = {timeline.get('fps')}")
    print(f"  params   = {sorted(timeline.get('timeline', {}).keys())}")

    print()
    print("[timeline 前 10 个数据]（每个参数取前若干帧）:")
    for param in sorted(timeline.get("timeline", {}).keys()):
        frames = timeline["timeline"][param]
        head = frames[:10]
        print(f"  ▸ {param}: {json.dumps(head, ensure_ascii=False)}")

    # 3) 统计
    total_frames = sum(len(v) for v in timeline.get("timeline", {}).values())
    print()
    print(f"[统计] 参数 {len(timeline['timeline'])} 个，"
          f"关键帧总数 {total_frames} 个")

    print()
    print("=" * 72)
    print("动作链路测试完成 ✅")
    print("=" * 72)


if __name__ == "__main__":
    main()
