$ErrorActionPreference = 'Stop'
$token = [Console]::ReadLine().Trim()
if ($token -notmatch '^[A-Za-z0-9_-]{16,512}$') { throw 'Token inválido.' }
$config = Get-Content -LiteralPath (Join-Path $PSScriptRoot '../config.json') -Raw | ConvertFrom-Json
$response = Invoke-RestMethod -Uri 'https://api.tiny.com.br/api2/info.php' -Method Post -TimeoutSec 20 -Body @{token=$token;formato='JSON'}
$cnpj = [string]$response.retorno.conta.cnpj_cpf -replace '\D',''
if ($response.retorno.status -ne 'OK' -or $cnpj -ne '40705828000160') { throw 'Conta SegSun não confirmada.' }
$credentialPath = $config.credential_file
$temporary = "$credentialPath.$([guid]::NewGuid().ToString('N')).tmp"
New-Item -ItemType Directory -Path (Split-Path -Parent $credentialPath) -Force | Out-Null
$secure = ConvertTo-SecureString -String $token -AsPlainText -Force
try {
    [IO.File]::WriteAllText($temporary, ($secure | ConvertFrom-SecureString))
    if ([IO.File]::Exists($credentialPath)) { [IO.File]::Replace($temporary, $credentialPath, $null) }
    else { [IO.File]::Move($temporary, $credentialPath) }
} finally {
    $secure.Dispose()
    if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
}
