# 心轩提交前自检：Python 编译 + Electron 主进程语法 + Flutter 静态分析。
# 用法：在项目根目录执行  powershell -ExecutionPolicy Bypass -File scripts\check.ps1
#       加 -SkipFlutter 可跳过较慢的 flutter analyze。
param(
  [switch]$SkipFlutter
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$py = Join-Path $root 'core\.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }

$failed = 0

function Write-Step($msg) {
  Write-Host "`n==== $msg ====" -ForegroundColor Cyan
}

# 1) Python：编译 core 下全部源码（排除 .venv）
Write-Step 'Python compileall'
& $py -m compileall -q (Join-Path $root 'core') -x '[\\/]\.venv[\\/]'
if ($LASTEXITCODE -ne 0) { Write-Host 'Python 编译失败' -ForegroundColor Red; $failed = 1 }
else { Write-Host 'Python OK' -ForegroundColor Green }

# 2) Electron 主进程 CommonJS 语法（renderer 由 esbuild 打包，不做 node --check）
Write-Step 'Node syntax check'
$nodeFiles = @(
  'pet_char\main.js',
  'pet_char\model-library.js',
  'pet_char\preload.js',
  'pet_char\scripts\pack-portable.js'
)
foreach ($rel in $nodeFiles) {
  $f = Join-Path $root $rel
  if (Test-Path $f) {
    node --check $f
    if ($LASTEXITCODE -ne 0) { Write-Host "JS 语法失败: $rel" -ForegroundColor Red; $failed = 1 }
  }
}
if ($failed -eq 0) { Write-Host 'Node OK' -ForegroundColor Green }

# 3) Flutter analyze
if (-not $SkipFlutter) {
  Write-Step 'Flutter analyze'
  $flutter = $env:FLUTTER_BIN
  if (-not $flutter) {
    $cmd = Get-Command flutter -ErrorAction SilentlyContinue
    if ($cmd) { $flutter = 'flutter' }
    elseif (Test-Path 'D:\Xinxuan\flutter\flutter\bin\flutter.bat') {
      $flutter = 'D:\Xinxuan\flutter\flutter\bin\flutter.bat'
    }
  }
  if ($flutter) {
    Push-Location (Join-Path $root 'shell')
    try {
      & $flutter analyze
      if ($LASTEXITCODE -ne 0) { Write-Host 'Flutter analyze 有问题' -ForegroundColor Red; $failed = 1 }
      else { Write-Host 'Flutter OK' -ForegroundColor Green }
    }
    finally { Pop-Location }
  }
  else {
    Write-Host '未找到 Flutter，跳过（设置 FLUTTER_BIN 或加入 PATH）' -ForegroundColor Yellow
  }
}

Write-Host ''
if ($failed -ne 0) {
  Write-Host '自检未通过，请先修复上述问题。' -ForegroundColor Red
  exit 1
}
Write-Host '全部自检通过。' -ForegroundColor Green
