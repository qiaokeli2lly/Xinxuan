"""历史对话导入工具 v2 —— 适配 DeepSeek 新版导出格式（messages[].fragments[]）。

为什么需要它：
    core/universal_parser.py 的 parse_deepseek 期望 messages[] 里有顶层 content 字段。
    新版导出（2026-11 起）没有该字段，正文全在 fragments[] 里，按 type 区分：
        REQUEST       用户真实输入          ← 我们要的
        RESPONSE      AI 回复               ← 我们要的
        THINK         AI 内部推理           ← 不是对话，默认剔除
        CONTENT_RISK  平台风险提示           ← 剔除
        FILE/TOOL_*   附件与工具调用记录      ← 剔除
    解析不到 content 时 universal_parser 会退回正则兜底 fallback_extract，
    结果是：轮数虚高（861 vs 真实 493）、THINK 推理混入正文、
    Unicode 转义未解码成 mojibake、"This response is AI-generated" 被当成用户发言。
    本脚本按 type 精确取 REQUEST/RESPONSE，并修复 latin-1 误解码。

用法（在 core 目录下，用项目 venv）：
    .venv\\Scripts\\python.exe history_import_v2.py "<单个json路径>" ["<输出目录>"]
    .venv\\Scripts\\python.exe history_import_v2.py --all "<chat_sessions目录>" ["<输出目录>"]

输出：每个会话一个 txt（用户：/AI：交替），外加一份 _summary.json 统计报告。
默认输出目录：<项目>/tmp/history_processed/
原始数据只读，本脚本不写入源目录。
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

# 复用项目既有的本地脱敏（手机/身份证/邮箱正则 + 黑名单词），不重复造轮子
try:
    from . import universal_parser as _up  # 作为包导入
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import universal_parser as _up  # 脚本直跑

_BLACKLIST: list[str] | None = None


def _sanitize(text: str) -> tuple[str, int]:
    """调用 universal_parser.sanitize 做本地隐私脱敏，返回 (清洗文本, 命中数)。"""
    global _BLACKLIST
    if _BLACKLIST is None:
        _BLACKLIST = _up.load_blacklist()
    return _up.sanitize(text, _BLACKLIST)

# fragment type → 归属。只有这两类算真实对话。
ROLE_BY_TYPE = {"REQUEST": "user", "RESPONSE": "assistant"}
# 明确剔除的类型（保留常量便于审计与扩展）
SKIP_TYPES = {"THINK", "CONTENT_RISK", "FILE", "TOOL_SEARCH", "TOOL_OPEN"}

DEFAULT_OUT_DIR = Path(__file__).resolve().parent.parent / "tmp" / "history_processed"

# 平台自动附加的免责声明，不是用户说的话
_NOISE_LINES = (
    "This response is AI-generated, for reference only.",
    "内容由AI生成，仅供参考",
)

_MOJIBAKE_RE = re.compile(r"[\u00c0-\u00ff]{2,}")


def fix_mojibake(text: str) -> str:
    """修复 UTF-8 字节被按 latin-1 解码造成的乱码（如 'æ\u0088\u0091' → '我'）。"""
    if not _MOJIBAKE_RE.search(text):
        return text
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text  # 修不了就原样保留，不静默丢数据


def clean_text(text: str) -> str:
    """去噪：修乱码、剥免责声明、本地脱敏、压多余空行。"""
    if not text:
        return ""
    text = fix_mojibake(text)
    lines = [ln for ln in text.splitlines() if ln.strip() not in _NOISE_LINES]
    text = "\n".join(lines).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    clean, n = _sanitize(text)
    if n:
        clean_text.hits += n
    return clean


clean_text.hits = 0  # 模块级计数：本次处理脱敏命中总数


def extract_messages(data: dict) -> list[tuple[str, str]]:
    """从新版导出结构提取 (role, text) 列表，保持原始顺序。"""
    out: list[tuple[str, str]] = []
    for msg in data.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        for frag in msg.get("fragments") or []:
            if not isinstance(frag, dict):
                continue
            ftype = frag.get("type")
            role = ROLE_BY_TYPE.get(ftype)
            if role is None:
                continue
            text = clean_text(str(frag.get("content") or ""))
            if text:
                out.append((role, text))
    return out


def count_types(data: dict) -> dict:
    """统计各 fragment type 数量与字数，用于价值评估报告。"""
    stat: dict[str, dict[str, int]] = {}
    for msg in data.get("messages") or []:
        for frag in (msg.get("fragments") or []) if isinstance(msg, dict) else []:
            if not isinstance(frag, dict):
                continue
            t = str(frag.get("type"))
            s = stat.setdefault(t, {"n": 0, "chars": 0})
            s["n"] += 1
            s["chars"] += len(str(frag.get("content") or ""))
    return stat


def process_file(src: Path, out_dir: Path) -> dict:
    data = json.loads(src.read_text(encoding="utf-8"))
    title = str(data.get("title") or src.stem).strip()
    safe_title = re.sub(r'[<>:"/\\|?*\s]+', "_", title)[:40].strip("_") or "untitled"
    clean_text.hits = 0  # 每个文件独立计数
    messages = extract_messages(data)
    if not messages:
        return {"file": src.name, "title": title, "error": "未提取到 REQUEST/RESPONSE"}

    lines: list[str] = []
    rounds = 0
    for role, text in messages:
        label = "用户" if role == "user" else "AI"
        lines.append(f"{label}：{text}")
        if role == "assistant":
            rounds += 1
            lines.append("")
    body = "\n".join(lines).rstrip() + "\n"

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{src.stem[:8]}_{safe_title}.txt"
    out_path.write_text(body, encoding="utf-8")

    u_chars = sum(len(t) for r, t in messages if r == "user")
    a_chars = sum(len(t) for r, t in messages if r == "assistant")
    return {
        "file": src.name,
        "title": title,
        "output": str(out_path),
        "messages": len(messages),
        "rounds": rounds,
        "user_chars": u_chars,
        "ai_chars": a_chars,
        "sanitized": clean_text.hits,
        "period": [data.get("inserted_at"), data.get("updated_at")],
        "fragment_types": count_types(data),
    }


def main() -> int:
    args = [a for a in sys.argv[1:] if a]
    if not args:
        print(__doc__)
        return 2

    batch = args[0] == "--all"
    target = Path(args[1] if batch else args[0])
    out_dir = Path(args[2]) if len(args) > 2 else DEFAULT_OUT_DIR

    if not target.exists():
        print(f"[错误] 路径不存在：{target}")
        return 2

    files = sorted(target.glob("*.json")) if batch else [target]
    if not files:
        print(f"[错误] 目录内没有 .json：{target}")
        return 2

    reports = []
    for f in files:
        try:
            r = process_file(f, out_dir)
        except (json.JSONDecodeError, OSError, ValueError) as e:
            r = {"file": f.name, "error": str(e)}
        reports.append(r)
        flag = "ERR" if r.get("error") else "OK "
        print(f"[{flag}] {r.get('title') or r['file']}: "
              f"{r.get('rounds', 0)} 轮, 用户 {r.get('user_chars', 0)} 字, "
              f"AI {r.get('ai_chars', 0)} 字, 脱敏 {r.get('sanitized', 0)} 处"
              + (f" | {r['error']}" if r.get("error") else ""))

    summary = out_dir / "_summary.json"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary.write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
    tot_u = sum(r.get("user_chars", 0) for r in reports)
    tot_a = sum(r.get("ai_chars", 0) for r in reports)
    print(f"\n合计：{len(reports)} 个会话，用户 {tot_u} 字 / AI {tot_a} 字")
    print(f"统计报告：{summary}")
    return 0 if all(not r.get("error") for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
