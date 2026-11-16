param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$config = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '..\config.json') | ConvertFrom-Json
New-Item -ItemType Directory -Path $config.state_root -Force | Out-Null
$state = Join-Path $config.state_root 'olist-panel-connection.json'
try {
    $result = & (Join-Path $PSScriptRoot 'run_olist.ps1') doctor | ConvertFrom-Json
    $status = if ($LASTEXITCODE -eq 0 -and $result.connected -and $result.verified) { 'verified' } else { 'failed' }
} catch { $status = 'failed' }
$entry = @{ status = $status; at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() } | ConvertTo-Json -Compress
$temp = $state + '.' + [guid]::NewGuid() + '.tmp'
[IO.File]::WriteAllText($temp, $entry)
Move-Item -LiteralPath $temp -Destination $state -Force
& (Join-Path $PSScriptRoot 'start_dashboard.ps1') -LocalOnly | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Painel local indisponível.' }
if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:8766/?modo=manual' }
