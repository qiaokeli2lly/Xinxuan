# 关闭玄宝桌宠：按端口结束占用进程，再清理残留的聊天壳/角色窗进程。
# 由 stop_pet.bat 调用，也可单独运行：powershell -File stop_pet.ps1
$ErrorActionPreference = 'SilentlyContinue'

$closed = New-Object System.Collections.Generic.List[string]

$ports = @(Get-NetTCPConnection -LocalPort 8010, 8011 -State Listen |
  Select-Object -ExpandProperty OwningProcess -Unique)
foreach ($procId in $ports) {
  $proc = Get-Process -Id $procId
  if ($proc) {
    $closed.Add($proc.ProcessName)
    Stop-Process -Id $procId -Force
  }
}

foreach ($name in @('xinxuan_pet', 'XinxuanPetChar')) {
  $procs = Get-Process $name
  if ($procs) {
    $closed.Add($name)
    $procs | Stop-Process -Force
  }
}

Start-Sleep -Milliseconds 900

$left = @()
foreach ($port in 8010, 8011) {
  if (Get-NetTCPConnection -LocalPort $port -State Listen) { $left += $port }
}

if ($closed.Count -gt 0) {
  Write-Host ("已结束: " + (($closed | Select-Object -Unique) -join ', '))
} else {
  Write-Host '没有发现正在运行的玄宝进程'
}

if ($left.Count -gt 0) {
  Write-Host ("端口仍被占用: " + ($left -join ', '))
  exit 1
}
exit 0
