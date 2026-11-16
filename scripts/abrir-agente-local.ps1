param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('catalogo', 'precificacao')]
    [string]$Agente,
    [switch]$SemNavegador
)

$ErrorActionPreference = 'Stop'
try {
    if ($Agente -eq 'catalogo') {
        $segsunLauncher = Join-Path $env:USERPROFILE '.codex\skills\segsun-catalogo-olist\scripts\start_dashboard.ps1'
        if (-not (Test-Path -LiteralPath $segsunLauncher)) { throw 'Inicializador do catalogo nao encontrado.' }
        & $segsunLauncher
        if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw 'Nao foi possivel iniciar o painel do catalogo.' }
        if (-not $SemNavegador) { Start-Process 'http://127.0.0.1:8766/' }
    } else {
        $segsunProject = Split-Path -Parent $PSScriptRoot
        $segsunPython = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
        $segsunLauncher = Join-Path $segsunProject 'projects\estudo-de-mercado\panel\launch.py'
        if (-not (Test-Path -LiteralPath $segsunPython)) { throw 'Python do Codex nao encontrado.' }
        if (-not (Test-Path -LiteralPath $segsunLauncher)) { throw 'Inicializador da precificacao nao encontrado.' }
        $segsunOptions = @('-B', $segsunLauncher)
        if (-not $SemNavegador) { $segsunOptions += '--open' }
        & $segsunPython @segsunOptions
        if ($LASTEXITCODE -ne 0) { throw 'Nao foi possivel iniciar o painel de precificacao.' }
    }
} catch {
    if (-not $SemNavegador) {
        $segsunPopup = New-Object -ComObject WScript.Shell
        $null = $segsunPopup.Popup($_.Exception.Message, 0, 'SegSun - Acesso local', 16)
    }
    Write-Error $_.Exception.Message
    exit 1
}
