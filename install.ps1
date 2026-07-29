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
#    2. Creates the "diatom" environment from environment-win.yml.
#    3. Records locations in  %USERPROFILE%\.diatom\config.json.
#    4. Runs an import self-test.
#
#  Usage:  right-click > "Run with PowerShell", or from a terminal:
#          powershell -ExecutionPolicy Bypass -File install.ps1
# ────────────────────────────────────────────────────────────────────
$ErrorActionPreference = "Stop"

$EnvName    = "diatom"
# Module name -> conda package name for everything the solver cannot run
# without. Keep in sync with environment-win.yml. rtree and networkx are
# trimesh's lazily-imported helpers: without them every import succeeds and
# the first solve fails.
#
# Versions are pinned to the minor release Diatom was tested against, so a
# fresh install a year from now resolves to what was actually verified.
# conda reads "numpy=2.4" as 2.4.*, so patch and security updates still come
# through; only the minor/major jumps that move APIs are held back. Keep these
# in step with CORE_PAIRS in install.sh and the environment-*.yml files.
$CorePkgs   = [ordered]@{
    numpy = "numpy=2.4"; scipy = "scipy=1.17"; skimage = "scikit-image=0.26"
    trimesh = "trimesh=4.12"; PIL = "pillow=12.3"; matplotlib = "matplotlib=3.11"
    pandas = "pandas=3.0"; rtree = "rtree=1.4"; networkx = "networkx=3.6"
    # pip is required, not incidental: environment-win.yml installs pypardiso
    # through it. A fresh install gets pip from that yml, but the top-up path
    # further down only repairs what is listed here, so leaving pip out means
    # an older environment gets "repaired" without it and pypardiso never
    # lands. Same drift that once cost every Mac user the fast solver.
    pip = "pip"
}
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ConfigDir  = Join-Path $env:USERPROFILE ".diatom"
$ConfigFile = Join-Path $ConfigDir "config.json"
# Miniforge is pinned to an exact release and checked against a SHA-256 baked
# in here, rather than tracking the moving "latest" URL. The hash lives in
# version control on purpose: fetching it from the same server as the
# installer would prove nothing, since anything able to swap the binary could
# swap the checksum beside it. This value was verified against the digest
# GitHub computes independently of the uploader.
#
# The cost of pinning is that this does not age on its own. To bump: pick a
# release at https://github.com/conda-forge/miniforge/releases and update the
# version and hash from the matching .sha256 file. Keep in step with install.sh.
$MiniforgeVersion = "26.3.2-3"
$MiniforgeUrl = "https://github.com/conda-forge/miniforge/releases/download/$MiniforgeVersion/Miniforge3-$MiniforgeVersion-Windows-x86_64.exe"
$MiniforgeSha256 = "14a8635465b5190537ddad6286746ffebbc55a1ed2a7bb14a506595fe3191e1e"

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
    # A private temp dir, so this never writes to a name another user on the
    # machine could have pre-created or redirected elsewhere.
    $DlDir = Join-Path $env:TEMP ("diatom-" + [System.Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $DlDir -Force | Out-Null
    $Installer = Join-Path $DlDir "Miniforge3-Installer.exe"

    Write-Host "  Downloading Miniforge $MiniforgeVersion..."
    Invoke-WebRequest -Uri $MiniforgeUrl -OutFile $Installer

    Write-Host "  Verifying the download..."
    $ActualSha = (Get-FileHash -Path $Installer -Algorithm SHA256).Hash
    if ($ActualSha -ne $MiniforgeSha256.ToUpper()) {
        Remove-Item $DlDir -Recurse -Force -ErrorAction SilentlyContinue
        Write-Host ""
        Write-Host "  Expected: $($MiniforgeSha256.ToUpper())"
        Write-Host "  Received: $ActualSha"
        throw ("The Miniforge download does not match its expected checksum, so it was NOT run. " +
               "This usually means the download was corrupted or interrupted - try again. " +
               "If it keeps failing, do not force it: install Miniforge yourself from " +
               "https://github.com/conda-forge/miniforge and re-run install.ps1.")
    }
    Write-Host "  Checksum verified."

    $CondaRoot = Join-Path $env:USERPROFILE "miniforge3"
    Start-Process -Wait -FilePath $Installer -ArgumentList `
        "/InstallationType=JustMe /RegisterPython=0 /S /D=$CondaRoot"
    Remove-Item $DlDir -Recurse -Force -ErrorAction SilentlyContinue
    if (-not (Test-Path (Join-Path $CondaRoot "Scripts\conda.exe"))) {
        throw "Miniforge installation failed."
    }
    $InstalledMiniforge = $true
    Write-Host "  Miniforge installed."
}
$CondaExe = Join-Path $CondaRoot "Scripts\conda.exe"

# ── 2. create the solver environment ─────────────────────────────────
$EnvPython = Join-Path $CondaRoot "envs\$EnvName\python.exe"

# Is a package present? Checked without importing it, so a package whose
# native libraries fail to load cannot abort the installer.
function Test-Pkg([string]$Module) {
    & $EnvPython -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('$Module') else 1)" 2>$null
    return ($LASTEXITCODE -eq 0)
}

# Did *we* create this environment, or was one called "$EnvName" already
# here? The uninstaller must only ever delete an environment Diatom made.
# (v0.1.0 used the name "pytopo3d", which collides with upstream
# PyTopo3D's own environment — hence "diatom".)
$CreatedEnv = $false
if ((Test-Path $ConfigFile) -and (Test-Path $EnvPython) -and
    ((Get-Content $ConfigFile -Raw) -match '"created_env"\s*:\s*true')) {
    $CreatedEnv = $true
}

if (-not (Test-Path $EnvPython)) {
    Write-Host ""
    Write-Host "  Diatom requires: $($CorePkgs.Values -join ', '), imageio, pypardiso"
    Write-Host "  (~1 GB on disk, from the conda-forge channel)."
    if (-not (Confirm-Step "Confirm the installation to proceed.")) {
        throw "Installation cancelled."
    }
    & $CondaExe env create -n $EnvName -f (Join-Path $ProjectDir "environment-win.yml")
    if (-not (Test-Path $EnvPython)) { throw "Environment creation failed." }
    $CreatedEnv = $true
} else {
    # The environment may predate a Diatom update that added a package, so
    # top it up rather than making the user rebuild ~1.5 GB.
    Write-Host ""
    Write-Host "  A '$EnvName' environment already exists."
    $Missing = @($CorePkgs.Keys | Where-Object { -not (Test-Pkg $_) } |
                 ForEach-Object { $CorePkgs[$_] })
    if ($Missing.Count -gt 0) {
        Write-Host "  It is missing packages Diatom now needs: $($Missing -join ', ')"
        Write-Host "  Without them the install looks fine but the first solve fails."
        Write-Host "  Only the missing packages are downloaded - nothing is rebuilt."
        if (-not (Confirm-Step "Install them now?")) {
            throw "Those packages are required - installation cancelled."
        }
        & $CondaExe install -n $EnvName -c conda-forge -y @Missing
        if ($LASTEXITCODE -ne 0) { throw "Could not install the missing packages." }
        Write-Host "  Environment repaired."
    } else {
        Write-Host "  All required packages are present."
    }
}
if (-not (Test-Path $EnvPython)) { throw "Environment creation did not produce a python at $EnvPython" }

# imageio and pypardiso are NOT in $CorePkgs, because neither is required for
# a solve to run. That means the top-up branch above never repairs them: an
# environment made before Diatom needed them - or by hand - would be declared
# healthy while the GIF component silently does nothing and every solve takes
# the slow path. Fresh installs get both from environment-win.yml; these two
# checks are what make the REUSED-environment path end up in the same state.
# Same shape as install.sh, deliberately: the two installers should not
# disagree about what a working environment contains.
$ImageioOk = $false
if (Test-Pkg "imageio") {
    $ImageioOk = $true
    Write-Host "  imageio already installed."
} else {
    Write-Host ""
    Write-Host "  Diatom requires imageio to export animated GIFs of the"
    Write-Host "  optimization (small download)."
    Write-Host "  Without it, everything works except the GIF component."
    if (Confirm-Step "Confirm to proceed with the installation.") {
        & $CondaExe install -n $EnvName -c conda-forge -y imageio=2.37
        if ($LASTEXITCODE -eq 0) { $ImageioOk = $true }
    }
}
if (-not $ImageioOk) { Write-Host "  Skipping imageio - the GIF component will be unavailable." }

# pypardiso is the fast direct solver on Windows and comes from pip, not
# conda-forge (there is no conda-forge build). Needs pip in the environment,
# which is why pip is a $CorePkgs entry.
$PardisoOk = $false
if (Test-Pkg "pypardiso") {
    $PardisoOk = $true
    Write-Host "  pypardiso already installed."
} else {
    Write-Host ""
    Write-Host "  Diatom requires pypardiso for the fast solver."
    Write-Host "  Without it, solves still work but take substantially longer."
    if (Confirm-Step "Confirm to proceed with the installation.") {
        & $EnvPython -m pip install "pypardiso<1"
        if ($LASTEXITCODE -eq 0) { $PardisoOk = $true }
    }
}
if (-not $PardisoOk) { Write-Host "  Skipping pypardiso - the solver will use the slower SciPy fallback." }

# ── 3. record locations for the Grasshopper components ───────────────
New-Item -ItemType Directory -Force -Path $ConfigDir | Out-Null
@{
    project_dir         = $ProjectDir
    python_path         = $EnvPython
    installed_miniforge = $InstalledMiniforge
    created_env         = $CreatedEnv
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
# Not just imports: tools/selftest.py voxelizes a small test model through
# the real solver pipeline, so an environment that imports cleanly but
# cannot actually solve is caught here rather than by the first user run.
Write-Host ""
Write-Host "  Running a self-test on a small test model..."
$env:DIATOM_DIR = $ProjectDir
& $EnvPython (Join-Path $ProjectDir "tools\selftest.py")
if ($LASTEXITCODE -ne 0) { throw "Self-test failed - scroll up for the error." }

Write-Host ""
Write-Host "✅ Diatom is installed (remember: Windows support is untested)."
Write-Host "   1. Open  examples\quickstart.3dm  in Rhino 8."
Write-Host "   2. In Rhino, type 'Grasshopper' and open  Diatom.gh"
Write-Host "   3. Follow  examples\quickstart-guide.md"
Write-Host ""
