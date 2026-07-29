# Diatom Live Preview - live in-run preview settings - Rhino 8 Script-Mode
# ────────────────────────────────────────────────────────────────
# Turns on the live preview during an optimization: while the Diatom
# Solver runs, it imports the evolving design every N iterations and
# DRAWS it in the viewport so you can watch the topology form. Emits a
# JSON spec string for the Diatom Configurator `live_preview` input,
# which embeds it into the settings the solver receives.
#
# Wiring this component in (and leaving `enabled` True) is what turns
# the live preview ON. If the Configurator's `live_preview` input is
# left unconnected, the live preview is OFF - the solver writes and
# imports no intermediate meshes at all. Pure function: no state, no
# scheduling, no disk I/O.
#
# THIS component's preview toggle (eye icon) shows/hides the evolving
# design in the viewport: the solver draws the mesh, but it follows
# this component's visibility. Keep the eye ON to watch solves; toggle
# it OFF to hide the live mesh without touching the run.
#
# INPUTS (add via ZUI zoom, rename each; all Item access):
#   enabled  bool  Import the evolving design during the solve
#                  (default True)
#   freq     int   Refresh the preview every N iterations (default 10)
#   keep_frames  bool  Also KEEP every refresh as a numbered STL in the
#                      run's frames/ subfolder, for external animation
#                      (default False). Without it each refresh
#                      overwrites the last.
#
# OUTPUTS:
#   preview  str - connect to the Diatom Configurator `live_preview` input
#
# MIGRATING A "Diatom Live Preview" COMPONENT ON THE CANVAS:
#   Rename the `frequency` input to `freq` and the `preview_spec` output
#   to `preview` (double-click the names), paste this script, then wire
#   `preview` -> Diatom Configurator `live_preview` (NOT the solver -
#   the solver's preview_spec input is gone).
# ────────────────────────────────────────────────────────────────

import json

SPEC_NAME = "diatom_live_preview"

# Tooltips for the input params (hover text; defaults in brackets).
# Applied on every run, so a rebuilt component picks them up automatically.
INPUT_HINTS = {
    "enabled": "Draw the evolving design in the viewport while the "
               "solve runs. Uncheck to keep this component wired but "
               "idle. [True]",
    "freq":    "Refresh the live preview every N iterations. Larger = "
               "less overhead. [10]",
    "keep_frames": "Keep every refresh as a numbered STL in the run's "
                   "frames/ subfolder instead of overwriting one file - "
                   "for animating the solve elsewhere (Blender). Costs "
                   "disk: one mesh per refresh. [False]",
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


try:
    apply_input_hints(INPUT_HINTS)

    spec = {
        "spec": SPEC_NAME,
        "version": 1,
        "enabled": bool(val("enabled", True)),
        "frequency": max(1, int(val("freq", 10))),
        "keep_frames": bool(val("keep_frames", False)),
    }
    preview = json.dumps(spec)

    log("live preview settings ready:")
    log("  enabled = %s" % spec["enabled"])
    log("  frequency = every %d iteration(s)" % spec["frequency"])
    log("  keep frames = %s" % spec["keep_frames"])
    if not spec["enabled"]:
        log("(enabled is False - the solver will not draw previews)")
    elif spec["keep_frames"]:
        log("(frames kept as frames/frame_####.stl in the run folder)")

except Exception as e:
    import traceback
    preview = None
    log("SCRIPT ERROR: %s\n%s" % (e, traceback.format_exc()))

print("\n".join(_messages))
