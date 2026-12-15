"""动作路由：自定义动作（自学习图纸）的保存与查询。

大模型现场生成的动作（ACTION_CUSTOM）在用户确认「记住啦」后落到
custom_motions 表，并热重载动作库，下次可直接走 [ACTION: id] 通道。
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

try:
    from .. import db
    from ..services import action_service, vrm_action_service
    from ..motion.library import custom_motion_id
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db
    from services import action_service, vrm_action_service
    from motion.library import custom_motion_id

router = APIRouter()


class SaveCustomMotionRequest(BaseModel):
    name: str
    config: dict
    # 可选：前端带上时间轴里的 motion_id，缺省时按名字推导
    motion_id: str | None = None


@router.post("/action/save_custom")
async def save_custom_motion(req: SaveCustomMotionRequest):
    """保存一条自学习动作图纸，并立刻热重载动作库。"""
    mid = (req.motion_id or "").strip() or custom_motion_id(req.name)
    ok = db.save_custom_motion(mid, req.name, req.config)
    if not ok:
        return {"ok": False, "error": "保存失败（图纸为空或数据库错误）"}

    # 热重载：库 + 可用动作列表同步更新
    try:
        action_service.reload_library()
    except Exception as e:
        print(f"[motion] 动作库重载失败: {e}")

    print(f"[motion] 已记住自定义动作: {req.name} -> {mid}")
    return {"ok": True, "motion_id": mid, "name": req.name}


@router.get("/action/custom_list")
async def list_custom_motions():
    """列出已保存的自定义动作（调试/前端展示用）。"""
    return {"items": db.list_custom_motions()}


@router.get("/action/vrm_custom_list")
async def list_vrm_custom_motions():
    """3D 角色窗启动时拉取已保存的 VRM 动作。"""
    return {"items": db.list_vrm_motions()}


@router.delete("/action/vrm/{motion_id}")
async def delete_vrm_custom_motion(motion_id: str):
    """删除一条 3D 动作，并通知角色窗从内存移除。"""
    ok = db.delete_vrm_motion(motion_id)
    if ok:
        try:
            await vrm_action_service.remove_recipe(motion_id)
        except Exception as e:
            print(f"[vrm-action] 删除后通知 3D 失败: {e}")
    return {"ok": ok, "motion_id": motion_id}


@router.delete("/action/custom/{motion_id}")
async def delete_custom_motion(motion_id: str):
    """删除一条自定义动作并热重载动作库。"""
    ok = db.delete_custom_motion(motion_id)
    if ok:
        try:
            action_service.reload_library()
        except Exception as e:
            print(f"[motion] 动作库重载失败: {e}")
    return {"ok": ok, "motion_id": motion_id}
