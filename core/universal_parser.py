"""通用 AI 聊天记录解析器（纯标准库，全程本地执行）。

支持三类输入：
  1. DeepSeek 导出 JSON（含 "mapping" 树）
  2. 普通 JSON 数组 / {"messages": [...]} 结构
  3. .txt / .md 纯文本（按 "我：" / "AI：" 等前缀识别）

处理流程：解析 → 本地隐私脱敏 → 统一为
    用户：...
    AI：...

输出到 data/cleaned_history.txt。

用法：
    python universal_parser.py "D:\\path\\to\\chat.json"
"""

from __future__ import annotations

import json
import os
import re
import sys
import traceback
from pathlib import Path

try:
    from .config import settings
except ImportError:  # 允许在 core 目录下直接运行
    from config import settings

# ---------------- 脱敏规则 ----------------

# 中国大陆手机号
_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
# 18 位身份证（末位可为 X）
_ID_CARD_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
# 邮箱
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

_SANITIZE_RULES = (
    (_PHONE_RE, "[已脱敏]"),
    (_ID_CARD_RE, "[已脱敏]"),
    (_EMAIL_RE, "[已脱敏]"),
)

# 纯文本角色前缀
_USER_PREFIX_RE = re.compile(
    r"^\s*(?:我|用户|User|Human|You|提问)\s*[:：]\s*", re.IGNORECASE)
_AI_PREFIX_RE = re.compile(
    r"^\s*(?:AI|Assistant|助手|Bot|ChatGPT|GPT|DeepSeek|Claude|模型)\s*[:：]\s*",
    re.IGNORECASE)

_USER_ROLES = {"request", "user", "human", "prompt", "提问"}
_AI_ROLES = {"response", "assistant", "ai", "bot", "model", "answer", "回复"}


# ---------------- 格式识别 ----------------

def detect_format(path: str) -> str:
    """返回 deepseek / json / text 三种格式标识。"""
    suffix = Path(path).suffix.lower()
    if suffix in (".txt", ".md", ".markdown"):
        return "text"
    if suffix == ".json":
        data = _load_json(path)
        if isinstance(data, dict) and "mapping" in data:
            return "deepseek"
        return "json"
    # 未知后缀：嗅探内容
    try:
        raw = _read_text(path)
        if raw.lstrip().startswith(("{", "[")):
            data = json.loads(raw)
            if isinstance(data, dict) and "mapping" in data:
                return "deepseek"
            return "json"
    except (OSError, json.JSONDecodeError):
        pass
    return "text"


def _read_text(path: str) -> str:
    """按 utf-8-sig → gbk 顺序尝试解码文本。"""
    data = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _load_json(path: str):
    return json.loads(_read_text(path))


# ---------------- 暴力正则兜底提取 ----------------

# 匹配 JSON 里 "content": "..." 或 "text": "..." 的值（尽量容忍嵌套引号和换行）
_CONTENT_KEY_RE = re.compile(
    r'"(?:content|text|message|body|output|input|prompt|reply|answer)"\s*:\s*'
    r'"((?:[^"\\]|\\.)*)"',
    re.IGNORECASE | re.DOTALL,
)
# 另外抓 role 字段（用于 fallback 时尝试区分 user/assistant）
_ROLE_KEY_RE = re.compile(r'"role"\s*:\s*"([^"]+)"', re.IGNORECASE)


def fallback_extract(raw: str) -> list[tuple[str, str]]:
    """暴力正则兜底：不管 JSON 嵌套多深、哪怕 JSON 本身有损坏，
    直接从整个文件里用正则挖出所有 "content"/"text" 值，按 role 配对。

    返回 list[tuple[role, text]]；如果连 role 都没了，全部按 user。
    """
    if not raw or len(raw.strip()) < 10:
        return []

    # 1. 先找所有 role
    roles = [m.group(1).strip().lower() for m in _ROLE_KEY_RE.finditer(raw)]
    # 2. 再找所有 content/text
    contents_raw = [m.group(1) for m in _CONTENT_KEY_RE.finditer(raw)]
    # 反转义
    contents = [c.encode("utf-8").decode("unicode_escape")
                if "\\\\" in c or '\\"' in c else c
                for c in contents_raw]

    if not contents:
        return []

    messages: list[tuple[str, str]] = []
    if roles and len(roles) >= len(contents):
        # role 和 content 能配对上
        for i, text in enumerate(contents):
            if not text or not text.strip():
                continue
            role = roles[i] if i < len(roles) else "user"
            if role in _USER_ROLES:
                messages.append(("user", text.strip()))
            elif role in _AI_ROLES:
                messages.append(("assistant", text.strip()))
            else:
                messages.append(("user", text.strip()))
    else:
        # role 数量不够或没有 role：所有 content 交替配对 user/assistant
        for i, text in enumerate(contents):
            if not text or not text.strip():
                continue
            role = "user" if i % 2 == 0 else "assistant"
            messages.append((role, text.strip()))

    return messages


# ---------------- 解析器 ----------------

def parse_deepseek(data: dict) -> list[tuple[str, str]]:
    """遍历 DeepSeek 导出的 mapping 树，提取用户/AI 片段。"""
    mapping = data.get("mapping") or {}
    messages: list[tuple[str, str]] = []

    for node in mapping.values():
        if not isinstance(node, dict):
            continue
        msg = node.get("message") or {}
        if not isinstance(msg, dict):
            continue

        fragments = msg.get("fragments") or []
        if not fragments:
            continue

        role = (msg.get("role") or "").strip().lower()
        texts: list[str] = []
        for frag in fragments:
            if not isinstance(frag, dict):
                continue
            frag_type = (frag.get("type") or "").strip().lower()
            if not role and frag_type:
                role = frag_type
            content = frag.get("content")
            if isinstance(content, str) and content.strip():
                texts.append(content.strip())
            elif isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        texts.append(part["text"].strip())
                    elif isinstance(part, str) and part.strip():
                        texts.append(part.strip())

        if not texts:
            continue
        text = "\n".join(t for t in texts if t)
        if not text:
            continue

        if role in _USER_ROLES:
            messages.append(("user", text))
        elif role in _AI_ROLES:
            messages.append(("assistant", text))
    return messages


def parse_generic_json(data) -> list[tuple[str, str]]:
    """通用 JSON：从常见键名里提取 role/content、sender/text 等。"""
    items = data
    if isinstance(data, dict):
        for key in ("messages", "data", "conversation", "chat", "items", "history"):
            if isinstance(data.get(key), list):
                items = data[key]
                break
        else:
            items = [data]

    if not isinstance(items, list):
        return []

    messages: list[tuple[str, str]] = []
    for item in items:
        if isinstance(item, str):
            messages.append(("user", item.strip()))
            continue
        if not isinstance(item, dict):
            continue

        role = (item.get("role") or item.get("sender") or
                item.get("from") or item.get("author") or "")
        if isinstance(role, dict):
            role = role.get("role") or role.get("name") or ""
        role = str(role).strip().lower()

        content = item.get("content")
        if content is None:
            content = item.get("text") or item.get("message") or item.get("body")
        if isinstance(content, list):
            parts = []
            for p in content:
                if isinstance(p, dict):
                    parts.append(str(p.get("text") or p.get("content") or ""))
                elif isinstance(p, str):
                    parts.append(p)
            content = "".join(parts)
        if not isinstance(content, str) or not content.strip():
            continue

        text = content.strip()
        if role in _USER_ROLES:
            messages.append(("user", text))
        elif role in _AI_ROLES:
            messages.append(("assistant", text))
        else:
            # 无角色信息：整段按用户输入处理
            messages.append(("user", text))
    return messages


def parse_text(raw: str) -> list[tuple[str, str]]:
    """纯文本：按 “我：”“AI：” 等前缀切分角色。"""
    messages: list[tuple[str, str]] = []
    current_role: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        if current_role and buffer:
            text = "\n".join(buffer).strip()
            if text:
                messages.append((current_role, text))
        buffer = []

    for line in raw.splitlines():
        user_match = _USER_PREFIX_RE.match(line)
        ai_match = _AI_PREFIX_RE.match(line)
        if user_match:
            flush()
            current_role = "user"
            buffer = [line[user_match.end():]]
        elif ai_match:
            flush()
            current_role = "assistant"
            buffer = [line[ai_match.end():]]
        else:
            if current_role is None:
                if not line.strip():
                    continue
                current_role = "user"  # 无前缀：整段默认按用户输入
            buffer.append(line)
    flush()

    if not messages:
        text = raw.strip()
        if text:
            messages.append(("user", text))
    return messages


def parse_file(path: str) -> list[tuple[str, str]]:
    """解析单个文件，带绝对详细的日志和暴力正则兜底。

    流程：结构化解析（deepseek/json/text）→ 空或异常 → fallback_extract → 还空则打印严重警告。
    """
    print(f"[解析] === 文件: {path}")

    # 先读 raw，打印前 200 字符
    try:
        raw = _read_text(path)
        preview = raw[:200].replace("\n", "\\n")
        print(f"[解析] 开头内容 ({len(raw)} bytes): {preview}")
    except Exception as e:
        print(f"[解析] 读文件本身就炸了: {e}")
        traceback.print_exc()
        return []

    # 尝试结构化解析
    messages: list[tuple[str, str]] = []
    fmt = "unknown"
    try:
        fmt = detect_format(path)
        print(f"[解析] detect_format 结果: {fmt}")
        if fmt == "deepseek":
            messages = parse_deepseek(_load_json(path))
        elif fmt == "json":
            messages = parse_generic_json(_load_json(path))
        else:
            messages = parse_text(raw)
    except Exception as e:
        print(f"[解析] 结构化解析抛异常: {e}")
        traceback.print_exc()
        messages = []

    print(f"[解析] 结构化解析提取到 {len(messages)} 条消息")

    # 结构化解析为空 → 暴力正则兜底
    if not messages:
        print(f"[解析] 结构化结果为空，启动 fallback_extract 正则兜底...")
        try:
            messages = fallback_extract(raw)
            print(f"[解析] fallback_extract 提取到 {len(messages)} 条消息")
        except Exception as e:
            print(f"[解析] fallback_extract 也炸了: {e}")
            traceback.print_exc()
            messages = []

    if not messages:
        print(f"[严重警告] 文件 {path} 所有解析路径都返回空！"
              f" 文件格式={fmt}, 大小={len(raw)} bytes")

    return messages


# ---------------- 目录遍历（跳过 user，只抓 conversation） ----------------

# 允许收集的后缀白名单
_ALLOWED_SUFFIXES = {".json", ".txt", ".md", ".markdown"}
# 默认需要跳过的目录名黑名单（大小写不敏感，就地从 dirs 裁剪）
_DEFAULT_EXCLUDE_DIRS = {
    "user",      # 按任务要求：跳过 user 目录（通常存个人隐私资料）
    ".git", ".idea", ".vscode", "__pycache__", "node_modules",
    ".venv", "venv", "venv_", ".cache", ".DS_Store",
}
# 片段分隔符（多文件拼接时插入）
_FRAGMENT_SEPARATOR = "\n\n===== 历史对话片段 =====\n\n"


def parse_directory(dir_path: str,
                    exclude_dirs: set[str] | None = None,
                    require_conversation: bool = True) -> str:
    """遍历文件夹，跳过 user 等黑名单目录，收集 conversation 下的对话文件。

    参数：
      dir_path           目标目录
      exclude_dirs       要跳过的目录名集合（默认跳过 user + 常见工程目录）
      require_conversation: True=只在名为 conversation 的目录下找文件，
                            False=整个目录树下（除黑名单外）的文件都找

    返回：合并并脱敏后的纯文本（已通过 build_output 拼成 用户/AI 前缀格式）。

    异常前置：
      - 路径不存在 → FileNotFoundError
      - 路径不是目录 → NotADirectoryError
    """
    root = Path(dir_path)
    if not root.exists():
        raise FileNotFoundError(f"目录不存在：{dir_path}")
    if not root.is_dir():
        raise NotADirectoryError(f"路径不是目录：{dir_path}")

    blacklist = exclude_dirs or _DEFAULT_EXCLUDE_DIRS
    blacklist_lower = {d.lower() for d in blacklist}

    # 1. 收集候选文件路径
    candidate_files: list[Path] = []

    def _walk_err(err: OSError) -> None:
        """权限错误/断链：打印告警，不让遍历中断。"""
        name = getattr(err, "filename", "<unknown>")
        print(f"[universal_parser] WARN: 无法访问 {name}: {err}")

    for dirpath, dirnames, filenames in os.walk(
        root, onerror=_walk_err, followlinks=False
    ):
        # 就地裁剪：从 dirnames 移除黑名单目录，阻断向下深入
        dirnames[:] = [
            d for d in dirnames
            if d.lower() not in blacklist_lower
        ]

        current = Path(dirpath)

        if require_conversation:
            # 只在 conversation 目录下收集（conversation 目录自身或其子目录都算）
            if "conversation" not in current.parts:
                continue

        # 过滤后缀
        for fn in filenames:
            fp = current / fn
            if fp.suffix.lower() in _ALLOWED_SUFFIXES:
                candidate_files.append(fp)

    if not candidate_files:
        raise ValueError(
            f"在目录 {dir_path} 下未找到任何对话文件"
            f"（require_conversation={require_conversation}，"
            f"跳过目录={sorted(blacklist_lower)}）")

    print(f"[parse_directory] 找到 {len(candidate_files)} 个候选文件：")
    for fp in candidate_files:
        print(f"    - {fp}")

    # 2. 逐个文件解析 → 脱敏，保留非空片段
    blacklist_words = load_blacklist()
    fragments: list[str] = []
    total_rounds = 0
    total_sanitized = 0
    skipped_files = 0

    for fp in candidate_files:
        try:
            messages = parse_file(str(fp))
            if not messages:
                print(f"[严重警告] 文件 {fp} 解析结果为空！")
                skipped_files += 1
                continue
            sanitized: list[tuple[str, str]] = []
            n_replaced = 0
            for role, text in messages:
                clean, n = sanitize(text, blacklist_words)
                n_replaced += n
                sanitized.append((role, clean))
            body, rounds = build_output(sanitized)
            total_rounds += rounds
            total_sanitized += n_replaced
            fragments.append(body.rstrip())
            print(f"[parse_directory] ✅ {fp.name}: {len(messages)} 条 → {rounds} 轮")
        except Exception as e:
            print(f"[parse_directory] ❌ 跳过文件 {fp}: {e}")
            traceback.print_exc()
            skipped_files += 1

    if not fragments:
        raise ValueError(f"目录 {dir_path} 下所有文件都解析为空")

    # 3. 用分隔符拼接
    merged = _FRAGMENT_SEPARATOR.join(fragments)

    print(
        f"[universal_parser] 目录解析完成："
        f"{len(fragments)} 个文件 / {total_rounds} 轮对话 / "
        f"脱敏 {total_sanitized} 处 / 跳过 {skipped_files} 个"
    )
    return merged


def parse_directory_to_file(dir_path: str, output_path: str | None = None,
                            **kwargs) -> str:
    """parse_directory 的便捷封装：直接把合并脱敏后的文本保存到文件，返回输出路径。"""
    body = parse_directory(dir_path, **kwargs)
    out = Path(output_path) if output_path else (
        Path(settings.pet_data_dir) / "cleaned_history_dir.txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(body, encoding="utf-8")
    return str(out)


# ---------------- 脱敏 ----------------

def load_blacklist() -> list[str]:
    """项目根目录 privacy_blacklist.txt，每行一个词。"""
    root = Path(__file__).resolve().parent.parent
    f = root / "privacy_blacklist.txt"
    if not f.is_file():
        return []
    words = []
    for line in _read_text(str(f)).splitlines():
        w = line.strip()
        if w and not w.startswith("#"):
            words.append(w)
    return words


def sanitize(text: str, blacklist: list[str]) -> tuple[str, int]:
    """本地正则脱敏 + 黑名单替换，返回 (结果, 替换次数)。"""
    count = 0
    for pattern, replacement in _SANITIZE_RULES:
        text, n = pattern.subn(replacement, text)
        count += n
    for word in blacklist:
        if word in text:
            count += text.count(word)
            text = text.replace(word, "用户")
    return text, count


# ---------------- 输出 ----------------

def build_output(messages: list[tuple[str, str]]) -> tuple[str, int]:
    """拼成 用户：... / AI：... 的纯文本，返回 (正文, 轮数)。"""
    lines: list[str] = []
    rounds = 0
    for role, text in messages:
        label = "用户" if role == "user" else "AI"
        lines.append(f"{label}：{text}")
        if role == "assistant":
            rounds += 1
            lines.append("")  # 每轮 AI 回复后空一行
    return "\n".join(lines).rstrip() + "\n", rounds


def process(input_path: str, output_path: str | None = None) -> dict:
    """完整流程：解析 → 脱敏 → 保存。返回清洗报告字典。"""
    messages = parse_file(input_path)
    if not messages:
        raise ValueError("未从文件中解析出任何对话内容")

    blacklist = load_blacklist()
    sanitized: list[tuple[str, str]] = []
    total_replaced = 0
    for role, text in messages:
        clean, n = sanitize(text, blacklist)
        total_replaced += n
        sanitized.append((role, clean))

    body, rounds = build_output(sanitized)

    out = Path(output_path) if output_path else (
        Path(settings.pet_data_dir) / "cleaned_history.txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(body, encoding="utf-8")

    report = {
        "messages": len(messages),
        "rounds": rounds,
        "sanitized": total_replaced,
        "output": str(out),
        "format": detect_format(input_path),
    }
    print(f"共提取 {report['rounds']} 轮对话（{report['messages']} 条消息），"
          f"已脱敏 {report['sanitized']} 处敏感信息，"
          f"已保存至 {report['output']}")
    return report


def main() -> int:
    if len(sys.argv) < 2:
        print('用法：python universal_parser.py "<聊天记录文件路径>"')
        print('示例：python universal_parser.py "D:\\chat\\deepseek_export.json"')
        return 2
    path = sys.argv[1]
    if not os.path.isfile(path):
        print(f"[错误] 文件不存在：{path}")
        return 2
    try:
        process(path)
    except (ValueError, json.JSONDecodeError, OSError) as e:
        print(f"[错误] 解析失败：{e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
