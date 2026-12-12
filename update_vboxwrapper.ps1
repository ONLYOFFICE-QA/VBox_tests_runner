# Refresh the locked tip of the vboxwrapper git branch and reinstall into .venv.
# pyproject.toml tracks the branch name; uv.lock pins the commit until upgraded.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# --upgrade-package is required: with a branch source uv keeps the locked SHA otherwise.
# --refresh bypasses the uv git cache when resolving the branch tip.
uv lock --upgrade-package vboxwrapper --upgrade-package vboxapi --refresh
uv sync --reinstall-package vboxwrapper --reinstall-package vboxapi

Write-Host "Locked source:"
Select-String -Path uv.lock -Pattern 'name = "vboxwrapper"|VBoxWrapper\.git'
Write-Host "Installed:"
uv pip show vboxwrapper
