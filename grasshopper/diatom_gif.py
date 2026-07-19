# Diatom GIF Export - iteration GIF recording settings - Rhino 8 Script-Mode
# ────────────────────────────────────────────────────────────────
# Records an animated GIF of the optimization while the Diatom Solver
# runs (frames are captured during the solve, so this must be set before
# the run starts - it cannot be done afterwards). Emits a JSON spec
# string for the Diatom Configurator `gif_export` input, which embeds it
# into the settings the solver receives.
#
# Wiring this component in (and leaving `enabled` True) is what turns
# GIF recording ON. If the Configurator's `gif_export` input is left
# unconnected, no GIF is produced. Pure function: no state, no
# scheduling, no disk I/O.
#
# INPUTS (add via ZUI zoom, rename each; all Item access):
#   enabled  bool  Record the iteration GIF               (default True)
#   style    —     0/"isometric" or 1/"slices"            (default isometric)
#   freq     int   Capture a frame every N iterations     (default 5)
#   fps      int   GIF playback speed                     (default 8)
#
# OUTPUTS:
#   gif   str - connect to the Diatom Configurator `gif_export` input
#         (a Panel on this component's `out` shows what will be recorded)
#
# MIGRATING A "Diatom GIF" COMPONENT ON THE CANVAS:
#   Rename the `frequency` input to `freq` and the `gif_spec` output to
#   `gif` (double-click the names), paste this script, then wire
#   `gif` -> Diatom Configurator `gif_export` (NOT the solver - the
#   solver's gif_spec input is gone).
# ────────────────────────────────────────────────────────────────

import json

SPEC_NAME = "diatom_gif"

GIF_STYLES = ("isometric", "slices")
STYLE_NUMBERS = {0: "isometric", 1: "slices"}

# Tooltips for the input params (hover text; defaults in brackets).
# Applied on every run, so a rebuilt component picks them up automatically.
INPUT_HINTS = {
    "enabled": "Record an animated GIF of the iterations during the "
               "solve. Uncheck to keep this component wired but idle. "
               "[True]",
    "style":   "GIF style: 0/'isometric' (rotating 3D view) or "
               "1/'slices' (cross-sections). [isometric]",
    "freq":    "Capture a GIF frame every N iterations. [5]",
    "fps":     "GIF playback speed in frames per second. [8]",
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


def parse_style(x):
    """Normalize the style input: 0/1 from a slider, or text."""
    if x is None:
        return "isometric", None
    try:
        num = int(round(float(str(x))))
        if num in STYLE_NUMBERS:
            return STYLE_NUMBERS[num], None
        return "isometric", ("style %d unknown - using 'isometric' "
                             "(0 = isometric, 1 = slices)" % num)
    except Exception:
        pass
    s = str(x).strip().lower()
    if s in GIF_STYLES:
        return s, None
    return "isometric", ("style '%s' unknown - using 'isometric' "
                         "(options: %s, or 0/1)" % (s, ", ".join(GIF_STYLES)))


try:
    apply_input_hints(INPUT_HINTS)

    style, style_warn = parse_style(globals().get("style"))
    if style_warn:
        import Grasshopper
        ghenv.Component.AddRuntimeMessage(
            Grasshopper.Kernel.GH_RuntimeMessageLevel.Warning, style_warn)
        log("WARNING: " + style_warn)

    spec = {
        "spec": SPEC_NAME,
        "version": 1,
        "enabled": bool(val("enabled", True)),
        "frequency": max(1, int(val("freq", 5))),
        "style": style,
        "fps": max(1, int(val("fps", 8))),
    }
    gif = json.dumps(spec)

    log("gif settings ready:")
    log("  enabled = %s" % spec["enabled"])
    log("  style = %s" % spec["style"])
    log("  renders a frame every %d iteration(s)" % spec["frequency"])
    log("  plays back at %d fps" % spec["fps"])
    log("The GIF lands in the run folder when the solve finishes.")
    if not spec["enabled"]:
        log("(enabled is False - the solver will not record a GIF)")

except Exception as e:
    import traceback
    gif = None
    log("SCRIPT ERROR: %s\n%s" % (e, traceback.format_exc()))

print("\n".join(_messages))
