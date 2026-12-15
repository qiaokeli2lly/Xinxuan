"""本机系统级操作路由：一键退出、手动备份。"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

try:
    from ..services import system_control
    from ..services.backup_service import create_backup
except ImportError:
    from services import system_control
    from services.backup_service import create_backup

router = APIRouter(prefix="/system", tags=["system"])

_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


def _ensure_local(request: Request) -> None:
    client_host = request.client.host if request.client else ""
    if client_host not in _LOCAL_HOSTS:
        raise HTTPException(status_code=403, detail="仅允许本机调用")


@router.post("/quit")
async def quit_pet(request: Request):
    _ensure_local(request)

    # 响应先返回，detached 脚本延迟半秒再杀进程（含后端自身）。
    system_control.shutdown_pet()
    return {"ok": True, "message": "正在关闭心轩桌宠…"}


@router.post("/backup")
async def backup_now(request: Request):
    """立即创建一份数据库/向量库备份（不含图片素材）。"""
    _ensure_local(request)
    try:
        manifest = await asyncio.to_thread(create_backup, "api", False, 7)
    except Exception as exc:  # 备份失败返回 500，但不影响主服务
        raise HTTPException(status_code=500, detail=f"备份失败: {exc}")
    return {"ok": True, "backup": manifest}
