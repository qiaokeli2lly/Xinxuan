@echo off
chcp 65001 >nul
title 小轩桌宠一键启动器（3D）
setlocal enabledelayedexpansion

rem ===== 路径全部相对脚本位置，换目录/换机器不用改 =====
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "CORE=%ROOT%\core"
set "PET=%ROOT%\pet_char"
set "SHELL_EXE=%ROOT%\shell\build\windows\x64\runner\Debug\xinxuan_pet.exe"

if not exist "%ROOT%\tmp" mkdir "%ROOT%\tmp"
set "LOG=%ROOT%\tmp\start_pet.log"

> "%LOG%" echo [%DATE% %TIME%] start
>> "%LOG%" echo ROOT=%ROOT%

rem ===== Python：优先项目虚拟环境，其次系统 python =====
set "PYTHON_BIN=%CORE%\.venv\Scripts\python.exe"
if not exist "%PYTHON_BIN%" (
  where python >nul 2>nul && set "PYTHON_BIN=python"
)
>> "%LOG%" echo PYTHON_BIN=%PYTHON_BIN%

rem ===== Flutter：环境变量 ^> PATH ^> 项目父目录常见位置 ^> 旧固定路径 =====
if not defined FLUTTER_BIN (
  where flutter >nul 2>nul && set "FLUTTER_BIN=flutter"
)
if not defined FLUTTER_BIN (
  if exist "%ROOT%\..\flutter\flutter\bin\flutter.bat" set "FLUTTER_BIN=%ROOT%\..\flutter\flutter\bin\flutter.bat"
)
if not defined FLUTTER_BIN (
  if exist "D:\Xinxuan\flutter\flutter\bin\flutter.bat" set "FLUTTER_BIN=D:\Xinxuan\flutter\flutter\bin\flutter.bat"
)
>> "%LOG%" echo FLUTTER_BIN=%FLUTTER_BIN%

echo ========================================
echo   1. 正在启动后端服务 (Port: 8010)...
echo ========================================
powershell -NoProfile -Command "try { Invoke-RestMethod -Uri 'http://127.0.0.1:8010/state/panel' -TimeoutSec 1 | Out-Null; exit 0 } catch { exit 1 }"
if not errorlevel 1 (
  echo 检测到后端已在运行，跳过重复启动。
  >> "%LOG%" echo backend already running, skip
  goto backend_ready
)
if not exist "%PYTHON_BIN%" (
  echo [错误] 找不到 Python，请先创建 core\.venv 或安装 Python。
  >> "%LOG%" echo python not found
  goto char_start
)
powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -FilePath '%PYTHON_BIN%' -ArgumentList '-m','uvicorn','main:app','--host','127.0.0.1','--port','8010' -WorkingDirectory '%CORE%' -WindowStyle Hidden"
>> "%LOG%" echo backend start sent

:backend_ready
echo 等待后端准备就绪...
powershell -NoProfile -Command "$ok=$false; for($i=0;$i -lt 60;$i++){ try { Invoke-RestMethod -Uri 'http://127.0.0.1:8010/state/panel' -TimeoutSec 1 | Out-Null; $ok=$true; break } catch { Start-Sleep -Milliseconds 500 } }; if(-not $ok){ exit 1 }"
if errorlevel 1 (
  echo [警告] 后端未在预期时间内就绪，继续启动角色窗...
  >> "%LOG%" echo backend not ready
)

:char_start
echo ========================================
echo   2. 正在启动 3D 角色窗 (Port: 8011)...
echo ========================================
powershell -NoProfile -Command "try { Invoke-RestMethod -Uri 'http://127.0.0.1:8011/health' -TimeoutSec 1 | Out-Null; exit 0 } catch { exit 1 }"
if not errorlevel 1 (
  echo 检测到角色窗已在运行，跳过重复启动。
  >> "%LOG%" echo pet already running, skip
  goto char_ready
)
if exist "%PET%\dist\XinxuanPetChar\XinxuanPetChar.exe" goto pet_portable
goto pet_npm

:pet_portable
start "" /D "%PET%" "%PET%\dist\XinxuanPetChar\XinxuanPetChar.exe"
>> "%LOG%" echo pet_char portable start sent
goto char_ready

:pet_npm
start "Pet Char 3D" /D "%PET%" cmd /k "npm start"
>> "%LOG%" echo pet_char npm start sent

:char_ready
echo 等待角色窗准备就绪...
powershell -NoProfile -Command "$ok=$false; for($i=0;$i -lt 60;$i++){ try { Invoke-RestMethod -Uri 'http://127.0.0.1:8011/health' -TimeoutSec 1 | Out-Null; $ok=$true; break } catch { Start-Sleep -Milliseconds 500 } }; if(-not $ok){ exit 1 }"
if errorlevel 1 (
  echo [警告] 角色窗未在预期时间内就绪，继续启动聊天壳...
  >> "%LOG%" echo pet_char not ready
)

echo ========================================
echo   3. 正在启动聊天壳...
echo ========================================
powershell -NoProfile -Command "if (Get-Process xinxuan_pet -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"
if not errorlevel 1 (
  echo 检测到聊天壳已在运行，跳过重复启动。
  >> "%LOG%" echo shell already running, skip
  goto shell_done
)
if exist "%SHELL_EXE%" goto shell_built
goto shell_flutter

:shell_built
start "" /D "%ROOT%\shell\build\windows\x64\runner\Debug" "%SHELL_EXE%"
>> "%LOG%" echo chat shell built exe start sent
goto shell_done

:shell_flutter
if not defined FLUTTER_BIN (
  echo [警告] 找不到 Flutter，且没有已构建的 xinxuan_pet.exe。
  echo        请安装 Flutter，或先在 shell 目录执行 flutter build windows。
  >> "%LOG%" echo flutter not found and no built exe
  goto shell_done
)
start "Chat Shell" /D "%ROOT%\shell" cmd /k "%FLUTTER_BIN% run -d windows"
>> "%LOG%" echo flutter start sent

:shell_done
echo ========================================
echo 启动流程结束：后端 8010、角色窗 8011、聊天壳。
echo 关闭请运行 stop_pet.bat 或桌面“关闭小轩桌宠”。
echo 日志：%LOG%
echo ========================================
ping -n 4 127.0.0.1 >nul
exit /b 0
