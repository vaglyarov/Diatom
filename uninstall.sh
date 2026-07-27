#!/bin/bash
# ────────────────────────────────────────────────────────────────────
#  Diatom uninstaller — macOS
#
#  Removes what install.sh created, asking before every step. Anything
#  that was on your machine BEFORE you installed Diatom is left alone:
#    1. The "diatom" conda environment (~1 GB) — offered for removal
#       only if the Diatom installer is the one that created it. If it
#       already existed, Diatom merely borrowed it, and it is kept
#       unless you insist. Diatom v0.1.0 used the name "pytopo3d"
#       instead (upstream PyTopo3D's own name); if that one is still
#       around it is offered separately, and kept by default.
#    2. Miniforge itself — ONLY if the Diatom installer installed it,
#       and only at the exact path it was installed to. A conda that was
#       already on your machine is never touched.
#    3. Your solve outputs in ~/Diatom_runs (kept by default).
#    4. The Diatom Grasshopper components — matched by exact filename,
#       never a wildcard, so your own UserObjects are safe.
#    5. The ~/.diatom configuration folder.
#  Finally it reminds you to drag the Diatom folder to the Trash —
#  the script does not delete the folder it is running from.
#
#  Usage:  cd <the Diatom folder> && bash uninstall.sh
# ────────────────────────────────────────────────────────────────────
set -u

ENV_NAME="diatom"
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
CREATED_ENV=unknown   # yes | no | unknown (configs written before v0.1.1
                      # have no record, so we must not assume ownership)
RECORDED_ROOT=""
if [ -f "$CONFIG_FILE" ]; then
    grep -q '"installed_miniforge": true' "$CONFIG_FILE" && INSTALLED_MINIFORGE=true
    if grep -q '"created_env"' "$CONFIG_FILE"; then
        if grep -q '"created_env": true' "$CONFIG_FILE"; then
            CREATED_ENV=yes
        else
            CREATED_ENV=no
        fi
    fi
    RECORDED_ROOT="$(sed -n 's/.*"conda_root": *"\([^"]*\)".*/\1/p' "$CONFIG_FILE")"
fi

# Find conda even if the config file is gone. This may land on a different
# conda than the one recorded above — which is why the two are kept apart:
# the "Diatom installed it" flag belongs to $RECORDED_ROOT alone, and must
# never be allowed to authorize deleting whatever conda we happen to find.
CONDA_BIN=""
CONDA_ROOT=""
for base in "$RECORDED_ROOT" "$HOME/miniforge3" "$HOME/miniconda3" \
            "$HOME/anaconda3" "$HOME/mambaforge"; do
    if [ -n "$base" ] && [ -x "$base/bin/conda" ]; then
        CONDA_BIN="$base/bin/conda"; CONDA_ROOT="$base"; break
    fi
done

# ── 1. the solver environment ────────────────────────────────────────
# Only if the Diatom installer created it — never an environment that was
# already here and which Diatom merely borrowed.
if [ -n "$CONDA_BIN" ] && [ -d "$CONDA_ROOT/envs/$ENV_NAME" ]; then
    case "$CREATED_ENV" in
        yes)
            if confirm "Remove the '$ENV_NAME' Python environment (~1 GB)?"; then
                "$CONDA_BIN" env remove -n "$ENV_NAME" -y && note "Environment removed. ✓"
            else
                note "Keeping the environment."
            fi ;;
        no)
            echo
            note "The '$ENV_NAME' environment was NOT created by Diatom — it was"
            note "already on this machine, and Diatom simply used it."
            note "It is left alone by default, in case you still need it."
            note "  $CONDA_ROOT/envs/$ENV_NAME"
            if confirm_no "Remove it anyway?"; then
                "$CONDA_BIN" env remove -n "$ENV_NAME" -y && note "Environment removed. ✓"
            else
                note "Keeping the environment."
            fi ;;
        *)
            echo
            note "There is no record of who created the '$ENV_NAME' environment,"
            note "so it cannot be told apart from one you made yourself."
            note "  $CONDA_ROOT/envs/$ENV_NAME"
            note "Say no if you are not sure — it only costs disk space."
            if confirm_no "Remove it?"; then
                "$CONDA_BIN" env remove -n "$ENV_NAME" -y && note "Environment removed. ✓"
            else
                note "Keeping the environment."
            fi ;;
    esac
else
    note "No '$ENV_NAME' environment found — nothing to remove there."
fi

# ── 1b. the "pytopo3d" environment left by Diatom v0.1.0 ─────────────
# v0.1.0 named its environment "pytopo3d" — the same name upstream
# PyTopo3D uses, which is exactly why later versions switched to
# "diatom". It is only offered for removal when the recorded
# python_path proves *this* Diatom install was the one using it, and
# always defaults to no: v0.1.0 kept no record of whether it created
# that environment or adopted one the user already had.
LEGACY_ENV="pytopo3d"
RECORDED_PYTHON=""
[ -f "$CONFIG_FILE" ] && RECORDED_PYTHON="$(sed -n 's/.*"python_path": *"\([^"]*\)".*/\1/p' "$CONFIG_FILE")"
case "$RECORDED_PYTHON" in
    *"/envs/$LEGACY_ENV/"*)
        if [ -n "$CONDA_BIN" ] && [ -d "$CONDA_ROOT/envs/$LEGACY_ENV" ]; then
            echo
            note "This machine also has the '$LEGACY_ENV' environment that Diatom"
            note "v0.1.0 used (~1 GB). Diatom no longer needs it."
            note "  $CONDA_ROOT/envs/$LEGACY_ENV"
            note "If you also use upstream PyTopo3D, this may be ITS environment —"
            note "v0.1.0 kept no record either way, so say no if you are unsure."
            if confirm_no "Remove the old '$LEGACY_ENV' environment?"; then
                "$CONDA_BIN" env remove -n "$LEGACY_ENV" -y && note "Old environment removed. ✓"
            else
                note "Keeping '$LEGACY_ENV'."
            fi
        fi ;;
esac

# ── 2. Miniforge (only if Diatom installed it) ───────────────────────
# Guarded on the recorded path, not the one just found: if Diatom's own
# Miniforge is gone, the flag must not transfer to somebody else's conda.
# Second line of defence on the recorded path. install.sh already refuses to
# put Miniforge anywhere but a new folder, but config.json is a plain text
# file a user could edit or corrupt, and this branch runs "rm -rf" on whatever
# it says. Anything that is not plausibly a conda root gets refused outright.
safe_to_remove() {
    local p="${1%/}"
    case "$p" in
        "" | / | /bin | /sbin | /usr | /usr/* | /etc | /etc/* | /var | /var/* \
        | /System | /System/* | /Library | /Library/* | /Applications \
        | /Applications/* | /Volumes | /private | /private/* | /opt | /Users \
        | /tmp) return 1 ;;
    esac
    [ "$p" = "$HOME" ] && return 1
    # a real conda root has a conda binary in it
    [ -x "$p/bin/conda" ] || return 1
    return 0
}

if $INSTALLED_MINIFORGE && [ -n "$RECORDED_ROOT" ] && [ -d "$RECORDED_ROOT" ] \
   && ! safe_to_remove "$RECORDED_ROOT"; then
    echo
    note "The recorded Miniforge location does not look like a conda"
    note "installation, so it will NOT be removed automatically:"
    note "  $RECORDED_ROOT"
    note "If that path is wrong, delete it yourself after checking it."
    INSTALLED_MINIFORGE=false
fi

if $INSTALLED_MINIFORGE && [ -n "$RECORDED_ROOT" ] && [ -d "$RECORDED_ROOT" ]; then
    echo
    note "The Diatom installer originally installed Miniforge at:"
    note "  $RECORDED_ROOT"
    if confirm_no "Remove Miniforge entirely (~500 MB)? Only do this if nothing else on your machine uses it."; then
        rm -rf "$RECORDED_ROOT" && note "Miniforge removed. ✓"
    else
        note "Keeping Miniforge."
    fi
elif $INSTALLED_MINIFORGE; then
    note "The Miniforge that Diatom installed is no longer at the recorded"
    note "location — nothing to remove."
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
PLUGINS_DIR="$HOME/Library/Application Support/McNeel/Rhinoceros/8.0/Plug-ins"

# Resolve the folder the same way install.sh does, so files are never
# orphaned in a Grasshopper plugin folder with a different GUID.
UO_DEST="$PLUGINS_DIR/$GH_PLUGIN_GUID/UserObjects"
if [ ! -d "$UO_DEST" ]; then
    for d in "$PLUGINS_DIR"/Grasshopper\ \(*\); do
        if [ -d "$d/UserObjects" ]; then UO_DEST="$d/UserObjects"; break; fi
    done
fi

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
