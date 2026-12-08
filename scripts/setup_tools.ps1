# Installs the external OSINT tools into repo-local venvs under tools/ (gitignored). Idempotent.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$tools = Join-Path $root "tools"
New-Item -ItemType Directory -Force $tools | Out-Null

function Install-Tool($name, $spec, $exe) {
    $venv = Join-Path $tools $name
    $exePath = Join-Path $venv "Scripts\$exe"
    if (Test-Path $exePath) { Write-Host "$name already installed"; return }
    if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) { python -m venv $venv }
    & (Join-Path $venv "Scripts\python.exe") -m pip install --quiet --disable-pip-version-check $spec
    if ($LASTEXITCODE -ne 0) { Write-Host "FAILED: $name"; return }
    Write-Host "$name installed"
}

Install-Tool "maigret" "maigret==0.6.7" "maigret.exe"
Install-Tool "numint" "git+https://github.com/whoamitang/numint@9186c35ad0836e8094bfa1a0e264fe6e01a82823" "numint.exe"
Install-Tool "ghunt" "ghunt" "ghunt.exe"
