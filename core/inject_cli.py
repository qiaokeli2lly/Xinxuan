"""小说/自传记忆注入 —— 独立命令行版（不依赖 FastAPI）。

用法（在 core 目录下）：
    python inject_cli.py "D:\\Xinxuan\\jobs.txt" "乔布斯传" "乔布斯"

会实时打印 LangGraph 各节点进度：
    [chunk]   文本切片
    [extract] 结构化提取（逐段调用大模型）
    [store]   向量化入库
    [persona] 大五人格画像
"""

from __future__ import annotations

import asyncio
import os
import sys

try:
    from . import novel_injector
except ImportError:  # 允许在 core 目录下直接运行
    import novel_injector


async def run(file_path: str, book_name: str, character: str) -> int:
    if not os.path.exists(file_path):
        print(f"[错误] 文件不存在：{file_path}")
        return 2

    graph = novel_injector.build_inject_graph()
    state = {
        "novel_path": file_path,
        "source_work": book_name,
        "character": character,
    }

    print(f"[开始] 《{book_name}》/ {character}  <- {file_path}")
    final: dict = {}
    try:
        async for update in graph.astream(state, stream_mode="updates"):
            for node, payload in update.items():
                payload = payload or {}
                final.update(payload)
                if node == "chunk":
                    if payload.get("error"):
                        print(f"[chunk] 失败：{payload['error']}")
                    else:
                        print(f"[chunk] 文本切片完成：{len(payload.get('chunks') or [])} 段")
                elif node == "extract":
                    items = payload.get("extracted") or []
                    ok = sum(1 for i in items if not i.get("_error"))
                    print(f"[extract] 结构化提取完成：{len(items)} 条（成功 {ok}）")
                elif node == "store":
                    print("[store] 向量化入库完成")
                elif node == "persona":
                    persona = payload.get("persona") or {}
                    if persona:
                        print("[persona] 人格画像：" + ", ".join(
                            f"{k}={v:.2f}" for k, v in persona.items()))
                    else:
                        print("[persona] 人格画像生成失败（已跳过）")
    except Exception as e:
        print(f"[错误] 注入管线异常：{e}")
        return 1

    if final.get("error"):
        print(f"[失败] {final['error']}")
        return 1

    print(f"[完成] 《{book_name}》记忆注入完成："
          f"{len(final.get('chunks') or [])} 段文本，"
          f"{len(final.get('extracted') or [])} 条记忆")
    return 0


def main() -> int:
    if len(sys.argv) != 4:
        print('用法：python inject_cli.py "<文件绝对路径>" "<书名>" "<主角名>"')
        print('示例：python inject_cli.py "D:\\Xinxuan\\jobs.txt" "乔布斯传" "乔布斯"')
        return 2
    return asyncio.run(run(sys.argv[1], sys.argv[2], sys.argv[3]))


if __name__ == "__main__":
    raise SystemExit(main())
