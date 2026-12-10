@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "LAUNCHER=%~f0"
pwsh -NoProfile -ExecutionPolicy Bypass -Command "$t=Get-Content -LiteralPath 'start-project.bat' -Raw -Encoding UTF8; Invoke-Expression ($t.Substring($t.LastIndexOf('# PS7-START')+11))"
exit /b
# PS7-START
# ============================================================
#  校园学习平台 · 一键启动器（PowerShell 7）
#  双击本 BAT 即可：数据库 -> 后端 -> 前端 -> 打开浏览器
#  注意：本文件名请保持为 start-project.bat（启动器靠它读取自身）
#  停止服务：关闭「后端 API」「前端 Vite」两个独立窗口即可
# ============================================================

$ErrorActionPreference = 'Stop'
$root       = (Get-Location).Path
$backendDir = Join-Path $root 'backend'
$python     = Join-Path $backendDir '.venv\Scripts\python.exe'
$backPort   = 8000
$frontPort  = 5173
$frontUrl   = 'http://localhost:5173/'
$healthUrl  = 'http://127.0.0.1:8000/api/health'

function Test-Port([int]$port) {
  $client = New-Object System.Net.Sockets.TcpClient
  try {
    $iar = $client.BeginConnect('127.0.0.1', $port, $null, $null)
    if ($iar.AsyncWaitHandle.WaitOne(300, $false)) { $client.EndConnect($iar); return $true }
    return $false
  } catch { return $false }
  finally { $client.Close() }
}

Write-Host '============================================================' -ForegroundColor Cyan
Write-Host ' 校园学习平台 · 一键启动器 (PowerShell 7)' -ForegroundColor Cyan
Write-Host '============================================================' -ForegroundColor Cyan
Write-Host " 项目目录: $root"
Write-Host ''

# ---------- 权限检查：启动数据库服务需要管理员 ----------
# 仅在数据库未运行时才需要提权；已在运行则无需打扰用户。
$svcCheck = Get-Service -Name 'MySQL84' -ErrorAction SilentlyContinue
$needDbStart = ($null -eq $svcCheck) -or ($svcCheck.Status -ne 'Running')
if ($needDbStart) {
  $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
  $isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
  if (-not $isAdmin) {
    Write-Host '数据库未运行，启动服务需要管理员权限，正在请求提权...' -ForegroundColor Yellow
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
}

# ---------- 1. 数据库 ----------
Write-Host '[1/4] 数据库 MySQL84 ...' -NoNewline
try {
  $svc = Get-Service -Name 'MySQL84' -ErrorAction Stop
  if ($svc.Status -ne 'Running') {
    Start-Service -Name 'MySQL84' -ErrorAction Stop
    Start-Sleep -Seconds 3
    Write-Host ' 已启动' -ForegroundColor Green
  } else {
    Write-Host ' 已在运行' -ForegroundColor Green
  }
} catch {
  Write-Host ' 启动失败（当前无管理员权限）' -ForegroundColor Yellow
  Write-Host '      请关闭本窗口，右键 start-project.bat →「以管理员身份运行」。' -ForegroundColor Yellow
  Write-Host '      数据库是唯一需要管理员权限的环节；后端/前端无需提权。' -ForegroundColor Yellow
}

# ---------- 2. 后端 ----------
Write-Host "[2/4] 后端 API (:$backPort) ..." -NoNewline
if (Test-Port $backPort) {
  Write-Host ' 端口已占用，复用现有服务' -ForegroundColor Green
} elseif (-not (Test-Path $python)) {
  Write-Host " 未找到 $python，跳过" -ForegroundColor Red
} else {
  Start-Process -FilePath $python `
    -ArgumentList @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port',"$backPort") `
    -WorkingDirectory $backendDir
  Write-Host ' 启动中（独立窗口显示日志）' -ForegroundColor Green
}

# ---------- 3. 前端 ----------
Write-Host "[3/4] 前端 Vite (:$frontPort) ..." -NoNewline
if (Test-Port $frontPort) {
  Write-Host ' 端口已占用，复用现有服务' -ForegroundColor Green
} else {
  Start-Process -FilePath 'pwsh' -ArgumentList @('-NoProfile','-Command','npm run dev') -WorkingDirectory $root
  Write-Host ' 启动中（独立窗口显示日志）' -ForegroundColor Green
}

# ---------- 4. 等待就绪 ----------
Write-Host '[4/4] 等待服务就绪（最多 120 秒）...'
$be = $false
$fe = $false
$deadline = (Get-Date).AddSeconds(120)
while ((Get-Date) -lt $deadline) {
  $be = Test-Port $backPort
  $fe = Test-Port $frontPort
  if ($fe -and $be) { break }
  Start-Sleep -Milliseconds 800
}
Write-Host ("  后端: {0}    前端: {1}" -f $(if ($be) {'OK'} else {'未就绪'}), $(if ($fe) {'OK'} else {'未就绪'}))

# 顺手确认后端健康检查
if ($be) {
  try {
    $h = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 5
    Write-Host "  后端健康检查: $($h.status)  LLM: $($h.llm_provider)" -ForegroundColor DarkGray
  } catch {
    Write-Host '  后端健康检查暂不可达（服务可能仍在初始化）' -ForegroundColor DarkGray
  }
}

# ---------- 打开浏览器 ----------
if ($fe) {
  Write-Host "`n正在打开浏览器: $frontUrl" -ForegroundColor Cyan
  Start-Process $frontUrl
  Write-Host "`n演示账号（登录页可选角色，或手动填入）：" -ForegroundColor DarkGray
  Write-Host '  学生 student@campus.test / 教师 teacher@campus.test / 管理员 admin@campus.test' -ForegroundColor DarkGray
  Write-Host '  统一密码: campus2026' -ForegroundColor DarkGray
} else {
  Write-Host "`n前端未能就绪，请查看「前端 Vite」窗口的日志。" -ForegroundColor Yellow
}

Write-Host "`n提示：后端与前端在各自的独立窗口运行，关闭对应窗口即可停止服务。" -ForegroundColor DarkGray
Write-Host ''
Read-Host '按回车关闭本启动窗口（不会停止已启动的服务）'
