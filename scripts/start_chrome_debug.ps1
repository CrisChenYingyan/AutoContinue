# start_chrome_debug.ps1 - 改进版
# 以远程调试端口启动 Chrome,供 monitor.py 通过 CDP 接管。
# 用法:右键“使用 PowerShell 运行”,或在终端执行 .\start_chrome_debug.ps1
# 启动后在该 Chrome 窗口里登录 Claude.ai 并保持打开。
#
# 双击运行若闪退:多半是执行策略限制。可改用:
#   powershell -ExecutionPolicy Bypass -File "<本文件完整路径>"

param(
    [int]$Port = 9222,
    # 用独立的调试专用 profile,避免和你日常 Chrome 冲突;首次需在其中登录一次 Claude。
    [string]$UserDataDir = "$env:USERPROFILE\.claude\auto_continue\chrome-profile",
    [string]$StartUrl = "https://claude.ai"
)

# 任何未捕获错误也停下来让用户看到信息,而不是闪退
trap {
    Write-Host ""
    Write-Host "发生未预期的错误: $_" -ForegroundColor Red
    Read-Host "按 Enter 键退出"
    exit 1
}

$chrome = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if (-not $chrome) {
    Write-Host "未找到 chrome.exe,请确认已安装 Google Chrome。" -ForegroundColor Red
    Write-Host "常见安装路径:C:\Program Files\Google\Chrome\Application\chrome.exe"
    Read-Host "按 Enter 键退出"
    exit 1
}

if (-not (Test-Path $UserDataDir)) {
    New-Item -ItemType Directory -Force -Path $UserDataDir | Out-Null
    Write-Host "已创建新的 Chrome profile 文件夹: $UserDataDir"
}

Write-Host "找到 Chrome: $chrome" -ForegroundColor Green
Write-Host "启动 Chrome (调试端口 $Port,profile: $UserDataDir)..." -ForegroundColor Cyan

# 用 Start-Process 启动 GUI 程序:立即返回、不阻塞本窗口
$chromeArgs = @(
    "--remote-debugging-port=$Port",
    "--user-data-dir=$UserDataDir",
    "--no-first-run",
    "--no-default-browser-check",
    $StartUrl
)

try {
    Start-Process -FilePath $chrome -ArgumentList $chromeArgs -ErrorAction Stop
}
catch {
    Write-Host "启动 Chrome 失败: $_" -ForegroundColor Red
    Write-Host "提示:若该 profile 的 Chrome 已在运行,请先全部关闭后重试。" -ForegroundColor Yellow
    Read-Host "按 Enter 键退出"
    exit 1
}

# 健康检查:确认调试端口真的起来了(全新 profile 首次启动较慢,最多等约 30 秒)
$debugUrl = "http://localhost:$Port/json/version"
$ok = $false
foreach ($i in 1..60) {
    Start-Sleep -Milliseconds 500
    try {
        $resp = Invoke-WebRequest -Uri $debugUrl -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
        if ($resp.StatusCode -eq 200) { $ok = $true; break }
    }
    catch {
        # 端口还没起来,继续等
    }
}

Write-Host ""
if ($ok) {
    Write-Host "Chrome 启动成功,调试端口 $Port 已就绪。" -ForegroundColor Green
    Write-Host "monitor.py 可通过 $debugUrl 接管。" -ForegroundColor Green
    Write-Host "请在打开的 Chrome 中登录 Claude.ai 并保持其打开。" -ForegroundColor Yellow
}
else {
    Write-Host "Chrome 已启动,但 $debugUrl 在 30 秒内未响应。" -ForegroundColor Yellow
    Write-Host "可能原因:该 profile 的 Chrome 已在运行(请全部关闭后重试),或被安全软件拦截。" -ForegroundColor Yellow
}

Read-Host "按 Enter 键退出"
