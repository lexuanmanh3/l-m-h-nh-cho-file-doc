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
$dashboardUrl = 'http://127.0.0.1:8788'
$running = $false
try {
    $health = Invoke-RestMethod -Uri ($dashboardUrl + '/healthz') -TimeoutSec 2
    $running = $health.ok -eq $true
} catch {}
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
Start-Process -FilePath $dashboardUrl
Write-Host ('Da mo ' + $dashboardUrl + '. Du lieu local nam trong ' + $dataPath)
