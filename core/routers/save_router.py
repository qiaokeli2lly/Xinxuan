"""存档相关路由：列表 / 创建 / 切换 / 改皮囊 / 改人格 / 删除。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

try:
    from .. import db, scan_models, qdrant_manager
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db
    import scan_models
    import qdrant_manager

router = APIRouter()


class SaveCreateRequest(BaseModel):
    save_name: str
    live2d_model_path: str | None = None


class SaveSwitchRequest(BaseModel):
    save_id: str


class SaveModelUpdateRequest(BaseModel):
    save_id: str
    live2d_model_path: str


class SavePersonalityUpdateRequest(BaseModel):
    save_id: str
    openness: float | None = None
    conscientiousness: float | None = None
    extraversion: float | None = None
    agreeableness: float | None = None
    neuroticism: float | None = None


def _available_model_paths() -> list[str]:
    """返回磁盘上真实存在的模型路径列表（不含幽灵模型）。"""
    cfg = scan_models.load_config()
    return [m["path"] for m in cfg.get("models", [])
            if scan_models.model_exists(m.get("path"))]


def _default_model_path() -> str | None:
    """优先当前激活模型，失效时回退到第一个可用模型。"""
    cfg = scan_models.load_config()
    active = cfg.get("active_model") or ""
    if scan_models.model_exists(active):
        return active
    paths = [m["path"] for m in cfg.get("models", [])
             if scan_models.model_exists(m.get("path"))]
    return paths[0] if paths else None


@router.get("/save/list")
def api_save_list():
    """列出全部存档，并逐个校验绑定的皮囊文件是否真实存在。"""
    saves = db.list_saves()
    for save in saves:
        path = save.get("live2d_model_path")
        save["is_valid_model"] = bool(path) and scan_models.model_exists(path)
    active = next((s for s in saves if s["is_active"]), None)
    return {"saves": saves, "active_save_id": active["save_id"] if active else None,
            "personality_is_blank": db.personality_is_blank(),
            "available_models": _available_model_paths()}


@router.post("/save/create")
def api_save_create(req: SaveCreateRequest):
    if not req.save_name.strip():
        raise HTTPException(400, "save_name 不能为空")
    requested = req.live2d_model_path
    warning = None
    model_path = requested
    if requested and not scan_models.model_exists(requested):
        model_path = _default_model_path()
        warning = (f"指定模型不存在，已改用：{model_path}"
                   if model_path else "指定模型不存在，且系统内没有可用模型。")
    elif not requested:
        # 皮囊与灵魂解耦：新建存档默认继承当前皮囊，避免空绑定
        model_path = _default_model_path()
    save = db.create_save(req.save_name.strip(), model_path)
    return {"status": "success", "save": save, "warning": warning}


@router.post("/save/switch")
def api_save_switch(req: SaveSwitchRequest):
    target = next((s for s in db.list_saves()
                   if s["save_id"] == req.save_id), None)
    if target is None:
        raise HTTPException(404, f"存档不存在: {req.save_id}")

    # 皮囊缺失自动兜底：换成系统内任一可用模型，并回写存档
    warning = None
    replacement = None
    if not scan_models.model_exists(target.get("live2d_model_path")):
        replacement = _default_model_path()
        if replacement:
            warning = f"该存档绑定的模型已丢失，已自动切换为：{replacement}"
        else:
            warning = "该存档绑定的模型已丢失，且系统内没有可用模型。"

    try:
        save = db.switch_save(req.save_id, live2d_model_path=replacement)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return {"status": "success", "save": save, "warning": warning}


@router.post("/save/update_model")
def api_save_update_model(req: SaveModelUpdateRequest):
    """把存档的皮囊重新绑定到指定模型（必须先确认文件存在）。"""
    if not scan_models.model_exists(req.live2d_model_path):
        raise HTTPException(400, f"模型文件不存在：{req.live2d_model_path}")
    ok = db.update_save_model(req.save_id, req.live2d_model_path)
    if not ok:
        raise HTTPException(404, "存档不存在")
    return {"status": "success",
            "save_id": req.save_id,
            "live2d_model_path": req.live2d_model_path}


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
