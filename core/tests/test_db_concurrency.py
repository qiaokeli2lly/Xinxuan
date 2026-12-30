"""P0-7 SQLite 并发写事务回归测试（4 线程 × 200 次读改写）。

每个线程在 write_transaction()（BEGIN IMMEDIATE）里执行
「读 app_state.counter → +1 → 写回」，验证：
1. 最终计数精确等于 4 × 200 = 800（无丢失更新）；
2. 没有任何线程抛异常，尤其不能出现 SQLITE_BUSY_SNAPSHOT。

用法（项目根目录）：
    .venv\\Scripts\\python.exe core\\test_db_concurrency.py
"""

import os
import sys
import tempfile
import threading
import traceback
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parent.parent
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

# 隔离数据目录：不会写入真实 data/pet.db
os.environ["PET_DATA_DIR"] = tempfile.mkdtemp(prefix="db_concurrency_")
os.environ.setdefault("DEEPSEEK_API_KEY", "offline-test-only")

import db  # noqa: E402

COUNTER_KEY = "concurrency_counter"
THREADS = 4
ROUNDS = 200


def _bump() -> None:
    """一次完整的读改写：BEGIN IMMEDIATE 保证读到的是写锁内的最新值。"""
    with db.write_transaction() as conn:
        row = conn.execute(
            "SELECT value FROM app_state WHERE key = ?", (COUNTER_KEY,)).fetchone()
        current = int(row["value"]) if row else 0
        conn.execute(
            "INSERT INTO app_state (key, value) VALUES (?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (COUNTER_KEY, str(current + 1)),
        )


def _worker(worker_id: int, errors: list, barrier: threading.Barrier) -> None:
    barrier.wait()  # 让 4 个线程尽量同时起跑，放大竞争
    for _ in range(ROUNDS):
        try:
            _bump()
        except Exception:
            errors.append((worker_id, traceback.format_exc()))
            return


def main() -> int:
    db.init_db()
    with db.write_transaction() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO app_state (key, value) VALUES (?, ?)",
            (COUNTER_KEY, "0"),
        )

    errors: list = []
    barrier = threading.Barrier(THREADS)
    threads = [
        threading.Thread(target=_worker, args=(i, errors, barrier), name=f"w{i}")
        for i in range(THREADS)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    expected = THREADS * ROUNDS
    final = int(db.get_app_state(COUNTER_KEY))
    busy_snapshot = [e for e in errors if "BUSY_SNAPSHOT" in e[1]]

    print(f"线程数={THREADS}，每线程次数={ROUNDS}")
    print(f"期望计数={expected}，实际计数={final}")
    print(f"异常数={len(errors)}，其中 SQLITE_BUSY_SNAPSHOT={len(busy_snapshot)}")
    if errors:
        print("首个异常堆栈:\n" + errors[0][1])

    assert not errors, "并发写过程中出现异常"
    assert final == expected, f"计数不准确: {final} != {expected}"
    print("\nPASS: 800 次并发读改写全部成功，无 SQLITE_BUSY_SNAPSHOT")
    return 0


if __name__ == "__main__":
    sys.exit(main())
