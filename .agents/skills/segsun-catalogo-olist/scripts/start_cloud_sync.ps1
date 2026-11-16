param([switch]$Once)
$ErrorActionPreference = 'Stop'
$configPath = Join-Path $PSScriptRoot '..\config.json'
$configuration = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
if ($null -eq $configuration.cloud_sync -or $configuration.cloud_sync.enabled -ne $true) { exit 0 }
$stateDirectory = $configuration.state_root
New-Item -ItemType Directory -Path $stateDirectory -Force | Out-Null
$pidPath = Join-Path $stateDirectory 'cloud-sync.pid'
if (-not $Once -and (Test-Path -LiteralPath $pidPath)) {
    $existingProcessId = 0
    if ([int]::TryParse((Get-Content -LiteralPath $pidPath -Raw).Trim(), [ref]$existingProcessId)) {
        $existingProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $existingProcessId" -ErrorAction SilentlyContinue
        if ($null -ne $existingProcess -and $existingProcess.CommandLine -like '*segsun-catalogo-olist*cloud_sync.py*') { exit 0 }
    }
}
$credentialPath = $configuration.cloud_sync.credential_file
if (-not $credentialPath -or -not (Test-Path -LiteralPath $credentialPath)) { throw 'Ponte sem credencial de sincronização protegida; não foi iniciada.' }
$encryptedValue = (Get-Content -LiteralPath $credentialPath -Raw).Trim()
$secureValue = ConvertTo-SecureString -String $encryptedValue
$pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureValue)
$previousValue = $env:SEGSUN_DASHBOARD_SYNC_TOKEN
$previousEncoding = $env:PYTHONIOENCODING
try {
    $env:SEGSUN_DASHBOARD_SYNC_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    $env:PYTHONIOENCODING = 'utf-8'
    $scriptPath = Join-Path $PSScriptRoot 'cloud_sync.py'
    if ($Once) {
        & $configuration.python $scriptPath --config $configPath --once
        if ($LASTEXITCODE -ne 0) { throw 'A execução pontual da ponte falhou.' }
    } else {
        $arguments = @('-u', ('"' + $scriptPath + '"'), '--config', ('"' + $configPath + '"'), '--loop')
        $process = Start-Process -FilePath $configuration.python -ArgumentList $arguments -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $stateDirectory 'cloud-sync.stdout.log') -RedirectStandardError (Join-Path $stateDirectory 'cloud-sync.stderr.log')
        $process.Id | Set-Content -LiteralPath $pidPath -Encoding ascii
    }
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    $env:SEGSUN_DASHBOARD_SYNC_TOKEN = $previousValue
    $env:PYTHONIOENCODING = $previousEncoding
    $secureValue.Dispose()
}
