# Diatom Model - FE model assembly + conditions preview - Rhino 8 SDK-Mode
# ────────────────────────────────────────────────────────────────
# Merges the Domain / Supports / Loads specs with the grid resolution
# into ONE model spec for the Diatom Solver, and owns the boundary-
# condition markers in the viewport:
#
#   • The grid is derived HERE, once: nel_i = max(1, round(bbox_i /
#     voxel_size)). The readout on this component always matches the grid
#     the solver actually runs.
#   • Conditions preview is ON DEMAND: press the `voxelize` Button and a
#     short-lived subprocess (topo_runner.py in "preview" mode) voxelizes
#     the scene exactly like a real run, then this component draws support
#     crosses, load arrows and the domain cells directly into the viewport.
#     HIDE/SHOW THEM WITH THIS COMPONENT'S PREVIEW TOGGLE.
#     Nothing runs in the background between presses: voxelizing needs a
#     full numpy/scipy/trimesh interpreter (~300 MB), so firing it on every
#     edit would compete with the solver for memory and cores. One press,
#     one process, and it exits as soon as the report is written.
#   • Markers are Vector-Display style: thin lines of CONSTANT PIXEL
#     WIDTH no matter the zoom (screen-sized arrowheads on the load
#     arrows), so they never melt into a blob when zoomed out.
#   • Stale markers are never drawn: when the setup changes, the old
#     markers vanish and the readout asks for a fresh press.
#
# The preview subprocess needs a python + the PyTopo3D folder. Wire a
# Diatom Environment component to `environment` to control them; left
# unwired, the same auto-detection the Environment component uses kicks
# in (conda env "diatom", common project locations).
#
# Whatever arrives on `environment` is also passed along inside the model
# spec, so the Solver gets it from here rather than needing its own wire
# from the Environment component. Wire Environment ONCE, to this input.
#
# INPUTS - exactly these, IN THIS ORDER (add via ZUI zoom, rename each;
# type hint + access as noted; the SDK-mode RunScript signature matches
# them by position):
#   domain       str, ITEM    From Diatom Domain (required)
#   supports     str, ITEM    From Diatom Supports (required)
#   loads        str, ITEM    From Diatom Loads (required)
#   voxel_size   float, ITEM  Grid cell size in Rhino model units - wire
#                             a slider (required)
#   environment  str, ITEM    From Diatom Environment (optional → auto)
#   voxelize     bool, ITEM   Button: voxelize the scene once and draw the
#                             condition markers (optional → never voxelizes)
#
# OUTPUTS - exactly these, IN THIS ORDER:
#   info          - THIS IS THE BUILT-IN `out` PARAM, renamed to `info`
#                   (grid + voxelization readout - connect a Panel).
#   model         - str - connect to the Diatom Solver `model` input
#   sample_voxel  - Box - one grid cell at the bbox corner, to judge the
#                   voxel size against the model
# ────────────────────────────────────────────────────────────────

import json
import os
import subprocess
import time

import System
import Rhino
import Rhino.Geometry as rg
import Grasshopper
import scriptcontext as sc

SPEC_NAME = "diatom_model"

# Grids beyond this many cells make the solve crawl (CPU FEA)
CELL_WARN_LIMIT = 300000

# Marker colors - the Diatom brand palette, matching the iteration GIF
# (see pytopo3d/visualization/animation.py) so the two views agree.
COLOR_SUPPORT = System.Drawing.Color.FromArgb(248, 85, 73)    # #F85549
COLOR_LOAD = System.Drawing.Color.FromArgb(101, 128, 225)     # #6580E1
COLOR_DOMAIN = System.Drawing.Color.FromArgb(125, 130, 135)
COLOR_VOXEL = System.Drawing.Color.FromArgb(80, 198, 152)     # #50C598
ARROWHEAD_PX = 15     # screen-space arrowhead size (Vector-Display style)
LINE_PX = 1           # constant line width in pixels
VOXEL_PX = 2          # sample-voxel cube edge width in pixels
DOMAIN_PX = 2         # screen-space radius of the domain cell crosses

INPUT_HINTS = {
    "domain":      "Wire from a Diatom Domain component. Required.",
    "supports":    "Wire from a Diatom Supports component. Required.",
    "loads":       "Wire from a Diatom Loads component. Required.",
    "voxel_size":  "Grid cell size in Rhino model units (e.g. 25 = 25 mm "
                   "cubes in a mm file). Smaller = finer result, slower "
                   "solve. Required.",
    "environment": "Wire from a Diatom Environment component (python + "
                   "paths for the voxel preview). [auto-detect]",
    "voxelize":    "Wire a Button: voxelizes the scene once and draws the "
                   "condition markers. Nothing runs between presses, so "
                   "the solver keeps the memory to itself.",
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

DEFAULT_CONDA_ENV = "diatom"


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
                "using %s from PATH." % (env_name, found))
            return found, None

    return None, (
        "Could not find python for conda env '%s'. Wire a Diatom "
        "Environment component and set its `python_path` input."
        % env_name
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


# ── spec parsing ────────────────────────────────────────────────────────

def parse_json_spec(spec_str, expected, label, wire_hint):
    """Common JSON-spec envelope check. Returns (dict_or_None, err)."""
    if spec_str is None or not str(spec_str).strip():
        return None, ("no %s - connect a %s component to `%s`"
                      % (label, wire_hint, label))
    try:
        data = json.loads(str(spec_str))
    except Exception as e:
        return None, ("%s is not valid JSON (%s) - wire it from a %s "
                      "component" % (label, e, wire_hint))
    if data.get("spec") not in expected:
        return None, ("%s does not come from a %s component (got: %.60s...)"
                      % (label, wire_hint, str(spec_str)))
    return data, None


def parse_domain_spec(spec_str):
    """Geometry-only domain spec (v2) from the Diatom Domain component."""
    data, err = parse_json_spec(spec_str, ("diatom_domain",), "domain",
                                "Diatom Domain")
    if err:
        return None, err
    if int(data.get("version", 1)) < 2:
        return None, ("the wired Diatom Domain component is outdated "
                      "(spec v%s) - paste the current diatom_domain.py "
                      "into it" % data.get("version"))
    for key in ("bounds_min", "bounds_max", "domain"):
        if key not in data:
            return None, "domain spec is missing '%s'" % key
    if not data["domain"].get("faces"):
        return None, "domain spec contains an empty domain mesh"
    return data, None


def parse_supports_spec(spec_str):
    data, err = parse_json_spec(spec_str, ("diatom_supports",), "supports",
                                "Diatom Supports")
    if err:
        return None, err
    regions = data.get("regions", [])
    if not any(region_has_geometry(r) for r in regions):
        return None, "supports spec contains no support regions"
    return regions, None


def parse_loads_spec(spec_str):
    # accept the legacy "diatom_forces" spec so an old Forces component
    # keeps working mid-migration
    data, err = parse_json_spec(spec_str, ("diatom_loads", "diatom_forces"),
                                "loads", "Diatom Loads")
    if err:
        return None, err
    regions = data.get("regions", [])
    if not any(region_has_geometry(r) for r in regions):
        return None, "loads spec contains no load regions"
    return regions, None


# ── geometry export (STL straight from the spec dicts) ─────────────────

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


def export_preview_scene(pv_dir, model):
    """Write the geometry STLs + the preview config for `pv_dir`.
    Returns (config, error_or_None). Everything comes straight from the
    model spec, so the preview voxelizes exactly the solver's scene."""
    exported = {}
    # Domain / voids / solids stay merged: they are always closed volumes and
    # the runner treats each as one mask. Supports and loads are per-region,
    # because each can now be a point, curve, surface or solid.
    for key, dicts in [
        ("domain", [model["domain"]]),
        ("void", model["voids"]),
        ("solid", model["solids"]),
    ]:
        stl_name = key + "_mesh.stl"
        if write_stl_dicts(dicts, os.path.join(pv_dir, stl_name)):
            exported[key + "_mesh"] = stl_name

    support_entries = export_regions(model["supports"], pv_dir, "support_mesh")
    load_entries = export_regions(model["loads"], pv_dir, "load_mesh")
    if not load_entries:
        return None, "no valid load regions - check the Diatom Loads component"

    config = {
        "config_version": 2,
        "mode": "preview",
        "nelx": model["nelx"], "nely": model["nely"], "nelz": model["nelz"],
        "voxel_size": model["voxel_size"],
        "bounds_min": model["bounds_min"], "bounds_max": model["bounds_max"],
        "supports": support_entries,
        "loads": load_entries,
    }
    config.update(exported)
    return config, None


# ── sticky state + scheduling ───────────────────────────────────────────

STATE_VERSION = 2  # bump when the state dict shape changes


def _state_key():
    return "diatom_model_" + str(ghenv.Component.InstanceGuid)


def get_state():
    st = sc.sticky.get(_state_key())
    if st is None or st.get("version") != STATE_VERSION:
        st = {
            "version": STATE_VERSION,
            "pv_proc": None,       # Popen of an in-flight voxelization
            "pv_console": None,    # its console log handle
            "pv_dir": None,        # <output_dir>/<run_name>_preview
            "pv_proc_sig": None,   # signature the in-flight preview is for
            "pv_sig": None,        # signature the CACHED info/markers are for
            "pv_current_sig": None,  # signature of what is wired right now
            "pv_info": "",         # cached voxelization readout
            "pv_markers": None,    # cached marker wires (lines + points)
            "last_voxelize": False,  # previous value of the `voxelize` button
        }
        sc.sticky[_state_key()] = st
    return st


def schedule_recheck(ms=1200):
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


# ── marker geometry (Vector-Display style: constant-width wires) ───────

def _decode_centers(b64):
    """Base64 float32 xyz triples (from the preview report) -> Point3d."""
    import base64
    import struct
    if not b64:
        return []
    raw = base64.b64decode(b64)
    return [rg.Point3d(x, y, z) for x, y, z in struct.iter_unpack("<3f", raw)]


def build_markers(report):
    """Marker wires from a preview report. Everything is drawn as thin
    constant-pixel-width lines (plus screen-sized arrowheads), so the
    markers stay legible at any zoom - no meshes, no blobs."""
    from System.Collections.Generic import List as NetList
    markers = report.get("markers", {})
    cell = max(report.get("cell_size") or [1.0])

    # support crosses: 3 axis-aligned lines per fixed cell
    arm = 0.4 * cell
    crosses = NetList[rg.Line]()
    for p in _decode_centers(markers.get("support", {}).get("b64")):
        crosses.Add(rg.Line(rg.Point3d(p.X - arm, p.Y, p.Z),
                            rg.Point3d(p.X + arm, p.Y, p.Z)))
        crosses.Add(rg.Line(rg.Point3d(p.X, p.Y - arm, p.Z),
                            rg.Point3d(p.X, p.Y + arm, p.Z)))
        crosses.Add(rg.Line(rg.Point3d(p.X, p.Y, p.Z - arm),
                            rg.Point3d(p.X, p.Y, p.Z + arm)))

    # load arrows: shaft line ending AT the loaded cell (the force pushes
    # onto the surface) + a screen-sized arrowhead drawn at the tip
    shaft_len = 1.8 * cell
    shafts = NetList[rg.Line]()
    heads = []  # (tip Point3d, direction Vector3d) pairs
    for entry in markers.get("loads", []):
        f = entry.get("force") or [0, 0, -1]
        v = rg.Vector3d(float(f[0]), float(f[1]), float(f[2]))
        if not v.Unitize():
            continue
        for p in _decode_centers(entry.get("b64")):
            tail = p - v * shaft_len
            shafts.Add(rg.Line(tail, p))
            heads.append((p, v))

    cloud = NetList[rg.Point3d]()
    for p in _decode_centers(markers.get("domain", {}).get("b64")):
        cloud.Add(p)

    return {
        "crosses": crosses if crosses.Count else None,
        "shafts": shafts if shafts.Count else None,
        "heads": heads,
        "cloud": cloud if cloud.Count else None,
    }


def format_voxel_info(report):
    """Human-readable summary of a preview report."""
    g = report["grid"]
    c = report["counts"]
    cs = report["cell_size"]
    lines = [
        "Voxel preview (%.4g s)" % report.get("elapsed_seconds", 0),
        "Grid: %d x %d x %d  (%s cells, ~%.4g x %.4g x %.4g each)"
        % (g[0], g[1], g[2], format(c["total"], ","), cs[0], cs[1], cs[2]),
        "Domain: %s active cells  (%s void, %s forced solid)"
        % (format(c["active"], ","), format(c["void"], ","),
           format(c["solid"], ",")),
        "Supports: %s cells" % format(c["support"], ","),
    ]
    # Memory scales with the cell count, and voxel_size is a cubic lever on
    # it - so show the cost here, where voxel_size is still being chosen.
    mem = report.get("memory") or {}
    if mem.get("peak_bytes"):
        line = "Estimated peak memory: ~%.1f GB" % (mem["peak_bytes"] / 1e9)
        if mem.get("ram_bytes"):
            line += " of %.1f GB RAM (%.0f%%)" % (
                mem["ram_bytes"] / 1e9, (mem.get("fraction") or 0) * 100)
        lines.append(line)
    for i, ld in enumerate(c.get("loads", [])):
        f = ld["force"]
        mag = (f[0] ** 2 + f[1] ** 2 + f[2] ** 2) ** 0.5
        lines.append("Load %d: %s cells, force [%.3g, %.3g, %.3g] "
                     "(magnitude %.4g)"
                     % (i, format(ld["cells"], ","), f[0], f[1], f[2], mag))
    for w in report.get("warnings", []):
        lines.append("WARNING: " + w)
    return "\n".join(lines)


# ── conditions-preview state machine ────────────────────────────────────

def _pv_cleanup_proc(state, kill):
    if kill and state["pv_proc"] is not None and state["pv_proc"].poll() is None:
        try:
            state["pv_proc"].terminate()
        except Exception:
            pass
    if state["pv_console"]:
        try:
            state["pv_console"].close()
        except Exception:
            pass
    state["pv_proc"] = None
    state["pv_console"] = None


def start_preview(state, sig, model, env):
    """Launch the voxelization-preview subprocess. Returns error text or
    None. Runs in <run_folder>_preview so real run files stay untouched."""
    if env["errors"]:
        return "PREVIEW blocked:\n" + "\n".join(env["errors"])

    pv_dir = os.path.join(clean_path(env["output_dir"]),
                          (str(env["run_name"]).strip() or "gh_run")
                          + "_preview")
    try:
        if not os.path.isdir(pv_dir):
            os.makedirs(pv_dir)
    except Exception as e:
        return "PREVIEW blocked:\ncould not create %s (%s)" % (pv_dir, e)

    config, cfg_err = export_preview_scene(pv_dir, model)
    if cfg_err:
        return "PREVIEW blocked:\n" + cfg_err
    config_path = os.path.join(pv_dir, "topo_config.json")
    with open(config_path, "w") as f:
        json.dump(config, f, indent=2)
    stale = os.path.join(pv_dir, "preview_report.json")
    if os.path.exists(stale):
        os.remove(stale)

    popen_kwargs = {}
    if os.name == "nt":
        # CREATE_NO_WINDOW - otherwise a console pops up over Rhino
        popen_kwargs["creationflags"] = 0x08000000
    console = open(os.path.join(pv_dir, "runner_console.log"), "w")
    runner_path = os.path.join(env["project_dir"], "topo_runner.py")
    state["pv_proc"] = subprocess.Popen(
        [env["python"], runner_path, config_path],
        cwd=env["project_dir"], stdout=console, stderr=subprocess.STDOUT,
        **popen_kwargs
    )
    state["pv_console"] = console
    state["pv_dir"] = pv_dir
    state["pv_proc_sig"] = sig
    return None


def harvest_preview(state):
    """Read a finished voxelization's report; cache the readout and the
    marker wires, stamped with the signature they were computed for."""
    _pv_cleanup_proc(state, kill=False)
    report = None
    report_path = os.path.join(state["pv_dir"], "preview_report.json")
    if os.path.exists(report_path):
        try:
            with open(report_path) as f:
                report = json.load(f)
        except Exception:
            report = None
    if report is None:
        state["pv_info"] = ("PREVIEW ERROR: no report produced - check "
                            "%s" % os.path.join(state["pv_dir"],
                                                "runner_console.log"))
        state["pv_markers"] = None
    elif report.get("status") != "ok":
        state["pv_info"] = "PREVIEW ERROR: %s" % report.get("error")
        state["pv_markers"] = None
    else:
        state["pv_info"] = format_voxel_info(report)
        try:
            state["pv_markers"] = build_markers(report)
        except Exception as e:
            state["pv_markers"] = None
            state["pv_info"] += "\n(marker geometry failed: %s)" % e
    state["pv_sig"] = state["pv_proc_sig"]


PRESS_HINT = "Press the voxelize button to see the conditions markers."


def handle_preview(state, sig, model, env, vox_edge):
    """Conditions-preview state machine. A voxelization starts ONLY on a
    rising edge of the `voxelize` button - between presses this component
    owns no subprocess at all, so the solver keeps the machine's memory
    and cores to itself. Returns (voxel_info_text, wants_recheck)."""
    state["pv_current_sig"] = sig

    if state["pv_proc"] is not None:
        if state["pv_proc"].poll() is None:
            if state["pv_proc_sig"] == sig and not vox_edge:
                return "voxelizing preview...", True
            # the setup changed (or the button was pressed again)
            # mid-voxelization - drop that run so the restart below wins
            _pv_cleanup_proc(state, kill=True)
        else:
            harvest_preview(state)

    if not vox_edge:
        if state["pv_sig"] == sig and state["pv_info"]:
            return state["pv_info"], False
        if state["pv_info"]:
            # markers for an older setup are already blanked by the
            # freshness gate in RunScript - say why the viewport is empty
            return "conditions changed. " + PRESS_HINT, False
        return PRESS_HINT, False

    err = start_preview(state, sig, model, env)
    if err:
        # stamp the failure against THIS signature so it stays on screen
        # between presses instead of reverting to the "press me" hint;
        # pressing again always retries, since the edge is what launches
        state["pv_sig"] = sig
        state["pv_info"] = err
        state["pv_markers"] = None
        return err, False
    return "voxelizing preview...", True


# ── component (SDK mode) ────────────────────────────────────────────────

_messages = []


def log(msg):
    _messages.append(str(msg))


class MyComponent(Grasshopper.Kernel.GH_ScriptInstance):

    def RunScript(self, domain, supports, loads, voxel_size, environment,
                  voxelize):
        globals()["_messages"] = []

        model_out = None
        sample_voxel = None
        info_lines = []
        # blank the drawn geometry up front: if this pass errors early we
        # show nothing rather than last frame's (possibly stale) markers
        self._draw_markers = None
        self._draw_sample_voxel = None
        # Pin OUR component for the draw-time visibility gate: `ghenv` is
        # only guaranteed to point at this component while RunScript is
        # executing, not later inside the viewport draw callbacks - and a
        # wrong component there makes the markers follow the wrong eye
        # icon.
        try:
            self._owner = ghenv.Component
        except Exception:
            pass

        try:
            apply_input_hints(INPUT_HINTS)
            state = get_state()
            env = parse_environment(environment, log)

            # Rising edge only: a GH Button falls back to False on the next
            # solution by itself, and the recheck loop re-runs this script
            # while a voxelization is in flight - without the edge test that
            # would look like a fresh press every 1.2 s.
            vox_edge = bool(voxelize) and not state["last_voxelize"]
            state["last_voxelize"] = bool(voxelize)

            errors = []
            dom, dom_err = parse_domain_spec(domain)
            if dom_err:
                errors.append(dom_err)
            support_regions, sup_err = parse_supports_spec(supports)
            if sup_err:
                errors.append(sup_err)
            load_regions, load_err = parse_loads_spec(loads)
            if load_err:
                errors.append(load_err)

            vs = None
            try:
                vs = float(voxel_size) if voxel_size is not None else None
            except Exception:
                vs = None
            if vs is None:
                errors.append("voxel_size is not set - wire a slider "
                              "(model units, e.g. 25 = 25 mm cubes in a "
                              "mm file)")
            elif vs <= 0:
                errors.append("voxel_size must be positive (got %s)" % vs)

            if errors:
                for e in errors:
                    log("ERROR: " + e)
                    ghenv.Component.AddRuntimeMessage(
                        Grasshopper.Kernel.GH_RuntimeMessageLevel.Error, e)
                # nothing valid wired: also drop any cached preview so
                # stale markers cannot linger
                state["pv_current_sig"] = None
            else:
                bmin = dom["bounds_min"]
                bmax = dom["bounds_max"]
                size = [bmax[i] - bmin[i] for i in range(3)]
                nels = [max(1, int(round(s / vs))) for s in size]
                nelx, nely, nelz = nels
                actual = [size[i] / nels[i] for i in range(3)]
                total = nelx * nely * nelz

                if total > CELL_WARN_LIMIT:
                    w = ("%s grid cells - expect a slow solve. Increase "
                         "voxel_size to thin the grid." % format(total, ","))
                    log("WARNING: " + w)
                    ghenv.Component.AddRuntimeMessage(
                        Grasshopper.Kernel.GH_RuntimeMessageLevel.Warning, w)

                model = {
                    "spec": SPEC_NAME,
                    "version": 1,
                    "voxel_size": vs,
                    "bounds_min": [float(v) for v in bmin],
                    "bounds_max": [float(v) for v in bmax],
                    "nelx": nelx, "nely": nely, "nelz": nelz,
                    "domain": dom["domain"],
                    "voids": dom.get("voids", []),
                    "solids": dom.get("solids", []),
                    "supports": support_regions,
                    "loads": load_regions,
                }
                # Carry the environment through to the Solver, so it only has
                # to be wired ONCE - here - instead of to this component and
                # the Solver separately. The Solver prefers its own
                # `environment` input when one is wired, so files built
                # against the old two-wire layout keep working.
                #
                # Deliberately the RAW spec string, not the parsed `env`: the
                # Solver re-parses it with its own copy of parse_environment,
                # which means preview and solve cannot end up disagreeing
                # about the python path because one of them normalized it
                # differently.
                if environment:
                    model["environment"] = environment
                model_out = json.dumps(model)

                corner = rg.BoundingBox(
                    rg.Point3d(bmin[0], bmin[1], bmin[2]),
                    rg.Point3d(bmin[0] + actual[0], bmin[1] + actual[1],
                               bmin[2] + actual[2]),
                )
                sample_voxel = rg.Box(corner)

                info_lines = [
                    "Grid: %d x %d x %d  (%s cells)"
                    % (nelx, nely, nelz, format(total, ",")),
                    "Voxel size: %.4g requested -> %.4g x %.4g x %.4g actual"
                    % (vs, actual[0], actual[1], actual[2]),
                ]

                # conditions preview - signature covers everything that
                # affects the voxelization or how it is launched
                sig = hash("|".join([
                    str(domain), str(supports), str(loads), str(vs),
                    env["python"], env["project_dir"],
                    env["output_dir"], str(env["run_name"]),
                ]))
                pv_info, pv_recheck = handle_preview(state, sig, model, env,
                                                     vox_edge)
                if pv_recheck:
                    schedule_recheck(1200)
                info_lines.append(pv_info)

            # Hand the markers to the draw overrides via `self` - the draw
            # methods then touch no globals/sticky during the viewport
            # redraw. Only FRESH markers (matching what is wired right now)
            # are drawn, so a moved support/load/domain blanks them until
            # the re-voxelization lands.
            if (state.get("pv_markers") is not None
                    and state.get("pv_sig") == state.get("pv_current_sig")
                    and state.get("pv_current_sig") is not None):
                self._draw_markers = state["pv_markers"]
            else:
                self._draw_markers = None

            # The sample voxel is NOT gated on the preview: it is derived
            # from the grid alone, so it stays on screen while the markers
            # wait for a press and gives the voxel-size slider live feedback.
            self._draw_sample_voxel = sample_voxel

        except Exception as e:
            import traceback
            log("SCRIPT ERROR: %s\n%s" % (e, traceback.format_exc()))
            model_out = None

        print("\n".join(info_lines + _messages))
        return (model_out, sample_voxel)

    # ── viewport drawing (markers + sample voxel) ───────────────────────
    # Called by the Grasshopper preview pipeline every frame. Rhino 8
    # script components invoke these overrides even when the component's
    # preview toggle is OFF, so we gate on the live Hidden/Locked state
    # ourselves - that is what makes THIS component's preview toggle
    # show/hide the markers.
    #
    # NOTE: defining DrawViewportWires REPLACES Grasshopper's default
    # output-geometry wire pass for this component, which is why the
    # `sample_voxel` Box output silently stopped drawing when the markers
    # were added. Anything that should appear in the viewport has to be
    # drawn here explicitly. Never raise here: a failing draw handler can
    # take the whole viewport down. `_hidden()` fails OPEN (draws) so a
    # quirk never leaves the conditions invisible while the component is
    # shown.
    #
    # Everything is drawn through DrawViewportWires as constant-pixel-
    # width lines / points / screen-sized arrowheads (the Vector Display
    # look): zooming out never turns the markers into a blob.

    def _hidden(self):
        try:
            comp = getattr(self, "_owner", None)
            if comp is None:
                comp = ghenv.Component
            return bool(comp.Hidden) or bool(comp.Locked)
        except Exception:
            return False

    def get_ClippingBox(self):
        # Feeds GH's preview census and zoom-extents. Defining
        # DrawViewportWires REPLACES Grasshopper's default output-geometry
        # pass, so the `sample_voxel` Box output no longer contributes its
        # own bounds - report them here instead. Must be the METHOD form:
        # pythonnet ignores property overrides (same reason as the note in
        # diatom_solver.py).
        box = rg.BoundingBox.Empty
        try:
            if self._hidden():
                return box
            sv = getattr(self, "_draw_sample_voxel", None)
            if sv is not None:
                box = sv.BoundingBox
            mk = getattr(self, "_draw_markers", None)
            cloud = mk.get("cloud") if mk else None
            if cloud is not None and cloud.Count:
                cbox = rg.BoundingBox(cloud)
                box = cbox if not box.IsValid else rg.BoundingBox.Union(box,
                                                                       cbox)
        except Exception:
            pass
        return box

    def DrawViewportWires(self, args):
        try:
            if self._hidden():
                return
            # Drawn before the early-out below: the resolution cue should be
            # visible whether or not the conditions have been voxelized yet.
            sv = getattr(self, "_draw_sample_voxel", None)
            if sv is not None:
                args.Display.DrawBox(sv, COLOR_VOXEL, VOXEL_PX)
            mk = getattr(self, "_draw_markers", None)
            if not mk:
                return
            cloud = mk.get("cloud")
            if cloud is not None and cloud.Count:
                # Small crosses rather than filled dots: the domain cloud
                # covers the whole design volume, so RoundSimple at radius 3
                # read as a solid mass and hid the model inside it.
                #
                # These are point STYLES, not geometry. The support crosses
                # above are real world-space lines, but there are at most
                # 1500 of those against up to 20000 domain cells
                # (topo_runner.py `cap=`) - building 3 lines each would put
                # 60k lines through the display pipeline every redraw. A
                # PointStyle costs exactly what the old dots cost. The
                # trade-off is that these stay a constant size on screen
                # instead of scaling with the model.
                args.Display.DrawPoints(
                    cloud, Rhino.Display.PointStyle.X, DOMAIN_PX,
                    COLOR_DOMAIN)
            crosses = mk.get("crosses")
            if crosses is not None and crosses.Count:
                args.Display.DrawLines(crosses, COLOR_SUPPORT, LINE_PX)
            shafts = mk.get("shafts")
            if shafts is not None and shafts.Count:
                args.Display.DrawLines(shafts, COLOR_LOAD, LINE_PX)
            for tip, direction in (mk.get("heads") or []):
                args.Display.DrawArrowHead(tip, direction, COLOR_LOAD,
                                           ARROWHEAD_PX, 0.0)
        except Exception:
            pass
