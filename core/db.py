import asyncio
import contextlib
import json
import os
import sqlite3
import uuid

try:
    from .config import settings
except ImportError:
    from config import settings

DB_PATH = os.path.join(settings.pet_data_dir, "pet.db")

# 写锁等待上限（毫秒）：WAL 下多写者串行化时避免立刻抛 SQLITE_BUSY
BUSY_TIMEOUT_MS = 5000


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS};")
    # 显式声明自动检查点阈值（默认值即 1000 页），避免被外部 PRAGMA 意外关闭
    conn.execute("PRAGMA wal_autocheckpoint=1000;")
    return conn


def wal_checkpoint(mode: str = "TRUNCATE") -> tuple | None:
    """执行一次 WAL 检查点（默认 TRUNCATE：落主库并把 wal 文件截断到 0）。

    供 main.py 的低频后台任务调用；返回 (busy, log_pages, checkpointed_pages)。
    """
    conn = get_conn()
    try:
        row = conn.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
        return tuple(row) if row is not None else None
    finally:
        conn.close()


@contextlib.contextmanager
def write_transaction(conn: sqlite3.Connection | None = None):
    """显式写事务：BEGIN IMMEDIATE → COMMIT，异常时 ROLLBACK。

    WAL 下 deferred 事务若"先读后写"，把读锁升级成写锁时可能直接抛
    SQLITE_BUSY_SNAPSHOT，而 busy_timeout 对该错误无效。BEGIN IMMEDIATE
    在事务一开始就抢写锁，从根源上避免这个冲突。

    传入 conn 时复用该连接（不负责关闭）；否则内部新建连接并在结束时关闭。
    不支持嵌套：检测到已有事务直接报错，避免逻辑误用。
    """
    owns_conn = conn is None
    if owns_conn:
        conn = get_conn()
    try:
        if conn.in_transaction:
            raise RuntimeError("write_transaction 不能嵌套使用")
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        if owns_conn:
            conn.close()


def init_db() -> None:
    os.makedirs(settings.pet_data_dir, exist_ok=True)
    conn = get_conn()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS agent_identity_nodes (
                node_id  TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                content  TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 5,
                version  INTEGER NOT NULL DEFAULT 1,
                active   INTEGER NOT NULL DEFAULT 1
            );
            CREATE INDEX IF NOT EXISTS idx_identity_active_priority
                ON agent_identity_nodes(active, priority DESC);

            CREATE TABLE IF NOT EXISTS user_profile (
                fact_id    TEXT PRIMARY KEY,
                content    TEXT NOT NULL,
                confidence REAL NOT NULL DEFAULT 0.5,
                source     TEXT NOT NULL,
                scope      TEXT NOT NULL DEFAULT 'global',
                version    INTEGER NOT NULL DEFAULT 1,
                is_valid   INTEGER NOT NULL DEFAULT 1
            );
            CREATE INDEX IF NOT EXISTS idx_profile_valid_scope
                ON user_profile(is_valid, scope);

            CREATE TABLE IF NOT EXISTS sessions (
                session_id     TEXT PRIMARY KEY,
                title          TEXT NOT NULL DEFAULT '',
                created_at     TEXT NOT NULL,
                last_active_at TEXT NOT NULL,
                status         TEXT NOT NULL DEFAULT 'active',
                memory_scope   TEXT NOT NULL DEFAULT 'shared'
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_status_active
                ON sessions(status, last_active_at DESC);

            CREATE TABLE IF NOT EXISTS memories (
                memory_id        TEXT PRIMARY KEY,
                content          TEXT NOT NULL,
                embedding        BLOB,
                create_time      TEXT NOT NULL,
                last_access_time TEXT NOT NULL,
                weight           REAL NOT NULL DEFAULT 1.0,
                tag              TEXT NOT NULL DEFAULT '',
                session_id       TEXT,
                source           TEXT NOT NULL DEFAULT 'user_explicit',
                version          INTEGER NOT NULL DEFAULT 1,
                is_valid         INTEGER NOT NULL DEFAULT 1
            );
            CREATE INDEX IF NOT EXISTS idx_memories_valid_session
                ON memories(is_valid, session_id);
            CREATE INDEX IF NOT EXISTS idx_memories_weight
                ON memories(weight DESC);

            CREATE TABLE IF NOT EXISTS messages (
                message_id  TEXT PRIMARY KEY,
                session_id  TEXT NOT NULL,
                role        TEXT NOT NULL,
                content     TEXT NOT NULL,
                create_time TEXT NOT NULL,
                refs        TEXT NOT NULL DEFAULT '[]'
            );
            CREATE INDEX IF NOT EXISTS idx_messages_session_time
                ON messages(session_id, create_time ASC);

            CREATE TABLE IF NOT EXISTS app_state (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                audit_id        TEXT PRIMARY KEY,
                action          TEXT NOT NULL,
                target_type     TEXT NOT NULL,
                target_id       TEXT NOT NULL,
                reason          TEXT NOT NULL DEFAULT '',
                operator        TEXT NOT NULL DEFAULT 'user',
                before_snapshot TEXT NOT NULL DEFAULT '{}',
                create_time     TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_audit_target
                ON audit_log(target_type, target_id);
            CREATE INDEX IF NOT EXISTS idx_audit_time
                ON audit_log(create_time DESC);

            CREATE TABLE IF NOT EXISTS avatars (
                avatar_id       TEXT PRIMARY KEY,
                emotion_tag     TEXT NOT NULL,
                image_path      TEXT NOT NULL,
                source_image_id TEXT NOT NULL DEFAULT '',
                version         INTEGER NOT NULL DEFAULT 1,
                is_active       INTEGER NOT NULL DEFAULT 1
            );

            CREATE INDEX IF NOT EXISTS idx_avatars_emotion
                ON avatars(emotion_tag, is_active);

            CREATE TABLE IF NOT EXISTS todos (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                content     TEXT NOT NULL,
                status      TEXT DEFAULT 'pending',
                create_time TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS agent_personality (
                id                INTEGER PRIMARY KEY CHECK (id = 1),
                openness          REAL DEFAULT 0.5,
                conscientiousness REAL DEFAULT 0.5,
                extraversion      REAL DEFAULT 0.5,
                agreeableness     REAL DEFAULT 0.5,
                neuroticism       REAL DEFAULT 0.5
            );

            CREATE TABLE IF NOT EXISTS agent_state (
                id                  INTEGER PRIMARY KEY CHECK (id = 1),
                pad_p               REAL DEFAULT 0.0,
                pad_a               REAL DEFAULT 0.0,
                pad_d               REAL DEFAULT 0.0,
                need_social         REAL DEFAULT 0.0,
                need_energy         REAL DEFAULT 100.0,
                last_update_time    TEXT NOT NULL,
                last_proactive_time TEXT NOT NULL,
                last_policy         TEXT DEFAULT '{}'
            );
            """
        )

        # 兼容旧数据库，增加缺失字段
        def add_column_if_missing(table, column, col_type):
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")
            except sqlite3.OperationalError:
                pass

        add_column_if_missing("memories", "pad_p", "REAL DEFAULT 0.0")
        add_column_if_missing("memories", "pad_a", "REAL DEFAULT 0.0")
        # 记忆溯源与语义字段（兼容旧库；旧数据保留 episode/active）
        add_column_if_missing("memories", "fact_type", "TEXT DEFAULT 'episode'")
        add_column_if_missing("memories", "predicate", "TEXT DEFAULT ''")
        add_column_if_missing("memories", "source_message_id", "TEXT")
        add_column_if_missing("memories", "source_quote", "TEXT DEFAULT ''")
        add_column_if_missing("memories", "confidence", "REAL DEFAULT 0.0")
        add_column_if_missing("memories", "valid_from", "TEXT")
        add_column_if_missing("memories", "valid_to", "TEXT")
        add_column_if_missing("memories", "superseded_by", "TEXT")
        add_column_if_missing("memories", "status", "TEXT DEFAULT 'active'")
        add_column_if_missing("memories", "extractor_version", "TEXT DEFAULT ''")
        # 画像事实同样要能指回原消息；单值槽位用 predicate + status 做更新
        add_column_if_missing("user_profile", "predicate", "TEXT DEFAULT ''")
        add_column_if_missing("user_profile", "source_message_id", "TEXT")
        add_column_if_missing("user_profile", "source_quote", "TEXT DEFAULT ''")
        add_column_if_missing("user_profile", "valid_from", "TEXT")
        add_column_if_missing("user_profile", "valid_to", "TEXT")
        add_column_if_missing("user_profile", "superseded_by", "TEXT")
        add_column_if_missing("user_profile", "status", "TEXT DEFAULT 'active'")
        add_column_if_missing("memory_ledger", "file_name", "TEXT NOT NULL DEFAULT ''")
        # 2D 皮囊遗留列：2026-12-15 起 Python 不再读写，为避免 SQLite 删列迁移而保留。
        add_column_if_missing("saves", "live2d_model_path", "TEXT")
        add_column_if_missing("messages", "is_archived", "INTEGER NOT NULL DEFAULT 0")
        add_column_if_missing("agent_state", "last_policy", "TEXT DEFAULT '{}'")

        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS memory_ledger (
                ledger_id     TEXT PRIMARY KEY,
                import_type   TEXT NOT NULL,
                origin_tag    TEXT NOT NULL,
                changes_json  TEXT NOT NULL,
                file_name     TEXT NOT NULL DEFAULT '',
                save_id       TEXT,
                create_time   TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_ledger_import_type
                ON memory_ledger(import_type, create_time DESC);

            CREATE INDEX IF NOT EXISTS idx_memories_source_message
                ON memories(source_message_id);
            CREATE INDEX IF NOT EXISTS idx_memories_status
                ON memories(status, is_valid);
            CREATE INDEX IF NOT EXISTS idx_profile_predicate
                ON user_profile(predicate, status, is_valid);

            CREATE TABLE IF NOT EXISTS agent_relationship (
                id           INTEGER PRIMARY KEY CHECK (id = 1),
                affinity     REAL NOT NULL DEFAULT 0.5,
                interactions INTEGER NOT NULL DEFAULT 0,
                last_update  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS saves (
                save_id             TEXT PRIMARY KEY,
                save_name           TEXT NOT NULL,
                model_name          TEXT NOT NULL DEFAULT '',
                live2d_model_path   TEXT, -- 2D 皮囊遗留列，已废弃，保留不删
                personality_json    TEXT,
                pad_json            TEXT,
                is_active           INTEGER NOT NULL DEFAULT 0,
                create_time         TEXT NOT NULL,
                last_update         TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS custom_motions (
                motion_id    TEXT PRIMARY KEY,
                name         TEXT NOT NULL,
                config_json  TEXT NOT NULL,
                create_time  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS vrm_custom_motions (
                motion_id    TEXT PRIMARY KEY,
                name         TEXT NOT NULL,
                recipe_json  TEXT NOT NULL,
                source       TEXT NOT NULL DEFAULT 'text',
                description  TEXT NOT NULL DEFAULT '',
                create_time  TEXT NOT NULL,
                update_time  TEXT NOT NULL
            );
            """
        )
        # 旧库补列：新建库已在上面的 CREATE TABLE 里带 model_name
        add_column_if_missing("saves", "model_name", "TEXT NOT NULL DEFAULT ''")

        now = _now()
        conn.execute("INSERT OR IGNORE INTO agent_personality (id) VALUES (1)")
        conn.execute(
            "INSERT OR IGNORE INTO agent_state"
            " (id, last_update_time, last_proactive_time) VALUES (1, ?, ?)",
            (now, now),
        )
        conn.execute("INSERT OR IGNORE INTO app_state (key, value) VALUES ('agent_brain_state', 'idle')")
        conn.execute("INSERT OR IGNORE INTO app_state (key, value) VALUES ('agent_brain_hint', '')")
        conn.execute("INSERT OR IGNORE INTO app_state (key, value) VALUES ('is_importing', 'false')")
        conn.commit()
    finally:
        conn.close()


# ---------- 全局键值状态 ----------

def get_app_state(key: str, default: str | None = None) -> str | None:
    conn = get_conn()
    try:
        row = conn.execute("SELECT value FROM app_state WHERE key = ?", (key,)).fetchone()
    finally:
        conn.close()
    return row["value"] if row else default


def set_app_state(key: str, value: str) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT INTO app_state (key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
    finally:
        conn.close()


# ---------- 身份节点 CRUD ----------

def add_identity_node(category: str, content: str, priority: int = 5, node_id: str | None = None) -> str:
    node_id = node_id or f"idn_{uuid.uuid4().hex[:12]}"
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO agent_identity_nodes (node_id, category, content, priority)"
            " VALUES (?, ?, ?, ?)",
            (node_id, category, content, priority),
        )
        conn.commit()
    finally:
        conn.close()
    return node_id


def get_identity_top(n: int = 3) -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM agent_identity_nodes WHERE active = 1"
            " ORDER BY priority DESC LIMIT ?",
            (n,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def update_identity_node(node_id: str, content: str | None = None, priority: int | None = None, active: int | None = None) -> None:
    sets, params = ["version = version + 1"], []
    if content is not None:
        sets.append("content = ?")
        params.append(content)
    if priority is not None:
        sets.append("priority = ?")
        params.append(priority)
    if active is not None:
        sets.append("active = ?")
        params.append(active)
    params.append(node_id)
    conn = get_conn()
    try:
        conn.execute(f"UPDATE agent_identity_nodes SET {', '.join(sets)} WHERE node_id = ?", params)
        conn.commit()
    finally:
        conn.close()


def deactivate_identity_node(node_id: str) -> None:
    update_identity_node(node_id, active=0)


# ---------- 用户画像 CRUD ----------

def add_profile_fact(content: str, source: str, scope: str = "global", confidence: float = 0.5,
                     source_message_id: str | None = None, source_quote: str = "",
                     predicate: str = "") -> str:
    fact_id = f"fact_{uuid.uuid4().hex[:12]}"
    now = _now()
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO user_profile (fact_id, content, confidence, source, scope,"
            " predicate, source_message_id, source_quote, valid_from, status)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (fact_id, content, confidence, source, scope, predicate,
             source_message_id, source_quote, now, "active"),
        )
        conn.commit()
    finally:
        conn.close()
    return fact_id


def list_profile_facts(include_invalid: bool = False, limit: int = 500,
                       source_prefix: str | None = None) -> list[dict]:
    """列出画像事实；面板/冲突决策用，默认只返回有效事实。"""
    where, params = [], []
    if not include_invalid:
        where.append("is_valid = 1")
    if source_prefix:
        where.append("source LIKE ?")
        params.append(f"{source_prefix}%")
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    conn = get_conn()
    try:
        rows = conn.execute(
            f"SELECT * FROM user_profile {clause}"
            " ORDER BY COALESCE(valid_from, '') DESC, rowid DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def get_profile_fact(fact_id: str) -> dict | None:
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM user_profile WHERE fact_id = ?", (fact_id,)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def get_profile_relevant(scope: str = "global", limit: int = 5) -> list[dict]:
    if scope == "global":
        where, params = "is_valid = 1 AND scope = 'global'", ()
    else:
        where = "is_valid = 1 AND (scope = 'global' OR scope = ?)"
        params = (scope,)
    conn = get_conn()
    try:
        rows = conn.execute(
            f"SELECT * FROM user_profile WHERE {where} ORDER BY confidence DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def invalidate_profile_fact(fact_id: str, superseded_by: str | None = None) -> None:
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE user_profile SET is_valid = 0, status = 'expired',"
            " valid_to = ?, superseded_by = ?, version = version + 1"
            " WHERE fact_id = ?",
            (_now(), superseded_by, fact_id),
        )
        conn.commit()
    finally:
        conn.close()


def update_profile_fact(fact_id: str, content: str | None = None, confidence: float | None = None) -> None:
    sets, params = ["version = version + 1"], []
    if content is not None:
        sets.append("content = ?")
        params.append(content)
    if confidence is not None:
        sets.append("confidence = ?")
        params.append(confidence)
    params.append(fact_id)
    conn = get_conn()
    try:
        conn.execute(f"UPDATE user_profile SET {', '.join(sets)} WHERE fact_id = ?", params)
        conn.commit()
    finally:
        conn.close()


# ---------- 阶段四：会话 / 记忆 / 消息 ----------

def _now() -> str:
    from datetime import datetime
    return datetime.now().isoformat()


# ----- 会话 -----

def create_session(title: str = "") -> str:
    session_id = f"sess_{uuid.uuid4().hex[:12]}"
    now = _now()
    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT INTO sessions (session_id, title, created_at, last_active_at) VALUES (?, ?, ?, ?)",
                (session_id, title, now, now),
            )
    finally:
        conn.close()
    return session_id


def get_session(session_id: str) -> dict | None:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def touch_session(session_id: str) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE sessions SET last_active_at = ? WHERE session_id = ?", (_now(), session_id))
    finally:
        conn.close()


def archive_session(session_id: str) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE sessions SET status = 'archived' WHERE session_id = ?", (session_id,))
    finally:
        conn.close()


def list_sessions(status: str = "active", limit: int = 20) -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM sessions WHERE status = ? ORDER BY last_active_at DESC LIMIT ?",
            (status, limit),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


# ----- 记忆 -----

def add_memory(content: str, session_id: str | None = None, tag: str = "", source: str = "user_explicit", weight: float = 1.0, pad_p: float = 0.0, pad_a: float = 0.0, embedding: bytes | None = None,
               fact_type: str = "episode", source_message_id: str | None = None,
               source_quote: str = "", confidence: float = 0.0,
               extractor_version: str = "", predicate: str = "") -> str:
    memory_id = f"mem_{uuid.uuid4().hex[:12]}"
    now = _now()
    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT INTO memories (memory_id, content, embedding, create_time, last_access_time, weight, tag, session_id, source, pad_p, pad_a, fact_type, predicate, source_message_id, source_quote, confidence, valid_from, status, extractor_version)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (memory_id, content, embedding, now, now, weight, tag, session_id, source, pad_p, pad_a, fact_type, predicate, source_message_id, source_quote, confidence, now, "active", extractor_version),
            )
    finally:
        conn.close()
    return memory_id


def get_memory(memory_id: str) -> dict | None:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM memories WHERE memory_id = ?", (memory_id,)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def list_memories(session_id: str | None = None, include_invalid: bool = False, limit: int = 100) -> list[dict]:
    where, params = [], []
    if session_id is not None:
        where.append("session_id = ?")
        params.append(session_id)
    if not include_invalid:
        where.append("is_valid = 1")
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    conn = get_conn()
    try:
        rows = conn.execute(
            f"SELECT * FROM memories {clause} ORDER BY create_time DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def touch_memory(memory_id: str) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE memories SET last_access_time = ? WHERE memory_id = ?", (_now(), memory_id))
    finally:
        conn.close()


def invalidate_memory(memory_id: str) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE memories SET is_valid = 0, version = version + 1 WHERE memory_id = ?", (memory_id,))
    finally:
        conn.close()


def set_memory_embedding(memory_id: str, embedding_bytes: bytes) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "UPDATE memories SET embedding = ?, version = version + 1 WHERE memory_id = ?",
                (embedding_bytes, memory_id),
            )
    finally:
        conn.close()


# ----- 消息 -----

_MESSAGE_ROLES = {"user", "assistant", "system_summary"}

def add_message(session_id: str, role: str, content: str,
                refs: dict | list | None = None) -> str:
    if role not in _MESSAGE_ROLES:
        raise ValueError(f"非法 role: {role}，只允许 {sorted(_MESSAGE_ROLES)}")
    message_id = f"msg_{uuid.uuid4().hex[:12]}"
    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT INTO messages (message_id, session_id, role, content, create_time, refs) VALUES (?, ?, ?, ?, ?, ?)",
                (message_id, session_id, role, content, _now(), json.dumps(refs, ensure_ascii=False) if refs is not None else "[]"),
            )
    finally:
        conn.close()
    return message_id


def list_auto_memories(include_invalid: bool = False, limit: int = 500) -> list[dict]:
    """自动抽取的事件/计划事实；面板只展示这些，避免导入记忆刷屏。"""
    where = ["source = 'auto_extract'"]
    if not include_invalid:
        where.append("is_valid = 1")
    clause = " AND ".join(where)
    conn = get_conn()
    try:
        rows = conn.execute(
            f"SELECT * FROM memories WHERE {clause} ORDER BY create_time DESC LIMIT ?",
            (limit,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def list_messages(session_id: str, limit: int = 200, order: str = "asc", include_archived: bool = True) -> list[dict]:
    direction = "ASC" if order == "asc" else "DESC"
    archived_clause = "" if include_archived else " AND is_archived = 0"
    conn = get_conn()
    try:
        rows = conn.execute(
            f"SELECT * FROM messages WHERE session_id = ?{archived_clause} ORDER BY create_time {direction} LIMIT ?",
            (session_id, limit),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def count_messages(session_id: str, include_archived: bool = True) -> int:
    archived_clause = "" if include_archived else " AND is_archived = 0"
    conn = get_conn()
    try:
        row = conn.execute(
            f"SELECT COUNT(*) AS c FROM messages WHERE session_id = ?{archived_clause}",
            (session_id,),
        ).fetchone()
    finally:
        conn.close()
    return int(row["c"]) if row else 0


def archive_messages(message_ids: list[str]) -> int:
    if not message_ids:
        return 0
    placeholders = ",".join("?" for _ in message_ids)
    conn = get_conn()
    try:
        with conn:
            cur = conn.execute(f"UPDATE messages SET is_archived = 1 WHERE message_id IN ({placeholders})", tuple(message_ids))
        return cur.rowcount
    finally:
        conn.close()


def add_memory_ledger(import_type: str, origin_tag: str, changes: dict,
                      file_name: str = "", save_id: str | None = None) -> str:
    """写一条记忆变更台账，供“这条记忆从哪来、改了什么”回溯。

    与 memories 表分开：memories 存最终事实，ledger 存一次写入动作的批次结果
    （写了什么、跳过了什么、命中哪些冲突），不进入模型提示词。
    """
    ledger_id = f"led_{uuid.uuid4().hex[:12]}"
    now = _now()
    conn = get_conn()
    try:
        with conn:
            conn.execute(
                "INSERT INTO memory_ledger"
                " (ledger_id, import_type, origin_tag, changes_json,"
                "  file_name, save_id, create_time)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (ledger_id, import_type, origin_tag,
                 json.dumps(_jsonable(changes), ensure_ascii=False),
                 file_name or "", save_id, now),
            )
    finally:
        conn.close()
    return ledger_id


def list_memory_ledger(limit: int = 100) -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM memory_ledger ORDER BY create_time DESC LIMIT ?", (limit,)).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def list_messages_by_range(session_id: str, start_time: str, end_time: str) -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM messages WHERE session_id = ? AND create_time >= ? AND create_time <= ? ORDER BY create_time ASC",
            (session_id, start_time, end_time),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def get_message_by_id(message_id: str) -> dict | None:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM messages WHERE message_id = ?", (message_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    d = dict(row)
    d["refs"] = json.loads(d.get("refs") or "[]")
    return d


def list_summary_messages(session_id: str | None = None, limit: int = 20) -> list[dict]:
    conn = get_conn()
    try:
        if session_id is None:
            rows = conn.execute("SELECT * FROM messages WHERE role = 'system_summary' ORDER BY create_time DESC LIMIT ?", (limit,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM messages WHERE role = 'system_summary' AND session_id = ? ORDER BY create_time DESC LIMIT ?", (session_id, limit)).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def update_message_content(message_id: str, new_content: str) -> None:
    conn = get_conn()
    try:
        with conn:
            conn.execute("UPDATE messages SET content = ? WHERE message_id = ?", (new_content, message_id))
    finally:
        conn.close()


# ---------- 审计 ----------

def _jsonable(obj):
    if isinstance(obj, bytes): return f"<bytes {len(obj)}>"
    if isinstance(obj, dict): return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list): return [_jsonable(v) for v in obj]
    return obj


def log_audit(
    action: str,
    target_type: str,
    target_id: str,
    reason: str = "",
    before_snapshot: dict | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    audit_id = f"aud_{uuid.uuid4().hex[:12]}"
    snap = json.dumps(_jsonable(before_snapshot or {}), ensure_ascii=False)
    sql = (
        "INSERT INTO audit_log (audit_id, action, target_type, target_id, reason,"
        " before_snapshot, create_time) VALUES (?, ?, ?, ?, ?, ?, ?)"
    )
    params = (audit_id, action, target_type, target_id, reason, snap, _now())
    # 传入 conn 时复用调用方的写事务，保证「审计 + 业务写」原子提交
    if conn is not None:
        conn.execute(sql, params)
        return audit_id
    with write_transaction() as own_conn:
        own_conn.execute(sql, params)
    return audit_id


def list_audit(target_type: str | None = None, limit: int = 50) -> list[dict]:
    conn = get_conn()
    try:
        if target_type is None:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY create_time DESC LIMIT ?", (limit,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM audit_log WHERE target_type = ? ORDER BY create_time DESC LIMIT ?", (target_type, limit)).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d["before_snapshot"] = json.loads(d.get("before_snapshot") or "{}")
        out.append(d)
    return out


# ---------- 删除 ----------

def expire_memory(memory_id: str, superseded_by: str | None = None) -> None:
    """软失效一条记忆：保留内容与历史，只把状态改为 expired。"""
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE memories SET is_valid = 0, status = 'expired',"
            " valid_to = ?, superseded_by = ?, version = version + 1"
            " WHERE memory_id = ?",
            (_now(), superseded_by, memory_id),
        )
        conn.commit()
    finally:
        conn.close()


def delete_memory(memory_id: str, confirm: bool = False, reason: str = "") -> dict:
    if confirm is not True: raise ValueError("删除需显式授权 confirm=True")
    # 读快照 → 写审计 → 删除：同一写事务内完成，避免并发下快照与删除不一致
    with write_transaction() as conn:
        row = conn.execute(
            "SELECT * FROM memories WHERE memory_id = ?", (memory_id,)).fetchone()
        if row is None: raise ValueError("memory 不存在")
        audit_id = log_audit("delete_memory", "memory", memory_id, reason,
                             before_snapshot=dict(row), conn=conn)
        conn.execute("DELETE FROM memories WHERE memory_id = ?", (memory_id,))
    try:
        from .vector_store import remove_from_index
    except ImportError:
        from vector_store import remove_from_index
    remove_from_index(memory_id)
    return {"deleted": True, "audit_id": audit_id}


def delete_profile_fact(fact_id: str, confirm: bool = False, reason: str = "") -> dict:
    if confirm is not True: raise ValueError("删除需显式授权 confirm=True")
    with write_transaction() as conn:
        row = conn.execute(
            "SELECT * FROM user_profile WHERE fact_id = ?", (fact_id,)).fetchone()
        if row is None: raise ValueError("profile_fact 不存在")
        audit_id = log_audit("delete_profile_fact", "profile_fact", fact_id, reason,
                             before_snapshot=dict(row), conn=conn)
        conn.execute("DELETE FROM user_profile WHERE fact_id = ?", (fact_id,))
    return {"deleted": True, "audit_id": audit_id}


# ---------- 待办 ----------

def add_todo(content: str) -> int:
    conn = get_conn()
    try:
        with conn:
            cur = conn.execute("INSERT INTO todos (content, create_time) VALUES (?, ?)", (content, _now()))
            return int(cur.lastrowid)
    finally:
        conn.close()


def list_todos() -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM todos WHERE status = 'pending' ORDER BY id ASC").fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


# ---------- 人格基线与动态状态 ----------

_PERSONALITY_FIELDS = ("openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism")
_STATE_FIELDS = ("pad_p", "pad_a", "pad_d", "need_social", "need_energy", "last_update_time", "last_proactive_time", "last_policy")

def get_personality() -> dict:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM agent_personality WHERE id = 1").fetchone()
    finally:
        conn.close()
    if row: return dict(row)
    return {"id": 1, **{name: 0.5 for name in _PERSONALITY_FIELDS}}


def update_personality(**values) -> dict:
    fields = {k: max(0.0, min(1.0, float(v))) for k, v in values.items() if k in _PERSONALITY_FIELDS}
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        conn = get_conn()
        try:
            with conn:
                conn.execute(f"UPDATE agent_personality SET {sets} WHERE id = 1", (*fields.values(),))
        finally:
            conn.close()
    return get_personality()


def get_agent_state() -> dict:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM agent_state WHERE id = 1").fetchone()
    finally:
        conn.close()
    return dict(row) if row else {}


def update_agent_state(**values) -> dict:
    fields = {k: v for k, v in values.items() if k in _STATE_FIELDS}
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        conn = get_conn()
        try:
            with conn:
                conn.execute(f"UPDATE agent_state SET {sets} WHERE id = 1", (*fields.values(),))
        finally:
            conn.close()
    return get_agent_state()


# ---------- 面板专用查询 ----------

def get_affinity() -> float:
    conn = get_conn()
    try:
        row = conn.execute("SELECT affinity FROM agent_relationship WHERE id = 1").fetchone()
    finally:
        conn.close()
    return float(row["affinity"]) if row else 0.5


def get_relationship() -> dict:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM agent_relationship WHERE id = 1").fetchone()
    finally:
        conn.close()
    return dict(row) if row else {"affinity": 0.5, "interactions": 0, "last_update": ""}


def search_user_memories(limit: int = 5) -> list[dict]:
    try:
        from . import qdrant_manager
        qdrant_manager.ensure_collection()
        rows = qdrant_manager.search_memory(query_text="user history anchor preferences", current_pad=(0.0, 0.0, 0.0), k=limit, memory_origin="user")
        if rows:
            return [{"source": "qdrant", "text": r.get("text", "")[:120], "importance": r.get("importance", 1.0), "pad": r.get("pad")} for r in rows]
    except Exception: pass

    conn = get_conn()
    try:
        rows = conn.execute("SELECT content, confidence, source, scope FROM user_profile WHERE is_valid = 1 AND scope IN ('anchor','global') ORDER BY confidence DESC LIMIT ?", (limit,)).fetchall()
    finally:
        conn.close()
    return [{"source": "sqlite", "text": r["content"][:120], "importance": float(r["confidence"] or 0.5), "scope": r["scope"], "source_import": r["source"]} for r in rows]


# ---------- 存档系统 ----------

def list_saves() -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT save_id, save_name, model_name, personality_json, pad_json, is_active, create_time, last_update FROM saves ORDER BY is_active DESC, create_time DESC").fetchall()
    finally:
        conn.close()
    result = []
    for r in rows:
        row = dict(r)
        row["is_active"] = bool(row["is_active"])
        row["personality"] = json.loads(row.pop("personality_json") or "null")
        row["pad"] = json.loads(row.pop("pad_json") or "null")
        result.append(row)
    return result


def get_active_save() -> dict | None:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM saves WHERE is_active = 1 LIMIT 1").fetchone()
    finally:
        conn.close()
    if not row: return None
    result = dict(row)
    result.pop("live2d_model_path", None)  # 2D 皮囊遗留字段，不对外返回
    result["personality"] = json.loads(result.pop("personality_json") or "null")
    result["pad"] = json.loads(result.pop("pad_json") or "null")
    result["is_active"] = True
    return result


def create_save(save_name: str, model_name: str = "") -> dict:
    persona = get_personality() or {}
    state = get_agent_state() or {}
    save_id = f"save_{uuid.uuid4().hex[:10]}"
    now = _now()
    # 「清空旧激活 + 插入新存档」必须原子，否则并发会同时出现两个激活存档
    with write_transaction() as conn:
        conn.execute("UPDATE saves SET is_active = 0 WHERE is_active = 1")
        conn.execute(
            "INSERT INTO saves (save_id, save_name, model_name, personality_json, pad_json, is_active, create_time, last_update) VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
            (save_id, save_name, model_name, json.dumps(persona, ensure_ascii=False), json.dumps({k: state.get(k, 0.0) for k in ("pad_p", "pad_a", "pad_d")}, ensure_ascii=False), now, now),
        )
    set_app_state("active_save_id", save_id)
    return {"save_id": save_id, "save_name": save_name,
            "model_name": model_name, "is_active": True}


def switch_save(save_id: str) -> dict:
    # 读目标存档 → 切激活 → 回写人格/PAD：整体读改写，必须锁在同一写事务里
    with write_transaction() as conn:
        target = conn.execute("SELECT * FROM saves WHERE save_id = ?", (save_id,)).fetchone()
        if not target: raise ValueError(f"存档不存在: {save_id}")
        conn.execute("UPDATE saves SET is_active = 0 WHERE is_active = 1")
        conn.execute("UPDATE saves SET is_active = 1, last_update = ? WHERE save_id = ?", (_now(), save_id))
        persona = json.loads(target["personality_json"] or "null")
        if persona:
            ocean_fields = {k: max(0.0, min(1.0, float(v))) for k, v in persona.items() if k in _PERSONALITY_FIELDS}
            if ocean_fields:
                sets = ", ".join(f"{k} = ?" for k in ocean_fields)
                conn.execute(f"UPDATE agent_personality SET {sets} WHERE id = 1", (*ocean_fields.values(),))
        pad = json.loads(target["pad_json"] or "null")
        if pad:
            sets = ", ".join(f"{k} = ?" for k in pad.keys())
            if sets:
                conn.execute(f"UPDATE agent_state SET {sets}, last_update_time = ? WHERE id = 1", (*pad.values(), _now()))
    set_app_state("active_save_id", save_id)
    active = get_active_save()
    return active or {"save_id": save_id, "save_name": target["save_name"], "is_active": True}


def update_save_name(save_id: str, save_name: str) -> bool:
    """改名：save_name 是角色自称的唯一真相源。

    只更新存档行；提示词每次请求都重新读取存档名，
    因此改名在下一条消息立即生效，无需重启后端。
    """
    with write_transaction() as conn:
        cur = conn.execute(
            "UPDATE saves SET save_name = ?, last_update = ? WHERE save_id = ?",
            (save_name, _now(), save_id),
        )
        return cur.rowcount > 0


def update_save_personality(save_id: str, **ocean_values) -> dict:
    persona = get_personality() or {}
    for k in ("openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism"):
        if k in ocean_values:
            persona[k] = float(ocean_values[k])
    now = _now()
    with write_transaction() as conn:
        conn.execute("UPDATE saves SET personality_json = ?, last_update = ? WHERE save_id = ?", (json.dumps(persona, ensure_ascii=False), now, save_id))
    active = get_active_save()
    if active and active["save_id"] == save_id:
        update_personality(**persona)
    return persona


def delete_save(save_id: str) -> bool:
    conn = get_conn()
    try:
        conn.execute("DELETE FROM memory_ledger WHERE save_id = ?", (save_id,))
        cur = conn.execute("DELETE FROM saves WHERE save_id = ?", (save_id,))
        conn.commit()
        affected = cur.rowcount
    finally:
        conn.close()
    if affected and get_active_save() is None:
        rest = list_saves()
        if rest: switch_save(rest[0]["save_id"])
    return bool(affected)


def personality_is_blank() -> bool:
    persona = get_personality() or {}
    for k in ("openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism"):
        v = float(persona.get(k, 0.5))
        if abs(v - 0.5) > 0.01: return False
    return True


# ---------- 自学习动作 ----------

def save_custom_motion(motion_id: str, name: str, config: dict) -> bool:
    if not motion_id or not isinstance(config, dict): return False
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO custom_motions (motion_id, name, config_json, create_time) VALUES (?, ?, ?, ?) ON CONFLICT(motion_id) DO UPDATE SET name = excluded.name, config_json = excluded.config_json",
            (motion_id, name or motion_id, json.dumps(config, ensure_ascii=False), _now()),
        )
        conn.commit()
        return True
    except sqlite3.Error as e:
        print(f"[db] 保存自定义动作失败: {e}")
        return False
    finally:
        conn.close()


def list_custom_motions() -> list[dict]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT motion_id, name, config_json FROM custom_motions ORDER BY create_time ASC").fetchall()
    except sqlite3.Error: return []
    finally: conn.close()
    result = []
    for row in rows:
        try: cfg = json.loads(row["config_json"])
        except (TypeError, json.JSONDecodeError): continue
        if isinstance(cfg, dict):
            result.append({"motion_id": row["motion_id"], "name": row["name"], "config": cfg})
    return result


def delete_custom_motion(motion_id: str) -> bool:
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM custom_motions WHERE motion_id = ?", (motion_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


# ---------- 3D VRM 文字动作库 ----------

def save_vrm_motion(motion_id: str, name: str, recipe: dict,
                    source: str = "text", description: str = "") -> bool:
    """保存一条 3D VRM 动作 recipe。

    与 Live2D 的 custom_motions 分表，避免两种完全不同的图纸结构互相污染。
    """
    if not motion_id or not isinstance(recipe, dict) or not recipe.get("tracks"):
        return False
    conn = get_conn()
    try:
        now = _now()
        conn.execute(
            "INSERT INTO vrm_custom_motions "
            "(motion_id, name, recipe_json, source, description, create_time, update_time) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(motion_id) DO UPDATE SET "
            "name = excluded.name, recipe_json = excluded.recipe_json, "
            "source = excluded.source, description = excluded.description, "
            "update_time = excluded.update_time",
            (motion_id, name or motion_id,
             json.dumps(recipe, ensure_ascii=False),
             source or "text", description or "", now, now),
        )
        conn.commit()
        return True
    except sqlite3.Error as e:
        print(f"[db] 保存 3D 动作失败: {e}")
        return False
    finally:
        conn.close()


def list_vrm_motions() -> list[dict]:
    """列出所有已保存的 3D 动作。"""
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT motion_id, name, recipe_json, source, description, "
            "create_time, update_time FROM vrm_custom_motions "
            "ORDER BY create_time ASC"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    result = []
    for row in rows:
        try:
            recipe = json.loads(row["recipe_json"])
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(recipe, dict):
            result.append({
                "motion_id": row["motion_id"],
                "name": row["name"],
                "recipe": recipe,
                "source": row["source"],
                "description": row["description"],
                "create_time": row["create_time"],
                "update_time": row["update_time"],
            })
    return result


def get_vrm_motion(motion_id: str) -> dict | None:
    for item in list_vrm_motions():
        if item["motion_id"] == motion_id:
            return item
    return None


def delete_vrm_motion(motion_id: str) -> bool:
    conn = get_conn()
    try:
        cur = conn.execute(
            "DELETE FROM vrm_custom_motions WHERE motion_id = ?", (motion_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()



# ---------- 异步封装 ----------

async def acreate_session(title: str = "") -> str:
    return await asyncio.to_thread(create_session, title)

async def aget_session(session_id: str) -> dict | None:
    return await asyncio.to_thread(get_session, session_id)

async def atouch_session(session_id: str) -> None:
    return await asyncio.to_thread(touch_session, session_id)

async def aadd_message(session_id: str, role: str, content: str, refs: list | None = None) -> str:
    return await asyncio.to_thread(add_message, session_id, role, content, refs)

async def aget_agent_state() -> dict:
    return await asyncio.to_thread(get_agent_state)