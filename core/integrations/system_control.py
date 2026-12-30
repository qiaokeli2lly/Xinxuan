"""桌宠进程控制：一键关闭整个桌宠（后端 / 3D 角色窗 / 聊天壳）。

逻辑与根目录 stop_pet.bat 等价：按 8010/8011 监听端口找进程，
再按可执行文件名兜底，避免硬编码项目路径。
"""

from __future__ import annotations

import subprocess
import sys

_SHUTDOWN_PS = r"""
Start-Sleep -Milliseconds 500
$ErrorActionPreference = 'SilentlyContinue'
$ids = @(Get-NetTCPConnection -LocalPort 8010,8011 -State Listen |
    Select-Object -ExpandProperty OwningProcess -Unique)
foreach ($procId in $ids) {
    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
}
Get-Process xinxuan_pet,XinxuanPetChar -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue
"""


def shutdown_pet() -> None:
    """ detached 启动 PowerShell，延迟半秒后杀进程；不阻塞 HTTP 响应。"""
    if not sys.platform.startswith("win"):
        # 非 Windows 开发环境暂不实现，避免误杀。
        print("[system_control] 非 Windows 平台，忽略 shutdown_pet")
        return

    creationflags = 0
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        creationflags |= subprocess.CREATE_NO_WINDOW

    try:
        subprocess.Popen(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                _SHUTDOWN_PS,
            ],
            creationflags=creationflags,
            close_fds=True,
        )
    except Exception as e:
        print(f"[system_control] 启动关闭脚本失败: {e}")
