@echo off
chcp 936 >nul
title 关闭玄宝桌宠
setlocal

echo 正在关闭玄宝（角色窗 / 聊天壳 / 后端）...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop_pet.ps1"
if errorlevel 1 (
  echo.
  echo [提示] 仍有进程占用端口，可稍等再点一次，或在任务管理器里结束 xinxuan_pet / XinxuanPetChar。
  pause
  exit /b 1
)

echo 已关闭，窗口 2 秒后自动消失。
ping -n 3 127.0.0.1 >nul
exit /b 0
