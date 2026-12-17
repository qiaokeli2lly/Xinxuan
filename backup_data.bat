@echo off
chcp 65001 >nul
title 备份心轩本地数据（数据库 / 向量�?/ 素材�?set "ROOT=%~dp0"
set "PYTHON_BIN=%ROOT%core\.venv\Scripts\python.exe"
if not exist "%PYTHON_BIN%" set "PYTHON_BIN=python"

echo 正在备份心轩数据（默认不含图片素材，�?--media 可连素材一起备份）...
"%PYTHON_BIN%" "%ROOT%core\backup_data.py" %*
echo.
echo 备份位于 data\backups\，本窗口 5 秒后关闭�?ping -n 6 127.0.0.1 >nul
