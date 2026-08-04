# Diatom Solver - PyTopo3D Grasshopper Interface - Rhino 8 SDK-Mode v10
# ────────────────────────────────────────────────────────────────
# WHAT'S NEW vs v9:
#   • The in-run live preview (the evolving design drawn in the
#     viewport) is shown/hidden by the DIATOM LIVE PREVIEW component's
#     preview toggle (eye icon) now - the solver locates that component
#     by following the wires through the Configurator. The solver's own
#     eye icon only gates it when no Live Preview component is wired
#     (e.g. a reattached run from an older setup).
#   • The instance overrides get_ClippingBox to report the live mesh's
#     bounds: Grasshopper skips the custom preview pass whenever no
#     visible component reports preview geometry, which is what made
#     the live mesh appear only while the Diatom Model (whose
#     sample_voxel box fed that census) was visible.
#   • The `MODEL` handle to a finished run carries a per-run `finished`
#     stamp. Without it, re-running into the same run folder produced a
#     byte-identical handle, so the Diatom Result component's cache
#     never invalidated and it kept showing the PREVIOUS run's result.
#
# WHAT'S NEW vs v8 (the netlist restructure):
#   • The solver reads ONE `model` spec (from the new Diatom Model
#     component - domain + supports + loads + grid merged) and ONE
#     `configure` spec (from the Diatom Configurator - all settings,
#     with the Live Preview and GIF specs embedded inside it).
#   • Machine config (output_dir, run_name, conda_env, python_path,
#     project_dir) moved into the new Diatom Environment component.
#     Wire that to the Diatom MODEL, not here - the Model passes it
#     along inside the model spec. The `environment` input below still
#     works and takes priority when wired, so older two-wire
#     definitions are unaffected. With neither, auto-detection kicks in.
#   • The conditions preview (support crosses / load arrows / domain
#     cell crosses + the voxelization readout) moved to the Diatom Model
#     component - ITS preview toggle shows/hides the markers now.
#   • New `reset` input (wire a Button): cancels any active run and
#     wipes this component's cached result/state.
#   • Outputs are down to three: `status` (the event log + live
#     progress line), `MODEL` (the JSON handle to the finished run -
#     wire to Diatom Result), and `data` (histories + model info -
#     wire to Diatom Data).
#   • The evolving design during a solve is DRAWN into the viewport by
#     this component (enable it via the Diatom Live Preview component
#     wired into the Configurator) - there is no preview_mesh output.
#     The DIATOM LIVE PREVIEW component's preview toggle (eye icon)
#     shows/hides it. The final result mesh is displayed by the Diatom
#     Result component.
#   • The `data` volume history is the GEOMETRY's volume in model
#     units^3 per iteration (thresholded solid cells x cell volume) -
#     not the constraint-held volume fraction, which never moves.
#
# HISTORY (v5-v8): voxelization preview + Topos-style markers; live
# preview + convergence histories; threshold explorer; split component
# graph; SDK-mode viewport drawing; run reattach via run_state.json.
#
# INPUTS - exactly these, IN THIS ORDER (add via ZUI zoom, rename each;
# type hint + access as noted; the SDK-mode RunScript signature matches
# them by position):
#   reset        bool, ITEM   Button: cancel + clear cached result/state
#   run          bool, ITEM   Toggle: True starts a run, False cancels
#   model        str,  ITEM   From Diatom Model (required)
#   configure    str,  ITEM   From Diatom Configurator (optional → defaults)
#
# There is deliberately NO `environment` input: wire Diatom Environment to
# the Diatom Model, which passes the spec along inside `model`.
#
# OUTPUTS - exactly these, IN THIS ORDER:
#   status  - THIS IS THE BUILT-IN `out` PARAM, renamed to `status`
#             (event log + the live one-line progress readout - connect
#             a Panel). Do not add a separate status param. In SDK mode
#             the RunScript return tuple fills the params AFTER `out`,
#             so the 2 outputs below map to the returned values in order.
#   MODEL   - str - JSON handle to the finished run - wire to the
#             Diatom Result `model` input
#   data    - str - histories + model info - wire to the Diatom Data
#             `data` input
#
# MIGRATING A v8 SOLVER ON THE CANVAS:
#   1. Zoom in. Remove inputs `domain_spec`, `supports_spec`,
#      `forces_spec`, `options_spec`, `preview_spec`, `gif_spec`,
#      `output_dir`, `run_name`, `conda_env`, `python_path`,
#      `project_dir`, `bake` (minus button on each).
#   2. Add inputs so the order reads: `reset`, `run`, `model`,
#      `configure` (all ITEM; reset/run bool, rest str). If the component
#      still has an `environment` input from an earlier version, remove it
#      - RunScript matches inputs BY POSITION, so a leftover one shifts
#      every argument and the component errors on its signature.
#   3. Remove outputs `progress`, `result_mesh`, `done`, `voxel_info`,
#      `preview_mesh`, `objective_history`, `volume_history`; rename
#      `result_spec` to `MODEL` and add a `data` output after it.
#   4. Paste this script. Wire: Diatom Model `model` -> `model`,
#      Diatom Configurator `settings` -> `configure`, Button -> `reset`,
#      Toggle -> `run`, `MODEL` -> Diatom Result, `data` -> Diatom Data.
#      Diatom Environment goes to the Diatom Model, not here.
#   The input/output ORDER matters in SDK mode - if the component errors
#   about the RunScript signature, check the order against the lists
#   above.
#
# NOTES:
#   • No Timer component is needed: while a run is active the component
#     re-schedules its own solution.
#   • Quitting Rhino mid-run does NOT kill the solve - it keeps running in
#     the background. Reopen the file with the `run` toggle still True and
#     the component reattaches: progress tracking resumes, or the finished
#     result is imported. Toggle `run` off to cancel the orphaned run.
# ────────────────────────────────────────────────────────────────

import os
import json
import re
import struct
import subprocess
import time

import System
import Rhino
import Rhino.Geometry as rg
import Grasshopper
import scriptcontext as sc

# Defaults applied when `configure` is not connected (kept in sync with
# the Diatom Configurator component).
PV_OFF = {"enabled": False, "frequency": 10, "keep_frames": False}
GIF_OFF = {"enabled": False, "frequency": 5, "style": "isometric", "fps": 8}
OPTION_DEFAULTS = {
    # rmin_units = minimum member size in MODEL UNITS; 0 = auto, which the
    # runner resolves to the legacy 1.5 voxels. `rmin` is kept so settings
    # specs written by an older Configurator still carry their voxel radius.
    "volfrac": 0.3, "penal": 3.0, "rmin_units": 0.0, "rmin": 1.5,
    "maxloop": 200, "tolx": 0.01,
    "iso_threshold": 0.5, "remove_islands": True,
    "symmetry": "",
    "bake": False,
}

DEFAULT_CONDA_ENV = "diatom"

# Live in-run preview drawing (shaded, drawn in DrawViewportMeshes)
LIVE_COLOR = System.Drawing.Color.FromArgb(120, 200, 160)

# Tooltips for the input params (hover text; defaults in brackets).
# Applied on every run, so a rebuilt component picks them up automatically.
INPUT_HINTS = {
    "reset":       "Wire a Button: cancels any active run and clears the "
                   "cached result/state.",
    "run":         "True: start a run (or reattach to one from a previous "
                   "session). False: cancel the active run. [False]",
    "model":       "Wire from a Diatom Model component. Required.",
    "configure":   "Wire from a Diatom Configurator component. "
                   "[all defaults]",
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


def clean_path(p):
    """Strip whitespace and stray quotes that sneak in via text panels."""
    return str(p).strip().strip('"').strip("'").rstrip("/\\") if p else ""


# ── environment (shared defaults with the Diatom Environment component) ─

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
    topo_runner.py). Mirrors the Diatom Environment component.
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
                "using %s from PATH. If the run fails to start, set the "
                "Diatom Environment `python_path` input to your conda "
                "env's python executable." % (env_name, found))
            return found, None

    return None, (
        "Could not find python for conda env '%s'. Checked:\n  %s\n"
        "Wire a Diatom Environment component and set its `python_path` "
        "input (find the path with: conda run -n %s python -c "
        "\"import sys; print(sys.executable)\")."
        % (env_name, "\n  ".join(tried), env_name)
    )


def parse_environment(spec_str, log):
    """Parse the environment spec, or build the auto-detect fallback.
    Returns a dict: output_dir, run_name, conda_env, python_path,
    project_dir, python (resolved exe or ''), errors (list)."""
    env = {
        "output_dir": default_output_dir(),
        "run_name": "gh_run",
        "conda_env": DEFAULT_CONDA_ENV,
        "python_path": "",
        "project_dir": "",
        "python": "",
        "errors": [],
    }
    wired = spec_str is not None and str(spec_str).strip()
    if wired:
        try:
            data = json.loads(str(spec_str))
        except Exception as e:
            env["errors"].append("environment is not valid JSON (%s) - "
                                 "wire it from a Diatom Environment "
                                 "component" % e)
            data = {}
        if data and data.get("spec") != "diatom_environment":
            env["errors"].append("environment does not come from a Diatom "
                                 "Environment component (got: %.60s...)"
                                 % str(spec_str))
            data = {}
        for key in ("output_dir", "run_name", "conda_env", "python_path",
                    "project_dir", "python"):
            if data.get(key):
                env[key] = data[key]

    if not env["project_dir"]:
        env["project_dir"] = detect_project_dir()
    if not env["project_dir"]:
        env["errors"].append(
            "PyTopo3D folder not found - wire a Diatom Environment "
            "component and set its `project_dir` input")
    elif not os.path.isfile(os.path.join(env["project_dir"],
                                         "topo_runner.py")):
        env["errors"].append("topo_runner.py not found in: %s"
                             % env["project_dir"])

    if not env["python"]:
        python, py_err = find_python(str(env["conda_env"]),
                                     clean_path(env["python_path"]), log)
        if py_err:
            env["errors"].append(py_err)
        env["python"] = python or ""
    return env


STATE_VERSION = 16  # bump when the script changes; stale cached state is discarded


def _state_key():
    return "diatom_" + str(ghenv.Component.InstanceGuid)


def _blank_state():
    return {
        "version": STATE_VERSION,
        "phase": "idle",       # idle | running | done | error | cancelled
        "proc": None,
        "pid": None,           # OS pid; persisted in run_state.json for reattach
        "reattached": False,   # True when tracking a run this state didn't start
        "run_dir": None,
        "console": None,       # open file handle for the child's console
        "started": None,
        "maxloop": 0,
        "result_spec": None,   # JSON handle for the Diatom Result component
        "summary": "",
        "convergence": "",     # how the finished run's loop ended (one line)
        "last_run": False,     # previous value of the `run` input
        "last_reset": False,   # previous value of the `reset` input
        # live preview + convergence (updated while running)
        "live_enabled": False, # was live preview on when this run started?
        "live_iter": -1,       # iteration of the cached live mesh
        "live_mesh": None,     # cached rg.Mesh of the evolving design
        "hist_obj": [],        # objective per iteration (from the log)
        "hist_vol": [],        # volume FRACTION per iteration (from the log)
        "hist_solid": [],      # thresholded solid CELL COUNT per iteration
        "hist_time": [],       # seconds per iteration (drives the ETA)
        # for converting fractions into real material volume (parsed from
        # the run's own log + config, so they always match the run)
        "design_cells": None,  # designable cell count of the tracked run
        "solid_cells": 0,      # forced-solid cell count
        "cell_vol": None,      # one grid cell's volume in model units^3
    }


def get_state():
    """Returns (state, fresh). fresh=True means the cached state was just
    (re)built - i.e. Rhino restarted or the script was updated - so a
    background run from a previous session may need reattaching."""
    st = sc.sticky.get(_state_key())
    fresh = st is None or st.get("version") != STATE_VERSION
    if fresh:
        st = _blank_state()
        sc.sticky[_state_key()] = st
    return st, fresh


def schedule_recheck(ms=1500):
    """Ask Grasshopper to re-run this component in `ms` milliseconds."""
    gh_doc = ghenv.Component.OnPingDocument()
    if gh_doc is None:
        return

    def _expire(doc):
        try:
            ghenv.Component.ExpireSolution(False)
        except Exception:
            pass

    gh_doc.ScheduleSolution(
        ms, Grasshopper.Kernel.GH_Document.GH_ScheduleDelegate(_expire)
    )


# ── run-folder bookkeeping (reattach support) ───────────────────────────
# run_state.json is written next to the config when a run starts. It lets a
# component that lost its in-memory state (Rhino restart, script update)
# find the run again: pid for liveness checks + cancel, started/maxloop for
# the progress display, handled=True once a result has been imported.

def resolve_run_dir(env):
    """The run folder implied by the environment."""
    _outdir = clean_path(env["output_dir"])
    if not _outdir:
        return ""
    name = str(env["run_name"]).strip() or "gh_run"
    return os.path.join(_outdir, name)


def read_run_state(run_dir):
    if not run_dir:
        return None
    path = os.path.join(run_dir, "run_state.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path) as f:
            data = json.load(f)
        return data if data.get("spec") == "diatom_run_state" else None
    except Exception:
        return None


def write_run_state(run_dir, pid, started, maxloop):
    info = {
        "spec": "diatom_run_state",
        "pid": int(pid),
        "started": float(started),
        "started_iso": time.strftime("%Y-%m-%d %H:%M:%S",
                                     time.localtime(started)),
        "maxloop": int(maxloop),
        "handled": False,
    }
    with open(os.path.join(run_dir, "run_state.json"), "w") as f:
        json.dump(info, f, indent=2)


def mark_run_handled(run_dir):
    """Record that this run's outcome was shown/imported, so a later
    reattach knows not to bake the same result twice."""
    path = os.path.join(run_dir, "run_state.json")
    try:
        with open(path) as f:
            info = json.load(f)
        info["handled"] = True
        with open(path, "w") as f:
            json.dump(info, f, indent=2)
    except Exception:
        pass


def pid_alive(pid):
    """Is the process with this pid still running? Uses .NET (works on both
    Windows and macOS in Rhino); falls back to os.kill(pid, 0) on posix.
    A pid recycled by some non-python program counts as dead."""
    if not pid:
        return False
    pid = int(pid)
    try:
        p = System.Diagnostics.Process.GetProcessById(pid)
        try:
            if p.HasExited:
                return False
        except Exception:
            pass
        try:
            if "python" not in p.ProcessName.lower():
                return False
        except Exception:
            pass
        return True
    except Exception:
        pass
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    return False


def kill_pid(pid):
    try:
        System.Diagnostics.Process.GetProcessById(int(pid)).Kill()
        return True
    except Exception:
        pass
    if os.name != "nt":
        try:
            os.kill(int(pid), 15)  # SIGTERM, same as Popen.terminate()
            return True
        except OSError:
            return False
    return False


def read_run_config(run_dir):
    """The topo_config.json a run was started with (source of truth for
    that run's settings), or {} if unreadable."""
    try:
        with open(os.path.join(run_dir, "topo_config.json")) as f:
            return json.load(f)
    except Exception:
        return {}


def try_adopt_run(state, log, adopt_seen_results, env):
    """
    Look in the run folder for a previous session's run that this component
    is not tracking, and adopt it: still running -> resume progress
    tracking via its pid; finished -> import the result. Returns True if a
    run was adopted. adopt_seen_results=True also re-imports a result that
    was already handled once (used after a restart to repopulate the
    outputs - the result is loaded again but NOT baked again).
    """
    run_dir = resolve_run_dir(env)
    prev = read_run_state(run_dir)
    if not prev:
        return False

    state_common = {
        "run_dir": run_dir,
        "proc": None,
        "console": None,
        "started": float(prev.get("started") or time.time()),
        "maxloop": int(prev.get("maxloop") or 0),
        "pid": prev.get("pid"),
        "reattached": True,
        "result_spec": None,
        # honor whatever live-preview setting the adopted run started with
        "live_enabled": bool(read_run_config(run_dir).get("live_preview",
                                                          False)),
    }

    if os.path.exists(os.path.join(run_dir, "status.json")):
        if prev.get("handled") and not adopt_seen_results:
            return False
        state.update(state_common)
        log("Found a finished run from a previous session in %s - "
            "importing its result." % run_dir)
        finish_run(state, log, env, allow_bake=not prev.get("handled"))
        log("Toggle `run` off and on again to start a fresh run.")
        return True

    if prev.get("pid") and pid_alive(prev["pid"]):
        state.update(state_common)
        state["phase"] = "running"
        log("A solver from a previous session is still running in %s "
            "(pid %s) - reattached to it." % (run_dir, prev["pid"]))
        log("Toggle `run` off to cancel it.")
        return True

    return False


def orphan_note(env):
    """One-liner about an untracked previous run, shown while idle."""
    run_dir = resolve_run_dir(env)
    prev = read_run_state(run_dir)
    if not prev:
        return None
    if os.path.exists(os.path.join(run_dir, "status.json")):
        if not prev.get("handled"):
            return ("A finished run from a previous session is waiting in "
                    "%s - flip `run` True to import it." % run_dir)
        return None
    if prev.get("pid") and pid_alive(prev["pid"]):
        return ("A solver from a previous session is still running in %s "
                "(pid %s) - flip `run` True to reattach to it."
                % (run_dir, prev["pid"]))
    return None


# ── spec parsing ────────────────────────────────────────────────────────

def parse_settings(spec_str):
    """
    Parse the `configure` spec from the Diatom Configurator.
    Unconnected input → all defaults, live preview + GIF off.
    Accepts the legacy "diatom_options" spec (pre-Configurator) too.
    Returns (options_dict, error_or_None); the dict always carries
    "live_preview" and "gif" sub-dicts.
    """
    options = dict(OPTION_DEFAULTS)
    options["live_preview"] = dict(PV_OFF)
    options["gif"] = dict(GIF_OFF)
    if spec_str is None or not str(spec_str).strip():
        return options, None
    try:
        data = json.loads(str(spec_str))
    except Exception as e:
        return options, ("configure is not valid JSON (%s) - wire it "
                         "from a Diatom Configurator component" % e)
    if data.get("spec") not in ("diatom_settings", "diatom_options"):
        return options, ("configure does not come from a Diatom "
                         "Configurator component (got: %.60s...)"
                         % str(spec_str))
    for key in OPTION_DEFAULTS:
        if key in data:
            options[key] = data[key]
    for sub, fallback in (("live_preview", PV_OFF), ("gif", GIF_OFF)):
        raw = data.get(sub)
        if isinstance(raw, dict):
            merged = dict(fallback)
            for key in fallback:
                if key in raw:
                    merged[key] = raw[key]
            options[sub] = merged
    return options, None


def parse_model(spec_str):
    """
    Parse the `model` spec from the Diatom Model component: grid +
    bounds + mesh dicts for domain/voids/solids/supports/loads.
    Returns (dict, error_or_None).
    """
    if spec_str is None or not str(spec_str).strip():
        return None, ("no model - connect a Diatom Model component to "
                      "`model`")
    try:
        data = json.loads(str(spec_str))
    except Exception as e:
        return None, ("model is not valid JSON (%s) - wire it from a "
                      "Diatom Model component" % e)
    if data.get("spec") != "diatom_model":
        return None, ("model does not come from a Diatom Model component "
                      "(got: %.60s...)" % str(spec_str))
    try:
        out = {
            "domain": data["domain"],
            "voids": data.get("voids", []),
            "solids": data.get("solids", []),
            "supports": data.get("supports", []),
            "loads": data.get("loads", []),
            "bounds_min": [float(v) for v in data["bounds_min"]],
            "bounds_max": [float(v) for v in data["bounds_max"]],
            "voxel_size": float(data["voxel_size"]),
            "nelx": int(data["nelx"]),
            "nely": int(data["nely"]),
            "nelz": int(data["nelz"]),
            # The environment spec the Model carried through, so it only has
            # to be wired once (to the Model) instead of here as well. May
            # be absent: older model specs predate it, and the Model omits it
            # when its own `environment` input is unwired. Consumers read
            # this dict by explicit key, so carrying an extra one is inert.
            "environment": data.get("environment"),
        }
    except Exception as e:
        return None, ("model is malformed (%s) - re-run the Diatom Model "
                      "component" % e)
    if not out["domain"].get("faces"):
        return None, "model contains an empty domain mesh"
    if not out["loads"]:
        return None, "model contains no load regions"
    if not out["supports"]:
        return None, "model contains no support regions"
    return out, None


def convergence_text(conv):
    """One line on how the optimizer's loop ended. A run that stops on
    maxloop is still mid-flight: the design is smoother and fatter than
    its settled shape, which is the usual explanation for 'the finer grid
    lost its branching' - finer grids need more iterations, not just more
    time per iteration."""
    if not conv:
        return ""
    try:
        reason = conv.get("stop_reason")
        if reason == "topology":
            return ("Settled after %d iterations - only %.3g of the material "
                    "still moving. (change %.4g never reached tolx %.4g; that "
                    "one is a max over single cells, so on a fine grid a few "
                    "flickering cells hold it up long after the design stops "
                    "moving.)"
                    % (conv["iterations"], conv["final_topology_change"],
                       conv["final_change"], conv["tolx"]))
        if reason == "tolx" or (reason is None and conv.get("converged")):
            return ("Converged after %d iterations (change %.4g <= tolx %.4g)."
                    % (conv["iterations"], conv["final_change"], conv["tolx"]))
        return ("NOT CONVERGED: stopped at maxloop %d with change %.4g "
                "(> tolx %.4g) - raise maxloop for a settled design."
                % (conv["maxloop"], conv["final_change"], conv["tolx"]))
    except Exception:
        return ""


def model_info_text(model):
    """The Data-panel readout: elements / DOFs / size."""
    if not model:
        return ""
    nelx, nely, nelz = model["nelx"], model["nely"], model["nelz"]
    elements = nelx * nely * nelz
    dofs = 3 * (nelx + 1) * (nely + 1) * (nelz + 1)
    size = [model["bounds_max"][i] - model["bounds_min"][i]
            for i in range(3)]
    return ("Elements: %s (%d x %d x %d)\nDOFs: %s\n"
            "Size: %.4g x %.4g x %.4g model units"
            % (format(elements, ","), nelx, nely, nelz,
               format(dofs, ","), size[0], size[1], size[2]))


def build_data_spec(state, model):
    """The `data` output: histories + model info for the Diatom Data
    component. Rebuilt every pass so graphs animate during a solve.
    The volume history is the GEOMETRY's volume (model units^3) per
    iteration: thresholded solid cells x cell volume - the curve that
    actually evolves as the design crisps up. (The optimizer's own Vol=
    fraction is constraint-held constant, so it makes a flat, useless
    graph.) Fallbacks for older logs: material volume from the Vol=
    fraction, then the raw fractions."""
    cell_vol = state.get("cell_vol")
    solid_hist = state.get("hist_solid") or []
    fractions = [float(v) for v in state.get("hist_vol") or []]
    design = state.get("design_cells")
    if solid_hist and cell_vol:
        volume = [n * cell_vol for n in solid_hist]
    elif design and cell_vol:
        solid = state.get("solid_cells") or 0
        volume = [(v * design + solid) * cell_vol for v in fractions]
    else:
        volume = fractions
    info = model_info_text(model)
    conv = state.get("convergence")
    if conv:
        info = (info + "\n" + conv) if info else conv
    return json.dumps({
        "spec": "diatom_data",
        "version": 2,
        "objective_history": [float(v) for v in state.get("hist_obj") or []],
        "volume_history": volume,
        "model_info": info,
    })


# ── geometry helpers ────────────────────────────────────────────────────

def write_stl_dicts(mesh_dicts, stl_path):
    """Write mesh dicts ({vertices, faces} with triangle faces) to one
    ASCII STL. Returns True if anything was written."""
    lines = ["solid diatom"]
    tri_count = 0
    for d in mesh_dicts:
        verts = d.get("vertices") or []
        for f in d.get("faces") or []:
            try:
                v0, v1, v2 = verts[f[0]], verts[f[1]], verts[f[2]]
            except Exception:
                continue
            ax, ay, az = (v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2])
            bx, by, bz = (v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2])
            nx, ny, nz = (ay * bz - az * by, az * bx - ax * bz,
                          ax * by - ay * bx)
            norm = (nx * nx + ny * ny + nz * nz) ** 0.5
            if norm > 1e-12:
                nx, ny, nz = nx / norm, ny / norm, nz / norm
            lines.append("  facet normal %.6f %.6f %.6f" % (nx, ny, nz))
            lines.append("    outer loop")
            for v in (v0, v1, v2):
                lines.append("      vertex %.6f %.6f %.6f"
                             % (v[0], v[1], v[2]))
            lines.append("    endloop")
            lines.append("  endfacet")
            tri_count += 1
    lines.append("endsolid diatom")
    if tri_count == 0:
        return False
    with open(stl_path, "w") as f:
        f.write("\n".join(lines))
    return True


def region_has_geometry(r):
    """True when a spec region carries something the runner can voxelize.
    Points and curves have no faces, so a faces-only test would reject them."""
    t = r.get("type")
    if t == "point":
        return bool(r.get("points"))
    if t == "curve":
        return len(r.get("polyline") or []) >= 2
    return bool(r.get("faces"))


def export_regions(regions, out_dir, prefix):
    """Spec regions -> config entries, one per region.

    Mesh-backed regions (surface/volume, and untyped ones from a pre-v2
    component) get an STL each; points and curves travel inline as plain
    coordinates, because STL has no way to carry them. A region's "force"
    rides along when present, so entries stay paired with their vector even
    if a region is dropped for having no geometry.
    """
    entries = []
    for i, r in enumerate(regions):
        t = r.get("type")
        entry = None
        if t == "point":
            pts = r.get("points") or []
            if pts:
                entry = {"kind": "point", "points": pts}
        elif t == "curve":
            poly = r.get("polyline") or []
            if len(poly) >= 2:
                entry = {"kind": "curve", "polyline": poly}
        else:
            stl_name = "%s_%d.stl" % (prefix, i)
            if write_stl_dicts([r], os.path.join(out_dir, stl_name)):
                entry = {"mesh": stl_name}
                # No "kind" for untyped legacy regions: the runner then
                # classifies the mesh itself (closed -> volume).
                if t in ("surface", "volume"):
                    entry["kind"] = t
        if entry is None:
            continue
        if r.get("force") is not None:
            entry["force"] = [float(c) for c in r["force"]]
        entries.append(entry)
    return entries


def read_stl(path):
    """Read an STL file (binary or ASCII) into an rg.Mesh."""
    mesh = rg.Mesh()
    size = os.path.getsize(path)

    with open(path, "rb") as f:
        f.seek(80)
        count_bytes = f.read(4)
        is_binary = False
        if len(count_bytes) == 4:
            n_tri = struct.unpack("<I", count_bytes)[0]
            is_binary = (size == 84 + n_tri * 50)

        if is_binary:
            body = f.read(n_tri * 50)
            for rec in struct.iter_unpack("<12fH", body):
                base = mesh.Vertices.Count
                mesh.Vertices.Add(rec[3], rec[4], rec[5])
                mesh.Vertices.Add(rec[6], rec[7], rec[8])
                mesh.Vertices.Add(rec[9], rec[10], rec[11])
                mesh.Faces.AddFace(base, base + 1, base + 2)

    if not mesh.Faces.Count:  # ASCII fallback
        current = []
        with open(path, "r", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith("vertex"):
                    p = line.split()
                    mesh.Vertices.Add(float(p[1]), float(p[2]), float(p[3]))
                    current.append(mesh.Vertices.Count - 1)
                elif line == "endloop" and len(current) == 3:
                    mesh.Faces.AddFace(current[0], current[1], current[2])
                    current = []

    mesh.Vertices.CombineIdentical(True, True)
    mesh.Normals.ComputeNormals()
    mesh.Compact()
    return mesh


def bake_mesh(mesh):
    """Bake the result mesh onto the 'topo_result' layer in the Rhino doc."""
    doc = Rhino.RhinoDoc.ActiveDoc
    layer_index = doc.Layers.FindByFullPath("topo_result", -1)
    if layer_index < 0:
        layer = Rhino.DocObjects.Layer()
        layer.Name = "topo_result"
        layer.Color = System.Drawing.Color.FromArgb(74, 240, 160)
        layer_index = doc.Layers.Add(layer)
    attr = Rhino.DocObjects.ObjectAttributes()
    attr.LayerIndex = layer_index
    doc.Objects.AddMesh(mesh, attr)
    doc.Views.Redraw()


# ── run management ──────────────────────────────────────────────────────

def export_scene(run_dir, model, opts, log):
    """Write the geometry STLs and build the config dict for `run_dir`.
    The same model spec drives the Diatom Model voxel preview, so both
    voxelize exactly the same scene. Returns (config, error_or_None)."""
    exported = {}
    # Domain / voids / solids stay merged: they are always closed volumes and
    # the runner treats each as one mask. Supports and loads are per-region,
    # because each can now be a point, curve, surface or solid.
    for key, dicts in [
        ("domain", [model["domain"]]),
        ("void", model["voids"]), ("solid", model["solids"]),
    ]:
        stl_name = key + "_mesh.stl"
        if write_stl_dicts(dicts, os.path.join(run_dir, stl_name)):
            exported[key + "_mesh"] = stl_name
            log("  exported %s (%d region(s))" % (key, len(dicts)))

    support_entries = export_regions(model["supports"], run_dir, "support_mesh")
    log("  exported supports (%d region(s))" % len(support_entries))

    load_entries = export_regions(model["loads"], run_dir, "load_mesh")
    if not load_entries:
        return None, "no valid load regions - check the Diatom Loads component"
    total_force = 0.0
    for i, entry in enumerate(load_entries):
        force = entry.get("force", [0, 0, -1])
        mag = (force[0] ** 2 + force[1] ** 2 + force[2] ** 2) ** 0.5
        total_force += mag
        log("  exported load region %d (%s, force [%.3g, %.3g, %.3g], "
            "magnitude %.4g)"
            % (i, entry.get("kind", "mesh"), force[0], force[1], force[2],
               mag))
    # Each region carries its FULL vector, so N regions apply N vectors.
    log("  total applied force (sum of region magnitudes): %.4g" % total_force)

    pv = opts["live_preview"]
    gif = opts["gif"]
    config = {
        "config_version": 2,
        "nelx": model["nelx"], "nely": model["nely"], "nelz": model["nelz"],
        "voxel_size": model["voxel_size"],
        "volfrac": float(opts["volfrac"]), "penal": float(opts["penal"]),
        # both travel: the runner prefers rmin_units when it is positive and
        # falls back to the voxel radius otherwise (see resolve_rmin)
        "rmin_units": float(opts["rmin_units"]),
        "rmin": float(opts["rmin"]),
        "maxloop": int(opts["maxloop"]), "tolx": float(opts["tolx"]),
        "supports": support_entries,
        "loads": load_entries,
        "live_preview": bool(pv["enabled"]),
        "preview_frequency": int(pv["frequency"]),
        "preview_keep_frames": bool(pv.get("keep_frames", False)),
        "save_gif": bool(gif["enabled"]),
        "gif_frequency": int(gif["frequency"]),
        "gif_style": str(gif["style"]),
        "gif_fps": int(gif["fps"]),
        "iso_threshold": float(opts["iso_threshold"]),
        "remove_islands": bool(opts["remove_islands"]),
        "symmetry": str(opts["symmetry"]),
        "bake": bool(opts["bake"]),
        "bounds_min": model["bounds_min"], "bounds_max": model["bounds_max"],
    }
    config.update(exported)
    warn_rmin(model, opts, log)
    return config, None


def warn_rmin(model, opts, log):
    """`rmin` is a minimum member size in MODEL UNITS, but the density filter
    works on the voxel lattice, so what matters is how many voxels it spans.
    Below one voxel the filter has no neighbours to reach and collapses to an
    identity - the result speckles into checkerboard noise. The runner logs
    this too, but only once a solve is underway; catching it here puts it in
    the `status` panel before anything is spent.

    This component is the only place that knows both numbers: `rmin` arrives
    from the Configurator, the grid from the Model."""
    try:
        units = float(opts.get("rmin_units") or 0.0)
        if units <= 0.0:
            return                      # auto mode - the runner picks 1.5 voxels
        nel = [model["nelx"], model["nely"], model["nelz"]]
        size = [model["bounds_max"][i] - model["bounds_min"][i] for i in range(3)]
        cell = sum(size[i] / max(1, nel[i]) for i in range(3)) / 3.0
        if cell <= 0:
            return
        vox = units / cell
        if vox <= 1.0:
            log("WARNING: rmin is %.4g model units, which is only %.3g voxels "
                "at this voxel size (%.4g). Under one voxel the smoothing "
                "filter switches OFF and the result will break up into "
                "checkerboard speckle. Raise rmin to about %.3g, or use a "
                "smaller voxel size." % (units, vox, cell, 2.0 * cell))
        elif vox > 12.0:
            log("WARNING: rmin is %.4g model units = %.3g voxels. Filters "
                "this wide are slow to build and grow memory roughly with "
                "the cube of the radius; the design will also come out "
                "heavily smoothed." % (units, vox))
    except Exception:
        pass                            # never block a run over a warning


def start_run(state, log, env, model, model_err, opts, opt_err):
    # A previous session may have left a solve in this run folder (Rhino
    # was quit mid-run) or a finished result nobody imported yet. Adopt it
    # instead of starting a rival run on top of its files.
    if try_adopt_run(state, log, adopt_seen_results=False, env=env):
        return

    errors = list(env["errors"])
    _outdir = clean_path(env["output_dir"])
    if _outdir:
        try:
            if not os.path.isdir(_outdir):
                os.makedirs(_outdir)
                log("Created output folder: %s" % _outdir)
        except Exception as e:
            errors.append("could not create output_dir %s (%s)" % (_outdir, e))
    else:
        errors.append("output_dir is not set - wire a Diatom Environment "
                      "component")

    if opt_err:
        errors.append(opt_err)
    if model_err:
        errors.append(model_err)

    if errors:
        state["phase"] = "error"
        state["summary"] = "ERRORS:\n" + "\n".join(errors)
        log(state["summary"])
        return

    run_dir = resolve_run_dir(env)
    if not os.path.isdir(run_dir):
        os.makedirs(run_dir)

    pv = opts["live_preview"]
    gif = opts["gif"]
    log("Run folder: %s" % run_dir)
    log("Grid: %d x %d x %d (voxel size %.4g)"
        % (model["nelx"], model["nely"], model["nelz"],
           model["voxel_size"]))
    if str(opts["symmetry"]):
        log("Symmetry: mirror about %s mid-plane(s)"
            % str(opts["symmetry"]).upper())
    if pv["enabled"]:
        log("Live preview: every %d iteration(s) - drawn in the viewport "
            "while the solve runs." % pv["frequency"])
    if gif["enabled"]:
        log("GIF: %s style, frame every %d iteration(s), %d fps."
            % (gif["style"], gif["frequency"], gif["fps"]))

    config, cfg_err = export_scene(run_dir, model, opts, log)
    if cfg_err:
        state["phase"] = "error"
        state["summary"] = "ERRORS:\n" + cfg_err
        log(state["summary"])
        return

    config_path = os.path.join(run_dir, "topo_config.json")
    with open(config_path, "w") as f:
        json.dump(config, f, indent=2)

    # Run folders get reused, so clear the previous run's leftovers - including
    # reexport.log, or a new run's folder would still carry the OLD run's
    # re-export log next to it.
    for stale in ("status.json", "topo_runner.log", "run_state.json",
                  "preview.stl", "preview_meta.json",
                  "density_field.json", "reexport.stl",
                  "reexport_meta.json", "reexport.log"):
        p = os.path.join(run_dir, stale)
        if os.path.exists(p):
            os.remove(p)

    log("Solver python: %s" % env["python"])

    popen_kwargs = {}
    if os.name == "nt":
        # CREATE_NO_WINDOW - otherwise a console window pops up over Rhino
        popen_kwargs["creationflags"] = 0x08000000

    runner_path = os.path.join(env["project_dir"], "topo_runner.py")
    console = open(os.path.join(run_dir, "runner_console.log"), "w")
    proc = subprocess.Popen(
        [env["python"], runner_path, config_path],
        cwd=env["project_dir"],
        stdout=console,
        stderr=subprocess.STDOUT,
        **popen_kwargs
    )

    state.update({
        "phase": "running",
        "proc": proc,
        "pid": proc.pid,
        "reattached": False,
        "run_dir": run_dir,
        "console": console,
        "started": time.time(),
        "maxloop": int(opts["maxloop"]),
        "result_spec": None,
        "live_enabled": bool(pv["enabled"]),
        "live_iter": -1, "live_mesh": None,
        "hist_obj": [], "hist_vol": [],
    })
    # pid + metadata on disk so a fresh component (Rhino restart) can
    # find this run again
    write_run_state(run_dir, proc.pid, state["started"], state["maxloop"])
    log("Solver started in the background (pid %d)." % proc.pid)
    log("Rhino stays responsive - progress updates every ~1.5 s.")


# Every field the runner writes per iteration. All but Obj/Vol are optional
# so a run started by an older runner (or reattached from one) still parses.
_NUM = r"[-+]?(?:inf|\d*\.?\d+(?:[eE][-+]?\d+)?)"
ITER_RE = re.compile(
    r"Iter\s+(?P<it>\d+):\s+Obj=\s*(?P<obj>" + _NUM + r")"
    # The delta's label is "ΔObj" - matched as \S*Obj so the line still
    # parses whatever the non-ASCII Δ decodes to on this machine.
    r"(?:,\s*\S*Obj=\s*(?P<dobj>" + _NUM + r"))?"
    r"[^\n]*?Vol=\s*(?P<vol>" + _NUM + r")"
    r"(?:[^\n]*?change=\s*(?P<change>" + _NUM + r"))?"
    r"(?:[^\n]*?dTopo=\s*(?P<dtopo>" + _NUM + r"))?"
    r"(?:[^\n]*?time=\s*(?P<time>" + _NUM + r")\s*s)?"
)
# written once at run start by topo_runner.py; lets us turn the Vol=
# fraction (mean density over DESIGN cells) into real material volume
DESIGN_RE = re.compile(r"Design cells:\s*(\d+)\s*\(solid\s*(\d+)\)")
# written per iteration by topo_runner.py's callback: cells at/above the
# export threshold - the geometry's ACTUAL volume, which evolves, unlike
# the constraint-held Vol= fraction
SOLID_RE = re.compile(r"Iter\s+(\d+):\s+SolidCells=(\d+)")
# Everything the runner logs before iteration 1 lands. Without this the
# readout said "voxelizing meshes" for the whole start-up phase, so a slow
# FIRST STIFFNESS SOLVE - which can take minutes on a badly conditioned
# model - looked exactly like a hung voxelizer. Report the real stage.
STAGE_RE = re.compile(
    r"\]\s+(?:INFO|WARNING)\s+-\s+(?P<msg>"
    r"Building .*grid|Voxelizing [^\n]*|Starting topology optimization"
    r"|Linear solver: [^\n]*|.*CG did not converge[^\n]*"
    r"|PyTorch CG did not converge[^\n]*)"
)


def scan_progress(state):
    """Parse every iteration line from the runner's log. Returns
    (last_match, objective_list, volume_list) and caches the histories
    in the state for the `data` output."""
    log_path = os.path.join(state["run_dir"], "topo_runner.log")
    last = None
    obj, vol, solid, times = [], [], [], []
    if os.path.exists(log_path):
        try:
            with open(log_path, "r", errors="replace") as f:
                for line in f:
                    m = ITER_RE.search(line)
                    if m:
                        last = m
                        obj.append(float(m.group("obj")))
                        vol.append(float(m.group("vol")))
                        secs = m.group("time")
                        if secs:
                            try:
                                times.append(float(secs))
                            except ValueError:
                                pass
                        continue
                    s = SOLID_RE.search(line)
                    if s:
                        solid.append(int(s.group(2)))
                        continue
                    if state.get("design_cells") is None:
                        d = DESIGN_RE.search(line)
                        if d:
                            state["design_cells"] = int(d.group(1))
                            state["solid_cells"] = int(d.group(2))
                            continue
                    g = STAGE_RE.search(line)
                    if g:
                        state["stage"] = g.group("msg").strip().rstrip(".")
        except Exception:
            pass
    # cell volume from the run's OWN config, so the conversion still holds
    # when the model wired on the canvas has changed since the run started
    if state.get("design_cells") and state.get("cell_vol") is None:
        cfg = read_run_config(state["run_dir"])
        try:
            size = [float(cfg["bounds_max"][i]) - float(cfg["bounds_min"][i])
                    for i in range(3)]
            nels = [int(cfg["nelx"]), int(cfg["nely"]), int(cfg["nelz"])]
            state["cell_vol"] = ((size[0] / nels[0]) * (size[1] / nels[1])
                                 * (size[2] / nels[2]))
        except Exception:
            state["cell_vol"] = None
    state["hist_obj"] = obj
    state["hist_vol"] = vol
    state["hist_solid"] = solid
    state["hist_time"] = times
    return last, obj, vol


# Iterations averaged for the per-iteration cost behind the ETA. Short
# enough to track a solve that speeds up or slows down as the design
# settles, long enough not to jump around on one noisy iteration.
ETA_SAMPLES = 20


def format_duration(seconds):
    """'45s' / '5m 56s' / '1h 02m' - compact, for the ETA."""
    seconds = int(max(0, round(seconds)))
    if seconds < 60:
        return "%ds" % seconds
    if seconds < 3600:
        return "%dm %02ds" % (seconds // 60, seconds % 60)
    return "%dh %02dm" % (seconds // 3600, (seconds % 3600) // 60)


def latest_progress(state):
    """Multi-line progress readout parsed from the runner's log file."""
    last, _, _ = scan_progress(state)
    elapsed = time.time() - state["started"]
    clock = time.strftime("%M:%S", time.gmtime(elapsed))
    if not last:
        # Name the stage the runner is actually in. "Starting topology
        # optimization" with the clock running means the FIRST stiffness
        # solve, which is the slow one on a poorly conditioned model - say
        # so, rather than blaming the voxelizer for someone else's wait.
        stage = state.get("stage")
        if not stage:
            return "starting up... | %s elapsed" % clock
        if stage.startswith(("Starting topology", "Linear solver")):
            stage = "first stiffness solve (the slowest one)"
        return "starting up: %s | %s elapsed" % (stage, clock)

    it = int(last.group("it"))
    maxloop = int(state["maxloop"])

    head = "Iter %d/%d | Obj=%s" % (it, maxloop, last.group("obj"))
    dobj = last.group("dobj")
    if dobj:
        # iteration 1 logs -inf: there is no previous objective to difference
        head += " | ΔObj=%s" % ("n/a" if "inf" in dobj else dobj)
    head += " | Vol=%s" % last.group("vol")
    if last.group("change"):
        head += " | change=%s" % last.group("change")
    lines = [head]

    times = state.get("hist_time") or []
    recent = times[-ETA_SAMPLES:]
    if recent:
        avg = sum(recent) / len(recent)
        lines.append("Last iteration %.2fs (avg %.2fs over last %d) | "
                     "%s elapsed" % (times[-1], avg, len(recent), clock))
    else:
        # a log from an older runner carries no per-iteration time; wall
        # clock over iterations also counts voxelizing, so it reads slow
        avg = elapsed / it if it else 0.0
        lines.append("%s elapsed" % clock)

    remaining = max(0, maxloop - it)
    if avg > 0 and remaining:
        eta = remaining * avg
        finish = time.strftime("%H:%M",
                               time.localtime(time.time() + eta))
        # Upper bound by construction: the solve usually settles and stops
        # well before maxloop, and nothing can predict which iteration that
        # will be - hence "based on maxloop" rather than a flat estimate.
        lines.append("≈ ETA based on maxloop: %s (≈ %s)"
                     % (format_duration(eta), finish))
    return "\n".join(lines)


def check_live_preview(state):
    """Pick up a fresh preview.stl written by the runner mid-solve. The
    runner replaces the file atomically, so a read never sees a torn
    mesh; the iteration stamp in preview_meta.json gates re-reads."""
    meta_path = os.path.join(state["run_dir"], "preview_meta.json")
    if not os.path.exists(meta_path):
        return
    try:
        with open(meta_path) as f:
            it = int(json.load(f).get("iter", -1))
    except Exception:
        return
    if it <= state["live_iter"]:
        return
    stl_path = os.path.join(state["run_dir"], "preview.stl")
    if not os.path.exists(stl_path):
        return
    try:
        state["live_mesh"] = read_stl(stl_path)
        state["live_iter"] = it
    except Exception:
        pass


def build_result_spec(state, run_status, env):
    """JSON handle to a finished run, for the Diatom Result component.
    Carries every path Result needs so it takes no path inputs itself.
    The `finished` stamp (status.json's mtime) makes each run's handle
    unique: Result invalidates its caches on the handle STRING, and
    consecutive runs into the same folder emit identical paths."""
    cfg = read_run_config(state["run_dir"])
    try:
        finished = os.path.getmtime(os.path.join(state["run_dir"],
                                                 "status.json"))
    except Exception:
        finished = time.time()
    spec = {
        "spec": "diatom_result",
        "version": 1,
        "finished": finished,
        "run_dir": state["run_dir"],
        "stl": run_status.get("stl") or "",
        "density": run_status.get("density") or os.path.join(
            state["run_dir"], "density_field.json"),
        "iso_threshold": float(cfg.get("iso_threshold", 0.5)),
        "remove_islands": bool(cfg.get("remove_islands", True)),
        "project_dir": env["project_dir"],
        "python": env["python"] or "",
    }
    return json.dumps(spec)


def finish_run(state, log, env, allow_bake=True):
    """Called when the background process has exited - or, after a
    reattach, when the run turns out to be already finished (state["proc"]
    is None then; the outcome is judged from status.json alone).
    allow_bake=False skips baking a result that an earlier session already
    baked."""
    proc = state["proc"]
    returncode = proc.returncode if proc is not None else None
    if state["console"]:
        try:
            state["console"].close()
        except Exception:
            pass
        state["console"] = None

    status_path = os.path.join(state["run_dir"], "status.json")
    run_status = None
    if os.path.exists(status_path):
        try:
            with open(status_path) as f:
                run_status = json.load(f)
        except Exception:
            run_status = None

    # final convergence histories (also covers adopting a finished run
    # whose progress was never polled in this session)
    _, hist_obj, _ = scan_progress(state)

    if run_status and run_status.get("status") == "done":
        log("Optimization complete in %ss." % run_status.get("run_time_seconds", "?"))
        if hist_obj:
            log("Final objective (compliance): %.4f after %d iterations."
                % (hist_obj[-1], len(hist_obj)))
        state["convergence"] = convergence_text(run_status.get("convergence"))
        if state["convergence"]:
            log(state["convergence"])
        stl_path = run_status.get("stl", "")
        # the bake setting travels inside the run's own config, so an
        # adopted run bakes (or not) exactly as it was started
        if bool(read_run_config(state["run_dir"]).get("bake", False)):
            if stl_path and os.path.exists(stl_path):
                if allow_bake:
                    bake_mesh(read_stl(stl_path))
                    log("Baked to Rhino layer 'topo_result'.")
                else:
                    log("(baked in a previous session - not baking again)")
        for key, label in [("png", "Slices PNG"), ("gif", "Iterations GIF")]:
            p = run_status.get(key)
            if p and os.path.exists(p):
                log("%s: %s" % (label, p))
        state["result_spec"] = build_result_spec(state, run_status, env)
        log("The `MODEL` output now points at the finished run - wire it "
            "to a Diatom Result component to see the mesh at any "
            "threshold.")
        state["phase"] = "done"
    else:
        state["phase"] = "error"
        # The runner reports its own failure message via status.json -
        # show that first; fall back to the console tail otherwise.
        if run_status and run_status.get("error"):
            log("ERROR: solver failed: %s" % run_status["error"])
        elif returncode not in (None, 0):
            log("ERROR: solver exited with code %s." % returncode)
        elif returncode == 0:
            log("Runner exited OK but wrote no status.json - check the run folder.")
        else:
            log("ERROR: the solver stopped without writing a result - "
                "check the run folder: %s" % state["run_dir"])
        if not (run_status and run_status.get("error")):
            console_path = os.path.join(state["run_dir"], "runner_console.log")
            if os.path.exists(console_path):
                with open(console_path, "r", errors="replace") as f:
                    tail = f.read()[-3000:]
                if tail.strip():
                    log("--- solver output ---\n" + tail)
    mark_run_handled(state["run_dir"])


def cancel_run(state, log):
    """Terminate an active run and forget it on disk."""
    if state["proc"] is not None:
        try:
            state["proc"].terminate()
        except Exception:
            pass
    elif state.get("pid"):
        kill_pid(state["pid"])
    if state["console"]:
        try:
            state["console"].close()
        except Exception:
            pass
        state["console"] = None
    # forget the run on disk too, so a later reattach doesn't chase the
    # cancelled pid
    if state["run_dir"]:
        try:
            os.remove(os.path.join(state["run_dir"], "run_state.json"))
        except Exception:
            pass


# ── component (SDK mode) ────────────────────────────────────────────────

_messages = []


def log(msg):
    _messages.append(str(msg))


def _upstream_component(comp, nick):
    """The component wired into `comp`'s input named `nick` (first
    source), or None."""
    try:
        for p in comp.Params.Input:
            if p.NickName == nick:
                for src in p.Sources:
                    top = src.Attributes.GetTopLevel.DocObject
                    if top is not None:
                        return top
    except Exception:
        pass
    return None


def find_live_preview_owner():
    """The Diatom Live Preview component feeding this solver (via the
    Configurator's `live_preview` input), or None. ITS preview toggle
    (eye icon) shows/hides the drawn in-run mesh."""
    cfg = _upstream_component(ghenv.Component, "configure")
    if cfg is None:
        return None
    return _upstream_component(cfg, "live_preview")


# ── live in-run preview drawing ─────────────────────────────────────────
# The evolving design is drawn by this component's GH draw callback
# (DrawViewportMeshes below), gated on the Diatom Live Preview
# component's eye icon. Two display dead ends, for the record:
# DisplayConduit subclasses and static DisplayPipeline event handlers
# both render NOTHING from Rhino 8 CPython script components on the
# Mac/Metal pipeline - the GH preview conduit is the one path that
# reliably draws here. Its catch: Grasshopper skips the whole
# custom-preview pass when no visible component reports preview
# geometry, so the instance also overrides get_ClippingBox (method
# form - pythonnet property overrides are ignored) to report the live
# mesh's bounds and keep that census fed without leaning on the Diatom
# Model's sample_voxel box.


def _unhook_legacy_live_draw():
    """Session cleanup: an earlier solver build subscribed a drawer to
    the static DisplayPipeline events; unhook it if one is still around
    (drawing lives in the GH callbacks again). Safe no-op otherwise."""
    drawer = sc.sticky.pop(
        "diatom_live_draw_v1_" + str(ghenv.Component.InstanceGuid), None)
    if drawer is not None:
        try:
            Rhino.Display.DisplayPipeline.CalculateBoundingBox -= drawer.on_bbox
            Rhino.Display.DisplayPipeline.PostDrawObjects -= drawer.on_draw
        except Exception:
            pass


class MyComponent(Grasshopper.Kernel.GH_ScriptInstance):

    def RunScript(self, reset, run, model, configure):
        globals()["_messages"] = []

        status = ""
        result_spec = None
        data_spec = None
        self._draw_live = None
        # Resolve the visibility gate at RunScript time (`ghenv` is only
        # guaranteed to point at this component while RunScript is
        # executing, not inside the draw callbacks): the Diatom Live
        # Preview component's eye icon controls the drawn in-run mesh;
        # fall back to this component's own eye when none is wired.
        try:
            self._live_gate = find_live_preview_owner() or ghenv.Component
        except Exception:
            self._live_gate = None

        try:
            _unhook_legacy_live_draw()
            apply_input_hints(INPUT_HINTS)
            state, fresh = get_state()

            opts, opt_err = parse_settings(configure)
            if configure is None:
                log("configure not connected - using defaults (live "
                    "preview and GIF off).")
            model_data, model_err = parse_model(model)

            # The environment arrives inside the model spec: Diatom
            # Environment wires to the Diatom Model, which passes it through.
            # This component has no `environment` input of its own - it was
            # removed once the Model carried it, since both always used the
            # same one. Absent (older model specs, or no Environment wired at
            # all), parse_environment falls back to auto-detection.
            #
            # parse_model must therefore run BEFORE this - it did not
            # originally, and nothing between the two calls uses `env`.
            env = parse_environment(
                model_data.get("environment") if model_data else None, log)

            was_running = state["phase"] == "running"
            rising_edge = bool(run) and not state["last_run"]
            state["last_run"] = bool(run)
            reset_edge = bool(reset) and not state["last_reset"]
            state["last_reset"] = bool(reset)

            if reset_edge:
                if was_running:
                    cancel_run(state, log)
                blank = _blank_state()
                blank["last_run"] = bool(run)
                state.clear()
                state.update(blank)
                state["summary"] = ("Reset: run state and cached result "
                                    "cleared."
                                    + ("\nToggle `run` off and on to start "
                                       "a new run." if run else ""))
                status = state["summary"]
                data_spec = build_data_spec(state, model_data)
                print(status)
                return (None, data_spec)

            # After a Rhino restart (or a script update) the cached state
            # is gone, but a background solve may still be alive - or may
            # have finished while nobody was watching. If `run` is already
            # True, pick that run back up instead of treating the saved
            # toggle as a fresh start.
            reattach_pass = fresh and bool(run)
            if reattach_pass:
                if not try_adopt_run(state, log, adopt_seen_results=True,
                                     env=env):
                    prev = read_run_state(resolve_run_dir(env))
                    if prev:
                        state["phase"] = "error"
                        log("A previous run in %s stopped before producing "
                            "a result (pid %s is gone) - check "
                            "runner_console.log there."
                            % (resolve_run_dir(env), prev.get("pid")))
                    else:
                        log("`run` is saved as True, but there is no "
                            "previous run to pick up.")
                    log("Toggle `run` off and on to start a new run.")
                if state["phase"] != "running":
                    state["summary"] = "\n".join(_messages)
                was_running = state["phase"] == "running"

            if not run:
                if was_running:
                    cancel_run(state, log)
                    state["phase"] = "cancelled"
                    state["summary"] = "Run cancelled."
                if state["phase"] == "idle":
                    status = ("Ready. Wire Model / Configurator / "
                              "Environment, flip `run` to True.")
                    if fresh:
                        note = orphan_note(env)
                        if note:
                            status += "\n" + note
                else:
                    status = state["summary"] or ("Status: %s" % state["phase"])

            elif state["phase"] == "running":
                proc = state["proc"]
                if proc is not None:
                    still_going = proc.poll() is None
                else:
                    # reattached run - tracked by pid; status.json appearing
                    # means the solver finished even if the pid lingers a
                    # moment longer
                    still_going = (
                        not os.path.exists(os.path.join(state["run_dir"],
                                                        "status.json"))
                        and pid_alive(state.get("pid"))
                    )
                if still_going:
                    progress = latest_progress(state)
                    if state.get("live_enabled"):
                        check_live_preview(state)
                    label = ("Running (reattached from a previous session)..."
                             if state.get("reattached") else "Running...")
                    status = (label + " (toggle `run` off to cancel)\n"
                              + progress)
                    schedule_recheck(1500)
                else:
                    finish_run(state, log, env)
                    status = "\n".join(_messages)
                    state["summary"] = status

            elif rising_edge and not reattach_pass:
                start_run(state, log, env, model_data, model_err,
                          opts, opt_err)
                status = "\n".join(_messages)
                state["summary"] = status
                if state["phase"] == "running":
                    schedule_recheck(1500)

            else:
                # run is True but this is not a fresh toggle (e.g. file
                # reopened, or a previous run already finished) - show the
                # last known state.
                status = state["summary"] or ("Toggle `run` off and on "
                                              "again to start a new run.")

            if state["phase"] == "done":
                result_spec = state.get("result_spec")

            # live in-run preview: DrawViewportMeshes draws this while
            # running; the Diatom Live Preview component's eye icon
            # shows/hides it
            if state["phase"] == "running" and state.get("live_enabled"):
                self._draw_live = state.get("live_mesh")

            data_spec = build_data_spec(state, model_data)

        except Exception as e:
            import traceback
            status = "SCRIPT ERROR: %s\n%s" % (e, traceback.format_exc())

        # `status` is the built-in `out` output (index 0): it shows
        # whatever the script prints. Everything else is returned, and in
        # Rhino 8 SDK mode the return tuple maps to the output params
        # AFTER `out`, in order - so return exactly the 2 params that
        # follow `status` (MODEL, data).
        print(status)

        return (result_spec, data_spec)

    # ── viewport drawing (live in-run preview) ──────────────────────────
    # Called through the GH preview conduit. Rhino 8 script components
    # invoke this even when the component's own preview toggle is OFF,
    # so visibility is gated here on the DIATOM LIVE PREVIEW component's
    # live Hidden/Locked state - its eye icon shows/hides the evolving
    # design. Never raise in these: a failing draw handler can take the
    # whole viewport down.

    def _live_hidden(self):
        try:
            comp = getattr(self, "_live_gate", None)
            if comp is None:
                comp = ghenv.Component
            return bool(comp.Hidden) or bool(comp.Locked)
        except Exception:
            return False

    def get_ClippingBox(self):
        # feeds GH's preview census (see the drawing note above): while
        # a live mesh is on display, report its bounds so Grasshopper
        # keeps running the custom-preview pass even when every other
        # component's preview is off
        try:
            mesh = getattr(self, "_draw_live", None)
            if mesh is not None and not self._live_hidden():
                return mesh.GetBoundingBox(False)
        except Exception:
            pass
        return rg.BoundingBox.Empty

    def DrawViewportMeshes(self, args):
        try:
            if self._live_hidden():
                return
            mesh = getattr(self, "_draw_live", None)
            if mesh is None:
                return
            material = getattr(self, "_live_material", None)
            if material is None:
                material = Rhino.Display.DisplayMaterial(LIVE_COLOR)
                self._live_material = material
            args.Display.DrawMeshShaded(mesh, material)
        except Exception:
            pass
