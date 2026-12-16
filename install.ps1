# Install grove on Windows (PowerShell):
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/JoshuaKoeck/grove/main/install.ps1 | iex"
# Uses uv (https://docs.astral.sh/uv), which also fetches Python if you don't have it.
# It downloads grove as a source archive, so installing doesn't run git.
$ErrorActionPreference = "Stop"

$source = if ($env:GROVE_SOURCE) { $env:GROVE_SOURCE } else { "grove @ https://github.com/JoshuaKoeck/grove/archive/refs/heads/main.tar.gz" }

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "grove needs Git for Windows (https://git-scm.com/download/win). Install it first, then run this again."
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Installing uv (Python tool installer)..."
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

uv tool install --force --refresh-package grove --python ">=3.11" $source
if ($LASTEXITCODE -ne 0) { throw "uv tool install failed" }
uv tool update-shell | Out-Null

Write-Host ""
Write-Host "grove is installed. Open a new terminal, cd into a git repo and run: grove (it opens in your browser)"
