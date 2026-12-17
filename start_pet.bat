@echo off
chcp 936 >nul
title 打开玄宝桌宠
setlocal enabledelayedexpansion

rem ===== 路径全部相对脚本位置，换目录/换机器不用改 =====
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "CORE=%ROOT%\core"
set "PET=%ROOT%\pet_char"
set "SHELL_EXE=%ROOT%\shell\build\windows\x64\runner\Debug\xinxuan_pet.exe"
set "ERR="

if not exist "%ROOT%\tmp" mkdir "%ROOT%\tmp"
set "LOG=%ROOT%\tmp\start_pet.log"
> "%LOG%" echo [%DATE% %TIME%] start
>> "%LOG%" echo ROOT=%ROOT%

rem ===== Python：优先项目虚拟环境，其次系统 python =====
set "PYTHON_BIN=%CORE%\.venv\Scripts\python.exe"
if exist "%PYTHON_BIN%" goto python_ready
where python >nul 2>nul && set "PYTHON_BIN=python"
:python_ready
>> "%LOG%" echo PYTHON_BIN=%PYTHON_BIN%

rem ===== Flutter：PATH > 项目父目录常见位置 > 旧固定路径 =====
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
echo   1. 后端服务 (Port 8010)
echo ========================================
powershell -NoProfile -Command "try { Invoke-RestMethod -Uri 'http://127.0.0.1:8010/state/panel' -TimeoutSec 1 | Out-Null; exit 0 } catch { exit 1 }"
if not errorlevel 1 (
  echo [跳过] 后端已在运行
  >> "%LOG%" echo backend already running
  goto backend_ready
)
if not exist "%PYTHON_BIN%" if /I not "%PYTHON_BIN%"=="python" (
  echo [错误] 找不到 Python，请先创建 core\.venv 或安装 Python。
  set "ERR=1"
  goto char_start
)
powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -FilePath '%PYTHON_BIN%' -ArgumentList '-m','uvicorn','main:app','--host','127.0.0.1','--port','8010' -WorkingDirectory '%CORE%' -WindowStyle Hidden"
>> "%LOG%" echo backend start sent
echo [启动] 正在拉起后端...

:backend_ready
powershell -NoProfile -Command "$ok=$false; for($i=0;$i -lt 60;$i++){ try { Invoke-RestMethod -Uri 'http://127.0.0.1:8010/state/panel' -TimeoutSec 1 | Out-Null; $ok=$true; break } catch { Start-Sleep -Milliseconds 500 } }; if(-not $ok){ exit 1 }"
if errorlevel 1 (
  echo [警告] 后端未在预期时间内就绪
  >> "%LOG%" echo backend not ready
  set "ERR=1"
)

:char_start
echo ========================================
echo   2. 3D 角色窗 (Port 8011)
echo ========================================
rem 0=已运行且可见  1=没运行  2=在运行但窗口被隐藏
powershell -NoProfile -Command "try { $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8011/health' -TimeoutSec 1; if ($h.visible -eq $false) { exit 2 } else { exit 0 } } catch { exit 1 }"
set "PET_STATE=!errorlevel!"

if "!PET_STATE!"=="0" (
  echo [跳过] 角色窗已在运行
  >> "%LOG%" echo pet already running and visible
  goto char_ready
)

if "!PET_STATE!"=="1" goto pet_launch

rem --- 在运行但看不见：先请它自己显示，旧版本没有该接口则重启 ---
echo [修复] 角色窗在后台隐藏，正在重新显示...
>> "%LOG%" echo pet hidden, try show
powershell -NoProfile -Command "try { Invoke-RestMethod -Method POST -Uri 'http://127.0.0.1:8011/window/show' -TimeoutSec 2 | Out-Null } catch { exit 1 }"
powershell -NoProfile -Command "try { $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8011/health' -TimeoutSec 2; if ($h.visible -eq $true) { exit 0 } else { exit 1 } } catch { exit 1 }"
if not errorlevel 1 (
  echo [完成] 角色窗已显示
  >> "%LOG%" echo pet shown by endpoint
  goto char_ready
)
echo [修复] 该版本不支持远程显示，改为重启角色窗...
>> "%LOG%" echo restart hidden pet
powershell -NoProfile -Command "$ids=@(Get-NetTCPConnection -LocalPort 8011 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique); foreach($pid in $ids){ Stop-Process -Id $pid -Force -ErrorAction SilentlyContinue }; Get-Process XinxuanPetChar -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue"
ping -n 3 127.0.0.1 >nul

:pet_launch
if exist "%PET%\dist\XinxuanPetChar\XinxuanPetChar.exe" goto pet_portable
goto pet_npm

:pet_portable
start "" /D "%PET%" "%PET%\dist\XinxuanPetChar\XinxuanPetChar.exe"
>> "%LOG%" echo pet_char portable start sent
echo [启动] 正在拉起角色窗...
goto char_ready

:pet_npm
start "Pet Char 3D" /D "%PET%" cmd /k "npm start"
>> "%LOG%" echo pet_char npm start sent
echo [启动] 正在用 npm start 拉起角色窗...

:char_ready
powershell -NoProfile -Command "$ok=$false; for($i=0;$i -lt 60;$i++){ try { Invoke-RestMethod -Uri 'http://127.0.0.1:8011/health' -TimeoutSec 1 | Out-Null; $ok=$true; break } catch { Start-Sleep -Milliseconds 500 } }; if(-not $ok){ exit 1 }"
if errorlevel 1 (
  echo [警告] 角色窗未在预期时间内就绪
  >> "%LOG%" echo pet_char not ready
  set "ERR=1"
)

echo ========================================
echo   3. 聊天壳
echo ========================================
powershell -NoProfile -Command "if (Get-Process xinxuan_pet -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"
if not errorlevel 1 (
  echo [跳过] 聊天壳已在运行
  >> "%LOG%" echo shell already running
  goto shell_done
)
if exist "%SHELL_EXE%" goto shell_built
goto shell_flutter

:shell_built
start "" /D "%ROOT%\shell\build\windows\x64\runner\Debug" "%SHELL_EXE%"
>> "%LOG%" echo chat shell built exe start sent
echo [启动] 正在拉起聊天壳...
goto shell_done

:shell_flutter
if not defined FLUTTER_BIN (
  echo [警告] 找不到 Flutter，且没有已构建的 xinxuan_pet.exe。
  >> "%LOG%" echo flutter not found and no built exe
  set "ERR=1"
  goto shell_done
)
start "Chat Shell" /D "%ROOT%\shell" cmd /k "%FLUTTER_BIN% run -d windows"
>> "%LOG%" echo flutter start sent
echo [启动] 正在用 flutter run 拉起聊天壳...

:shell_done
echo ========================================
if defined ERR (
  echo 启动过程中有步骤未成功，请查看日志：
  echo   %LOG%
  echo.
  pause
) else (
  echo 玄宝已就绪（后端 8010 / 角色窗 8011 / 聊天壳）
  echo 关闭请用桌面“关闭玄宝桌宠”。
  ping -n 3 127.0.0.1 >nul
)
exit /b 0
