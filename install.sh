#!/bin/bash
# ────────────────────────────────────────────────────────────────────
#  Diatom installer — macOS
#
#  This script is plain text: open it in any editor to read every step
#  before running it. It never uses sudo and never touches anything
#  outside the locations it prints and asks you to confirm.
#
#  What it does:
#    1. Checks that this is a Mac (Apple Silicon is the tested target).
#    2. Finds an existing conda installation, or — with your permission —
#       installs Miniforge (a free, open-source Python manager, ~500 MB).
#    3. Creates a Python environment named "diatom" with the solver
#       packages, asking you to confirm each package group (~1 GB total).
#    4. Records where Diatom lives in ~/.diatom/config.json so the
#       Grasshopper components find everything automatically.
#    5. Runs a self-test and tells you what to open in Rhino.
#
#  Usage:  cd <the unzipped Diatom folder> && bash install.sh
# ────────────────────────────────────────────────────────────────────
set -u

ENV_NAME="diatom"
# The packages the solver cannot run without, as <module>:<conda package>
# (the two names differ for scikit-image and pillow). Keep in sync with
# environment-mac.yml. rtree and networkx are trimesh's lazily-imported
# helpers: without them everything imports fine and the first solve fails.
#
# Versions are pinned to the minor release Diatom was tested against, so a
# fresh install a year from now resolves to what was actually verified.
# conda reads "numpy=2.4" as 2.4.*, so patch and security updates still come
# through; only the minor/major jumps that move APIs are held back. Bump
# these deliberately after re-running tools/selftest.py in a fresh env.
#
# pip is in this list because conda's python does NOT bundle it, and the
# PyTorch step below shells out to "$ENV_PYTHON -m pip". Without pip that
# step fails and the installer reports a routine "Skipping PyTorch", leaving
# the user on the ~10x slower SciPy solver after they asked for the fast one.
# Listing it here also means core_missing() repairs environments built by the
# installer before this was fixed.
CORE_PAIRS="numpy:numpy=2.4 scipy:scipy=1.17 skimage:scikit-image=0.26
            trimesh:trimesh=4.12 PIL:pillow=12.3 matplotlib:matplotlib=3.11
            pandas:pandas=3.0 rtree:rtree=1.4 networkx:networkx=3.6
            pip:pip"
CORE_PKGS="$(for p in $CORE_PAIRS; do printf '%s ' "${p##*:}"; done)"
CORE_PKGS="${CORE_PKGS% }"
# The folder this script lives in = the Diatom project folder.
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONFIG_DIR="$HOME/.diatom"
CONFIG_FILE="$CONFIG_DIR/config.json"
# Miniforge is pinned to an exact release and checked against a SHA-256 baked
# in here, rather than tracking the moving "latest" URL. The hash lives in
# version control on purpose: fetching it from the same server as the
# installer would prove nothing, since anything able to swap the binary could
# swap the checksum beside it. These values were verified against the digests
# GitHub computes independently of the uploader.
#
# The cost of pinning is that this does not age on its own. To bump: pick a
# release at https://github.com/conda-forge/miniforge/releases, update the
# version and all three hashes from the matching .sha256 files, and re-run
# tools/selftest.py in a fresh environment.
MINIFORGE_VERSION="26.3.2-3"
MINIFORGE_BASE="https://github.com/conda-forge/miniforge/releases/download/$MINIFORGE_VERSION"
MINIFORGE_URL="$MINIFORGE_BASE/Miniforge3-$MINIFORGE_VERSION-MacOSX-arm64.sh"
MINIFORGE_URL_INTEL="$MINIFORGE_BASE/Miniforge3-$MINIFORGE_VERSION-MacOSX-x86_64.sh"
MINIFORGE_SHA256="59168f1e24d0a4ad9932021170809fca836cd240e183eeeb331d5bcfc0098168"
MINIFORGE_SHA256_INTEL="39273e4c89a0a1af4538010615d44ae8f44e1af41007e02def593d20f316b003"

bold()  { printf '\033[1m%s\033[0m\n' "$1"; }
note()  { printf '   %s\n' "$1"; }
# A space-separated package list, printed the way a person reads one.
commas() { printf '%s' "$*" | tr ' ' ',' | sed 's/,/, /g'; }
fail()  { printf '\n❌ %s\n' "$1"; exit 1; }

# Ask a yes/no question. Default is yes: plain Enter accepts.
confirm() {
    local prompt="$1"
    printf '\n%s [Y/n] ' "$prompt"
    read -r answer
    case "$answer" in
        [nN]*) return 1 ;;
        *)     return 0 ;;
    esac
}

# Ask a yes/no question where the safe default is NO.
confirm_no() {
    local prompt="$1"
    printf '\n%s [y/N] ' "$prompt"
    read -r answer
    case "$answer" in
        [yY]*) return 0 ;;
        *)     return 1 ;;
    esac
}

echo
bold "──────────────────────────────────────────────"
bold "  Diatom installer"
bold "──────────────────────────────────────────────"
note "Diatom folder: $PROJECT_DIR"
note "Total download if starting from scratch: ~0.5 GB (~1.5 GB on disk)."
note "You can read this script in any text editor — it is plain text."

# ── 1. platform check ────────────────────────────────────────────────
[ "$(uname -s)" = "Darwin" ] || fail "This installer is for macOS. On Windows, see install.ps1 (untested) and the README."

ARCH="$(uname -m)"
INTEL_MAC=false
if [ "$ARCH" = "arm64" ]; then
    note "Apple Silicon Mac detected — this is the tested platform. ✓"
elif [ "$ARCH" = "x86_64" ]; then
    INTEL_MAC=true
    echo
    bold "⚠️  Intel Mac detected."
    note "Diatom has only been tested on Apple Silicon (M-chip) Macs."
    note "It should work here: the fast PyTorch solver IS available on"
    note "Intel Macs (conda-forge still builds osx-64), so speed should"
    note "be comparable. It just has not been verified on this hardware."
    confirm "Continue anyway?" || exit 0
else
    fail "Unrecognized architecture: $ARCH"
fi

[ -f "$PROJECT_DIR/topo_runner.py" ] || fail "topo_runner.py not found next to this script — run install.sh from inside the unzipped Diatom folder."

# ── 2. find or install conda ─────────────────────────────────────────
CONDA_BIN=""
INSTALLED_MINIFORGE=false
for base in "$HOME/miniforge3" "$HOME/miniconda3" "$HOME/anaconda3" \
            "$HOME/mambaforge" "/opt/miniconda3" "/opt/anaconda3" \
            "/opt/homebrew/Caskroom/miniforge/base" \
            "/opt/homebrew/Caskroom/miniconda/base" \
            "/usr/local/Caskroom/miniconda/base"; do
    if [ -x "$base/bin/conda" ]; then
        CONDA_BIN="$base/bin/conda"
        break
    fi
done
if [ -z "$CONDA_BIN" ] && command -v conda >/dev/null 2>&1; then
    CONDA_BIN="$(command -v conda)"
fi

if [ -n "$CONDA_BIN" ]; then
    echo
    note "Found an existing conda installation: $CONDA_BIN ✓"
else
    echo
    bold "Diatom needs a Python environment manager (conda)."
    note "None was found, so the installer can download Miniforge —"
    note "the free, open-source installer from the conda-forge project"
    note "(~90 MB download, ~500 MB on disk)."
    note "Default install location: $HOME/miniforge3"
    printf '\nInstall Miniforge to the default location? [Y/n], or type a custom path: '
    read -r answer
    case "$answer" in
        [nN])  fail "Cannot continue without conda. Install Miniforge or Miniconda yourself, then re-run install.sh." ;;
        ""|[yY]*) MINIFORGE_DIR="$HOME/miniforge3" ;;
        *)     MINIFORGE_DIR="${answer/#\~/$HOME}" ;;
    esac

    # Validate the destination before anything is written to it. This path is
    # recorded as "conda_root" in the config, and uninstall.sh will offer to
    # "rm -rf" it later on the strength of that record — so it must be a
    # folder THIS script created, never one that was already in use. Requiring
    # an absolute path to a missing-or-empty directory guarantees that.
    case "$MINIFORGE_DIR" in
        /*) : ;;
        *)  fail "Please give an absolute path starting with '/' (for example $HOME/miniforge3)." ;;
    esac
    MINIFORGE_DIR="${MINIFORGE_DIR%/}"          # drop any trailing slash
    case "$MINIFORGE_DIR" in
        "" | / | /bin | /sbin | /usr | /usr/* | /etc | /etc/* | /var | /var/* \
        | /System | /System/* | /Library | /Library/* | /Applications \
        | /Applications/* | /Volumes | /private | /private/* | /opt | /Users \
        | /tmp)
            fail "Refusing to install Miniforge into a system location ($MINIFORGE_DIR).
   Pick somewhere in your home folder, e.g. $HOME/miniforge3" ;;
    esac
    [ "$MINIFORGE_DIR" = "$HOME" ] && fail "Miniforge needs its own folder, not your home folder directly.
   Try $HOME/miniforge3"
    if [ -e "$MINIFORGE_DIR" ] && [ -n "$(ls -A "$MINIFORGE_DIR" 2>/dev/null)" ]; then
        fail "$MINIFORGE_DIR already exists and is not empty.
   Miniforge must go into a new (or empty) folder, so that uninstalling
   Diatom can never remove anything that was already there.
   Pick a different path, or delete that folder yourself first."
    fi
    [ -d "$(dirname "$MINIFORGE_DIR")" ] || fail "The folder that would contain Miniforge does not exist:
   $(dirname "$MINIFORGE_DIR")"
    URL="$MINIFORGE_URL";  EXPECTED_SHA="$MINIFORGE_SHA256"
    if $INTEL_MAC; then
        URL="$MINIFORGE_URL_INTEL"; EXPECTED_SHA="$MINIFORGE_SHA256_INTEL"
    fi
    # A private temp dir, so this never writes to a name another user on the
    # machine could have pre-created or symlinked somewhere else.
    DL_DIR="$(mktemp -d)" || fail "Could not create a temporary directory."
    DL_FILE="$DL_DIR/miniforge_installer.sh"
    # Braces are load-bearing: bash 3.2 (which is what /bin/bash is on macOS)
    # in a UTF-8 locale swallows the following multi-byte "…" into the variable
    # name, then `set -u` aborts on the resulting unbound name. Never write an
    # unbraced $VAR immediately before a non-ASCII character in this file.
    note "Downloading Miniforge ${MINIFORGE_VERSION}…"
    curl -fL "$URL" -o "$DL_FILE" || { rm -rf "$DL_DIR"; fail "Miniforge download failed — check your internet connection."; }

    note "Verifying the download…"
    ACTUAL_SHA="$(shasum -a 256 "$DL_FILE" | awk '{print $1}')"
    if [ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]; then
        rm -rf "$DL_DIR"
        echo
        note "Expected: $EXPECTED_SHA"
        note "Received: $ACTUAL_SHA"
        fail "The Miniforge download does not match its expected checksum, so it was NOT run.
   This usually means the download was corrupted or interrupted — try again.
   If it keeps failing, do not force it: install Miniforge yourself from
   https://github.com/conda-forge/miniforge and re-run install.sh."
    fi
    note "Checksum verified. ✓"

    bash "$DL_FILE" -b -p "$MINIFORGE_DIR" || { rm -rf "$DL_DIR"; fail "Miniforge installation failed."; }
    rm -rf "$DL_DIR"
    CONDA_BIN="$MINIFORGE_DIR/bin/conda"
    INSTALLED_MINIFORGE=true
    note "Miniforge installed. ✓"
fi

# ── 3. create the solver environment, group by group ────────────────
CONDA_ROOT="$(dirname "$(dirname "$CONDA_BIN")")"
ENV_PYTHON="$CONDA_ROOT/envs/$ENV_NAME/bin/python"

# Did *we* create this environment, or was one called "$ENV_NAME" already
# here? The uninstaller needs to know, so that it only ever deletes an
# environment Diatom made. (Diatom v0.1.0 used the name "pytopo3d", which
# collides with upstream PyTopo3D's own environment — hence "diatom".)
# A previous install already answered this - don't lose it by re-running.
CREATED_ENV=false
if [ -f "$CONFIG_FILE" ] && grep -q '"created_env": true' "$CONFIG_FILE" \
   && [ -x "$ENV_PYTHON" ]; then
    CREATED_ENV=true
fi

# Check whether a package is present without loading it (loading torch's
# native libraries can abort in a non-interactive shell).
has_pkg() {
    "$ENV_PYTHON" -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('$1') else 1)" >/dev/null 2>&1
}

# The conda names of the $CORE_PAIRS packages this environment lacks.
core_missing() {
    local missing=""
    for pair in $CORE_PAIRS; do
        has_pkg "${pair%%:*}" || missing="$missing ${pair##*:}"
    done
    printf '%s' "${missing# }"
}

if [ -x "$ENV_PYTHON" ]; then
    echo
    if $CREATED_ENV; then
        note "The '$ENV_NAME' environment Diatom created is still here."
    else
        note "A '$ENV_NAME' environment already exists, which Diatom did not"
        note "create — it will be reused as-is, and the uninstaller will"
        note "leave it alone."
    fi
    if confirm_no "Delete it and reinstall from scratch?"; then
        "$CONDA_BIN" env remove -n "$ENV_NAME" -y || fail "Could not remove the existing environment."
        CREATED_ENV=false
    fi
fi

if [ ! -x "$ENV_PYTHON" ]; then
    # Keep this list in sync with environment-mac.yml (see $CORE_PKGS above).
    echo
    bold "Diatom requires the scientific core to function:"
    note "$(commas "$CORE_PKGS")"
    note "(~700 MB on disk, from the community conda-forge channel)"
    confirm "Confirm to proceed with the installation." || fail "The scientific core is required — installation cancelled."
    # shellcheck disable=SC2086
    "$CONDA_BIN" create -n "$ENV_NAME" -c conda-forge -y python=3.11 $CORE_PKGS \
        || fail "Package installation failed. Re-run install.sh to try again."
    CREATED_ENV=true
else
    # The environment was kept. It may predate a Diatom update that added a
    # package, so top it up rather than making the user rebuild ~1.5 GB.
    MISSING="$(core_missing)"
    if [ -n "$MISSING" ]; then
        echo
        bold "This environment is missing packages Diatom now needs:"
        note "$(commas "$MISSING")"
        note "Without them the install looks fine but the first solve fails."
        note "Only the missing packages are downloaded — nothing is rebuilt."
        confirm "Install them now?" || fail "Those packages are required — installation cancelled."
        # shellcheck disable=SC2086
        "$CONDA_BIN" install -n "$ENV_NAME" -c conda-forge -y $MISSING \
            || fail "Could not install the missing packages. Re-run install.sh to try again."
        note "Environment repaired. ✓"
    else
        note "All required packages are present. ✓"
    fi
fi
[ -x "$ENV_PYTHON" ] || fail "Environment creation did not produce a python at $ENV_PYTHON"

# PyTorch comes from conda-forge (package name "pytorch", module name "torch"),
# NOT from pip. The pip wheel bundles its own libomp while conda-forge's
# scientific stack links another, and whichever loads second raises OMP Error
# #15 and calls abort() — a hard process kill that no except clause can catch.
# Installing from conda-forge means one OpenMP runtime and no such conflict.
#
# This also covers Intel Macs, which used to be offered the last upstream
# wheel (2.2, from 2024) because PyTorch stopped publishing Intel-Mac wheels.
# conda-forge builds from source and still ships current osx-64 builds, so
# both architectures now get the same modern version — arm64 resolves to a
# cpu_generic build, Intel to a cpu_mkl one. Diatom only ever uses torch for
# CPU sparse matrix-vector work, so neither needs GPU support.
TORCH_OK=false
if has_pkg torch; then
    TORCH_OK=true
    note "PyTorch already installed. ✓"
else
    echo
    bold "Diatom requires PyTorch for the fast solver"
    bold "(~800 MB on disk — the biggest single package)."
    note "Without it, solves still work but take roughly 10x longer."
    if confirm "Confirm to proceed with the installation."; then
        "$CONDA_BIN" install -n "$ENV_NAME" -c conda-forge -y pytorch=2.12 && TORCH_OK=true
    fi
fi
$TORCH_OK || note "Skipping PyTorch — the solver will use the slower SciPy fallback."

IMAGEIO_OK=false
if has_pkg imageio; then
    IMAGEIO_OK=true
    note "imageio already installed. ✓"
else
    echo
    bold "Diatom requires imageio to export animated GIFs of the"
    bold "optimization (small download)."
    note "Without it, everything works except the GIF component."
    if confirm "Confirm to proceed with the installation."; then
        "$CONDA_BIN" install -n "$ENV_NAME" -c conda-forge -y imageio=2.37 && IMAGEIO_OK=true
    fi
fi
$IMAGEIO_OK || note "Skipping imageio — the GIF component will be unavailable."

# ── 4. record locations for the Grasshopper components ───────────────
mkdir -p "$CONFIG_DIR"
cat > "$CONFIG_FILE" <<EOF
{
  "project_dir": "$PROJECT_DIR",
  "python_path": "$ENV_PYTHON",
  "installed_miniforge": $INSTALLED_MINIFORGE,
  "created_env": $CREATED_ENV,
  "conda_root": "$CONDA_ROOT"
}
EOF
echo
note "Wrote $CONFIG_FILE ✓"
note "(This is how the Grasshopper components find Diatom — you can"
note " keep the Diatom folder wherever it is now. If you move it later,"
note " just run install.sh again.)"

# ── 5. install the Grasshopper components (Diatom ribbon tab) ─────────
# Copies the .ghuser UserObjects into Grasshopper so the 11 Diatom
# components appear on their own "Diatom" ribbon tab, each with an icon.
# This is optional: the same components already live inside Diatom.gh.
UO_SRC="$PROJECT_DIR/userobjects"
GH_PLUGIN_GUID="Grasshopper (b45a29b1-4343-4035-989e-044e8580d9cf)"
PLUGINS_DIR="$HOME/Library/Application Support/McNeel/Rhinoceros/8.0/Plug-ins"

if [ -d "$UO_SRC" ] && ls "$UO_SRC"/*.ghuser >/dev/null 2>&1; then
    echo
    bold "Diatom can add a 'Diatom' tab to the Grasshopper ribbon,"
    bold "with an icon for each of the 11 components."
    note "This copies 11 small .ghuser files into Grasshopper's UserObjects"
    note "folder. The components also remain available inside Diatom.gh."
    if confirm "Add the Diatom tab to Grasshopper?"; then
        # Prefer the known Grasshopper plugin folder; else match any "Grasshopper (…)".
        GH_PLUGIN_DIR=""
        if [ -d "$PLUGINS_DIR/$GH_PLUGIN_GUID" ]; then
            GH_PLUGIN_DIR="$PLUGINS_DIR/$GH_PLUGIN_GUID"
        else
            for d in "$PLUGINS_DIR"/Grasshopper\ \(*\); do
                [ -d "$d" ] && GH_PLUGIN_DIR="$d" && break
            done
        fi
        # If Grasshopper has never been run, create the standard folder so the
        # components are ready the first time it starts.
        [ -z "$GH_PLUGIN_DIR" ] && GH_PLUGIN_DIR="$PLUGINS_DIR/$GH_PLUGIN_GUID"

        UO_DEST="$GH_PLUGIN_DIR/UserObjects"
        if mkdir -p "$UO_DEST"; then
            n=0
            for f in "$UO_SRC"/*.ghuser; do
                cp -f "$f" "$UO_DEST/" && n=$((n+1)) && note "installed $(basename "$f")"
            done
            note "Copied $n component(s) to:"
            note "  $UO_DEST"
            note "Restart Grasshopper (or Rhino) to see the Diatom tab."
        else
            note "Could not create $UO_DEST — skipping the ribbon tab."
            note "The components are still available inside Diatom.gh."
        fi
    else
        note "Skipped — use the components from Diatom.gh instead."
    fi
fi

# ── 6. self-test ─────────────────────────────────────────────────────
# Not just imports: tools/selftest.py voxelizes a small test model through
# the real solver pipeline, so an environment that imports cleanly but
# cannot actually solve is caught here rather than by the first user run.
echo
note "Running a self-test on a small test model…"
export DIATOM_DIR="$PROJECT_DIR"
if "$ENV_PYTHON" "$PROJECT_DIR/tools/selftest.py"
then
    :
else
    fail "Self-test failed — scroll up for the error. Re-running install.sh is safe."
fi

echo
bold "✅ Diatom is installed."
note "Next steps:"
note "  1. Open   examples/quickstart.3dm   in Rhino 8."
note "  2. In Rhino, type 'Grasshopper' and open   Diatom.gh"
note "     from this folder."
note "  3. Follow   examples/quickstart-guide.md"
if [ -n "${UO_DEST:-}" ]; then
note ""
note "If you added the Diatom tab, restart Grasshopper and look for the"
note "'Diatom' tab on the ribbon — you can build definitions from there too."
fi
echo
