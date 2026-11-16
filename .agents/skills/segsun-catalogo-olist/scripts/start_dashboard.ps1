param([switch]$LocalOnly)
$ErrorActionPreference = 'Stop'
$configPath = Join-Path $PSScriptRoot '..\config.json'
$configuration = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
function Start-CloudBridge {
    if ($LocalOnly) { return }
    try { & (Join-Path $PSScriptRoot 'start_cloud_sync.ps1') }
    catch { Write-Warning 'Painel local disponível; a ponte da nuvem precisa de conferência da configuração protegida.' }
}
$panelUrl = 'http://127.0.0.1:8766'
$existing = $null
try { $existing = Invoke-RestMethod -Uri ($panelUrl + '/api/state') -TimeoutSec 2 } catch { }
if ($null -ne $existing) {
    if ($null -eq $existing.csrf_token -or $null -eq $existing.roles) { throw 'A porta 8766 está ocupada por outro serviço; não foi alterado.' }
    Start-CloudBridge
    Write-Output $panelUrl
    exit 0
}
$stateDirectory = $configuration.state_root
New-Item -ItemType Directory -Path $stateDirectory -Force | Out-Null
$arguments = @('-u', ('"' + (Join-Path $PSScriptRoot 'dashboard_server.py') + '"'), '--config', ('"' + $configPath + '"'), '--port', '8766')
$process = Start-Process -FilePath $configuration.python -ArgumentList $arguments -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $stateDirectory 'dashboard.stdout.log') -RedirectStandardError (Join-Path $stateDirectory 'dashboard.stderr.log')
$process.Id | Set-Content -LiteralPath (Join-Path $stateDirectory 'dashboard.pid') -Encoding ascii
for ($attempt=0; $attempt -lt 30; $attempt++) {
    Start-Sleep -Milliseconds 200
    try {
        $result = Invoke-RestMethod -Uri ($panelUrl + '/api/state') -TimeoutSec 2
        if ($null -ne $result.csrf_token -and $null -ne $result.roles) { Start-CloudBridge; Write-Output $panelUrl; exit 0 }
    } catch { }
    if ($process.HasExited) { throw 'O painel não iniciou; consultar dashboard.stderr.log.' }
}
throw 'O painel ainda não respondeu; consultar os logs locais.'
