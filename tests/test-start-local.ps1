# Contract test for Windows PowerShell 5.1 serialization. No real Google or browser calls.
$ErrorActionPreference = 'Stop'
$testRepoRoot = Split-Path -Parent $PSScriptRoot
$testLauncher = Join-Path $testRepoRoot 'scripts\start-local.ps1'
$testStamp = Join-Path $testRepoRoot '.venv\requirements.sha256'
$testStampExisted = Test-Path -LiteralPath $testStamp
$testStampBytes = if ($testStampExisted) { [System.IO.File]::ReadAllBytes($testStamp) } else { $null }
$testBrowserStamp = Join-Path $testRepoRoot '.venv\playwright-chromium.ok'
$testBrowserStampExisted = Test-Path -LiteralPath $testBrowserStamp
$testOriginalLocation = Get-Location
$testClientPath = Join-Path ([System.IO.Path]::GetTempPath()) ('snapsave-launcher-' + [guid]::NewGuid().ToString('N') + '.json')
$testClientText = '{"installed":{"client_id":"unit-client.apps.googleusercontent.com","client_secret":"non-sensitive-test-value","note":"Ti' + [char]0x1EBF + 'ng Viet"}}'
$testVersion = (Select-String -LiteralPath (Join-Path $testRepoRoot 'pyproject.toml') -Pattern '^version = "([^"]+)"' | Select-Object -First 1).Matches[0].Groups[1].Value
$script:importedValue = $null
$script:browserCalls = 0
$script:failImport = $false

function Invoke-RestMethod {
    param([string]$Uri, [string]$Method = 'Get', $Headers, $Body, [string]$ContentType, [int]$TimeoutSec)
    if ($Uri.EndsWith('/healthz')) { return [pscustomobject]@{ ok=$true; version=$testVersion } }
    if ($Uri.EndsWith('/api/state')) { return [pscustomobject]@{ google_login=[pscustomobject]@{ client_configured=$true } } }
    if ($Uri.EndsWith('/api/google/client')) {
        if ($Method -ne 'Post' -or $Headers['X-App-Request'] -ne '1') { throw 'Sai request nhap client' }
        if ($Body -isnot [byte[]]) { throw 'Body phai la UTF-8 bytes' }
        $parsedBody = [System.Text.Encoding]::UTF8.GetString($Body) | ConvertFrom-Json
        if ($parsedBody.value -isnot [string]) { throw 'value phai la chuoi JSON, khong phai object metadata cua file' }
        if ($script:failImport) { throw 'mock-import-failure' }
        $script:importedValue = $parsedBody.value
        return [pscustomobject]@{ saved=$true }
    }
    throw 'Test khong cho phep request ngoai du kien'
}

function Start-Process {
    param([string]$FilePath)
    if ($FilePath -ne 'http://127.0.0.1:8788/#google=login') { throw 'Sai trang dang nhap' }
    $script:browserCalls++
}

try {
    (Get-FileHash -LiteralPath (Join-Path $testRepoRoot 'requirements.txt') -Algorithm SHA256).Hash |
        Set-Content -LiteralPath $testStamp -Encoding Ascii
    # Skip the one-time Chromium download in this contract test.
    Set-Content -LiteralPath $testBrowserStamp -Value 'ok' -Encoding Ascii
    [System.IO.File]::WriteAllText($testClientPath, $testClientText, [System.Text.Encoding]::UTF8)
    . $testLauncher -GoogleClientFile $testClientPath -ConsumeClientFile
    if ($script:importedValue -cne $testClientText) { throw 'Noi dung UTF-8 khong duoc giu nguyen' }
    if (Test-Path -LiteralPath $testClientPath) { throw 'Chua don file thiet lap sau khi luu thanh cong' }
    if ($script:browserCalls -ne 1) { throw 'Chua mo trang dang nhap' }

    [System.IO.File]::WriteAllText($testClientPath, $testClientText, [System.Text.Encoding]::UTF8)
    $script:failImport = $true
    try {
        . $testLauncher -GoogleClientFile $testClientPath -ConsumeClientFile
        throw 'Launcher khong dung khi luu client that bai'
    } catch {
        if ($_.Exception.Message -ne 'mock-import-failure') { throw }
    }
    if (-not (Test-Path -LiteralPath $testClientPath)) { throw 'Khong duoc xoa file khi nhap client that bai' }
    if ($script:browserCalls -ne 1) { throw 'Khong duoc mo Google khi nhap client that bai' }

    Remove-Item -LiteralPath $testClientPath
    . $testLauncher -GoogleClientFile $testClientPath -ConsumeClientFile
    if ($script:browserCalls -ne 2) { throw 'Khong dung lai duoc client da luu' }
    Write-Host 'Kiem thu launcher Windows: dat (UTF-8, luu thanh cong, luu that bai, dung lai cau hinh).'
} finally {
    if (Test-Path -LiteralPath $testClientPath) { Remove-Item -LiteralPath $testClientPath }
    if ($testStampExisted) { [System.IO.File]::WriteAllBytes($testStamp, $testStampBytes) }
    elseif (Test-Path -LiteralPath $testStamp) { Remove-Item -LiteralPath $testStamp }
    if (-not $testBrowserStampExisted -and (Test-Path -LiteralPath $testBrowserStamp)) { Remove-Item -LiteralPath $testBrowserStamp }
    Set-Location -LiteralPath $testOriginalLocation.Path
}
