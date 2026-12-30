"""每轮对话后的记忆抽取与写入（记忆写入闭环 P0-1）。

设计目标：
- 只从“用户本轮原话”抽取长期稳定、以后还用得上事实；
- 每条事实必须带用户原话中的连续 quote，校验不过直接丢弃，防止模型编造；
- profile 类事实写 user_profile，事件/计划类写 memories，统一写 memory_ledger；
- 后台异步执行，抽取失败只记日志，绝不影响聊天主链路。
"""

from __future__ import annotations

import array
import json
import os
import re

import db, embedder, llm_provider, vector_store, metrics
from services import conflict


# ---------- 开关与限制 ----------

_ENABLED = os.getenv("MEMORY_EXTRACT_ENABLED", "1").lower() not in (
    "0", "false", "off", "no")
_MIN_USER_CHARS = int(os.getenv("MEMORY_EXTRACT_MIN_CHARS", "8"))
_TIMEOUT = float(os.getenv("MEMORY_EXTRACT_TIMEOUT", "12"))
_MAX_FACTS = int(os.getenv("MEMORY_EXTRACT_MAX_FACTS", "3"))
_EXTRACTOR_VERSION = "auto_v1"
# 低于该置信度不落库，避免“用户可能喜欢”这类猜测污染画像
_MIN_CONFIDENCE = float(os.getenv("MEMORY_EXTRACT_MIN_CONFIDENCE", "0.6"))
# 相似度达到该值视为重复；自动抽取只跳过，不自动让旧记忆失效
_DUP_THRESHOLD = float(os.getenv("MEMORY_EXTRACT_DUP_THRESHOLD", "0.92"))
# 画像短句语义去重阈值：比记忆更严，避免“喜欢猫/喜欢狗”被误判重复
_PROFILE_DUP_THRESHOLD = float(
    os.getenv("MEMORY_EXTRACT_PROFILE_DUP_THRESHOLD", "0.93"))

# 写 user_profile 的类型：长期身份/偏好/关系/能力，适合每轮固定注入
_PROFILE_TYPES = {"identity", "preference", "relationship", "skill"}
# 写 memories 的类型：有时间性、需要语义召回的事件/计划
_MEMORY_TYPES = {"event", "plan"}
_ALLOWED_TYPES = _PROFILE_TYPES | _MEMORY_TYPES

# 谓词先收敛到固定表：谓词越少，槽位冲突判断越准
_ALLOWED_PREDICATES = {
    "identity", "name", "age", "city", "job", "school",
    "likes", "dislikes", "style", "relationship", "skill",
    "event", "plan",
}
# 这些谓词在现实世界通常是单值的：换城市/换工作/改名时旧事实失效
_SINGLE_VALUE_PREDICATES = {"name", "age", "city", "job", "school"}

# 即使模型没听话，这些内容也绝不落库/注入提示词
_SENSITIVE_PATTERNS = [
    re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),                 # 手机号
    re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),                 # 身份证
    re.compile(r"(?<!\d)\d{16,19}(?!\d)"),                    # 银行卡/长数字
    re.compile(r"(密码|passwd|password|支付密码|银行卡号|身份证号|手机号)"),
    re.compile(r"(门牌号|门牌|几号楼|单元|详细地址)"),
]

_SYSTEM_PROMPT = """你是心玄桌宠的记忆抽取器。你的任务是从【用户本轮原话】中
抽取“长期稳定、以后聊天还用得上”的事实，写成给角色看的第三人称记忆。

抽取原则：
1. 只抽取用户明确说出的内容，绝不根据助手回复、常识或上下文推测。
2. 宁缺毋滥。以下内容一律不要：
   - 一次性的情绪、天气、当前时间、当下的动作（如“我现在好累”“今天下雨”）；
   - 闲聊、寒暄、语气词、对助手的评价；
   - 助手说过的话、助手的身份或设定；
   - 身份证号、手机号、门牌号、密码、银行卡/支付账号等敏感信息；
   - 用户没有明确表达、只是你推测的偏好或计划。
3. 值得抽取的类型：
   - identity：姓名/称呼/年龄段/所在城市/职业/学校等稳定身份信息；
   - preference：长期喜欢或讨厌的食物、音乐、游戏、风格、称呼方式；
   - relationship：家人、宠物、朋友、恋人的稳定信息；
   - event：已经发生且会长期影响生活的事件（搬家、换工作、养宠物、考试结束）；
   - plan：用户明确说出的长期目标或计划；
   - skill：掌握的语言、技能、专业能力。
4. 每条事实必须附上【用户本轮原话】中连续出现的 quote（4-60 字，逐字复制，
   不要改写、不要跨句拼接）。没有合格 quote 就不要输出这条。
5. content 用“用户……”第三人称改写，不超过 80 字；不要写“我”。
6. predicate 必须从下面固定表里选一个；选不准就用类型默认值：
   - identity → name | age | city | job | school | identity
   - preference → likes | dislikes | style
   - relationship → relationship
   - skill → skill
   - event → event
   - plan → plan
   单值谓词只有 name/age/city/job/school：用户换城市、换工作、改名时，
   新事实要覆盖旧事实，不要把旧城市/旧职业当成仍然有效。
7. confidence 取 0.0-1.0；只有用户明确陈述才给 0.6 以上。

只输出 JSON，不要 markdown 代码块：
{"facts":[{"type":"identity|preference|relationship|event|plan|skill",
"predicate":"name|age|city|job|school|likes|dislikes|style|relationship|skill|event|plan",
"content":"用户……","quote":"用户原话中的连续片段","confidence":0.8}]}
最多 3 条；没有合格事实输出 {"facts":[]}。"""


def _norm(text: str) -> str:
    """比较用归一化：去掉空白与常见标点，降低模型改标点导致的误判。"""
    return re.sub(r"[\s。！？!?，,；;：:、\"'“”‘’（）()]+", "", text or "")


def _clip(text: str, limit: int = 80) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    return text[:limit].rstrip("，,。.；;：:")


def _is_sensitive(text: str) -> bool:
    return any(p.search(text or "") for p in _SENSITIVE_PATTERNS)


def _parse_json(raw: str) -> dict:
    """容忍模型偶尔包 ```json 或前后带解释的 JSON 解析。"""
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.I)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            try:
                obj = json.loads(raw[start:end + 1])
                return obj if isinstance(obj, dict) else {}
            except json.JSONDecodeError:
                pass
    return {}


def _quote_matches(quote: str, user_text: str) -> bool:
    """quote 必须是用户原话的连续片段；允许仅标点/空白差异。"""
    quote = (quote or "").strip()
    if len(quote) < 4:
        return False
    if quote in user_text:
        return True
    nq, nt = _norm(quote), _norm(user_text)
    return len(nq) >= 4 and nq in nt


def _infer_predicate(ftype: str | None, content: str) -> str:
    """模型没给 predicate 或给了非法值时，从类型 + 内容里保守推断。

    推断只用于“单值槽位更新”；推断不出来就返回类型默认值，
    不强行把一句话塞进某个槽位，避免误让旧事实失效。
    """
    ftype = (ftype or "").strip().lower()
    text = content or ""
    if ftype == "identity":
        if any(k in text for k in ("名字", "叫", "称呼")):
            return "name"
        if any(k in text for k in ("岁", "年龄")):
            return "age"
        if any(k in text for k in ("住在", "现居", "搬到", "城市", "老家")):
            return "city"
        if any(k in text for k in ("工作", "职业", "上班", "公司", "开发",
                                    "工程师", "程序员", "学生")):
            return "job"
        if any(k in text for k in ("学校", "大学", "学院", "专业", "读")):
            return "school"
        return "identity"
    if ftype == "preference":
        if any(k in text for k in ("不喜欢", "讨厌", "不吃", "受不了", "反感")):
            return "dislikes"
        if any(k in text for k in ("说话", "语气", "称呼", "交流", "风格")):
            return "style"
        return "likes"
    if ftype == "relationship":
        return "relationship"
    if ftype == "skill":
        return "skill"
    if ftype == "event":
        return "event"
    if ftype == "plan":
        return "plan"
    return "identity"


def _validate_fact(item: dict, user_text: str) -> dict | None:
    if not isinstance(item, dict):
        return None
    ftype = str(item.get("type") or "").strip().lower()
    if ftype not in _ALLOWED_TYPES:
        return None
    content = _clip(item.get("content"))
    quote = (item.get("quote") or "").strip()
    if len(content) < 6 or not _quote_matches(quote, user_text):
        return None
    if not content.startswith("用户"):
        content = "用户" + content.lstrip("，,。.：: ")
    try:
        confidence = float(item.get("confidence", 0.6))
    except (TypeError, ValueError):
        confidence = 0.6
    if confidence < _MIN_CONFIDENCE:
        return None
    predicate = str(item.get("predicate") or "").strip().lower()
    if predicate not in _ALLOWED_PREDICATES:
        predicate = _infer_predicate(ftype, content)
    return {
        "type": ftype,
        "predicate": predicate,
        "content": content,
        "quote": quote,
        "confidence": min(0.95, max(0.0, confidence)),
    }


async def _extract_facts(user_text: str, assistant_text: str) -> list[dict]:
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user",
         "content": (
             "【用户本轮原话】\n" + user_text.strip() +
             "\n\n【助手回复，仅供理解语境，不得作为事实来源】\n" +
             (assistant_text or "").strip()[:1200]
         )},
    ]
    raw = await llm_provider.chat(
        messages, timeout=_TIMEOUT,
        response_format={"type": "json_object"},
    )
    obj = _parse_json(raw)
    facts = obj.get("facts")
    if not isinstance(facts, list):
        return []
    out = []
    for item in facts[:_MAX_FACTS]:
        fact = _validate_fact(item, user_text)
        if fact:
            out.append(fact)
    return out


def _profile_duplicate(content: str) -> bool:
    """画像事实去重：归一化相同，或语义相似度达到阈值，视为重复。

    画像没有 embedding 列，不能像 memories 那样直接用库内向量；
    这里批量编码现有画像，避免逐条加载模型。
    """
    n = _norm(content)
    if len(n) < 4:
        return True
    try:
        existing = db.get_profile_relevant(scope="global", limit=200)
    except Exception:
        return False
    if not existing:
        return False
    texts = [f.get("content") or "" for f in existing]
    if any(n == _norm(t) for t in texts):
        return True
    try:
        # 先用字面包含做快速判断，再批量算语义相似度
        for t in texts:
            tn = _norm(t)
            if len(n) >= 8 and (n in tn or tn in n):
                return True
        new_emb = embedder.encode(content)
        old_embs = embedder.encode_batch(texts)
        new_norm = sum(x * x for x in new_emb) ** 0.5
        for t, old in zip(texts, old_embs):
            old_norm = sum(x * x for x in old) ** 0.5
            if new_norm == 0 or old_norm == 0:
                continue
            sim = sum(a * b for a, b in zip(new_emb, old)) / (new_norm * old_norm)
            if sim >= _PROFILE_DUP_THRESHOLD:
                print(f"[memory-writer] 画像语义去重命中 {sim:.3f}: {t[:30]}")
                return True
    except Exception as e:
        print(f"[memory-writer] 画像语义去重失败，退回字面判断: {e}")
    return False


def _profile_slot_conflicts(predicate: str) -> list[dict]:
    """返回同一单值槽位的有效旧画像事实；非单值谓词返回空。"""
    if predicate not in _SINGLE_VALUE_PREDICATES:
        return []
    try:
        existing = db.list_profile_facts(include_invalid=False, limit=500)
    except Exception as e:
        print(f"[memory-writer] 画像槽位查询失败，跳过旧事实失效: {e}")
        return []
    out = []
    for f in existing:
        old_pred = (f.get("predicate") or "").strip().lower()
        if not old_pred:
            old_pred = _infer_predicate(None, f.get("content") or "")
        if old_pred == predicate:
            out.append({**f, "predicate": old_pred})
    return out


def _memory_conflicts(content: str, session_id: str) -> list[dict]:
    try:
        return conflict.detect_potential_conflicts(
            content, session_id=session_id, threshold=_DUP_THRESHOLD)
    except Exception as e:
        print(f"[memory-writer] 冲突检测失败，按新记忆写入: {e}")
        return []


def _write_memory(content: str, session_id: str, ftype: str,
                  confidence: float, quote: str,
                  source_message_id: str | None = None,
                  predicate: str = "") -> str:
    state = db.get_agent_state() or {}
    # 先算一次向量并写入 memories.embedding：即使向量库索引失败，
    # 下一次冲突检测仍能发现重复，不会让同一事实反复堆积。
    try:
        emb = embedder.encode(content)
        emb_bytes = array.array("f", emb).tobytes()
    except Exception as e:
        print(f"[memory-writer] 记忆向量计算失败，仍写事实: {e}")
        emb_bytes = None
    mid = db.add_memory(
        content=content,
        session_id=session_id,
        source="auto_extract",
        tag=f"auto:{ftype};conf:{confidence:.2f}",
        pad_p=float(state.get("pad_p") or 0.0),
        pad_a=float(state.get("pad_a") or 0.0),
        embedding=emb_bytes,
        fact_type=ftype,
        predicate=predicate,
        source_message_id=source_message_id,
        source_quote=quote,
        confidence=confidence,
        extractor_version=_EXTRACTOR_VERSION,
    )
    try:
        vector_store.index_memory(mid, content, session_id)
    except Exception as e:
        # 向量索引失败不丢事实：标记待补，下次检索前 ensure_synced 会补算
        vector_store.mark_dirty()
        print(f"[memory-writer] 向量索引失败，待补同步: {e}")
    return mid


def _write_profile(content: str, ftype: str, confidence: float,
                   quote: str,
                   source_message_id: str | None = None,
                   predicate: str = "") -> str:
    return db.add_profile_fact(
        content=content,
        source=f"auto_extract:{ftype}",
        scope="global",
        confidence=confidence,
        source_message_id=source_message_id,
        source_quote=quote,
        predicate=predicate,
    )


async def write_turn(session_id: str, user_text: str,
                     assistant_text: str = "",
                     source_message_id: str | None = None) -> dict:
    """抽取并写入一轮对话中的用户长期事实；永不向聊天主链路抛异常。"""
    if not _ENABLED:
        return {"ok": True, "skipped": "disabled"}
    if not session_id or not user_text:
        return {"ok": True, "skipped": "empty"}
    user_text = user_text.strip()
    # 命令、超短句不抽取；寒暄本身没有长期信息
    if user_text.startswith("/") or len(user_text) < _MIN_USER_CHARS:
        return {"ok": True, "skipped": "too_short_or_command"}

    try:
        facts = await _extract_facts(user_text, assistant_text)
    except Exception as e:
        metrics.inc("memory_extract_failures")
        print(f"[memory-writer] 抽取失败，跳过本轮: {e}")
        return {"ok": False, "error": str(e)}

    if not facts:
        return {"ok": True, "written": [], "skipped": [], "facts_seen": 0}

    active_save = db.get_active_save() or {}
    save_id = active_save.get("save_id")
    written, skipped = [], []
    for fact in facts:
        content = fact["content"]
        ftype = fact["type"]
        predicate = fact.get("predicate") or _infer_predicate(ftype, content)
        if _is_sensitive(content) or _is_sensitive(fact["quote"]):
            skipped.append({"content": content, "reason": "sensitive",
                            "quote": fact["quote"]})
            continue
        if ftype in _PROFILE_TYPES and _profile_duplicate(content):
            skipped.append({"content": content, "reason": "profile_duplicate",
                            "quote": fact["quote"]})
            continue
        # 事件/计划仍走语义相似跳过；画像事实走单值槽位更新，不在这里拦
        if ftype in _MEMORY_TYPES:
            conflicts = _memory_conflicts(content, session_id)
            if conflicts:
                skipped.append({
                    "content": content,
                    "reason": "memory_similar",
                    "quote": fact["quote"],
                    "conflict_with": conflicts[:2],
                })
                continue

        try:
            if ftype in _PROFILE_TYPES:
                fid = _write_profile(content, ftype, fact["confidence"],
                                     fact["quote"], source_message_id,
                                     predicate)
                superseded = []
                if predicate in _SINGLE_VALUE_PREDICATES:
                    for old in _profile_slot_conflicts(predicate):
                        old_id = old.get("fact_id")
                        if not old_id or _norm(old.get("content") or "") == _norm(content):
                            continue
                        db.invalidate_profile_fact(old_id, superseded_by=fid)
                        try:
                            db.log_audit(
                                "supersede_profile_fact", "profile_fact", old_id,
                                f"predicate={predicate}; new={fid}",
                                before_snapshot=old)
                        except Exception as e:
                            print(f"[memory-writer] 旧画像审计写入失败: {e}")
                        superseded.append({
                            "profile_fact_id": old_id,
                            "content": old.get("content") or "",
                            "predicate": predicate,
                        })
                written.append({"type": ftype, "predicate": predicate,
                                "content": content,
                                "quote": fact["quote"],
                                "profile_fact_id": fid,
                                "superseded": superseded})
            else:
                mid = _write_memory(content, session_id, ftype,
                                    fact["confidence"], fact["quote"],
                                    source_message_id, predicate)
                written.append({"type": ftype, "predicate": predicate,
                                "content": content,
                                "quote": fact["quote"],
                                "memory_id": mid})
        except Exception as e:
            metrics.inc("memory_write_failures")
            print(f"[memory-writer] 写入失败，保留抽取结果待查: {e}")
            skipped.append({"content": content, "reason": f"write_error:{e}",
                            "quote": fact["quote"]})

    # 只要本轮真的有抽取结果就留台账；没有事实时不写，避免空转刷表
    try:
        db.add_memory_ledger(
            import_type="auto_extract",
            origin_tag="chat_turn",
            changes={
                "session_id": session_id,
                "source_message_id": source_message_id,
                "facts_seen": len(facts),
                "written": written,
                "skipped": skipped,
                "extractor_version": _EXTRACTOR_VERSION,
            },
            file_name="对话自动记忆",
            save_id=save_id,
        )
    except Exception as e:
        metrics.inc("memory_ledger_failures")
        print(f"[memory-writer] 台账写入失败（不影响记忆本身）: {e}")

    return {"ok": True, "facts_seen": len(facts),
            "written": written, "skipped": skipped}
