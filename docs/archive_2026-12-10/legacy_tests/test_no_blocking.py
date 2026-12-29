"""并发阻塞回归测试：1 个慢动作生成 + 5 个普通聊天。

模拟「动作图纸生成走到同步阻塞型 HTTP 客户端（sleep 10 秒）」：
如果后端把这次调用放在事件循环里直接 await，普通聊天会被一起卡住。

断言：
1. 5 个普通聊天请求都必须在 2 秒内返回；
2. 动作请求必须熔断降级：3 秒左右返回 200，action_timeline 为 null，
   error == "action_timeout"，绝不 500。

用法（项目根目录）：
    .venv\\Scripts\\python.exe core\\test_no_blocking.py
"""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from unittest.mock import Mock

CORE_DIR = os.path.dirname(os.path.abspath(__file__))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)

_TMP_DATA_DIR = tempfile.mkdtemp(prefix="no_blocking_")
os.environ["PET_DATA_DIR"] = _TMP_DATA_DIR
os.environ.setdefault("DEEPSEEK_API_KEY", "offline-test-only")

import httpx  # noqa: E402

import db  # noqa: E402
from main import app  # noqa: E402
from routers import chat_router  # noqa: E402
from services import action_service  # noqa: E402

NORMAL_MAX_SECONDS = 2.0
ACTION_MAX_SECONDS = 4.0

# 用于在测试结束时提前放行阻塞线程，避免进程退出时干等
_release = threading.Event()


async def _slow_blocking_design(*args, **kwargs):
    """模拟 requests 式同步阻塞：在事件循环里直接睡 10 秒。"""
    _release.wait(10.0)
    return json.dumps(
        {
            "name": "跳舞",
            "duration": 1.5,
            "curves": {"ParamAngleY": {"values": [0, 10, -10, 0]}},
        },
        ensure_ascii=False,
    )


async def _normal_chat(*args, **kwargs):
    """普通聊天：1 秒异步等待，保证动作开始阻塞时它们仍在途。"""
    await asyncio.sleep(1.0)
    return "我在。"


async def run() -> int:
    db.init_db()

    # 让 dance 不在动作库，强制走「现编图纸」分支
    action_service._library.pop("dance", None)
    action_service.llm_chat = _slow_blocking_design

    # 普通聊天全部打桩，避免真实 RAG / 大模型网络耗时干扰计时
    chat_router.build_messages = Mock(
        return_value=[{"role": "user", "content": "hi"}])
    chat_router.llm_provider.chat = _normal_chat
    chat_router.context.retrieve_context = Mock(return_value={"memories": []})

    failures = []
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver",
            timeout=30.0) as client:
        first = await client.post("/chat", json={"message": "给我跳个舞"})
        assert first.status_code == 200, first.text
        sid = first.json()["session_id"]

        async def one_normal(index: int):
            started = time.perf_counter()
            resp = await client.post(
                "/chat", json={"message": f"今天天气怎么样{index}"})
            return resp, time.perf_counter() - started

        # 先让 5 个普通聊天真正在途，再触发动作生成
        wall_start = time.perf_counter()
        normal_futures = [asyncio.create_task(one_normal(i)) for i in range(5)]
        await asyncio.sleep(0.2)

        action_start = time.perf_counter()
        action_task = asyncio.create_task(
            client.post("/chat", json={"message": "好", "session_id": sid}))

        # 墙钟：事件循环若被动作生成阻塞，在途的普通请求也无法完成
        normal_results = await asyncio.gather(*normal_futures)
        normal_wall = time.perf_counter() - wall_start

        try:
            action_resp = await asyncio.wait_for(action_task, timeout=15.0)
            action_elapsed = time.perf_counter() - action_start
        except asyncio.TimeoutError:
            action_resp = None
            action_elapsed = 15.0

    for index, (resp, elapsed) in enumerate(normal_results):
        status = getattr(resp, "status_code", "?")

        def _check(ok, detail):
            if not ok:
                failures.append(detail)

        _check(status == 200, f"普通请求{index} 状态码 {status}")
        _check(elapsed < NORMAL_MAX_SECONDS,
               f"普通请求{index} 耗时 {elapsed:.2f}s ≥ {NORMAL_MAX_SECONDS}s")
        print(f"  普通请求{index}: status={status} {elapsed:.2f}s")

    print(f"  5 个普通请求总墙钟: {normal_wall:.2f}s")
    if normal_wall >= NORMAL_MAX_SECONDS:
        failures.append(
            f"普通请求总墙钟 {normal_wall:.2f}s ≥ {NORMAL_MAX_SECONDS}s"
            "（事件循环被动作生成阻塞）")

    if action_resp is None:
        failures.append("动作请求 15 秒内未返回")
        print("  动作请求: 超时未返回")
    else:
        body = action_resp.json()
        print(f"  动作请求: status={action_resp.status_code} "
              f"{action_elapsed:.2f}s error={body.get('error')!r} "
              f"timeline={body.get('action_timeline')!r}")
        if action_resp.status_code != 200:
            failures.append(f"动作请求状态码 {action_resp.status_code}")
        if action_resp.status_code >= 500:
            failures.append("动作请求返回 500")
        if body.get("action_timeline") is not None:
            failures.append("动作超时后 action_timeline 应为 null")
        if body.get("error") != "action_timeout":
            failures.append(f"动作超时后 error 应为 action_timeout，实际 {body.get('error')!r}")
        if action_elapsed > ACTION_MAX_SECONDS:
            failures.append(
                f"动作请求 {action_elapsed:.2f}s 未熔断（阈值 {ACTION_MAX_SECONDS}s）")

    if failures:
        print("\nFAIL:")
        for item in failures:
            print("  - " + item)
        return 1
    print("\nPASS: 普通聊天未被动作生成阻塞，动作请求已熔断降级")
    return 0


def main() -> int:
    try:
        return asyncio.run(run())
    finally:
        _release.set()
        shutil.rmtree(_TMP_DATA_DIR, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
