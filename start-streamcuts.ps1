param(
    [switch]$Lan,
    [switch]$SetPin,
    [int]$Port = 8766,
    [string]$Python
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$venvPython = Join-Path $PSScriptRoot '.stream-venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath $venvPython)) {
    if ($Python) {
        & $Python -m venv .stream-venv
    } elseif (Get-Command py -ErrorAction SilentlyContinue) {
        py -3.12 -m venv .stream-venv
    } else {
        python -m venv .stream-venv
    }
    if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.12 and try again.' }
}
$requirements = Join-Path $PSScriptRoot 'backend/requirements-stream.txt'
$stamp = Join-Path $PSScriptRoot '.stream-venv/requirements.sha256'
$hash = (Get-FileHash -LiteralPath $requirements).Hash
if (!(Test-Path -LiteralPath $stamp) -or (Get-Content -LiteralPath $stamp) -ne $hash) {
    & $venvPython -m pip install -r $requirements
    if ($LASTEXITCODE -ne 0) { throw 'Could not install StreamCuts dependencies.' }
    Set-Content -LiteralPath $stamp -Value $hash
}
$serverArgs = @('streamcuts.py', '--port', $Port)
if ($Lan) { $serverArgs += '--lan' }
if ($SetPin) { $serverArgs += '--set-pin' }
& $venvPython @serverArgs
exit $LASTEXITCODE
