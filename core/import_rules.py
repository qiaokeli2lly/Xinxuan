"""数据源处理规则矩阵（Rule Matrix）。

三类数据的提取权限、Prompt 结构、SQLite 参数修改权限、
Qdrant importance 权重，全部集中在 PROCESS_RULES 里定义。
LangGraph 注入管线的每个节点都必须先查规则再动手。

严禁 import_type 之间串台，严禁让大模型自己选择输出结构。
"""

from __future__ import annotations

from datetime import datetime

try:
    from . import db
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db


# ---------------- 权限矩阵 ----------------
#
# allowed_to_modify / forbidden_to_modify 是针对 SQLite 的参数名。
# - forbidden_to_modify: ["*"] 表示禁止任何 SQLite 写操作
# - "*" 仅当出现在 forbidden_to_modify 时生效，allowed 里不允许
#
# importance_weight: 写入 Qdrant 时的 payload 权重
# origin_tag:        写入 Qdrant payload 的 memory_origin 字段值
# expected_fields:   大模型应该输出的 JSON 字段（用于提示词生成与结构校验）

PROCESS_RULES: dict[str, dict] = {
    "user_history": {
        "allowed_to_modify": ["affinity", "anchor_memories"],
        "forbidden_to_modify": ["ocean_base", "pad_baseline"],
        "importance_weight": 0.9,
        "origin_tag": "user",
        "expected_fields": [
            "affinity_delta",    # float ∈ [-1, 1]，加法域
            "anchors",           # list[{content, pad:[P,A,D]}]
        ],
    },
    "agent_lore": {
        "allowed_to_modify": ["ocean_base", "pad_baseline"],
        "forbidden_to_modify": ["affinity"],
        "importance_weight": 0.6,
        "origin_tag": "agent",
        "expected_fields": [
            "ocean",             # {O,C,E,A,N: float ∈ [0,1]}
            "events",            # list[{content, pad:[P,A,D]}]
        ],
    },
    "knowledge": {
        "allowed_to_modify": [],
        "forbidden_to_modify": ["*"],   # 禁止任何 SQLite 参数修改
        "importance_weight": 0.3,
        "origin_tag": "knowledge",
        "expected_fields": ["fact_chunks"],  # 纯 list[str]，不调 LLM
    },
}


_VALID_IMPORT_TYPES = frozenset(PROCESS_RULES.keys())


def get_rule(import_type: str) -> dict:
    """返回指定 import_type 的规则；未知类型回退到 agent_lore（最安全的默认）。"""
    return PROCESS_RULES.get(import_type, PROCESS_RULES["agent_lore"])


def is_forbidden(import_type: str, param_name: str) -> bool:
    """判断某 import_type 是否被禁止修改某参数。"""
    rule = get_rule(import_type)
    forbidden = rule.get("forbidden_to_modify") or []
    if "*" in forbidden:
        return True
    return param_name in forbidden


# ---------------- Prompt 生成 ----------------

_EXTRACT_SYSTEM_TEMPLATE_USER = (
    "你是用户画像分析器。针对给定的聊天片段，提取用户的偏好、习惯、情绪事件，"
    "并严格输出 JSON，不要多余文字。\n"
    "⚠️ 重要约束：绝对禁止输出任何角色性格（OCEAN）、人设、人格参数。\n"
    "只允许输出以下字段：\n"
    '{{\n'
    '  "affinity_delta": -0.15 或 +0.20,  // 该片段反映的亲密度变化（-1 ~ +1）\n'
    '  "anchors": [\n'
    '    {{"content": "用户的一条偏好/习惯/情绪事件", "pad": [P, A, D]}}\n'
    '  ]\n'
    '}}\n'
    "PAD 区间 [-1, 1]，P 愉悦、A 唤醒、D 支配。"
    "affinity_delta 正值=互动正向/亲密，负值=负面/疏离。"
)

_EXTRACT_SYSTEM_TEMPLATE_AGENT = (
    "你是文学角色分析专家。针对给定片段，提取角色的剧情事件和性格特质，"
    "并严格输出 JSON，不要多余文字。\n"
    "⚠️ 重要约束：绝对禁止输出任何关于用户（非角色自身）的偏好/情绪。\n"
    "只允许输出以下字段：\n"
    '{{\n'
    '  "ocean": {{"openness": 0.5, "conscientiousness": 0.5, '
    '"extraversion": 0.5, "agreeableness": 0.5, "neuroticism": 0.5}},\n'
    '  "events": [\n'
    '    {{"content": "角色发生了什么事(一句话)", "pad": [P, A, D]}}\n'
    '  ]\n'
    '}}\n'
    "每个 OCEAN 值 ∈ [0,1]。PAD ∈ [-1,1]。"
)


def build_extraction_prompt(import_type: str) -> str:
    """根据 import_type 从 PROCESS_RULES 取规则，动态拼出提取 Prompt。

    knowledge 类型不调 LLM，调用方自行跳过。
    """
    if import_type not in _VALID_IMPORT_TYPES:
        import_type = "agent_lore"

    if import_type == "user_history":
        return _EXTRACT_SYSTEM_TEMPLATE_USER
    if import_type == "agent_lore":
        return _EXTRACT_SYSTEM_TEMPLATE_AGENT
    # knowledge 不应走到这里（由 _extract_chunks 提前 return）
    return _EXTRACT_SYSTEM_TEMPLATE_AGENT


# ---------------- 带权限检查的参数更新 ----------------

def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def apply_import_impact(import_type: str, extracted_data: dict,
                        save_id: str | None = None,
                        file_name: str = "") -> list[str]:
    """根据 PROCESS_RULES 的权限矩阵，带检查地把提取结果写进 SQLite。

    返回值：本次实际执行的变更描述列表（用于 memory_ledger 记录）。
    对于被 forbidden 拦截的参数，不执行但会打印 warning 并记账。

    knowledge 类型：allowed_to_modify=[], forbidden=["*"]，所以全部跳过，
    只插入一条 ledger 记录说明"未对 SQLite 做任何修改"。
    """
    rule = get_rule(import_type)
    origin_tag = rule["origin_tag"]
    forbidden = rule.get("forbidden_to_modify") or []
    allowed = rule.get("allowed_to_modify") or []

    changes: list[str] = []

    # knowledge：禁止任何 SQLite 修改，记账后直接返回
    if "*" in forbidden:
        changes.append("sql_skipped: forbidden=[*] (knowledge 不碰 SQLite)")
        _write_ledger(import_type, changes, save_id, origin_tag, file_name)
        return changes

    # 1) user_history → affinity 加法（clamp [0,1]） + anchor_memories 写 user_profile
    if import_type == "user_history":
        if "affinity" in forbidden:
            print(f"[import_rules] WARN: user_history 被禁止修改 affinity，跳过")
            changes.append("affinity: skipped (forbidden)")
        elif "affinity" in allowed:
            delta = float(extracted_data.get("affinity_delta", 0.0))
            delta = _clamp(delta, -1.0, 1.0)
            new_affinity = _update_affinity_additive(delta)
            changes.append(f"affinity += {delta:+.3f} → {new_affinity:.3f}")

        anchors = extracted_data.get("anchors") or []
        if "anchor_memories" in forbidden:
            print(f"[import_rules] WARN: user_history 被禁止修改 anchor_memories")
            changes.append(f"anchor_memories({len(anchors)}): skipped (forbidden)")
        elif "anchor_memories" in allowed:
            n = _write_user_anchors(anchors)
            changes.append(f"anchor_memories: wrote {n} items to user_profile")

    # 2) agent_lore → 覆写 OCEAN + pad_baseline（如果算出来了的话）
    elif import_type == "agent_lore":
        if "ocean_base" in forbidden:
            print(f"[import_rules] WARN: agent_lore 被禁止修改 ocean_base")
            changes.append("ocean_base: skipped (forbidden)")
        elif "ocean_base" in allowed:
            ocean = extracted_data.get("ocean") or {}
            if ocean:
                new_persona = _override_personality(ocean)
                changes.append(f"ocean_base overwritten: "
                               f"O={new_persona.get('openness',0):.2f} "
                               f"C={new_persona.get('conscientiousness',0):.2f} "
                               f"E={new_persona.get('extraversion',0):.2f} "
                               f"A={new_persona.get('agreeableness',0):.2f} "
                               f"N={new_persona.get('neuroticism',0):.2f}")

        # pad_baseline 暂时不直接写（pad 是动态状态，不是基线参数），留 hook
        if "pad_baseline" in forbidden:
            changes.append("pad_baseline: skipped (forbidden)")
        elif "pad_baseline" in allowed:
            changes.append("pad_baseline: hook reserved (暂未启用)")

    _write_ledger(import_type, changes, save_id, origin_tag, file_name)
    return changes


# ---------------- SQLite 辅助 ----------------

def _ensure_agent_relationship_table() -> None:
    """增量建表：agent_relationship（被 _update_affinity_additive 使用）。"""
    conn = db.get_conn()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS agent_relationship (
                id           INTEGER PRIMARY KEY CHECK (id = 1),
                affinity     REAL NOT NULL DEFAULT 0.5,
                interactions INTEGER NOT NULL DEFAULT 0,
                last_update  TEXT NOT NULL
            );
            """
        )
        # 确保存在默认行
        conn.execute(
            "INSERT OR IGNORE INTO agent_relationship (id, affinity, last_update)"
            " VALUES (1, 0.5, ?)", (datetime.now().isoformat(timespec="seconds"),))
        conn.commit()
    finally:
        conn.close()


def _update_affinity_additive(delta: float) -> float:
    """对 agent_relationship.affinity 做加法（clamp 到 [0, 1]）。返回新值。"""
    _ensure_agent_relationship_table()
    conn = db.get_conn()
    try:
        row = conn.execute(
            "SELECT affinity FROM agent_relationship WHERE id = 1").fetchone()
        current = float(row["affinity"]) if row else 0.5
        new_val = _clamp(current + delta, 0.0, 1.0)
        conn.execute(
            "UPDATE agent_relationship SET affinity = ?, last_update = ? WHERE id = 1",
            (new_val, datetime.now().isoformat(timespec="seconds")))
        conn.commit()
        return new_val
    finally:
        conn.close()


def _write_user_anchors(anchors: list) -> int:
    """把 user_history 提取到的 anchors 写入 user_profile 表（scope='anchor'）。"""
    n = 0
    for item in anchors or []:
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        db.add_profile_fact(
            content=content,
            source="import_user_history",
            scope="anchor",
            confidence=0.9,  # anchor 记忆默认高置信度
        )
        n += 1
    return n


def _override_personality(ocean: dict) -> dict:
    """用传入的 OCEAN 值覆写 agent_personality（全部 clamp [0,1]）。"""
    allowed_keys = {"openness", "conscientiousness", "extraversion",
                    "agreeableness", "neuroticism"}
    cleaned = {
        k: _clamp(float(ocean[k]), 0.0, 1.0)
        for k in allowed_keys if k in ocean
    }
    if cleaned:
        db.update_personality(**cleaned)
    # 返回更新后的完整人格
    return db.get_personality()


# ---------------- 账本 ----------------

def _ensure_memory_ledger_table() -> None:
    """增量建表：memory_ledger（记录每次导入对 SQLite 做了什么）。"""
    conn = db.get_conn()
    try:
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
            """
        )
        cols = {row["name"]
                for row in conn.execute("PRAGMA table_info(memory_ledger)")}
        if "file_name" not in cols:
            conn.execute(
                "ALTER TABLE memory_ledger ADD COLUMN file_name TEXT NOT NULL DEFAULT ''")
        conn.commit()
    finally:
        conn.close()


def _write_ledger(import_type: str, changes: list[str],
                  save_id: str | None, origin_tag: str,
                  file_name: str = "") -> None:
    """把本次变更记入 memory_ledger（无论是否有实际修改都记）。"""
    _ensure_memory_ledger_table()
    import uuid
    import json as _json
    ledger_id = f"ledger_{uuid.uuid4().hex[:12]}"
    conn = db.get_conn()
    try:
        conn.execute(
            "INSERT INTO memory_ledger "
            "(ledger_id, import_type, origin_tag, changes_json, file_name,"
            " save_id, create_time)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ledger_id, import_type, origin_tag,
             _json.dumps(changes, ensure_ascii=False), file_name or "",
             save_id, datetime.now().isoformat(timespec="seconds")))
        conn.commit()
    finally:
        conn.close()
