$taskName = "XinxuanPetDailySummary"
$scriptPath = "D:\Xinxuan\xinxuan\scripts\daily_summary.ps1"
schtasks /Create /TN $taskName /TR "powershell.exe -ExecutionPolicy Bypass -File `"$scriptPath`"" /SC DAILY /ST 09:00 /F
Write-Host "已注册计划任务：$taskName（每天 09:00）"
