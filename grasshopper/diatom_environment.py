# Diatom Environment - paths + python configuration - Rhino 8 Script-Mode
# ────────────────────────────────────────────────────────────────
# Bundles everything machine-specific (where PyTopo3D lives, which
# python runs it, where run folders go) into one JSON spec string.
# Wire the `environment` output to the Diatom MODEL component - that is
# the only connection needed. The Model uses it for its voxel-preview
# subprocess and passes it along inside the model spec, so the Solver
# receives it without a second wire.
#
# The Solver still has its own `environment` input and prefers it when
# something is wired there, so definitions built against the older
# two-wire layout keep working unchanged.
#
# Every input is optional: unconnected inputs are auto-detected /
# defaulted, and the readout shows what was resolved. On a machine where
# the auto-detection works you can drop this component entirely - the
# Solver and Model fall back to the same detection when no environment
# reaches them.
#
# INPUTS (add via ZUI zoom, rename each; type hint str, ITEM access):
#   output_dir   str   Folder where run folders are created
#                      [~/Diatom_runs]
#   run_name     str   Subfolder name for a run [gh_run]
#   conda_env    str   Conda env with the solver packages [diatom]
#   python_path  str   Full path to a python executable - overrides the
#                      conda lookup [auto-detect]
#   project_dir  str   Path to the PyTopo3D folder (contains
#                      topo_runner.py) [auto-detect]
#
# OUTPUTS:
#   environment  str - connect to Diatom Model `environment`. The Solver
#                picks it up from there; no second wire needed.
# ────────────────────────────────────────────────────────────────

import json
import os

SPEC_NAME = "diatom_environment"

DEFAULT_CONDA_ENV = "diatom"

# Tooltips for the input params (hover text; defaults in brackets).
# Applied on every run, so a rebuilt component picks them up automatically.
INPUT_HINTS = {
    "output_dir":  "Folder where run folders are created. [~/Diatom_runs]",
    "run_name":    "Subfolder name for a run. [gh_run]",
    "conda_env":   "Name of the conda environment with the solver "
                   "packages. [diatom]",
    "python_path": "Full path to a python executable with the solver "
                   "packages - overrides the conda lookup. [auto-detect]",
    "project_dir": "Path to the PyTopo3D folder (contains topo_runner.py). "
                   "[auto-detect]",
}


def apply_input_hints(hints):
    """Set tooltip descriptions on the input params (idempotent)."""
    try:
        for p in ghenv.Component.Params.Input:
            hint = hints.get(p.NickName)
            if hint and p.Description != hint:
                p.Description = hint
    except Exception:
        pass


_messages = []


def log(msg):
    _messages.append(str(msg))


def val(name, fallback):
    """Default for unconnected (None) or never-added inputs."""
    x = globals().get(name)
    return fallback if x is None else x


def clean_path(p):
    """Strip whitespace and stray quotes that sneak in via text panels."""
    return str(p).strip().strip('"').strip("'").rstrip("/\\") if p else ""


def default_output_dir():
    return os.path.join(os.path.expanduser("~"), "Diatom_runs")


def read_diatom_config():
    """Read ~/.diatom/config.json (written by the Diatom installer).
    Returns a dict, or {} when the file is missing or unreadable."""
    try:
        path = os.path.join(os.path.expanduser("~"), ".diatom",
                            "config.json")
        if os.path.isfile(path):
            with open(path) as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def detect_project_dir():
    """Best-effort location of the Diatom/PyTopo3D folder (contains
    topo_runner.py). Mirrored by Diatom Model / Diatom Solver.
    Priority: installer config > PYTOPO3D_DIR env var > known folders."""
    home = os.path.expanduser("~")
    candidates = [read_diatom_config().get("project_dir", ""),
                  os.environ.get("PYTOPO3D_DIR", "")]
    for base in (os.path.join(home, "dev"), home,
                 os.path.join(home, "Documents")):
        candidates.append(os.path.join(base, "Diatom"))
        candidates.append(os.path.join(base, "PyTopo3D_new"))
        candidates.append(os.path.join(base, "PyTopo3D"))
    for cand in candidates:
        cand = clean_path(cand)
        if cand and os.path.isfile(os.path.join(cand, "topo_runner.py")):
            return cand
    return ""


def find_python(env_name, override, log):
    """
    Locate the python executable of a conda environment, cross-platform.
    Priority: explicit python_path > installer config > known conda
    install locations (per OS) > whatever python/python3 is on PATH
    (last resort). Returns (path_or_None, error_message_or_None).
    """
    if override:
        if os.path.isfile(override):
            return override, None
        return None, ("python_path is set but does not exist: %s" % override)

    cfg_python = clean_path(read_diatom_config().get("python_path", ""))
    if cfg_python and os.path.isfile(cfg_python):
        return cfg_python, None

    home = os.path.expanduser("~")
    if os.name == "nt":  # Windows
        bases = [
            os.path.join(home, "miniconda3"),
            os.path.join(home, "anaconda3"),
            os.path.join(home, "miniforge3"),
            os.path.join(home, "mambaforge"),
            os.path.join(home, "AppData", "Local", "miniconda3"),
            os.path.join(home, "AppData", "Local", "anaconda3"),
            r"C:\ProgramData\miniconda3",
            r"C:\ProgramData\anaconda3",
            r"C:\ProgramData\Anaconda3",
        ]
        rel = os.path.join("envs", env_name, "python.exe")
    else:  # macOS / Linux
        bases = [
            os.path.join(home, "miniconda3"),
            os.path.join(home, "anaconda3"),
            os.path.join(home, "miniforge3"),
            os.path.join(home, "mambaforge"),
            "/opt/miniconda3",
            "/opt/anaconda3",
            "/opt/homebrew/Caskroom/miniconda/base",
            "/opt/homebrew/Caskroom/miniforge/base",
            "/usr/local/Caskroom/miniconda/base",
        ]
        rel = os.path.join("envs", env_name, "bin", "python")

    tried = []
    for base in bases:
        cand = os.path.join(base, rel)
        tried.append(cand)
        if os.path.isfile(cand):
            return cand, None

    import shutil
    for name in (("python", "python3") if os.name == "nt"
                 else ("python3", "python")):
        found = shutil.which(name)
        if found:
            log("WARNING: conda env '%s' not found in the usual locations - "
                "using %s from PATH. If runs fail to start, set the "
                "`python_path` input to your conda env's python executable."
                % (env_name, found))
            return found, None

    return None, (
        "Could not find python for conda env '%s'. Checked:\n  %s\n"
        "Set the `python_path` input to the full path of the env's python "
        "executable (find it with: conda run -n %s python -c "
        "\"import sys; print(sys.executable)\")."
        % (env_name, "\n  ".join(tried), env_name)
    )


import Grasshopper  # noqa: E402


def add_warning(msg):
    log("WARNING: " + msg)
    ghenv.Component.AddRuntimeMessage(
        Grasshopper.Kernel.GH_RuntimeMessageLevel.Warning, msg
    )


environment = None

try:
    apply_input_hints(INPUT_HINTS)

    _outdir = clean_path(val("output_dir", "")) or default_output_dir()
    _runname = str(val("run_name", "")).strip() or "gh_run"
    _condaenv = str(val("conda_env", "")).strip() or DEFAULT_CONDA_ENV
    _pypath = clean_path(val("python_path", ""))
    _projdir = clean_path(val("project_dir", "")) or detect_project_dir()

    python, py_err = find_python(_condaenv, _pypath, log)
    if py_err:
        add_warning(py_err)

    if not _projdir:
        add_warning("PyTopo3D folder not found automatically - set the "
                    "`project_dir` input to the folder that contains "
                    "topo_runner.py")
    elif not os.path.isfile(os.path.join(_projdir, "topo_runner.py")):
        add_warning("topo_runner.py not found in: %s" % _projdir)

    environment = json.dumps({
        "spec": SPEC_NAME,
        "version": 1,
        "output_dir": _outdir,
        "run_name": _runname,
        "conda_env": _condaenv,
        "python_path": _pypath,
        "project_dir": _projdir,
        "python": python or "",
    })

    log("environment ready:")
    log("  output_dir  = %s" % _outdir)
    log("  run_name    = %s" % _runname)
    log("  project_dir = %s" % (_projdir or "NOT FOUND"))
    log("  python      = %s" % (python or "NOT FOUND"))

except Exception as e:
    import traceback
    environment = None
    log("SCRIPT ERROR: %s\n%s" % (e, traceback.format_exc()))

print("\n".join(_messages))
