param(
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"

$python = "python"
if (Test-Path ".\.venv\Scripts\python.exe") {
    $python = ".\.venv\Scripts\python.exe"
}

Write-Host "[1/2] Compile check..." -ForegroundColor Cyan
& $python -m compileall main.py src

if ($SkipTests) {
    Write-Host "[2/2] Tests skipped." -ForegroundColor Yellow
    exit 0
}

Write-Host "[2/2] Pytest..." -ForegroundColor Cyan
& $python -m pytest
