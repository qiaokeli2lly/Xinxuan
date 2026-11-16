@echo off
chcp 65001 >nul
title 小轩桌宠一键启动器

echo ========================================
echo   1. 正在启动后端服务 (Port: 8010)...
echo ========================================
start "Pet Backend" cmd /k "cd /d D:\Xinxuan\xinxuan\core && .venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8010"

echo 等待后端准备就绪...
timeout /t 2 >nul

echo ========================================
echo   2. 正在启动 Live2D 资源服务器 (Port: 8080)...
echo ========================================
start "Live2D Assets Server" cmd /k "cd /d D:\Xinxuan\xinxuan\shell\assets\live2d && python -m http.server 8080 --bind 127.0.0.1"

echo 等待资源服务器准备就绪...
timeout /t 2 >nul

echo ========================================
echo   3. 正在启动前端桌宠 (Flutter)...
echo ========================================
start "Pet Frontend" cmd /k "cd /d D:\Xinxuan\xinxuan\shell && flutter run -d windows"

echo ========================================
echo 启动指令已发送！不要关闭弹出的三个黑窗口！
echo 你可以关闭当前这个小窗口了。
timeout /t 5 >nul
exit