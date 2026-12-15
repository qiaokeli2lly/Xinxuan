"""存档相关路由：列表 / 创建 / 切换 / 改人格 / 改名 / 删除。

2026-12-10 起 2D（Live2D）皮囊体系退役：存档不再绑定 `live2d_model_path`，
角色模型由 `pet_char/models.json` 统一管理。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

try:
    from .. import db, qdrant_manager
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db
    import qdrant_manager

router = APIRouter()


class SaveCreateRequest(BaseModel):
    save_name: str


class SaveSwitchRequest(BaseModel):
    save_id: str


class SaveRenameRequest(BaseModel):
    save_id: str
    save_name: str


class SavePersonalityUpdateRequest(BaseModel):
    save_id: str
    openness: float | None = None
    conscientiousness: float | None = None
    extraversion: float | None = None
    agreeableness: float | None = None
    neuroticism: float | None = None


@router.get("/save/list")
def api_save_list():
    saves = db.list_saves()
    active = next((s for s in saves if s["is_active"]), None)
    return {"saves": saves, "active_save_id": active["save_id"] if active else None,
            "personality_is_blank": db.personality_is_blank()}


@router.post("/save/create")
def api_save_create(req: SaveCreateRequest):
    if not req.save_name.strip():
        raise HTTPException(400, "save_name 不能为空")
    save = db.create_save(req.save_name.strip())
    return {"status": "success", "save": save}


@router.post("/save/switch")
def api_save_switch(req: SaveSwitchRequest):
    target = next((s for s in db.list_saves()
                   if s["save_id"] == req.save_id), None)
    if target is None:
        raise HTTPException(404, f"存档不存在: {req.save_id}")
    try:
        save = db.switch_save(req.save_id)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return {"status": "success", "save": save}


@router.post("/save/rename")
def api_save_rename(req: SaveRenameRequest):
    """改角色名。save_name 是自称的唯一真相源，保存后下一条消息即生效。"""
    name = req.save_name.strip()
    if not name:
        raise HTTPException(400, "名字不能为空")
    if len(name) > 20:
        raise HTTPException(400, "名字最多 20 个字符")
    if any(ch in name for ch in "\r\n\t"):
        raise HTTPException(400, "名字不能包含换行或制表符")
    if not db.update_save_name(req.save_id, name):
        raise HTTPException(404, "存档不存在")
    return {"status": "success", "save_id": req.save_id, "save_name": name}


@router.post("/save/update_personality")
def api_save_update_personality(req: SavePersonalityUpdateRequest):
    update_kwargs = {k: v for k, v in {
        "openness": req.openness,
        "conscientiousness": req.conscientiousness,
        "extraversion": req.extraversion,
        "agreeableness": req.agreeableness,
        "neuroticism": req.neuroticism,
    }.items() if v is not None}
    if not update_kwargs:
        raise HTTPException(400, "至少要传一个 OCEAN 维度")
    for k, v in update_kwargs.items():
        if not (0.0 <= v <= 1.0):
            raise HTTPException(400, f"{k} 必须在 [0,1] 区间")
    try:
        persona = db.update_save_personality(req.save_id, **update_kwargs)
    except Exception as e:
        raise HTTPException(404, f"更新失败: {e}")
    return {"status": "success", "personality": persona}


@router.delete("/save/{save_id}")
def api_save_delete(save_id: str):
    """级联删除存档：SQLite 记录 + Qdrant 中归属该 save_id 的全部向量记忆。"""
    target = next((s for s in db.list_saves()
                   if s["save_id"] == save_id), None)
    if target is None:
        raise HTTPException(404, "存档不存在")
    deleted_vectors = 0
    try:
        deleted_vectors = qdrant_manager.delete_by_save(save_id)
    except Exception as e:
        print(f"[warn] 删除存档 {save_id} 的向量记忆失败: {e}")
    ok = db.delete_save(save_id)
    if not ok:
        raise HTTPException(404, "存档不存在")
    return {"status": "success", "deleted_vectors": deleted_vectors,
            "deleted_save": {"save_id": save_id,
                             "save_name": target.get("save_name", "")}}
