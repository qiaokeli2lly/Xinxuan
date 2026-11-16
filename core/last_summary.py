try:
    from . import db
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db

_KEY = "last_summary_date"


def get_last_summary_date() -> str | None:
    """读 app_state 中 key='last_summary_date'，返回 'YYYY-MM-DD' 或 None。"""
    db.init_db()
    conn = db.get_conn()
    try:
        row = conn.execute(
            "SELECT value FROM app_state WHERE key = ?", (_KEY,)
        ).fetchone()
    finally:
        conn.close()
    return row["value"] if row else None


def set_last_summary_date(date_str: str) -> None:
    """写入或覆盖 key='last_summary_date'。"""
    db.init_db()
    conn = db.get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT INTO app_state (key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (_KEY, date_str),
            )
    finally:
        conn.close()
