# Diatom Configurator - solver settings aggregator - Rhino 8 Script-Mode
# ────────────────────────────────────────────────────────────────
# Collects ALL solver settings into one JSON spec string for the Diatom
# Solver `configure` input. Pure function: no state, no scheduling, no
# disk I/O. Every input is optional - unconnected inputs fall back to the
# defaults shown below, so the emitted spec is always complete.
#
# The Live Preview and GIF components now funnel THROUGH this component
# (netlist routing):
#   "Diatom Live Preview" `preview` -> `live_preview` here
#   "Diatom GIF Export"   `gif`     -> `gif_export` here
# Leave them unwired and the solve runs with live preview / GIF off.
#
# INPUTS (add via ZUI zoom, rename each; all Item access):
#   live_preview   str    From Diatom Live Preview      (default off)
#   volfrac        float  Volume fraction               (default 0.3)
#   penal          float  SIMP penalty                  (default 3.0)
#   rmin           float  Minimum member size in MODEL UNITS; 0 = auto
#                         (1.5 voxels, the old default)  (default 0)
#   maxloop        int    Max iterations                (default 200)
#   tolx           float  Convergence tolerance         (default 0.01)
#   iso_threshold  float  STL isosurface threshold      (default 0.5)
#   remove_islands bool   Drop floating material        (default True)
#   symmetry       str    Mirror axes "x"/"y"/"z" or combos like "xz";
#                         "" or "none" = off            (default "")
#                         (mirrors the design about the domain's mid-plane
#                          perpendicular to each listed world axis)
#   bake           bool   Bake the finished result to Rhino layer
#                         'topo_result'                 (default False)
#   gif_export     str    From Diatom GIF Export        (default off)
#
# OUTPUTS:
#   settings   str - connect to the Diatom Solver `configure` input
#
# MIGRATING A "Diatom Options" COMPONENT ON THE CANVAS:
#   1. Add three inputs (ZUI plus button): `live_preview` (str, ITEM),
#      `gif_export` (str, ITEM), `bake` (bool, ITEM).
#   2. Rename the `options_spec` output to `settings`.
#   3. Paste this script. Wire: Diatom Live Preview `preview` ->
#      `live_preview`, Diatom GIF Export `gif` -> `gif_export`,
#      `settings` -> Diatom Solver `configure`.
# ────────────────────────────────────────────────────────────────

import json

SPEC_NAME = "diatom_settings"

# Below this many iterations, warn that the run will probably be truncated.
LOW_MAXLOOP = 150

# Tooltips for the input params (hover text; defaults in brackets).
# Applied on every run, so a rebuilt component picks them up automatically.
INPUT_HINTS = {
    "live_preview":   "Wire from a Diatom Live Preview component to watch "
                      "the design evolve during a solve. [off]",
    "volfrac":        "Volume fraction - share of the domain filled with "
                      "material, 0-1. [0.3]",
    "penal":          "SIMP penalization power. [3.0]",
    "rmin":           "Minimum member size, in MODEL UNITS (e.g. 3 = no "
                      "feature thinner than ~3 mm in a mm file). Keeps the "
                      "same structure when you change the voxel size. "
                      "0 = auto (1.5 voxels, so it follows the grid). [0]",
    "maxloop":        "Maximum optimization iterations. A run that hits "
                      "this limit stops mid-flight: smoother, fatter and "
                      "less branched than its settled shape. Finer grids "
                      "need MORE iterations, not just more time each. "
                      "[200]",
    "tolx":           "Classic convergence tolerance - stop when the LARGEST "
                      "density move of any single cell falls below this. On "
                      "fine grids it rarely fires; the solver also stops "
                      "once the design as a whole settles. [0.01]",
    "iso_threshold":  "Density threshold for the result mesh surface, "
                      "0-1. [0.5]",
    "remove_islands": "Remove floating material not connected to the main "
                      "structure. [True]",
    "symmetry":       "Mirror the design about the domain mid-planes: 'x', "
                      "'y', 'z' or combos like 'xz'; empty = off. [off]",
    "bake":           "Bake the result mesh to Rhino layer 'topo_result' "
                      "when the run finishes. [False]",
    "gif_export":     "Wire from a Diatom GIF Export component to record "
                      "an iteration GIF during the solve. [off]",
}

# Fallbacks when the Live Preview / GIF Export components are not wired.
PV_OFF = {"enabled": False, "frequency": 10, "keep_frames": False}
GIF_OFF = {"enabled": False, "frequency": 5, "style": "isometric", "fps": 8}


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


def add_warning(msg):
    import Grasshopper
    log("WARNING: " + msg)
    ghenv.Component.AddRuntimeMessage(
        Grasshopper.Kernel.GH_RuntimeMessageLevel.Warning, msg
    )


def val(name, fallback):
    """Default for unconnected (None) or never-added inputs."""
    x = globals().get(name)
    return fallback if x is None else x


def parse_subspec(name, expected_spec, fallback, source_hint):
    """Embed a Live Preview / GIF Export spec wired into this component.
    Unwired → fallback (off); wrong wire → warning + fallback."""
    raw = globals().get(name)
    if raw is None or not str(raw).strip():
        return dict(fallback)
    try:
        data = json.loads(str(raw))
    except Exception as e:
        add_warning("%s is not valid JSON (%s) - wire it from a %s "
                    "component; running with it off" % (name, e, source_hint))
        return dict(fallback)
    if data.get("spec") != expected_spec:
        add_warning("%s does not come from a %s component (got: %.60s...); "
                    "running with it off" % (name, source_hint, str(raw)))
        return dict(fallback)
    merged = dict(fallback)
    for key in fallback:
        if key in data:
            merged[key] = data[key]
    return merged


try:
    apply_input_hints(INPUT_HINTS)

    sym_raw = str(val("symmetry", "")).strip().lower()
    if sym_raw in ("none", "off", "false", "0"):
        sym_raw = ""
    sym = ""
    for ch in sym_raw:
        if ch in "xyz" and ch not in sym:
            sym += ch
    leftover = [ch for ch in sym_raw if ch not in "xyz ,;+"]
    if leftover:
        add_warning(
            "symmetry '%s' contains unknown characters - using '%s' "
            "(valid: x, y, z and combinations like xz)" % (sym_raw, sym)
        )

    pv = parse_subspec("live_preview", "diatom_live_preview", PV_OFF,
                       "Diatom Live Preview")
    gif = parse_subspec("gif_export", "diatom_gif", GIF_OFF,
                        "Diatom GIF Export")

    options = {
        "spec": SPEC_NAME,
        "version": 1,
        "volfrac": float(val("volfrac", 0.3)),
        "penal": float(val("penal", 3.0)),
        # Physical minimum member size. The runner divides it by the cell
        # size to get the filter radius in voxels; 0 means "auto", which
        # falls back to the legacy 1.5-voxels-whatever-that-is-in-real-life.
        "rmin_units": float(val("rmin", 0.0)),
        "maxloop": int(val("maxloop", 200)),
        "tolx": float(val("tolx", 0.01)),
        "iso_threshold": float(val("iso_threshold", 0.5)),
        "remove_islands": bool(val("remove_islands", True)),
        "symmetry": sym,
        "bake": bool(val("bake", False)),
        "live_preview": pv,
        "gif": gif,
    }
    # Measured on a 40x22x30 real model: the design settles around iteration
    # 260. A low maxloop is the usual reason a finer grid comes back LESS
    # branched than a coarse one - the design never got there. maxloop is a
    # safety net, not a target: the solver stops on its own once the design
    # settles, so setting this generously costs nothing.
    if options["maxloop"] < LOW_MAXLOOP:
        add_warning(
            "maxloop = %d is low: most models need a few hundred iterations "
            "to settle, and finer grids need more than coarse ones. A run "
            "that stops at maxloop is caught mid-way - smoother and fatter "
            "than its final shape. The solver stops by itself once the "
            "design settles, so maxloop can safely be set high; it reports "
            "which rule ended the run." % options["maxloop"]
        )
    # Whether rmin is sane depends on the voxel size, which lives on the
    # Diatom Model, not here - so the real check happens in the runner
    # (resolve_rmin) and is reported in the solver status.
    #
    # rmin = 0 is a legitimate choice, not a mistake, so it is NOT a runtime
    # warning - the trade-off is spelled out in the log below instead.

    settings = json.dumps(options)

    log("settings ready:")
    if options["rmin_units"] <= 0:
        log("  rmin = auto (1.5 voxels) - the filter radius follows the "
            "grid, so changing voxel_size also changes the structure you "
            "get, not just how finely it is resolved. Set rmin in model "
            "units for results that hold their shape across resolutions.")
    else:
        log("  rmin = %.4g model units" % options["rmin_units"])
    for k in ("volfrac", "penal", "maxloop", "tolx",
              "iso_threshold", "remove_islands", "symmetry", "bake"):
        log("  %s = %s" % (k, options[k]))
    log("  live preview = %s"
        % ("every %d iteration(s)" % pv["frequency"]
           if pv["enabled"] else "off"))
    log("  GIF = %s"
        % ("%s style, frame every %d iteration(s), %d fps"
           % (gif["style"], gif["frequency"], gif["fps"])
           if gif["enabled"] else "off"))

except Exception as e:
    import traceback
    settings = None
    log("SCRIPT ERROR: %s\n%s" % (e, traceback.format_exc()))

print("\n".join(_messages))
