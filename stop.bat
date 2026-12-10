@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "LAUNCHER=%~f0"
pwsh -NoProfile -ExecutionPolicy Bypass -Command "$t=Get-Content -LiteralPath 'stop.bat' -Raw -Encoding UTF8; Invoke-Expression ($t.Substring($t.LastIndexOf('# PS7-START')+11))"
exit /b
# PS7-START
# ============================================================
#  校园学习平台 · 一键停止器（PowerShell 7）
#  双击本 BAT 即可：停止前端 -> 后端 -> 数据库 MySQL84
#  注意：本文件名请保持为 stop.bat（启动器靠它读取自身）
#  停止数据库需要管理员权限，脚本会自动请求提权（弹 UAC）
# ============================================================

$ErrorActionPreference = 'Continue'
$root = (Get-Location).Path

# ---------- 权限检查：停止服务需要管理员 ----------
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
$isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
  Write-Host '停止数据库服务需要管理员权限，正在请求提权...' -ForegroundColor Yellow
  Write-Host '如弹出「用户账户控制」提示，请点击「是」。' -ForegroundColor Yellow
  try {
    Start-Process -FilePath $env:LAUNCHER -Verb RunAs -ErrorAction Stop
    Write-Host '已在提权窗口继续执行，本窗口即将关闭。' -ForegroundColor DarkGray
  } catch {
    Write-Host "提权失败：$($_.Exception.Message)" -ForegroundColor Red
    Write-Host '请右键本 BAT →「以管理员身份运行」。' -ForegroundColor Red
    Read-Host '按回车关闭'
  }
  Start-Sleep -Seconds 2
  exit 0
}

Write-Host '============================================================' -ForegroundColor Cyan
Write-Host ' 校园学习平台 · 一键停止器 (PowerShell 7)' -ForegroundColor Cyan
Write-Host '============================================================' -ForegroundColor Cyan
Write-Host " 项目目录: $root"
Write-Host ''

# ---------- 收集前后端进程 ----------
# 以端口 PID 为主，命令行关键词为辅（uvicorn / vite / npm run dev）
$procIds = @()
foreach ($port in 8000, 5173) {
  Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
    ForEach-Object { $procIds += $_.OwningProcess }
}
Get-CimInstance Win32_Process | Where-Object {
  $_.CommandLine -and $_.ProcessId -ne $PID -and (
    $_.CommandLine -match 'uvicorn app\.main:app' -or
    ($_.CommandLine -match 'vite' -and $_.CommandLine -match [regex]::Escape($root)) -or
    ($_.CommandLine -match 'npm run dev' -and $_.CommandLine -match [regex]::Escape($root))
  )
} | ForEach-Object { $procIds += $_.ProcessId }
$procIds = $procIds | Sort-Object -Unique

# ---------- 1. 停止前端与后端 ----------
Write-Host '[1/2] 停止前端与后端进程 ...'
if ($procIds.Count -eq 0) {
  Write-Host ' 未发现运行中的前端/后端进程' -ForegroundColor DarkGray
} else {
  foreach ($id in $procIds) {
    $p = Get-Process -Id $id -ErrorAction SilentlyContinue
    if ($p) {
      Write-Host "  停止 $($p.ProcessName) (PID $id)"
      Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
    }
  }
}

# ---------- 2. 停止数据库 ----------
Write-Host '[2/2] 停止数据库 MySQL84 ...'
$svc = Get-Service -Name 'MySQL84' -ErrorAction SilentlyContinue
if ($null -eq $svc) {
  Write-Host ' 未找到 MySQL84 服务' -ForegroundColor Yellow
} elseif ($svc.Status -eq 'Stopped') {
  Write-Host ' 已处于停止状态' -ForegroundColor DarkGray
} else {
  try {
    Stop-Service -Name 'MySQL84' -Force -ErrorAction Stop
    Write-Host ' 已停止' -ForegroundColor Green
  } catch {
    Write-Host " 停止失败：$($_.Exception.Message)" -ForegroundColor Red
  }
}

# ---------- 复核 ----------
Write-Host ''
Write-Host '--- 复核 ---'
foreach ($port in 8000, 5173) {
  $r = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
  Write-Host ("  端口 {0}: {1}" -f $port, $(if ($r) { '仍在监听' } else { '已释放' }))
}
$s = Get-Service -Name 'MySQL84' -ErrorAction SilentlyContinue
$dbStopped = ($null -eq $s) -or ($s.Status -eq 'Stopped')
Write-Host ("  数据库: {0}" -f $(if ($s) { $s.Status } else { '未找到服务' }))
Write-Host ''
$anyPort = $false
foreach ($port in 8000, 5173) {
  if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { $anyPort = $true }
}
if (-not $anyPort -and $dbStopped) {
  Write-Host '项目活动已全部停止（前后端 + 数据库）。' -ForegroundColor Cyan
} else {
  Write-Host '部分服务仍在运行，请按上方复核结果处理。' -ForegroundColor Yellow
}
Write-Host '再次启动：双击 start-project.bat（若数据库已停，需右键「以管理员身份运行」）。' -ForegroundColor DarkGray
Write-Host ''
Read-Host '按回车关闭本窗口'
