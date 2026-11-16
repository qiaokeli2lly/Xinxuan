import db

DEMO_TITLE = "阶段四演示"


def main() -> None:
    db.init_db()
    conn = db.get_conn()
    try:
        existing = conn.execute(
            "SELECT session_id FROM sessions WHERE title = ?", (DEMO_TITLE,)
        ).fetchone()
    finally:
        conn.close()

    if existing:
        print(f"skipped: 已存在演示会话 {existing['session_id']}")
        return

    sid = db.create_session(title=DEMO_TITLE)
    db.add_message(sid, "user", "你好，这是阶段四演示消息。")
    db.add_message(sid, "assistant", "收到，阶段四会话与消息写入正常。")
    db.add_memory("演示记忆1：用户喜欢用短句交流", session_id=sid,
                  tag="偏好", source="inferred", weight=0.8)
    db.add_memory("演示记忆2：用户在做桌面宠物项目", session_id=sid,
                  tag="项目", source="user_explicit", weight=1.0)
    db.add_memory("全局演示记忆：系统时区 Asia/Shanghai", session_id=None,
                  tag="环境", source="inferred", weight=0.5)
    print(f"seeded: 演示会话 {sid}，2 条消息，3 条 memories（2 会话 + 1 全局）")


if __name__ == "__main__":
    main()
