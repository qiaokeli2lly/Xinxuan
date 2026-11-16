"""小说记忆注入管线：用 LangGraph 编排「切片 → 结构化提取 → 向量化入库 → 画像生成」。

独立的异步工作流，供 /novel/inject 接口调用。
"""

from __future__ import annotations

import json
import os
import re
import uuid
from typing import Any, TypedDict

import httpx
from langgraph.graph import END, StateGraph

try:
    from .config import settings
    from . import db
    from . import qdrant_manager
    from . import psyche_engine
    from . import import_rules
    from . import local_llm
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    from config import settings
    import db
    import qdrant_manager
    import psyche_engine
    import import_rules
    import local_llm

CHUNK_SIZE = 500


class InjectState(TypedDict, total=False):
    novel_path: str
    source_work: str
    character: str
    import_type: str          # user_history | agent_lore | knowledge
    file_name: str            # 原始文件名，写入 memory_ledger 供档案馆展示
    chunks: list[str]
    extracted: list[dict]
    persona: dict
    error: str
    # 知识模式不调 LLM 提取，直接把 chunks 当 fact 存入
    raw_knowledge: list[dict]


# Ollama 不可用的警告只打一次，避免每个 chunk 都刷屏
_ollama_down_warned = False


async def _call_llm_json(system: str, user: str) -> dict:
    """后台结构化提取：优先本地 Ollama，连不上自动降级云端 DeepSeek。

    返回解析后的 dict。两条 LLM 都失败时返回空 dict（{}），
    由上层节点决定用默认值还是跳过当前 chunk。
    """
    global _ollama_down_warned

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    response_format = {"type": "json_object"}

    # --- 第一波：本地 Ollama（404 / 连接失败都只当"不可用"处理） ---
    raw = ""
    try:
        raw = await local_llm.call_ollama(
            messages, response_format=response_format, temperature=0.2)
    except Exception as e:
        print(f"[本地提取] Ollama 调用异常: {e}")
        raw = ""

    if not raw:
        if not _ollama_down_warned:
            _ollama_down_warned = True
            print("[警告] Ollama 不可用，自动降级使用 DeepSeek 进行摘要")
        # --- 第二波：云端 DeepSeek ---
        try:
            raw = await local_llm.call_deepseek_fallback(
                messages, response_format=response_format, temperature=0.2)
        except Exception as e:
            print(f"[本地提取] DeepSeek 降级失败: {e}")
            raw = ""

    if not raw:
        # 两条路全死 → 返回空 dict，让上层用默认值兜底
        return {}
    # 稳健地抠 JSON（小模型有时候会在外面包 ```json 或加废话）
    return local_llm.parse_json_safely(raw)


def _parse_json(text: str) -> dict:
    """从 LLM 输出里稳健地抠出 JSON 对象。"""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    return {}


# ---------------- Node 1：文本切片 ----------------

def _chunk_text(state: InjectState) -> dict:
    path = state["novel_path"]
    if not os.path.exists(path):
        return {"error": f"小说文件不存在：{path}"}
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()
    text = re.sub(r"\s+", " ", text).strip()
    chunks = [text[i:i + CHUNK_SIZE] for i in range(0, len(text), CHUNK_SIZE)]
    return {"chunks": chunks}


# ---------------- Node 2：结构化提取（按 PROCESS_RULES 动态拼 Prompt） ----------------

async def _extract_chunks(state: InjectState) -> dict:
    import_type = state.get("import_type", "agent_lore")
    chunks = state.get("chunks") or []
    rule = import_rules.get_rule(import_type)

    # 知识库模式：不调 LLM，直接把每个 chunk 当纯事实（无 Prompt，OCC/PAD 全跳过）
    if import_type == "knowledge":
        raw = [{"event": c[:80], "characters": [], "pad": [0.0, 0.0, 0.0],
                "type": "fact", "_knowledge": True} for c in chunks]
        return {"raw_knowledge": raw, "extracted": raw}

    # 从规则矩阵动态拼 Prompt，避免硬编码散落在代码里
    system = import_rules.build_extraction_prompt(import_type)
    extracted: list[dict] = []
    for i, chunk in enumerate(chunks):
        try:
            data = await _call_llm_json(system, f"文本片段：\n{chunk}")
            data.setdefault("event", chunk[:50])
            data.setdefault("characters", [])
            data.setdefault("pad", [0.0, 0.0, 0.0])
            data.setdefault("type", "fact")
            extracted.append(data)
        except Exception as e:
            extracted.append({
                "event": chunk[:50],
                "characters": [],
                "pad": [0.0, 0.0, 0.0],
                "type": "fact",
                "_error": str(e),
            })
    return {"extracted": extracted, "origin_tag": rule["origin_tag"]}


# ---------------- Node 3：向量化入库（参数全查 PROCESS_RULES） ----------------

def _embed_and_store(state: InjectState) -> dict:
    source_work = state["source_work"]
    character = state["character"]
    import_type = state.get("import_type", "agent_lore")
    chunks = state.get("chunks") or []
    extracted = state.get("extracted") or []

    # 每次用前查规则矩阵：从 import_rules 拿 origin_tag / importance
    rule = import_rules.get_rule(import_type)
    memory_origin = rule["origin_tag"]
    importance_weight = rule["importance_weight"]

    # 注入前先清掉该书的旧记忆，保证幂等可重跑
    qdrant_manager.delete_by_work(source_work)

    # 知识库模式不调 OCC，PAD 固定 (0,0,0)；且 forbidden=["*"] 所以下面完全不碰 SQLite
    apply_occ = import_type != "knowledge"
    persona = db.get_personality() or {} if apply_occ else {}

    for i, item in enumerate(extracted):
        text = f"{item.get('event', '')}｜{chunks[i][:120] if i < len(chunks) else ''}"
        pad = item.get("pad") or [0.0, 0.0, 0.0]
        if not isinstance(pad, list) or len(pad) != 3:
            pad = [0.0, 0.0, 0.0]
        try:
            pad_t = (float(pad[0]), float(pad[1]), float(pad[2]))
        except (TypeError, ValueError):
            pad_t = (0.0, 0.0, 0.0)

        occ_label = "neutral"
        if apply_occ:
            occ_label, occ_intensity = psyche_engine.classify_occ(text)
            occ_pad = psyche_engine.apply_occ_pulse(occ_label, occ_intensity, persona)
            if any(abs(v) > 1e-6 for v in occ_pad):
                pad_t = tuple(max(-1.0, min(1.0, float(v))) for v in occ_pad)

        extra = {
            "characters": item.get("characters", []),
            "pad": list(pad_t),
            "occ": occ_label,
            "memory_origin": memory_origin,
            "importance": importance_weight,
        }
        if "trait_hint" in item:
            extra["trait_hint"] = item["trait_hint"]
        if "user_trait" in item:
            extra["user_trait"] = item["user_trait"]

        qdrant_manager.upsert_memory(
            memory_id=f"novel_{uuid.uuid4().hex[:12]}",
            text=text,
            pad=pad_t,
            source_work=source_work,
            character=character,
            memory_type=item.get("type", "fact"),
            extra=extra,
        )
    return {"import_type": import_type, "memory_origin": memory_origin,
            "importance_weight": importance_weight}


# ---------------- Node 4：按 PROCESS_RULES 聚合后统一调 apply_import_impact ----------------

async def _aggregate_extracted(state: InjectState) -> dict:
    """把 Node2 逐 chunk 的提取结果，按 import_type 聚合成 PROCESS_RULES 期望的 extracted_data。"""
    import_type = state.get("import_type", "agent_lore")
    extracted = state.get("extracted") or []

    # knowledge：完全不聚合，不碰 SQLite
    if import_type == "knowledge":
        return {"aggregated": {}, "skipped": True}

    if import_type == "user_history":
        total_delta = 0.0
        anchors = []
        for item in extracted:
            delta = float(item.get("affinity_delta", 0.0) or 0.0)
            total_delta += delta
            for a in item.get("anchors") or []:
                if isinstance(a, dict):
                    anchors.append(a)
        return {
            "aggregated": {"affinity_delta": total_delta, "anchors": anchors},
            "affinity_delta_total": total_delta,
            "anchors_count": len(anchors),
        }

    if import_type == "agent_lore":
        # 多个 chunk 各自输出 ocean，用平均值做最终结果
        ocean_keys = ["openness", "conscientiousness", "extraversion",
                      "agreeableness", "neuroticism"]
        sums = {k: 0.0 for k in ocean_keys}
        count = 0
        events = []
        for item in extracted:
            ocean = item.get("ocean") or {}
            if ocean:
                count += 1
                for k in ocean_keys:
                    try:
                        sums[k] += float(ocean.get(k, 0.5))
                    except (TypeError, ValueError):
                        sums[k] += 0.5
            for ev in item.get("events") or []:
                if isinstance(ev, dict):
                    events.append(ev)
        avg_ocean = {k: (sums[k] / count if count else 0.5) for k in ocean_keys}
        return {
            "aggregated": {"ocean": avg_ocean, "events": events},
            "ocean_chunks": count,
            "events_count": len(events),
        }

    # 默认 fallback（不应走到这里）
    return {"aggregated": {}, "skipped": True}


async def _apply_db_updates(state: InjectState) -> dict:
    """调 import_rules.apply_import_impact 做带权限检查的 SQLite 参数更新。

    此函数是增量替换原先散落在 _generate_persona / _update_affinity 里的
    硬编码 db 操作。所有权限检查、禁止参数过滤、memory_ledger 记账，
    全部交给 import_rules 模块。
    """
    import uuid
    import_type = state.get("import_type", "agent_lore")
    source_work = state.get("source_work", "")
    file_name = state.get("file_name", "")
    save_id = f"save_{uuid.uuid4().hex[:12]}"

    # 先聚合 extracted
    agg = await _aggregate_extracted(state)
    if agg.get("skipped"):
        changes = import_rules.apply_import_impact(
            import_type, {}, save_id=save_id, file_name=file_name)
        return {"save_id": save_id, "db_changes": changes, "aggregated": {}}

    # 带 save_id 调 apply_import_impact → 内部自动查 PROCESS_RULES 权限矩阵
    changes = import_rules.apply_import_impact(
        import_type, agg["aggregated"], save_id=save_id, file_name=file_name)
    return {
        "save_id": save_id,
        "db_changes": changes,
        "aggregated": agg["aggregated"],
        "source_work": source_work,
        # 透传给上层摘要
        "stats": agg,
    }


# ---------------- 组装 LangGraph ----------------

def build_inject_graph():
    g = StateGraph(InjectState)
    g.add_node("chunk", _chunk_text)
    g.add_node("extract", _extract_chunks)
    g.add_node("store", _embed_and_store)
    g.add_node("db_updates", _apply_db_updates)
    g.set_entry_point("chunk")
    g.add_edge("chunk", "extract")
    g.add_edge("extract", "store")
    g.add_edge("store", "db_updates")
    g.add_edge("db_updates", END)
    return g.compile()


_VALID_IMPORT_TYPES = {"user_history", "agent_lore", "knowledge"}


async def inject_novel(
    novel_path: str,
    source_work: str,
    character: str,
    import_type: str = "agent_lore",
    file_name: str | None = None,
) -> dict:
    """入口：跑完整注入管线，返回摘要。

    全程遵循 import_rules.PROCESS_RULES：
      - user_history → memory_origin="user"，importance=0.9，
        可改 affinity / anchor_memories，禁止改 ocean / pad
      - agent_lore   → memory_origin="agent"，importance=0.6，
        可改 ocean_base / pad_baseline，禁止改 affinity
      - knowledge    → memory_origin="knowledge"，importance=0.3，
        forbidden=["*"]，完全不碰 SQLite
    """
    if import_type not in _VALID_IMPORT_TYPES:
        return {"ok": False, "error": f"非法 import_type: {import_type}，"
                f"仅支持 {sorted(_VALID_IMPORT_TYPES)}"}

    graph = build_inject_graph()
    result = await graph.ainvoke({
        "novel_path": novel_path,
        "source_work": source_work,
        "character": character,
        "import_type": import_type,
        "file_name": file_name or os.path.basename(novel_path),
    })
    if result.get("error"):
        return {"ok": False, "error": result["error"]}
    return {
        "ok": True,
        "import_type": import_type,
        "memory_origin": result.get("memory_origin"),
        "importance_weight": result.get("importance_weight"),
        "chunks": len(result.get("chunks") or []),
        "extracted": len(result.get("extracted") or []),
        "db_changes": result.get("db_changes") or [],
        "save_id": result.get("save_id"),
    }
