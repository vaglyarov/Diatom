# ────────────────────────────────────────────────────────────────────
#  Diatom installer — Windows        *** UNTESTED — READ THIS FIRST ***
#
#  This script has NEVER been run on real Windows hardware. Diatom was
#  developed and tested on Apple Silicon Macs only, and is shipped
#  as-is with no active maintenance. The solver is cross-platform
#  Python and the Grasshopper components know Windows conda paths, so
#  this *should* work — but you are the first to try. If you improve
#  it, please fork the project.
#
#  What it does (mirror of install.sh):
#    1. Finds an existing conda, or downloads Miniforge (~90 MB).
#    2. Creates the "pytopo3d" environment from environment-win.yml.
#    3. Records locations in  %USERPROFILE%\.diatom\config.json.
#    4. Runs an import self-test.
#
#  Usage:  right-click > "Run with PowerShell", or from a terminal:
#          powershell -ExecutionPolicy Bypass -File install.ps1
# ────────────────────────────────────────────────────────────────────
$ErrorActionPreference = "Stop"

$EnvName    = "pytopo3d"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ConfigDir  = Join-Path $env:USERPROFILE ".diatom"
$ConfigFile = Join-Path $ConfigDir "config.json"
$MiniforgeUrl = "https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Windows-x86_64.exe"

function Confirm-Step([string]$Prompt) {
    $a = Read-Host "$Prompt [Y/n]"
    return ($a -eq "" -or $a -match "^[Yy]")
}

Write-Host ""
Write-Host "──────────────────────────────────────────────"
Write-Host "  Diatom installer (Windows — UNTESTED)"
Write-Host "──────────────────────────────────────────────"
Write-Host "  Diatom folder: $ProjectDir"
Write-Host ""
Write-Host "  ⚠  This Windows installer has never been tested on real"
Write-Host "     hardware. It is provided as-is. Continue at your own risk."
if (-not (Confirm-Step "Continue?")) { exit 0 }

if (-not (Test-Path (Join-Path $ProjectDir "topo_runner.py"))) {
    throw "topo_runner.py not found next to this script - run install.ps1 from inside the unzipped Diatom folder."
}

# ── 1. find or install conda ─────────────────────────────────────────
$CondaBases = @(
    (Join-Path $env:USERPROFILE "miniforge3"),
    (Join-Path $env:USERPROFILE "miniconda3"),
    (Join-Path $env:USERPROFILE "anaconda3"),
    (Join-Path $env:USERPROFILE "mambaforge"),
    (Join-Path $env:LOCALAPPDATA "miniconda3"),
    (Join-Path $env:LOCALAPPDATA "anaconda3"),
    "C:\ProgramData\miniconda3",
    "C:\ProgramData\anaconda3",
    "C:\ProgramData\Anaconda3"
)
$CondaRoot = $null
foreach ($base in $CondaBases) {
    if (Test-Path (Join-Path $base "Scripts\conda.exe")) { $CondaRoot = $base; break }
}

$InstalledMiniforge = $false
if ($CondaRoot) {
    Write-Host "  Found an existing conda installation: $CondaRoot"
} else {
    Write-Host ""
    Write-Host "  Diatom needs a Python environment manager (conda)."
    Write-Host "  Miniforge (free, open-source, ~90 MB download) will be"
    Write-Host "  installed to $env:USERPROFILE\miniforge3"
    if (-not (Confirm-Step "Install Miniforge?")) {
        throw "Cannot continue without conda. Install Miniforge or Miniconda, then re-run."
    }
    $Installer = Join-Path $env:TEMP "Miniforge3-Installer.exe"
    Invoke-WebRequest -Uri $MiniforgeUrl -OutFile $Installer
    $CondaRoot = Join-Path $env:USERPROFILE "miniforge3"
    Start-Process -Wait -FilePath $Installer -ArgumentList `
        "/InstallationType=JustMe /RegisterPython=0 /S /D=$CondaRoot"
    Remove-Item $Installer -ErrorAction SilentlyContinue
    if (-not (Test-Path (Join-Path $CondaRoot "Scripts\conda.exe"))) {
        throw "Miniforge installation failed."
    }
    $InstalledMiniforge = $true
    Write-Host "  Miniforge installed."
}
$CondaExe = Join-Path $CondaRoot "Scripts\conda.exe"

# ── 2. create the solver environment ─────────────────────────────────
$EnvPython = Join-Path $CondaRoot "envs\$EnvName\python.exe"
if (-not (Test-Path $EnvPython)) {
    Write-Host ""
    Write-Host "  Diatom requires: numpy, scipy, scikit-image, trimesh,"
    Write-Host "  pillow, matplotlib, pandas, imageio, pypardiso"
    Write-Host "  (~1 GB on disk, from the conda-forge channel)."
    if (-not (Confirm-Step "Confirm the installation to proceed.")) {
        throw "Installation cancelled."
    }
    & $CondaExe env create -n $EnvName -f (Join-Path $ProjectDir "environment-win.yml")
    if (-not (Test-Path $EnvPython)) { throw "Environment creation failed." }
}

# ── 3. record locations for the Grasshopper components ───────────────
New-Item -ItemType Directory -Force -Path $ConfigDir | Out-Null
@{
    project_dir         = $ProjectDir
    python_path         = $EnvPython
    installed_miniforge = $InstalledMiniforge
    conda_root          = $CondaRoot
} | ConvertTo-Json | Set-Content -Path $ConfigFile -Encoding UTF8
Write-Host "  Wrote $ConfigFile"

# ── 4. install the Grasshopper components (Diatom ribbon tab) ─────────
# Copies the .ghuser UserObjects so the 11 Diatom components appear on a
# "Diatom" ribbon tab. Optional: they also live inside Diatom.gh.
$UoSrc = Join-Path $ProjectDir "userobjects"
if ((Test-Path $UoSrc) -and (Get-ChildItem -Path $UoSrc -Filter *.ghuser -ErrorAction SilentlyContinue)) {
    Write-Host ""
    Write-Host "  Diatom can add a 'Diatom' tab to the Grasshopper ribbon,"
    Write-Host "  with an icon for each of the 11 components."
    if (Confirm-Step "Add the Diatom tab to Grasshopper?") {
        $UoDest = Join-Path $env:APPDATA "Grasshopper\UserObjects"
        New-Item -ItemType Directory -Force -Path $UoDest | Out-Null
        $n = 0
        foreach ($f in Get-ChildItem -Path $UoSrc -Filter *.ghuser) {
            Copy-Item -Path $f.FullName -Destination $UoDest -Force
            Write-Host "  installed $($f.Name)"
            $n++
        }
        Write-Host "  Copied $n component(s) to $UoDest"
        Write-Host "  Restart Grasshopper (or Rhino) to see the Diatom tab."
    } else {
        Write-Host "  Skipped - use the components from Diatom.gh instead."
    }
}

# ── 5. self-test ─────────────────────────────────────────────────────
Write-Host ""
Write-Host "  Running a self-test..."
$env:DIATOM_DIR = $ProjectDir
& $EnvPython -c @"
import sys, os
sys.path.insert(0, os.environ['DIATOM_DIR'])
import numpy, scipy, trimesh, skimage, matplotlib
import pytopo3d.core.optimizer
print('   core packages + solver import cleanly')
"@
if ($LASTEXITCODE -ne 0) { throw "Self-test failed - scroll up for the error." }

Write-Host ""
Write-Host "✅ Diatom is installed (remember: Windows support is untested)."
Write-Host "   1. Open  examples\quickstart.3dm  in Rhino 8."
Write-Host "   2. In Rhino, type 'Grasshopper' and open  Diatom.gh"
Write-Host "   3. Follow  examples\quickstart-guide.md"
Write-Host ""
