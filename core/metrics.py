"""运行时可观测计数器（进程内、零依赖、线程安全）。

用途：把以前"只 print"的关键事件变成可查询的数字，供 /state 与面板读取。
只做累加与快照，不做持久化；进程重启归零，不影响任何业务逻辑。
"""

from __future__ import annotations

import threading

_lock = threading.Lock()
_counters: dict[str, int] = {}


def inc(name: str, delta: int = 1) -> None:
    """累加一个计数器。delta 为 0 时不产生键，避免噪声。"""
    if not delta:
        return
    with _lock:
        _counters[name] = _counters.get(name, 0) + delta


def get(name: str) -> int:
    """读取单个计数器当前值。"""
    with _lock:
        return _counters.get(name, 0)


def snapshot() -> dict[str, int]:
    """返回全部计数器的副本（按键排序，便于人工比对）。"""
    with _lock:
        return dict(sorted(_counters.items()))
