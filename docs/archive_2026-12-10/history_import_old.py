"""把 2026-06 旧版导出（mapping 树结构）清洗为可用文本，并与新批去重。

旧版结构：list[会话]，每个会话有 mapping{id: {parent, children, message}}，
message.fragments[] 里按 type 区分 REQUEST/RESPONSE。

去重规则：会话 id 已存在于新批索引的一律跳过（新批更全，如减肥 1366→1778 条）。
产物写入 tmp/history_processed/old2026-06/，原始数据只读。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parent
sys.path.insert(0, str(CORE))
import universal_parser as up  # noqa: E402

OLD = Path(r"D:\deepseek-user\deepseek_data-2026-06-02\conversations.json")
NEW_IDX = Path(r"E:\deepseek_data-2026-11-18\chat_session_index.json")
OUT = CORE.parent / "tmp" / "history_processed" / "old2026-06"

_MOJI = re.compile(r"[\u00c0-\u00ff]{2,}")
NOISE = ("AI-generated, for reference", "内容由AI生成")


def fix_mojibake(t: str) -> str:
    if not _MOJI.search(t):
        return t
    try:
        return t.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return t


def frag_pairs(msg: dict) -> list[tuple[str, str]]:
    """从一条 message 里取 REQUEST/RESPONSE，跳过 THINK 等内部类型。"""
    out: list[tuple[str, str]] = []
    for f in (msg.get("fragments") or []):
        if not isinstance(f, dict):
            continue
        typ = str(f.get("type"))
        if typ not in ("REQUEST", "RESPONSE"):
            continue
        t = fix_mojibake(str(f.get("content") or ""))
        t = "\n".join(ln for ln in t.splitlines() if not any(n in ln for n in NOISE)).strip()
        if t:
            out.append(("user" if typ == "REQUEST" else "assistant", t))
    return out


def ordered_messages(conv: dict) -> list[dict]:
    """按 mapping 树的父子关系还原时间顺序（迭代深搜，避免深层链递归溢出）。"""
    mapping = conv.get("mapping") or {}
    if not isinstance(mapping, dict) or not mapping:
        return []
    roots = [k for k, v in mapping.items() if isinstance(v, dict) and v.get("parent") is None]
    if not roots:
        roots = [k for k in mapping][:1]

    seq: list[dict] = []
    seen: set[str] = set()
    stack: list[str] = [str(r) for r in reversed(roots)]
    while stack:
        node_id = stack.pop()
        if node_id in seen:  # 防御环
            continue
        seen.add(node_id)
        node = mapping.get(node_id)
        if not isinstance(node, dict):
            continue
        msg = node.get("message")
        if isinstance(msg, dict):
            seq.append(msg)
        children = [str(c) for c in (node.get("children") or [])]
        stack.extend(reversed(children))  # 反转以保持原始兄弟顺序

    if not seq:  # 兜底：无 root 时按插入序
        seq = [v.get("message") for v in mapping.values()
               if isinstance(v, dict) and isinstance(v.get("message"), dict)]
    return seq


def main() -> int:
    convs = json.loads(OLD.read_text(encoding="utf-8"))
    dup_ids = {str(r.get("id")) for r in json.loads(NEW_IDX.read_text(encoding="utf-8"))
               if isinstance(r, dict)}
    blacklist = up.load_blacklist()

    OUT.mkdir(parents=True, exist_ok=True)
    kept: list[dict] = []
    skipped: list[dict] = []

    for conv in convs:
        rid = str(conv.get("id"))
        title = str(conv.get("title") or "untitled")
        msgs = ordered_messages(conv)
        if rid in dup_ids:
            skipped.append({"title": title, "msgs": len(msgs), "why": "新批已有且更全"})
            continue
        pairs: list[tuple[str, str]] = []
        for m in msgs:
            pairs += frag_pairs(m)
        if not pairs:
            skipped.append({"title": title, "msgs": len(msgs), "why": "无有效对话"})
            continue

        lines: list[str] = []
        sanitized_hits = 0
        for role, text in pairs:
            clean, n = up.sanitize(text, blacklist)
            sanitized_hits += n
            lines.append(("用户：" if role == "user" else "AI：") + clean)
            if role == "assistant":
                lines.append("")
        safe = re.sub(r'[<>:"/\\|?*\s]+', "_", title)[:36].strip("_") or "untitled"
        f = OUT / f"{rid[:8]}_{safe}.txt"
        f.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")

        n_u = sum(1 for r, _ in pairs if r == "user")
        kept.append({
            "id": rid[:8], "title": title, "msgs": len(pairs), "rounds": len(pairs) - n_u,
            "user_chars": sum(len(t) for r, t in pairs if r == "user"),
            "sanitized": sanitized_hits, "file": str(f),
            "period": [conv.get("inserted_at"), conv.get("updated_at")],
        })

    kept.sort(key=lambda x: -x["msgs"])
    print(f"旧批 {len(convs)} 个会话 → 保留 {len(kept)}，跳过 {len(skipped)}")
    print(f"\n{'条数':>6}{'轮':>6}{'用户字':>9}  标题")
    for k in kept[:15]:
        print(f"{k['msgs']:>6}{k['rounds']:>6}{k['user_chars']:>9,}  {k['title'][:34]}")
    if len(kept) > 15:
        print(f"...（共 {len(kept)} 个）")
    print(f"\n用户发言合计 {sum(k['user_chars'] for k in kept):,} 字 | 脱敏 {sum(k['sanitized'] for k in kept)} 处")
    print("\n跳过样例：")
    for s in skipped[:8]:
        print(f"  {s['msgs']:>4}条 {s['title'][:34]} ← {s['why']}")

    (OUT / "_summary_old.json").write_text(
        json.dumps({"kept": kept, "skipped": skipped}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n报告：{OUT / '_summary_old.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())