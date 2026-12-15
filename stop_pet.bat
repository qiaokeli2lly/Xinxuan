@echo off
chcp 65001 >nul
title 关闭小轩桌宠

echo 正在关闭小轩（3D 角色窗 / 聊天壳 / 后端）...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ids = @(Get-NetTCPConnection -LocalPort 8010,8011 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique); foreach ($procId in $ids) { Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue }; Get-Process xinxuan_pet,XinxuanPetChar -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue"
echo 已关闭。这个窗口 2 秒后自动消失。
ping -n 3 127.0.0.1 >nul
