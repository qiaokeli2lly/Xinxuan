"""Qdrant 向量库管理：小说记忆的语义 + 情绪（PAD）双向量检索。

Named Vectors:
  - semantic: bge 模型 512 维，用于语义相似度。
  - emotion:  3 维，对应 PAD（愉悦 Pleasure / 唤醒 Arousal / 支配 Dominance），
              用于「心境一致性」回忆。
"""

from __future__ import annotations

import os
import uuid

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

try:
    from . import embedder
    from .config import settings
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    from config import settings
    import embedder

QDRANT_URL = "http://127.0.0.1:6333"
COLLECTION = "agent_memories"
SEMANTIC_DIM = 512  # bge-small-zh-v1.5
EMOTION_DIM = 3     # PAD

_client: QdrantClient | None = None


def _clean_bad_proxy_env() -> None:
    """清理会让 httpx 崩溃的 NO_PROXY 值（如 "::1" / "[::1]"）。

    本机用户级 NO_PROXY 里带了 "::1"，httpx 解析它时把 ":1" 当端口号，
    抛 "Invalid port: ':1]'"，导致所有走 httpx 的客户端（含 QdrantClient）
    在建立连接前就崩。这里在进程内把坏值剔除，只保留 localhost / 127.0.0.1。
    """
    for key in ("NO_PROXY", "no_proxy"):
        val = os.environ.get(key)
        if not val:
            continue
        parts = [p.strip() for p in val.split(",")
                 if p.strip() and p.strip() not in ("::1", "[::1]")]
        os.environ[key] = ",".join(parts)


def _get_client() -> QdrantClient:
    global _client
    if _client is None:
        _clean_bad_proxy_env()
        _client = QdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key,
            timeout=30,
        )
    return _client


def ensure_collection() -> None:
    """创建/校验 `agent_memories` 集合（幂等）。"""
    client = _get_client()
    exists = client.collection_exists(COLLECTION)
    if exists:
        return
    client.create_collection(
        collection_name=COLLECTION,
        vectors_config={
            "semantic": qmodels.VectorParams(
                size=SEMANTIC_DIM, distance=qmodels.Distance.COSINE),
            "emotion": qmodels.VectorParams(
                size=EMOTION_DIM, distance=qmodels.Distance.COSINE),
        },
    )
    # Payload 索引：高效过滤 source_work / character / type / memory_origin / save_id
    for field in ("source_work", "character", "type", "memory_origin", "save_id"):
        client.create_payload_index(
            collection_name=COLLECTION,
            field_name=field,
            field_schema=qmodels.PayloadSchemaType.KEYWORD,
        )


def _pad_vector(pad: tuple[float, float, float]) -> list[float]:
    """把 PAD 三元组转成归一化的 3 维情绪向量。"""
    return [float(x) for x in pad]


def _to_uuid(memory_id: str) -> str:
    """把业务字符串 ID（mem_xxx）稳定映射成合法 UUID。

    Qdrant 的 point id 只接受无符号整数或 UUID，不接受 "mem_xxx" 字符串。
    用 UUID5 做确定性映射：同一个 memory_id 永远得到同一个 UUID，
    保证 upsert / delete / 检索之间的幂等与关联一致。
    """
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"xinxuan:{memory_id}"))


def upsert_memory(
    memory_id: str,
    text: str,
    pad: tuple[float, float, float],
    source_work: str,
    character: str,
    memory_type: str,
    extra: dict | None = None,
    save_id: str | None = None,
) -> None:
    """写入一条小说记忆：语义向量 + PAD 情绪向量 + payload。

    payload 会带上 save_id，用于删除存档时级联清理向量记忆（防止串台）。
    """
    ensure_collection()
    client = _get_client()
    semantic = embedder.get_embedder().encode(text)
    emotion = _pad_vector(pad)
    payload = {
        "memory_id": memory_id,
        "source_work": source_work,
        "character": character,
        "type": memory_type,
        "text": text,
    }
    if extra:
        payload.update(extra)
    if save_id:
        payload["save_id"] = save_id
    elif "save_id" not in payload:
        # 未显式指定时，自动归属当前激活存档（尽力而为，失败不影响写入）
        try:
            try:
                from . import db as _db
            except ImportError:
                import db as _db
            active = _db.get_active_save()
            if active and active.get("save_id"):
                payload["save_id"] = active["save_id"]
        except Exception:
            pass
    client.upsert(
        collection_name=COLLECTION,
        points=[
            qmodels.PointStruct(
                id=_to_uuid(memory_id),
                vector={"semantic": semantic, "emotion": emotion},
                payload=payload,
            )
        ],
    )


def search_memory(
    query_text: str,
    current_pad: tuple[float, float, float],
    source_work: str | None = None,
    character: str | None = None,
    k: int = 5,
    active_work: str | None = None,
    memory_origin: str | None = None,
) -> list[dict]:
    """同时用语义与情绪向量检索，返回带 payload 的命中列表。

    `active_work` 是 `source_work` 的别名（对外契约沿用小说激活名）。
    `memory_origin` 是来源过滤器：`user` / `agent` / `knowledge` / None(不过滤)。
      - 回忆用户偏好 → memory_origin="user"
      - 回忆角色人设 → memory_origin="agent"
      - 回答事实问题 → memory_origin="knowledge"
    情绪向量与语义向量分别预取，再用 RRF 加权融合：语义为主、情绪为辅。
    """
    if source_work is None:
        source_work = active_work
    ensure_collection()
    client = _get_client()

    semantic_q = embedder.get_embedder().encode(query_text)
    emotion_q = _pad_vector(current_pad)

    must = []
    if source_work:
        must.append(qmodels.FieldCondition(
            key="source_work", match=qmodels.MatchValue(value=source_work)))
    if character:
        must.append(qmodels.FieldCondition(
            key="character", match=qmodels.MatchValue(value=character)))
    if memory_origin:
        must.append(qmodels.FieldCondition(
            key="memory_origin", match=qmodels.MatchValue(value=memory_origin)))

    query_filter = qmodels.Filter(must=must) if must else None

    # Prefetch：语义命中 + 情绪命中分别召回，主查询用 RRF 融合两者。
    prefetch = [
        qmodels.Prefetch(
            query=semantic_q,
            using="semantic",
            limit=k * 4,
            filter=query_filter,
        ),
        qmodels.Prefetch(
            query=emotion_q,
            using="emotion",
            limit=k * 4,
            filter=query_filter,
        ),
    ]

    hits = client.query_points(
        collection_name=COLLECTION,
        prefetch=prefetch,
        query=qmodels.FusionQuery(fusion=qmodels.Fusion.RRF),
        limit=k,
        with_payload=True,
    ).points

    out = []
    for p in hits:
        pl = p.payload or {}
        out.append({
            "memory_id": pl.get("memory_id", p.id),
            "score": float(p.score or 0.0),
            "text": pl.get("text", ""),
            "source_work": pl.get("source_work", ""),
            "character": pl.get("character", ""),
            "type": pl.get("type", ""),
            "pad": pl.get("pad"),
            "memory_origin": pl.get("memory_origin"),
            "importance": pl.get("importance", 1.0),
        })
    return out


def count_points() -> int:
    """当前集合里的向量条数（诊断用）。"""
    try:
        ensure_collection()
        return _get_client().count(collection_name=COLLECTION).count
    except Exception:
        return 0


def delete_by_work(source_work: str) -> None:
    """按书名删除该小说的全部记忆（重新注入前清理）。"""
    try:
        ensure_collection()
        _get_client().delete(
            collection_name=COLLECTION,
            points_selector=qmodels.FilterSelector(
                filter=qmodels.Filter(must=[
                    qmodels.FieldCondition(
                        key="source_work",
                        match=qmodels.MatchValue(value=source_work),
                    )
                ])
            ),
        )
    except Exception:
        pass


def delete_by_save(save_id: str) -> int:
    """删除 payload.save_id 命中该存档的全部向量记忆，返回删除条数。

    用于存档级联删除，防止不同存档的记忆串台。
    """
    if not save_id:
        return 0
    try:
        ensure_collection()
        client = _get_client()
        flt = qmodels.Filter(must=[
            qmodels.FieldCondition(
                key="save_id",
                match=qmodels.MatchValue(value=save_id),
            )
        ])
        try:
            count = int(client.count(
                collection_name=COLLECTION, count_filter=flt,
                exact=True).count)
        except Exception:
            count = 0
        client.delete(
            collection_name=COLLECTION,
            points_selector=qmodels.FilterSelector(filter=flt),
        )
        return count
    except Exception:
        return 0