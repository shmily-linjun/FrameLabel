#Requires -Version 5.1
<#
.SYNOPSIS
    Build the Windows 11 x64 CPU single-file X-AnyLabeling executable.

.DESCRIPTION
    Run this from an activated x-anylabeling-cpu conda environment.
    By default it only builds. Pass -InstallDeps on a fresh environment to
    install the editable project with the [cpu,dev] extras and a pinned
    PyInstaller version.

.PARAMETER InstallDeps
    Install the current repository as editable [cpu,dev] and PyInstaller 6.22.3
    before building.

.PARAMETER Python
    Python interpreter to use. Defaults to "python" from PATH.

.EXAMPLE
    conda activate x-anylabeling-cpu
    powershell -ExecutionPolicy Bypass -File scripts\build_win_cpu_onefile.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\build_win_cpu_onefile.ps1 -InstallDeps
#>
[CmdletBinding()]
param(
    [switch]$InstallDeps,

    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$specPath = Join-Path $repoRoot "packaging\pyinstaller\specs\x-anylabeling-win-cpu.spec"
$pyprojectPath = Join-Path $repoRoot "pyproject.toml"
$distDir = Join-Path $repoRoot "dist"

if (-not (Test-Path -LiteralPath $pyprojectPath)) {
    throw "pyproject.toml not found; is this a repository checkout? $repoRoot"
}
if (-not (Test-Path -LiteralPath $specPath)) {
    throw "PyInstaller spec not found: $specPath"
}

Write-Host "Repository : $repoRoot"
Write-Host "Python     : $Python"
Write-Host "Spec       : $specPath"

Push-Location -LiteralPath $repoRoot
try {
    & $Python -c "import sys; print(sys.executable)"
    if ($LASTEXITCODE -ne 0) {
        throw "Cannot run Python: $Python. Activate the conda environment or pass -Python <path>."
    }

    if ($InstallDeps) {
        Write-Host ""
        Write-Host "Installing [cpu,dev] dependencies..."
        & $Python -m pip install -e ".[cpu,dev]"
        if ($LASTEXITCODE -ne 0) {
            throw "pip install -e `".[cpu,dev]`" failed."
        }

        Write-Host ""
        Write-Host "Installing PyInstaller 6.22.3..."
        & $Python -m pip install "pyinstaller==6.22.3"
        if ($LASTEXITCODE -ne 0) {
            throw "PyInstaller installation failed."
        }
    }

    Write-Host ""
    Write-Host "Checking build dependencies..."
    & $Python -c "import sys, PyInstaller, onnxruntime as ort; print('Python     :', sys.version.split()[0]); print('PyInstaller:', PyInstaller.__version__); print('ONNX RT    :', ort.__version__, ort.get_available_providers())"
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller or onnxruntime is missing. Run with -InstallDeps or install dependencies first."
    }

    $env:X_ANYLABELING_ROOT = $repoRoot
    $env:X_ANYLABELING_DEVICE = "CPU"
    Remove-Item Env:X_ANYLABELING_PACKAGE_MODE -ErrorAction SilentlyContinue

    Write-Host ""
    Write-Host "Building the single-file exe (about 7 minutes on first run)..."
    & $Python -m PyInstaller --noconfirm --clean $specPath
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE."
    }

    if (-not (Test-Path -LiteralPath $distDir)) {
        throw "Build finished but dist directory is missing: $distDir"
    }

    $exe = Get-ChildItem -LiteralPath $distDir -Filter "X-AnyLabeling-*-CPU.exe" |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1

    if (-not $exe) {
        throw "Build finished but no X-AnyLabeling-*-CPU.exe was found in dist."
    }

    $hash = Get-FileHash -LiteralPath $exe.FullName -Algorithm SHA256

    Write-Host ""
    Write-Host "Build completed" -ForegroundColor Green
    Write-Host "Artifact : $($exe.FullName)"
    Write-Host ("Size     : {0:N1} MB" -f ($exe.Length / 1MB))
    Write-Host "SHA256   : $($hash.Hash)"
    Write-Host ""
    Write-Host "The first launch extracts about 930 MB to %TEMP%; allow about 1.5 GB free space."
}
finally {
    Pop-Location
}
