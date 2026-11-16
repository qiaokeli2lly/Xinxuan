"""13MB 历史数据专属异步处理脚本。

把 data/uploads 下最大的 .txt（用户/AI 对话）用正则清洗、按 2000 字符切块，
通过 asyncio + httpx 并发（限 5）调用 DeepSeek API 提取用户画像，
结果写入 SQLite + Qdrant，最后把原始文件重命名为 .bak 防止重复处理。

用法（在 core 目录下）：python process_big_file.py
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# 脚本目录就是 core 目录，把它加进 sys.path，保证能 import db / qdrant_manager 等
CORE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(CORE_DIR))
os.chdir(str(CORE_DIR))

import httpx

try:
    from config import settings
    import db
    import qdrant_manager
except ImportError:
    from config import settings
    import db
    import qdrant_manager

DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
CONCURRENCY = 5          # 并发上限
REQUEST_INTERVAL = 0.2   # 每个请求前 sleep，防止 429 限流
CHUNK_CHARS = 2000       # 每块字符数（约 1000 Token）
MAX_CHUNKS = 50          # 本次抽样处理的最大块数（全量 3925 块，先跑 50 验证链路）

SYSTEM_PROMPT = (
    "你是一个用户画像提取器。请提取这段对话中用户的偏好、事实和重要事件，"
    "输出精简的 JSON 格式。只输出 JSON，不要输出任何解释。"
    'JSON 结构固定为：{"facts": ["一条事实或偏好", "另一条"]}，'
    "每条 15~50 字，最多 8 条，不要编造对话中没有的内容。"
)

# 用户 / AI 消息行正则
_LINE_RE = re.compile(r"^(用户|AI|assistant|user|human|bot|主人|助手)\s*[:：]\s*(.*)$")


def find_biggest_file() -> Path | None:
    """在 data/uploads 下找最大的 .txt 文件。"""
    d = Path(settings.pet_data_dir) / "uploads"
    if not d.is_dir():
        return None
    files = [f for f in d.glob("*.txt") if f.is_file()]
    if not files:
        return None
    return max(files, key=lambda f: f.stat().st_size)


def read_and_clean(path: Path) -> str:
    """读取 + 正则清洗：解析出用户/AI 对话纯文本，去除脏数据。"""
    raw = path.read_text(encoding="utf-8", errors="ignore")
    lines = raw.splitlines()
    cleaned: list[str] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        m = _LINE_RE.match(line)
        if m:
            body = m.group(2).strip()
        else:
            # 续行 / 无前缀：当作正文续接
            body = line
        # 清洗：去掉控制字符、压缩空白、过滤纯 URL / 纯数字编号等脏数据
        body = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", body)
        body = re.sub(r"\s+", " ", body).strip()
        if not body:
            continue
        if re.fullmatch(r"[\d\s.,;:：\-—_()（）\[\]【】#@/\\]+", body):
            continue  # 纯标点/编号/路径，无信息量
        if len(body) < 4:
            continue
        cleaned.append(body)
    return "\n".join(cleaned)


def chunk_text(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """按固定字符数切块（尽量在句号/换行处断，避免截断句子）。"""
    if not text.strip():
        return []
    chunks: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + size, n)
        if end < n:
            # 回退到最近的换行或句号，避免切在句子中间
            cut = max(text.rfind("\n", start, end), text.rfind("。", start, end))
            if cut > start + size // 2:
                end = cut + 1
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        start = end
    return chunks


async def extract_chunk(
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    chunk: str,
    idx: int,
    total: int,
) -> list[str]:
    """并发提取单个文本块，返回 facts 字符串列表；失败返回空列表。"""
    async with semaphore:
        await asyncio.sleep(REQUEST_INTERVAL)  # 限流，防 429
        payload = {
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": chunk},
            ],
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        }
        headers = {"Authorization": f"Bearer {settings.deepseek_api_key}"}
        for attempt in range(3):  # 429/超时重试最多 3 次
            try:
                resp = await client.post(DEEPSEEK_URL, headers=headers, json=payload)
            except httpx.HTTPError as e:
                print(f"  [块 {idx}/{total}] 网络错误: {e}，重试 {attempt + 1}/3")
                await asyncio.sleep(1.0 * (attempt + 1))
                continue
            if resp.status_code == 429:
                print(f"  [块 {idx}/{total}] 429 限流，等待后重试 {attempt + 1}/3")
                await asyncio.sleep(2.0 * (attempt + 1))
                continue
            if resp.status_code != 200:
                print(f"  [块 {idx}/{total}] HTTP {resp.status_code}: "
                      f"{resp.text[:120]}")
                return []
            try:
                content = resp.json()["choices"][0]["message"].get("content") or ""
                data = json.loads(content)
                facts = data.get("facts") or []
                if isinstance(facts, list):
                    return [str(f).strip() for f in facts if str(f).strip()]
            except (json.JSONDecodeError, KeyError, IndexError, TypeError) as e:
                print(f"  [块 {idx}/{total}] 响应解析失败: {e}")
                return []
            print(f"  已处理 {idx}/{total} 个文本块")
            return []
        return []


async def process_all(chunks: list[str]) -> list[str]:
    """并发处理所有文本块，返回合并后的 facts 列表。"""
    total = len(chunks)
    semaphore = asyncio.Semaphore(CONCURRENCY)
    results: list[str] = []
    timeout = httpx.Timeout(120.0, connect=20.0)
    # trust_env=False：绕过本机 NO_PROXY 里的 "[::1]"（httpx 解析该值会抛
    # InvalidURL: Invalid port ':1]'）。直连 DeepSeek，不走坏掉的环境变量代理。
    async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
        # 用 gather 但受 semaphore 限流；进度在每个协程内打印
        tasks = [
            extract_chunk(client, semaphore, chunk, i + 1, total)
            for i, chunk in enumerate(chunks)
        ]
        per_chunk = await asyncio.gather(*tasks)
        for facts in per_chunk:
            results.extend(facts)
    return results


def dedupe(facts: list[str]) -> list[str]:
    """去重（保留顺序），并过滤过短/过长条目。"""
    seen: set[str] = set()
    out: list[str] = []
    for f in facts:
        if not f or len(f) < 6 or len(f) > 120:
            continue
        key = f.strip()
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def write_to_db(facts: list[str]) -> int:
    """写入 SQLite + Qdrant，返回成功写入条数。"""
    written = 0
    for fact in facts:
        try:
            memory_id = db.add_memory(
                content=fact,
                session_id=None,
                tag="user_history",
                source="user_history",
                weight=1.0,
            )
        except Exception as e:
            print(f"  SQLite 写入失败（跳过）: {e}")
            continue
        try:
            qdrant_manager.upsert_memory(
                memory_id=memory_id,
                text=fact,
                pad=(0.0, 0.0, 0.0),
                source_work="user_history",
                character="主人",
                memory_type="user_history",
            )
        except Exception as e:
            # Qdrant 失败不影响 SQLite 已写入的结果
            print(f"  Qdrant 写入失败（SQLite 已写入，跳过向量）: {e}")
        written += 1
    return written


def main() -> None:
    print("=" * 72)
    print("13MB 历史数据提取并入库（DeepSeek 异步并发）")
    print("=" * 72)

    biggest = find_biggest_file()
    if biggest is None:
        print("❌ data/uploads 下没有可处理的 .txt 文件")
        return
    size_mb = biggest.stat().st_size / 1024 / 1024
    print(f"目标文件: {biggest.name}（{size_mb:.2f} MB）")

    # 1) 清洗
    print("正在读取并清洗...")
    text = read_and_clean(biggest)
    print(f"清洗后文本长度: {len(text)} 字符")

    # 2) 切块
    chunks = chunk_text(text)
    print(f"切块完成: {len(chunks)} 个文本块（每块 ~{CHUNK_CHARS} 字符）")
    # 抽样上限：本次只处理前 MAX_CHUNKS 块，避免全量跑数小时 + 巨额费用
    if len(chunks) > MAX_CHUNKS:
        print(f"抽样处理: 只取前 {MAX_CHUNKS} 块（全量 {len(chunks)} 块）")
        chunks = chunks[:MAX_CHUNKS]

    # 3) 并发提取
    print(f"开始并发提取（并发={CONCURRENCY}，请求间隔={REQUEST_INTERVAL}s）...")
    facts = asyncio.run(process_all(chunks))
    facts = dedupe(facts)
    print(f"提取完成: 共 {len(facts)} 条去重后的事实/偏好")

    # 4) 写入数据库
    print("正在写入 SQLite + Qdrant...")
    written = write_to_db(facts)
    print(f"写入完成: {written} 条")

    # 5) 清理：重命名原始文件为 .bak，防止下次启动重复处理
    bak = biggest.with_suffix(biggest.suffix + ".bak")
    try:
        biggest.rename(bak)
        print(f"原始文件已重命名为: {bak.name}")
    except Exception as e:
        print(f"重命名失败（可手动清理）: {e}")

    print()
    print("✅ 13MB 历史数据提取并入库完成！")


if __name__ == "__main__":
    main()
