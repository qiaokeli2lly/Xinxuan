import os
import subprocess
import sys

import db

RESULTS: list[bool] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append(ok)
    line = f"{'PASS' if ok else 'FAIL'} - {name}"
    if detail:
        line += f" - {detail}"
    print(line)


def identity_count() -> int:
    conn = db.get_conn()
    try:
        return conn.execute("SELECT COUNT(*) AS c FROM agent_identity_nodes").fetchone()["c"]
    finally:
        conn.close()


def main() -> int:
    db.init_db()

    # 1. pet.db 文件存在
    check("pet.db 文件存在", os.path.exists(db.DB_PATH), db.DB_PATH)

    # 2. 两张表存在
    conn = db.get_conn()
    try:
        tables = {
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        conn.close()
    check(
        "两张表存在",
        {"agent_identity_nodes", "user_profile"} <= tables,
        f"tables={sorted(tables)}",
    )

    # 3. 身份节点 >= 20
    n = identity_count()
    check("agent_identity_nodes 行数 >= 20", n >= 20, f"count={n}")

    # 4. user_profile 可写入并可读回
    fid = db.add_profile_fact("verify: 读写测试", source="user_explicit",
                              scope="global", confidence=0.9)
    conn = db.get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM user_profile WHERE fact_id = ?", (fid,)
        ).fetchone()
    finally:
        conn.close()
    check("user_profile 可写入并可读回",
          row is not None and row["content"] == "verify: 读写测试")

    # 5. get_identity_top(3) 返回 3 条且 priority 递减
    top = db.get_identity_top(3)
    prios = [r["priority"] for r in top]
    check("get_identity_top(3) 返回 3 条且 priority 递减",
          len(top) == 3 and prios[0] >= prios[1] >= prios[2],
          f"priorities={prios}")

    # 6. get_profile_relevant('global') 按 is_valid 过滤
    facts = db.get_profile_relevant("global")
    check("get_profile_relevant('global') 只返回 is_valid=1",
          all(f["is_valid"] == 1 for f in facts) and len(facts) > 0,
          f"returned={len(facts)}")

    # 7. update_identity_node 后 version 自增
    tmp_node = db.add_identity_node("表达习惯", "verify: 临时节点", priority=1)
    conn = db.get_conn()
    try:
        v1 = conn.execute(
            "SELECT version FROM agent_identity_nodes WHERE node_id = ?",
            (tmp_node,),
        ).fetchone()["version"]
    finally:
        conn.close()
    db.update_identity_node(tmp_node, content="verify: 临时节点（已更新）")
    conn = db.get_conn()
    try:
        v2 = conn.execute(
            "SELECT version FROM agent_identity_nodes WHERE node_id = ?",
            (tmp_node,),
        ).fetchone()["version"]
    finally:
        conn.close()
    check("update_identity_node 后 version 自增", v2 == v1 + 1, f"{v1} -> {v2}")

    # 8. deactivate_identity_node 后不再出现在 get_identity_top 中
    marker = "verify: 即将停用的高优先级节点"
    hot_node = db.add_identity_node("表达习惯", marker, priority=9)
    in_top_before = any(r["node_id"] == hot_node for r in db.get_identity_top(3))
    db.deactivate_identity_node(hot_node)
    in_top_after = any(r["node_id"] == hot_node for r in db.get_identity_top(3))
    check("deactivate_identity_node 后不再出现在 top 中",
          in_top_before and not in_top_after)

    # 9. invalidate_profile_fact 后不再出现在 get_profile_relevant 中
    marker_fact = db.add_profile_fact("verify: 即将失效的画像", source="inferred",
                                      scope="global", confidence=0.99)
    in_before = any(f["fact_id"] == marker_fact
                    for f in db.get_profile_relevant("global"))
    db.invalidate_profile_fact(marker_fact)
    in_after = any(f["fact_id"] == marker_fact
                   for f in db.get_profile_relevant("global"))
    check("invalidate_profile_fact 后不再出现在 relevant 中",
          in_before and not in_after)

    # 10. 重复跑 seed_identity.py 不重复写入
    seed_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "seed_identity.py")
    subprocess.run([sys.executable, seed_path], check=True,
                   capture_output=True, text=True)
    c1 = identity_count()
    r2 = subprocess.run([sys.executable, seed_path], check=True,
                        capture_output=True, text=True)
    c2 = identity_count()
    check("重复跑 seed_identity.py 行数不变", c1 == c2,
          f"{c1} -> {c2} | seed 输出: {r2.stdout.strip()}")

    total, passed = len(RESULTS), sum(RESULTS)
    print(f"\n{passed}/{total} PASS")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
