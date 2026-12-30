"""身份来源回归测试：自称只取存档名，模型资源名不得进入提示词。

运行：cd core && .venv\\Scripts\\python.exe tests\test_identity_source.py
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
from services import chat_service  # noqa: E402

failures: list[str] = []


def check(name: str, cond: bool) -> None:
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        failures.append(name)


def identity_block() -> str:
    msgs = chat_service.build_messages(None, "你叫什么名字？")
    return msgs[0]["content"]


def main() -> None:
    tmp = os.path.join(tempfile.gettempdir(), "xinxuan_identity_test.db")
    for suffix in ("", "-wal", "-shm"):
        try:
            os.remove(tmp + suffix)
        except OSError:
            pass
    db.DB_PATH = tmp
    db.init_db()

    save = db.create_save("玄宝", model_name="薇薇安")
    text = identity_block()
    check("提示词使用存档名", "【玄宝】" in text)
    check("模型自带名不进入提示词", "薇薇安" not in text)

    db.update_save_name(save["save_id"], "小玄")
    text2 = identity_block()
    check("改名后下一条消息生效", "【小玄】" in text2 and "玄宝" not in text2)

    for suffix in ("", "-wal", "-shm"):
        try:
            os.remove(tmp + suffix)
        except OSError:
            pass
    print("\nFAILURES:", failures)
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()