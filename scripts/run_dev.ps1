$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
if (-not (Test-Path ".venv\Scripts\Activate.ps1")) {
  throw "Create the virtual environment and install backend dependencies first. See README.md."
}
& .\.venv\Scripts\Activate.ps1
npm run dev
