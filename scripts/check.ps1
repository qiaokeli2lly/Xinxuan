# 心玄提交前自检：Python 编译 + 自测脚本 + Electron 主进程语法 + Flutter 静态分析。
# 用法：在项目根目录执行  powershell -ExecutionPolicy Bypass -File scripts\check.ps1
#       加 -SkipFlutter 可跳过较慢的 flutter analyze。
#       加 -SkipTests   可跳过 core\tests 下的自测脚本。
param(
  [switch]$SkipFlutter,
  [switch]$SkipTests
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

# 2) 静态导入守卫：悬空导入 / 相对导入 / 分层越界（秒级，能抓到懒加载里的坏导入）
Write-Step 'Python 导入守卫'
& $py (Join-Path $root 'scripts\check_imports.py')
if ($LASTEXITCODE -ne 0) { Write-Host '导入检查未通过' -ForegroundColor Red; $failed = 1 }
else { Write-Host '导入 OK' -ForegroundColor Green }

# 3) 自测脚本：core\tests\test_*.py 逐个直接运行（它们是脚本，不是 pytest 函数）
if (-not $SkipTests) {
  Write-Step 'Python 自测脚本'
  $env:PYTHONIOENCODING = 'utf-8'
  # 自测会把诊断 JSON 打到 stderr，那是正常输出；这里不能让 stderr 触发 Stop。
  $prevEAP = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  $testDir = Join-Path $root 'core\tests'
  $tests = @()
  if (Test-Path $testDir) {
    $tests = Get-ChildItem -LiteralPath $testDir -Filter 'test_*.py' | Sort-Object Name
  }
  if ($tests.Count -eq 0) {
    Write-Host '没有找到自测脚本' -ForegroundColor Yellow
  }
  foreach ($t in $tests) {
    $out = & $py $t.FullName 2>&1
    $code = $LASTEXITCODE
    $tail = ($out | Select-Object -Last 1)
    if ($code -eq 0) {
      Write-Host ("PASS  {0,-32} {1}" -f $t.Name, $tail) -ForegroundColor Green
    }
    else {
      Write-Host ("FAIL  {0,-32} exit={1}" -f $t.Name, $code) -ForegroundColor Red
      $out | Select-Object -Last 15 | ForEach-Object { Write-Host "      $_" }
      $failed = 1
    }
  }
  $ErrorActionPreference = $prevEAP
}

# 3) Electron 主进程 CommonJS 语法（renderer 由 esbuild 打包，不做 node --check）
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

# 4) Flutter analyze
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
