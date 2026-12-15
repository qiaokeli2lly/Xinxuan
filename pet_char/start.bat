@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist "node_modules\electron\dist\electron.exe" (
  echo [ERROR] Electron 二进制不存在。
  echo 先执行：
  echo   npm install
  echo   set ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/
  echo   node node_modules\electron\install.js
  pause
  exit /b 1
)

npm start
