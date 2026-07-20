#!/bin/bash
# ────────────────────────────────────────────────────────────────────
#  Diatom uninstaller — macOS
#
#  Removes what install.sh created, asking before every step:
#    1. The "pytopo3d" conda environment (~1 GB).
#    2. Miniforge itself — ONLY if the Diatom installer installed it.
#       A conda that was already on your machine is never touched.
#    3. Your solve outputs in ~/Diatom_runs (kept by default).
#    4. The ~/.diatom configuration folder.
#  Finally it reminds you to drag the Diatom folder to the Trash —
#  the script does not delete the folder it is running from.
#
#  Usage:  cd <the Diatom folder> && bash uninstall.sh
# ────────────────────────────────────────────────────────────────────
set -u

ENV_NAME="pytopo3d"
CONFIG_DIR="$HOME/.diatom"
CONFIG_FILE="$CONFIG_DIR/config.json"

bold() { printf '\033[1m%s\033[0m\n' "$1"; }
note() { printf '   %s\n' "$1"; }

confirm() {  # default yes
    printf '\n%s [Y/n] ' "$1"; read -r a
    case "$a" in [nN]*) return 1 ;; *) return 0 ;; esac
}
confirm_no() {  # default no
    printf '\n%s [y/N] ' "$1"; read -r a
    case "$a" in [yY]*) return 0 ;; *) return 1 ;; esac
}

echo
bold "──────────────────────────────────────────────"
bold "  Diatom uninstaller"
bold "──────────────────────────────────────────────"

# Read what the installer recorded (plain grep — no python needed).
INSTALLED_MINIFORGE=false
CONDA_ROOT=""
if [ -f "$CONFIG_FILE" ]; then
    grep -q '"installed_miniforge": true' "$CONFIG_FILE" && INSTALLED_MINIFORGE=true
    CONDA_ROOT="$(sed -n 's/.*"conda_root": *"\([^"]*\)".*/\1/p' "$CONFIG_FILE")"
fi

# Find conda even if the config file is gone.
CONDA_BIN=""
for base in "$CONDA_ROOT" "$HOME/miniforge3" "$HOME/miniconda3" \
            "$HOME/anaconda3" "$HOME/mambaforge"; do
    if [ -n "$base" ] && [ -x "$base/bin/conda" ]; then
        CONDA_BIN="$base/bin/conda"; CONDA_ROOT="$base"; break
    fi
done

# ── 1. the solver environment ────────────────────────────────────────
if [ -n "$CONDA_BIN" ] && [ -d "$CONDA_ROOT/envs/$ENV_NAME" ]; then
    if confirm "Remove the '$ENV_NAME' Python environment (~1 GB)?"; then
        "$CONDA_BIN" env remove -n "$ENV_NAME" -y && note "Environment removed. ✓"
    else
        note "Keeping the environment."
    fi
else
    note "No '$ENV_NAME' environment found — nothing to remove there."
fi

# ── 2. Miniforge (only if Diatom installed it) ───────────────────────
if $INSTALLED_MINIFORGE && [ -n "$CONDA_ROOT" ] && [ -d "$CONDA_ROOT" ]; then
    echo
    note "The Diatom installer originally installed Miniforge at:"
    note "  $CONDA_ROOT"
    if confirm_no "Remove Miniforge entirely (~500 MB)? Only do this if nothing else on your machine uses it."; then
        rm -rf "$CONDA_ROOT" && note "Miniforge removed. ✓"
    else
        note "Keeping Miniforge."
    fi
elif [ -n "$CONDA_ROOT" ]; then
    note "Your conda installation predates Diatom — leaving it untouched."
fi

# ── 3. solve outputs ─────────────────────────────────────────────────
if [ -d "$HOME/Diatom_runs" ]; then
    if confirm_no "Also delete your solve results in ~/Diatom_runs?"; then
        rm -rf "$HOME/Diatom_runs" && note "Solve outputs removed. ✓"
    else
        note "Keeping ~/Diatom_runs."
    fi
fi

# ── 4. the Grasshopper ribbon tab (Diatom UserObjects) ───────────────
# Removes ONLY the .ghuser files that Diatom installed, matched by exact
# name — never a wildcard, so any other UserObjects you have are untouched.
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
GH_PLUGIN_GUID="Grasshopper (b45a29b1-4343-4035-989e-044e8580d9cf)"
UO_DEST="$HOME/Library/Application Support/McNeel/Rhinoceros/8.0/Plug-ins/$GH_PLUGIN_GUID/UserObjects"

# The set of files Diatom ships (fall back to a fixed list if the source
# folder is already gone).
DIATOM_UO_NAMES=""
if [ -d "$PROJECT_DIR/userobjects" ]; then
    for f in "$PROJECT_DIR/userobjects"/*.ghuser; do
        [ -e "$f" ] && DIATOM_UO_NAMES="$DIATOM_UO_NAMES
$(basename "$f")"
    done
fi
if [ -z "$DIATOM_UO_NAMES" ]; then
    DIATOM_UO_NAMES="Diatom Domain.ghuser
Diatom Supports.ghuser
Diatom Loads.ghuser
Diatom Environment.ghuser
Diatom Model.ghuser
Diatom Configurator.ghuser
Diatom Solver.ghuser
Diatom Live Preview.ghuser
Diatom Result.ghuser
Diatom Data.ghuser
Diatom GIF.ghuser"
fi

if [ -d "$UO_DEST" ]; then
    present=0
    while IFS= read -r nm; do
        [ -n "$nm" ] && [ -f "$UO_DEST/$nm" ] && present=$((present+1))
    done <<EOF
$DIATOM_UO_NAMES
EOF
    if [ "$present" -gt 0 ]; then
        if confirm "Remove the Diatom tab from Grasshopper ($present component file(s))?"; then
            removed=0
            while IFS= read -r nm; do
                if [ -n "$nm" ] && [ -f "$UO_DEST/$nm" ]; then
                    rm -f "$UO_DEST/$nm" && removed=$((removed+1))
                fi
            done <<EOF
$DIATOM_UO_NAMES
EOF
            note "Removed $removed Diatom UserObject(s). ✓"
            note "Restart Grasshopper to clear the Diatom tab."
        else
            note "Keeping the Diatom tab."
        fi
    fi
fi

# ── 5. configuration ─────────────────────────────────────────────────
if [ -d "$CONFIG_DIR" ]; then
    if confirm "Remove the Diatom configuration (~/.diatom)?"; then
        rm -rf "$CONFIG_DIR" && note "Configuration removed. ✓"
    fi
fi

echo
bold "✅ Done."
note "Last step: drag the Diatom folder itself to the Trash."
note "(This script doesn't delete the folder it is running from.)"
echo
