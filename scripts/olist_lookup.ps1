# Credential stays encrypted for this Windows user; the child receives it only in memory.
$ErrorActionPreference = 'Stop'
$toolArgs = @($args)
$configuration = Get-Content -LiteralPath (Join-Path $env:USERPROFILE '.codex/skills/segsun-catalogo-olist/config.json') -Raw | ConvertFrom-Json
$credentialPath = $configuration.credential_file
if (-not (Test-Path -LiteralPath $credentialPath)) { throw 'Integração Olist sem credencial protegida. Conectar antes de executar operações de conta.' }
$encryptedValue = (Get-Content -LiteralPath $credentialPath -Raw).Trim()
$secureValue = ConvertTo-SecureString -String $encryptedValue
$pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureValue)
$previousValue = $env:OLIST_SESSION_TOKEN
$previousEncoding = $env:PYTHONIOENCODING
$resultCode = 1
try {
    $env:OLIST_SESSION_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    $env:PYTHONIOENCODING = 'utf-8'
    $runtimePath = $configuration.python
    if (-not (Test-Path -LiteralPath $runtimePath)) { $runtimePath = (Get-Command python -ErrorAction Stop).Source }
    & $runtimePath (Join-Path $PSScriptRoot 'olist_lookup.py') @toolArgs
    $resultCode = $LASTEXITCODE
}
finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    $env:OLIST_SESSION_TOKEN = $previousValue
    $env:PYTHONIOENCODING = $previousEncoding
    $secureValue.Dispose()
}
exit $resultCode
