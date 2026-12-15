param([string]$GoogleClientFile = '', [switch]$ConsumeClientFile)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $repoRoot
$pythonPath = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3.14 -m venv .venv
    } else {
        & python -m venv .venv
    }
    if ($LASTEXITCODE -ne 0) { throw 'Can cai Python 3.14 truoc khi chay.' }
}
& $pythonPath -c "import sys; assert sys.version_info[:2] == (3,14), 'Can Python 3.14'"
if ($LASTEXITCODE -ne 0) { throw 'Can Python 3.14.' }
$requirementsPath = Join-Path $repoRoot 'requirements.txt'
$requirementsHash = (Get-FileHash -LiteralPath $requirementsPath -Algorithm SHA256).Hash
$stampPath = Join-Path $repoRoot '.venv\requirements.sha256'
if (-not (Test-Path -LiteralPath $stampPath) -or (Get-Content -LiteralPath $stampPath -Raw).Trim() -ne $requirementsHash) {
    & $pythonPath -m pip install --disable-pip-version-check --no-cache-dir -r $requirementsPath
    if ($LASTEXITCODE -ne 0) { throw 'Cai dependencies that bai. Kiem tra ket noi Internet.' }
    Set-Content -LiteralPath $stampPath -Value $requirementsHash -Encoding Ascii
}
$dataPath = Join-Path $repoRoot 'data'
New-Item -ItemType Directory -Path $dataPath -Force | Out-Null
# ChatGPT tu dong uu tien Google Chrome da cai; Chromium cua Playwright la phuong an du phong.
$browserStamp = Join-Path $repoRoot '.venv\playwright-chromium.ok'
if (-not (Test-Path -LiteralPath $browserStamp)) {
    & $pythonPath -m playwright install chromium
    if ($LASTEXITCODE -eq 0) { Set-Content -LiteralPath $browserStamp -Value 'ok' -Encoding Ascii }
    else { Write-Warning 'Chua tai duoc Chromium cho Playwright; che do ChatGPT tu dong se dung Google Chrome neu co.' }
}
$dashboardUrl = 'http://127.0.0.1:8788'
$running = $false
$expectedVersion = ''
$versionMatch = Select-String -LiteralPath (Join-Path $repoRoot 'pyproject.toml') -Pattern '^version = "([^"]+)"' | Select-Object -First 1
if ($versionMatch) { $expectedVersion = $versionMatch.Matches[0].Groups[1].Value }
try {
    $health = Invoke-RestMethod -Uri ($dashboardUrl + '/healthz') -TimeoutSec 2
    $running = $health.ok -eq $true
} catch {}
if ($running -and $expectedVersion -and $health.version -ne $expectedVersion) {
    # A server from an older copy of the code is still running; stop it so the new code loads.
    Write-Host ('Dang tat ban cu ' + $health.version + ' de chay ban ' + $expectedVersion)
    try {
        Get-NetTCPConnection -LocalPort 8788 -State Listen -ErrorAction Stop |
            ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
    } catch {}
    Start-Sleep -Seconds 2
    $running = $false
}
if (-not $running) {
    $logId = Get-Date -Format 'yyyyMMdd-HHmmss'
    $serverProcess = Start-Process -FilePath $pythonPath -WindowStyle Hidden -WorkingDirectory $repoRoot `
        -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8788','--no-access-log' `
        -RedirectStandardOutput (Join-Path $dataPath ($logId + '.out.log')) `
        -RedirectStandardError (Join-Path $dataPath ($logId + '.err.log')) -PassThru
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        Start-Sleep -Milliseconds 500
        try {
            $health = Invoke-RestMethod -Uri ($dashboardUrl + '/healthz') -TimeoutSec 2
            if ($health.ok -eq $true) { $running = $true; break }
        } catch {}
        if ($serverProcess.HasExited) { break }
    }
    if (-not $running) { throw ('Khong khoi dong duoc dashboard. Xem log trong ' + $dataPath) }
}
$landingUrl = $dashboardUrl
if ($GoogleClientFile) {
    if ([Version]$health.version -lt [Version]'0.3.0') { throw 'Ung dung cu dang chay. Dong phien cu roi mo lai.' }
    if (Test-Path -LiteralPath $GoogleClientFile -PathType Leaf) {
        # Windows PowerShell 5.1 adds file metadata to Get-Content strings, which
        # ConvertTo-Json serializes as an object. Read a plain .NET string.
        $clientJson = [System.IO.File]::ReadAllText((Resolve-Path -LiteralPath $GoogleClientFile).ProviderPath, [System.Text.Encoding]::UTF8)
        $importBody = @{ value = $clientJson } | ConvertTo-Json -Compress
        Invoke-RestMethod -Uri ($dashboardUrl + '/api/google/client') -Method Post `
            -ContentType 'application/json; charset=utf-8' -Headers @{ 'X-App-Request' = '1' } `
            -Body ([System.Text.Encoding]::UTF8.GetBytes($importBody)) -TimeoutSec 15 | Out-Null
        $clientJson = $null
        $importBody = $null
        if ($ConsumeClientFile) { Remove-Item -LiteralPath $GoogleClientFile -ErrorAction Stop }
    } else {
        $googleState = Invoke-RestMethod -Uri ($dashboardUrl + '/api/state') -TimeoutSec 5
        if (-not $googleState.google_login.client_configured) { throw 'Chua co cau hinh Google. Chon file JSON trong dashboard.' }
    }
    $landingUrl += '/#google=login'
}
Start-Process -FilePath $landingUrl
Write-Host ('Da mo ' + $dashboardUrl + '. Du lieu local nam trong ' + $dataPath)
