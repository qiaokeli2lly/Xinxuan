import base64
import os
import sys

import db
import emotion_map

RESULTS: list[bool] = []
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8"
    "BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append(ok)
    line = f"{'PASS' if ok else 'FAIL'} - {name}"
    if detail:
        line += f" - {detail}"
    print(line)


def main_() -> int:
    db.init_db()

    # ---- B 组先备数：avatars 表 + 两张占位图 ----
    avatars_dir = os.path.join(db.settings.pet_data_dir, "avatars")
    os.makedirs(avatars_dir, exist_ok=True)
    p_happy1 = os.path.join(avatars_dir, "verify10_happy.png")
    p_calm = os.path.join(avatars_dir, "verify10_calm.png")
    for p in (p_happy1, p_calm):
        with open(p, "wb") as f:
            f.write(PNG_1X1)

    # 6. avatars 表存在
    conn = db.get_conn()
    try:
        t = conn.execute(
            "SELECT name FROM sqlite_master"
            " WHERE type='table' AND name='avatars'").fetchone()
    finally:
        conn.close()
    check("avatars 表存在", t is not None)

    # 7. add_avatar 后能取回
    aid1 = db.add_avatar("happy", p_happy1, source_image_id="verify10")
    got = db.get_avatar_by_emotion("happy")
    v1 = got["version"]
    check("add_avatar 后可取回", got is not None and got["avatar_id"] == aid1)

    # 8. 同 emotion 两条，get 返回 version 最大（复跑兼容：相对比较）
    aid2 = db.add_avatar("happy", p_happy1, source_image_id="verify10")
    got2 = db.get_avatar_by_emotion("happy")
    check("同表情取 version 最大",
          got2["avatar_id"] == aid2 and got2["version"] == v1 + 1,
          f"version={got2['version']}")

    # 9. deactivate 后 get 返回 None
    aid3 = db.add_avatar("caring", p_calm, source_image_id="verify10")
    db.deactivate_avatar(aid3)
    check("deactivate 后取回 None", db.get_avatar_by_emotion("caring") is None)

    # 10-12. 情绪规则
    check("classify('我很开心') == happy",
          emotion_map.classify("我很开心") == "happy")
    check("classify('有点困惑') == confused",
          emotion_map.classify("有点困惑") == "confused")
    check("classify('无关文本') == calm",
          emotion_map.classify("无关文本") == "calm")

    # ---- A 组 + API 组：TestClient ----
    import main
    from fastapi.testclient import TestClient
    with TestClient(main.app) as client:
        # 1. 元数据
        check("app 元数据已设置",
              main.app.title == "Xinxuan Pet Agent API"
              and main.app.version == "0.10.0"
              and bool(main.app.description))

        # 2. CORS 中间件已挂载
        cors_ok = any("CORSMiddleware" in getattr(m, "cls", type(m)).__name__
                      for m in main.app.user_middleware)
        check("CORS 中间件已挂载", cors_ok)

        # 3. /openapi.json 200 且含 info.title
        r3 = client.get("/openapi.json")
        check("openapi.json 可访问",
              r3.status_code == 200
              and r3.json()["info"]["title"] == "Xinxuan Pet Agent API")

        # 4. 不存在路径返回统一错误格式
        r4 = client.get("/no-such-path")
        b4 = r4.json()
        check("404 统一错误格式",
              r4.status_code == 404
              and {"error", "detail", "code"} <= b4.keys(), str(b4))

        # 5. confirm=False 删除返回 400 统一格式
        r5 = client.post("/memory/mem_000000000000/delete",
                         json={"confirm": False, "reason": ""})
        b5 = r5.json()
        check("confirm=False 返回 400 统一格式",
              r5.status_code == 400
              and {"error", "detail", "code"} <= b5.keys(), str(b5))

        # 13. /avatar/list 条数与表一致
        r13 = client.get("/avatar/list")
        check("GET /avatar/list 条数一致",
              r13.status_code == 200
              and len(r13.json()["items"]) == len(db.list_avatars()),
              f"api={len(r13.json()['items'])}, db={len(db.list_avatars())}")

        # 14. /avatar/happy 返回 image_base64 可解码
        r14 = client.get("/avatar/happy")
        ok14 = r14.status_code == 200
        if ok14:
            b14 = r14.json()
            try:
                base64.b64decode(b14["image_base64"], validate=True)
            except Exception:
                ok14 = False
        check("GET /avatar/happy 返回可解码 base64", ok14)

        # 15. 不存在的情绪返回 404
        check("GET /avatar/不存在 返回 404",
              client.get("/avatar/nope").status_code == 404)

    total, passed = len(RESULTS), sum(RESULTS)
    print(f"\n{passed}/{total} PASS")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main_())
