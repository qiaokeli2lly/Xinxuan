import sys

import db
import conflict
import vector_store

RESULTS: list[bool] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append(ok)
    line = f"{'PASS' if ok else 'FAIL'} - {name}"
    if detail:
        line += f" - {detail}"
    print(line)


def mem_count() -> int:
    conn = db.get_conn()
    try:
        return conn.execute("SELECT COUNT(*) AS c FROM memories").fetchone()["c"]
    finally:
        conn.close()


def audit_count(action: str | None = None) -> int:
    conn = db.get_conn()
    try:
        if action is None:
            return conn.execute(
                "SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"]
        return conn.execute(
            "SELECT COUNT(*) AS c FROM audit_log WHERE action = ?",
            (action,)).fetchone()["c"]
    finally:
        conn.close()


def main_() -> int:
    db.init_db()
    sid = db.create_session(title="verify9: 冲突与删除")

    # 1. audit_log 表存在
    conn = db.get_conn()
    try:
        t = conn.execute(
            "SELECT name FROM sqlite_master"
            " WHERE type='table' AND name='audit_log'").fetchone()
    finally:
        conn.close()
    check("audit_log 表存在", t is not None)

    # 2. 相似文本检测出冲突（相似度 > 0.85）
    mid_a = db.add_memory("我喜欢喝美式咖啡", session_id=sid)
    vector_store.index_memory(mid_a, "我喜欢喝美式咖啡", sid)
    hits2 = conflict.detect_potential_conflicts("我喜欢喝美式咖啡呀",
                                                session_id=sid)
    check("相似文本检出冲突",
          any(h["memory_id"] == mid_a and h["similarity"] > 0.85
              for h in hits2),
          f"top={hits2[0] if hits2 else None}")

    # 3. 极不同文本检测为空
    hits3 = conflict.detect_potential_conflicts("量子引力理论的拓扑缺陷研究",
                                                session_id=sid)
    check("极不同文本无冲突", len(hits3) == 0,
          f"n={len(hits3)}, top={hits3[0]['similarity'] if hits3 else '-'}")

    # 4. conflict_type=None 遇冲突不写入
    before4 = mem_count()
    r4 = conflict.write_memory_with_conflict_check("我喜欢喝美式咖啡呀",
                                                   session_id=sid)
    check("无类型遇冲突返回 written=False 且表不变",
          r4["written"] is False and mem_count() == before4
          and "hint" in r4)

    # 5. temporal：旧条失效 + version+1，新条写入
    b1 = conflict.write_memory_with_conflict_check("用户的猫叫年糕",
                                                   session_id=sid)
    old_b = db.get_memory(b1["memory_id"])
    r5 = conflict.write_memory_with_conflict_check(
        "用户的猫叫年糕糕", session_id=sid, conflict_type="temporal")
    old_b2 = db.get_memory(b1["memory_id"])
    new_b = db.get_memory(r5["memory_id"])
    check("temporal：旧失效 version+1，新条有效",
          r5["written"] and old_b2["is_valid"] == 0
          and old_b2["version"] == old_b["version"] + 1
          and new_b is not None and new_b["is_valid"] == 1,
          f"version {old_b['version']} -> {old_b2['version']}")

    # 6. user_correction：同 5 + 审计 1 条
    c1 = conflict.write_memory_with_conflict_check("用户讨厌香菜的味道",
                                                   session_id=sid)
    old_c = db.get_memory(c1["memory_id"])
    auc_before = audit_count("user_correction")
    r6 = conflict.write_memory_with_conflict_check(
        "用户其实不讨厌香菜的味道", session_id=sid,
        conflict_type="user_correction", conflict_reason="用户当面纠正")
    old_c2 = db.get_memory(c1["memory_id"])
    check("user_correction：旧失效 + 审计记录",
          r6["written"] and old_c2["is_valid"] == 0
          and old_c2["version"] == old_c["version"] + 1
          and audit_count("user_correction") == auc_before + 1)

    # 7. contextual：两条都保留，tag 分流
    d1 = conflict.write_memory_with_conflict_check("用户周末喜欢爬山",
                                                   session_id=sid)
    r7 = conflict.write_memory_with_conflict_check(
        "用户工作日也喜欢爬山", session_id=sid, conflict_type="contextual")
    old_d = db.get_memory(d1["memory_id"])
    new_d = db.get_memory(r7["memory_id"])
    check("contextual：双保留 + tag 分流",
          old_d["is_valid"] == 1 and "context:old" in old_d["tag"]
          and new_d["is_valid"] == 1 and "context:new" in new_d["tag"],
          f"old_tag={old_d['tag']!r}, new_tag={new_d['tag']!r}")

    # 8. delete_memory 不带 confirm 抛 ValueError
    try:
        db.delete_memory(mid_a)
        ok8 = False
    except ValueError:
        ok8 = True
    check("delete_memory 无 confirm 抛 ValueError", ok8)

    # 9. confirm=True 真删 + 审计 + 快照可还原
    aud_before = audit_count("delete_memory")
    r9 = db.delete_memory(mid_a, confirm=True, reason="验证删除")
    gone = db.get_memory(mid_a) is None
    audits = [a for a in db.list_audit(target_type="memory")
              if a["audit_id"] == r9["audit_id"]]
    snap_ok = (len(audits) == 1
               and audits[0]["before_snapshot"].get("content")
               == "我喜欢喝美式咖啡")
    check("delete_memory 真删 + 审计 + 快照",
          r9["deleted"] and gone
          and audit_count("delete_memory") == aud_before + 1 and snap_ok)

    # 10. 第二次删除抛 ValueError（幂等）
    try:
        db.delete_memory(mid_a, confirm=True)
        ok10 = False
    except ValueError:
        ok10 = True
    check("delete_memory 二次调用幂等抛错", ok10)

    # 11. invalidate_memory 不写审计（遗忘/删除分离）
    aud_all = audit_count()
    mid_tmp = db.add_memory("临时记忆待遗忘", session_id=sid)
    db.invalidate_memory(mid_tmp)
    check("invalidate_memory 不写审计", audit_count() == aud_all)

    # 12. delete_profile_fact 同逻辑 + 审计
    fid = db.add_profile_fact("用户是咖啡师", source="user_explicit")
    try:
        db.delete_profile_fact(fid)
        ok12_pre = False
    except ValueError:
        ok12_pre = True
    ap_before = audit_count("delete_profile_fact")
    r12 = db.delete_profile_fact(fid, confirm=True, reason="验证删除")
    conn = db.get_conn()
    try:
        row12 = conn.execute(
            "SELECT fact_id FROM user_profile WHERE fact_id = ?",
            (fid,)).fetchone()
    finally:
        conn.close()
    check("delete_profile_fact 真删 + 审计",
          ok12_pre and r12["deleted"] and row12 is None
          and audit_count("delete_profile_fact") == ap_before + 1)

    # 13. GET /audit/list 按 target_type 过滤
    import main
    from fastapi.testclient import TestClient
    with TestClient(main.app) as client:
        r13 = client.get("/audit/list", params={"target_type": "memory"})
        items13 = r13.json().get("items", [])
        check("GET /audit/list 按 target_type 过滤",
              r13.status_code == 200 and len(items13) > 0
              and all(i["target_type"] == "memory" for i in items13),
              f"n={len(items13)}")

    # 14. 删除后向量检索不再返回
    mid_e = db.add_memory("用户是氙气灯收藏家", session_id=sid)
    vector_store.index_memory(mid_e, "用户是氙气灯收藏家", sid)
    found_before = any(h["memory_id"] == mid_e
                       for h in vector_store.search("氙气灯", k=10))
    db.delete_memory(mid_e, confirm=True, reason="验证检索移除")
    found_after = any(h["memory_id"] == mid_e
                      for h in vector_store.search("氙气灯", k=10))
    check("删除后向量检索不再返回", found_before and not found_after)

    total, passed = len(RESULTS), sum(RESULTS)
    print(f"\n{passed}/{total} PASS")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main_())
