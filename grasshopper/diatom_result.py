# Diatom Result - post-solve result explorer - Rhino 8 Script-Mode
# ────────────────────────────────────────────────────────────────
# Wire this AFTER the Diatom Solver: connect the solver's `MODEL`
# output to `model` here. Then pick how to view the finished
# result - as a smooth MESH, as raw VOXEL boxes, or as a POINT CLOUD -
# at any density threshold, any time after the run. Nothing about the
# display is decided when the run starts: you can switch mode and drag
# the threshold freely afterwards (the runner ships the full density
# field back, so this component re-cuts it locally).
#
#   • mesh (0)   - smooth marching-cubes surface. At the run's own
#                  threshold this is the STL the run already produced; at
#                  any other threshold it re-runs marching cubes + island
#                  removal in a short background subprocess (a few seconds,
#                  debounced while the slider moves, cached per threshold).
#   • voxels (1) - raw voxel boxes at the threshold, islands included
#                  (instant; capped at 45,000 cells)
#   • points (2) - cell centers with density >= threshold (instant)
#
# INPUTS (add via ZUI zoom, rename each; set type hint + access as noted):
#   model      str,   ITEM   From the Diatom Solver `MODEL` output
#   mode       —,     ITEM   0/"mesh" | 1/"voxels" | 2/"points"
#                            (default mesh). Wire a 0-2 slider or a
#                            Value List with the three names.
#   threshold  float, ITEM   Density cut 0-1 (optional → the run's
#                            iso_threshold). Wire a slider.
#
# OUTPUTS:
#   geometry   Mesh (mesh/voxels) or Point3d list (points)
#   info       str - readout / status note (connect a Panel)
#
# SETUP CHECKLIST:
#   • model: type hint str, ITEM access, wired from the solver's MODEL.
#   • mode: NO type hint (accepts a number or text), ITEM. An integer
#     slider 0-2 or a Value List with "mesh", "voxels", "points".
#   • threshold: type hint float, ITEM. Wire a 0.0-1.0 slider (optional).
#   • Mesh mode at a non-run threshold needs the solver's python + the
#     project folder - both travel inside `model`, so this component
#     needs no path inputs of its own.
#
# MIGRATING A "Diatom Display" COMPONENT ON THE CANVAS:
#   Rename the `result_spec` input to `model` (double-click the name),
#   paste this script, wire Diatom Solver `MODEL` -> `model`.
# ────────────────────────────────────────────────────────────────

import array as _array
import base64
import json
import os
import struct
import subprocess
import time

import System
import Rhino
import Rhino.Geometry as rg
import Grasshopper
import scriptcontext as sc

SPEC_NAME = "diatom_result"
VOXEL_DISPLAY_LIMIT = 45000

INPUT_HINTS = {
    "model":     "Wire from the Diatom Solver `MODEL` output. Required.",
    "mode":      "How to show the result: 0/'mesh' (smooth surface), "
                 "1/'voxels' (raw boxes) or 2/'points' (cell cloud). Wire "
                 "a 0-2 slider or a Value List. [mesh]",
    "threshold": "Density threshold 0-1 for the displayed result. "
                 "Voxels/points react instantly; mesh re-cuts in the "
                 "background at non-run thresholds. [the run's "
                 "iso_threshold]",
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


# ── sticky state ────────────────────────────────────────────────────────
STATE_VERSION = 1


def _state_key():
    return "diatom_result_" + str(ghenv.Component.InstanceGuid)


def get_state():
    st = sc.sticky.get(_state_key())
    if st is None or st.get("version") != STATE_VERSION:
        st = {
            "version": STATE_VERSION,
            "res_sig": None,       # signature of the wired result_spec
            "density": None,       # decoded density field
            "run_mesh": None,      # the run's own STL mesh (run threshold)
            "load_err": None,      # why density/run mesh failed to load
            "disp_key": None,      # (mode, threshold) of disp_geo
            "disp_geo": None,      # cached displayed geometry
            "disp_note": None,     # one-liner about the current display
            "rx_proc": None,       # in-flight re-export subprocess
            "rx_console": None,
            "rx_want": None,       # threshold the user last asked for
            "rx_want_time": 0.0,   # when (for slider debouncing)
            "rx_failed_t": None,   # threshold whose re-export failed
            "rx_cache": {},        # threshold -> re-exported rg.Mesh
        }
        sc.sticky[_state_key()] = st
    return st


# Filtered densities never quite reach 0 or 1, so a threshold at either
# extreme would select the whole grid or none of it. Clamped in ONE place so
# the readout can report the threshold that was actually used - it used to
# print the raw slider value while cutting the geometry at the clamped one.
THRESHOLD_MIN, THRESHOLD_MAX = 0.02, 0.98


def clamp_threshold(t):
    """The usable threshold nearest to `t`."""
    return min(max(t, THRESHOLD_MIN), THRESHOLD_MAX)


# Each entry in rx_cache is a FULL result mesh, and the state dict lives in
# sc.sticky for the whole Rhino session. Exploring a dozen thresholds on a
# dense result would otherwise keep every one of those meshes alive until
# Rhino quits. Eight is small enough to bound that, and large enough that
# flipping back and forth between a few thresholds still answers instantly.
# The cache is per-run anyway - it is emptied whenever the wired result
# changes - so this only bounds a single run's exploration.
RX_CACHE_LIMIT = 8


def rx_cache_get(state, key):
    """Cached mesh for `key`, promoted to most-recently-used."""
    cache = state["rx_cache"]
    mesh = cache.get(key)
    if mesh is not None:
        # dicts preserve insertion order, so re-inserting moves it to the end
        cache[key] = cache.pop(key)
    return mesh


def rx_cache_put(state, key, mesh):
    """Cache `mesh` against `key`, dropping least-recently-used entries."""
    cache = state["rx_cache"]
    cache.pop(key, None)
    cache[key] = mesh
    while len(cache) > RX_CACHE_LIMIT:
        cache.pop(next(iter(cache)))


def schedule_recheck(ms=900):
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


# ── geometry helpers (self-contained copies) ────────────────────────────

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


def _add_box(m, c, hx, hy, hz):
    """Append an axis-aligned box (center c, half-sizes hx/hy/hz) to mesh m."""
    b = m.Vertices.Count
    for dz in (-hz, hz):
        m.Vertices.Add(c.X - hx, c.Y - hy, c.Z + dz)
        m.Vertices.Add(c.X + hx, c.Y - hy, c.Z + dz)
        m.Vertices.Add(c.X + hx, c.Y + hy, c.Z + dz)
        m.Vertices.Add(c.X - hx, c.Y + hy, c.Z + dz)
    m.Faces.AddFace(b + 0, b + 3, b + 2, b + 1)   # bottom
    m.Faces.AddFace(b + 4, b + 5, b + 6, b + 7)   # top
    m.Faces.AddFace(b + 0, b + 1, b + 5, b + 4)
    m.Faces.AddFace(b + 1, b + 2, b + 6, b + 5)
    m.Faces.AddFace(b + 2, b + 3, b + 7, b + 6)
    m.Faces.AddFace(b + 3, b + 0, b + 4, b + 7)


def load_density(path):
    """Parse density_field.json into stdlib structures (no numpy).
    Data is written little-endian float32; array('f') is fine on every
    platform Rhino runs on."""
    with open(path) as f:
        d = json.load(f)
    if d.get("spec") != "diatom_density":
        raise ValueError("not a Diatom density file")
    arr = _array.array("f")
    arr.frombytes(base64.b64decode(d["data"]))
    shape = [int(v) for v in d["shape"]]  # (nely, nelx, nelz)
    if len(arr) != shape[0] * shape[1] * shape[2]:
        raise ValueError("density field size mismatch")
    return {
        "shape": shape,
        "data": arr,
        "bounds_min": [float(v) for v in d["bounds_min"]],
        "steps": [float(v) for v in d["steps"]],
        "threshold": float(d["threshold"]),
    }


def gh_preview_color():
    """The document's Grasshopper preview colour (default is the classic
    GH maroon), made opaque for vertex-color display."""
    try:
        c = ghenv.Component.OnPingDocument().PreviewColour
        return System.Drawing.Color.FromArgb(255, c.R, c.G, c.B)
    except Exception:
        return System.Drawing.Color.FromArgb(255, 150, 0, 0)


def build_voxel_mesh(dens, t):
    """One joined box mesh of every cell with density >= t.
    Returns (mesh_or_None, note). The mesh gets monotone vertex colors
    in the Grasshopper preview colour: Grasshopper draws vertex-colored
    meshes flat (unlit), so each voxel reads as a crisp box instead of
    a lighting gradient."""
    data = dens["data"]
    n_solid = 0
    for v in data:
        if v >= t:
            n_solid += 1
    if n_solid == 0:
        return None, "threshold %.3g leaves no cells - lower it" % t
    if n_solid > VOXEL_DISPLAY_LIMIT:
        return None, ("threshold %.3g: %s cells is too many for voxel "
                      "display - raise it or use mesh mode"
                      % (t, format(n_solid, ",")))
    nely, nelx, nelz = dens["shape"]
    bmin = dens["bounds_min"]
    sx, sy, sz = dens["steps"]
    hx, hy, hz = sx / 2.0, sy / 2.0, sz / 2.0
    m = rg.Mesh()
    i = 0  # F-order: y fastest, then x, then z - matches the runner
    for z in range(nelz):
        cz = bmin[2] + (z + 0.5) * sz
        for x in range(nelx):
            cx = bmin[0] + (x + 0.5) * sx
            for y in range(nely):
                if data[i] >= t:
                    _add_box(m, rg.Point3d(cx, bmin[1] + (y + 0.5) * sy, cz),
                             hx, hy, hz)
                i += 1
    m.Normals.ComputeNormals()
    m.Compact()
    m.VertexColors.CreateMonotoneMesh(gh_preview_color())
    return m, ("voxel display: %s cells at threshold %.3g (flat shading)"
               % (format(n_solid, ","), t))


def build_point_cloud(dens, t):
    """Cell centers with density >= t as a .NET Point3d list.
    Returns (list_or_None, note). No cell cap - points are cheap to draw."""
    from System.Collections.Generic import List as NetList
    data = dens["data"]
    nely, nelx, nelz = dens["shape"]
    bmin = dens["bounds_min"]
    sx, sy, sz = dens["steps"]
    cloud = NetList[rg.Point3d]()
    i = 0
    for z in range(nelz):
        cz = bmin[2] + (z + 0.5) * sz
        for x in range(nelx):
            cx = bmin[0] + (x + 0.5) * sx
            for y in range(nely):
                if data[i] >= t:
                    cloud.Add(rg.Point3d(cx, bmin[1] + (y + 0.5) * sy, cz))
                i += 1
    if cloud.Count == 0:
        return None, "threshold %.3g leaves no cells - lower it" % t
    return cloud, ("point cloud: %s cells at threshold %.3g"
                   % (format(cloud.Count, ","), t))


# ── result handle + re-export ───────────────────────────────────────────

def parse_result(spec_str):
    """Parse the `model` JSON handle from the Diatom Solver.
    Returns (dict, error_or_None)."""
    if spec_str is None or not str(spec_str).strip():
        return None, ("no result yet - wire the Diatom Solver `MODEL` "
                      "output here and finish a run")
    try:
        data = json.loads(str(spec_str))
    except Exception as e:
        return None, ("model is not valid JSON (%s) - wire it from a "
                      "Diatom Solver component" % e)
    if data.get("spec") != SPEC_NAME:
        return None, ("model does not come from a Diatom Solver "
                      "(got: %.60s...)" % str(spec_str))
    return data, None


MODE_NUMBERS = {0: "mesh", 1: "voxels", 2: "points"}


def parse_mode(x):
    """Normalize the mode input: 0/1/2 from a slider, or text
    (case-insensitive, a few synonyms)."""
    if x is None:
        return "mesh"
    # numeric mode from a slider (a stringified number counts too)
    try:
        return MODE_NUMBERS.get(int(round(float(str(x)))), "mesh")
    except Exception:
        pass
    s = str(x).strip().lower()
    if s in ("mesh", "surface", "smooth"):
        return "mesh"
    if s in ("voxels", "voxel", "boxes", "box"):
        return "voxels"
    if s in ("points", "point", "cloud", "pointcloud", "point cloud"):
        return "points"
    return "mesh"


def start_reexport(state, res, t):
    """Launch topo_runner --reexport on the finished run, using the paths
    that travelled inside result_spec. Returns error text or None."""
    run_dir = res.get("run_dir") or ""
    config_path = os.path.join(run_dir, "topo_config.json")
    if not os.path.exists(config_path):
        return "re-export unavailable: %s is missing" % config_path
    projdir = res.get("project_dir") or ""
    runner_path = os.path.join(projdir, "topo_runner.py")
    if not os.path.isfile(runner_path):
        return ("re-export unavailable: topo_runner.py not found in %s"
                % projdir)
    python_exe = res.get("python") or ""
    if not python_exe or not os.path.isfile(python_exe):
        return ("re-export unavailable: solver python not found (%s)"
                % python_exe)

    stale = os.path.join(run_dir, "reexport_meta.json")
    if os.path.exists(stale):
        os.remove(stale)
    popen_kwargs = {}
    if os.name == "nt":
        popen_kwargs["creationflags"] = 0x08000000
    console = open(os.path.join(run_dir, "reexport_console.log"), "w")
    state["rx_proc"] = subprocess.Popen(
        [python_exe, runner_path, "--reexport", "--threshold=%.6g" % t,
         config_path],
        cwd=projdir, stdout=console, stderr=subprocess.STDOUT,
        **popen_kwargs
    )
    state["rx_console"] = console
    state["rx_want"] = t
    state["rx_want_time"] = time.time()
    return None


def abandon_reexport(state):
    """Drop an in-flight re-export and its console handle.

    Called when the wired result changes underneath us. Everything the
    running process was going to produce belongs to the PREVIOUS result, so
    it must not be left in the state: `rx_want` gets cleared along with the
    rest of the caches, and poll_reexport would then format it with %.3g and
    raise TypeError. The run folder is also reused between runs by default
    (`run_name` is "gh_run"), so a re-export left running would drop its
    reexport_meta.json into the new run's folder and be harvested as if it
    belonged there.
    """
    proc = state.get("rx_proc")
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    if state.get("rx_console"):
        try:
            state["rx_console"].close()
        except Exception:
            pass
    state["rx_proc"] = None
    state["rx_console"] = None


def poll_reexport(state, res, t):
    """Debounce the slider, run one re-export at a time, harvest results.
    Returns (mesh_or_None, note)."""
    fallback = state.get("run_mesh")

    if state["rx_proc"] is not None:
        if state["rx_proc"].poll() is None:
            schedule_recheck(900)
            # rx_want should always be set while a process is in flight;
            # formatting None here used to raise TypeError and replace the
            # result with a traceback, so it is not worth trusting.
            want = state.get("rx_want")
            if want is None:
                return fallback, "re-meshing..."
            return fallback, "re-meshing at threshold %.3g..." % want
        if state["rx_console"]:
            try:
                state["rx_console"].close()
            except Exception:
                pass
            state["rx_console"] = None
        state["rx_proc"] = None
        meta_path = os.path.join(res.get("run_dir") or "", "reexport_meta.json")
        err = None
        try:
            with open(meta_path) as f:
                meta = json.load(f)
            if meta.get("status") == "done" and os.path.exists(meta.get("stl") or ""):
                mesh = read_stl(meta["stl"])
                rx_cache_put(state, round(float(meta["threshold"]), 4), mesh)
            else:
                err = str(meta.get("error", "unknown"))
        except Exception as e:
            err = str(e)
        if err:
            state["rx_failed_t"] = round(float(state["rx_want"]), 4)
            state["disp_note"] = "re-export failed: %s" % err
            return fallback, state["disp_note"]
        schedule_recheck(200)  # let handle_display pick the cache up
        fresh = rx_cache_get(state, round(t, 4))
        return (fresh if fresh is not None else fallback), None

    if state.get("rx_failed_t") == round(t, 4):
        # don't relaunch a failing threshold forever - nudge the slider
        return fallback, state.get("disp_note")

    now = time.time()
    if state["rx_want"] != t:
        state["rx_want"] = t
        state["rx_want_time"] = now
        schedule_recheck(900)
        return fallback, "threshold %.3g (waiting for the slider...)" % t
    if now - state["rx_want_time"] < 0.8:
        schedule_recheck(900)
        return fallback, "threshold %.3g (waiting for the slider...)" % t

    launch_err = start_reexport(state, res, t)
    if launch_err:
        state["rx_failed_t"] = round(t, 4)
        state["disp_note"] = launch_err
        return fallback, launch_err
    schedule_recheck(900)
    return fallback, "re-meshing at threshold %.3g..." % t


def handle_display(state, res, mode, t):
    """What geometry should this component show right now?
    Returns (geometry_or_None, note_or_None)."""
    dens = state["density"]  # caller guarantees not None
    t = clamp_threshold(t)   # already clamped by the caller; kept as a guard
    if round(t, 4) != state.get("rx_failed_t"):
        state["rx_failed_t"] = None

    key = (mode, round(t, 4))
    if key == state.get("disp_key") and state.get("disp_geo") is not None:
        return state["disp_geo"], state.get("disp_note")

    if mode == "points":
        geo, note = build_point_cloud(dens, t)
        state["disp_key"] = key
        state["disp_geo"] = geo
        state["disp_note"] = note
        return geo, note

    if mode == "voxels":
        geo, note = build_voxel_mesh(dens, t)
        state["disp_key"] = key
        state["disp_geo"] = geo
        state["disp_note"] = note
        return geo, note

    # mesh mode: the run's own STL at the run threshold, else re-export
    if abs(t - dens["threshold"]) < 1e-6:
        geo = state.get("run_mesh")
        state["disp_key"] = key
        state["disp_geo"] = geo
        state["disp_note"] = (None if geo is not None
                              else "run STL not found: %s" % res.get("stl"))
        return geo, state["disp_note"]

    cached = rx_cache_get(state, round(t, 4))
    if cached is not None:
        state["disp_key"] = key
        state["disp_geo"] = cached
        state["disp_note"] = "re-meshed at threshold %.3g" % t
        return cached, state["disp_note"]

    return poll_reexport(state, res, t)


# ── main ────────────────────────────────────────────────────────────────

geometry = None
info = ""

try:
    apply_input_hints(INPUT_HINTS)
    state = get_state()
    res, err = parse_result(globals().get("model"))

    if err:
        geometry = None
        info = err
    else:
        # a new/changed result invalidates every cache and reloads the
        # density field + the run's own mesh
        sig = hash(str(globals().get("model")))
        if state.get("res_sig") != sig:
            # Stop any re-export still running for the OLD result first - it
            # owns rx_want, which the reset below clears.
            abandon_reexport(state)
            state.update({
                "res_sig": sig, "density": None, "run_mesh": None,
                "load_err": None, "disp_key": None, "disp_geo": None,
                "disp_note": None, "rx_cache": {}, "rx_failed_t": None,
                "rx_want": None,
            })
            dpath = res.get("density")
            if dpath and os.path.exists(dpath):
                try:
                    state["density"] = load_density(dpath)
                except Exception as e:
                    state["load_err"] = "density field unreadable (%s)" % e
            else:
                state["load_err"] = "density field not found (%s)" % dpath
            spath = res.get("stl")
            if spath and os.path.exists(spath):
                try:
                    state["run_mesh"] = read_stl(spath)
                except Exception:
                    state["run_mesh"] = None

        mode = parse_mode(globals().get("mode"))
        t_raw = globals().get("threshold")
        try:
            asked = (float(t_raw) if t_raw is not None
                     else float(res.get("iso_threshold", 0.5)))
        except Exception:
            asked = float(res.get("iso_threshold", 0.5))
        # Report what the geometry is actually cut at, not what the slider
        # says: at 0 or 1 those are different numbers.
        t = clamp_threshold(asked)
        clamped = ("" if t == asked
                   else "  (%.3g requested; clamped to the usable range "
                        "%.2g-%.2g)" % (asked, THRESHOLD_MIN, THRESHOLD_MAX))

        if state.get("density") is None:
            # no field to cut - fall back to the run mesh if we have it
            geometry = state.get("run_mesh")
            note = state.get("load_err") or "density field unavailable"
            info = ("Display mode: %s | threshold: %.3g%s\n%s"
                    % (mode, t, clamped, note))
            if geometry is not None:
                info += "\n(showing the run mesh; voxels/points/other "
                info += "thresholds need the density field)"
        else:
            geometry, note = handle_display(state, res, mode, t)
            lines = ["Display mode: %s | threshold: %.3g%s"
                     % (mode, t, clamped)]
            if note:
                lines.append(note)
            info = "\n".join(lines)

except Exception as e:
    import traceback
    geometry = None
    info = "SCRIPT ERROR: %s\n%s" % (e, traceback.format_exc())

print(info)
