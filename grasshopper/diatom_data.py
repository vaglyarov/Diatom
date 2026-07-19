# Diatom Data - run-data unpacker - Rhino 8 Script-Mode
# ────────────────────────────────────────────────────────────────
# Unpacks the Diatom Solver `data` output into plottable lists and a
# readable model summary. Updates live while a solve runs, so the graphs
# animate with the optimization. Pure function: no state.
#
# INPUTS (add via ZUI zoom, rename; type hint str, ITEM access):
#   data   str   From the Diatom Solver `data` output
#
# OUTPUTS:
#   obj_history  float list - compliance per iteration (wire to a
#                Quick Graph: the classic decay curve)
#   vol_history  float list - the GEOMETRY's volume per iteration in
#                model units^3, e.g. mm^3 (wire to a Quick Graph).
#                Volume of the thresholded solid, so the curve evolves
#                as the design forms - not the constraint-held volume
#                fraction, which stays flat.
#   model_info   str - elements / DOFs / size readout (connect a Panel)
# ────────────────────────────────────────────────────────────────

import json

import Grasshopper

SPEC_NAME = "diatom_data"

INPUT_HINTS = {
    "data": "Wire from the Diatom Solver `data` output. Required.",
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


def float_list(values):
    """Python floats -> .NET List[double]. Plain Python lists come out of
    cloned script outputs as ONE opaque goo; typed .NET lists marshal
    into proper Grasshopper lists."""
    from System.Collections.Generic import List as NetList
    out = NetList[float]()
    for v in values or []:
        out.Add(float(v))
    return out


obj_history = None
vol_history = None
model_info = ""
_messages = []


def log(msg):
    _messages.append(str(msg))


try:
    apply_input_hints(INPUT_HINTS)
    raw = globals().get("data")

    if raw is None or not str(raw).strip():
        model_info = ("no data yet - wire the Diatom Solver `data` output "
                      "here and start a run")
        log(model_info)
    else:
        parsed = None
        err = None
        try:
            parsed = json.loads(str(raw))
        except Exception as e:
            err = "data is not valid JSON (%s)" % e
        if parsed is not None and parsed.get("spec") != SPEC_NAME:
            err = ("data does not come from a Diatom Solver component "
                   "(got: %.60s...)" % str(raw))
        if err:
            ghenv.Component.AddRuntimeMessage(
                Grasshopper.Kernel.GH_RuntimeMessageLevel.Error, err)
            model_info = "ERROR: " + err
            log(model_info)
        else:
            hist_obj = parsed.get("objective_history") or []
            hist_vol = parsed.get("volume_history") or []
            if hist_obj:
                obj_history = float_list(hist_obj)
            if hist_vol:
                vol_history = float_list(hist_vol)
            model_info = parsed.get("model_info") or ""
            log("iterations: %d" % len(hist_obj))
            if model_info:
                log(model_info)

except Exception as e:
    import traceback
    model_info = "SCRIPT ERROR: %s\n%s" % (e, traceback.format_exc())
    obj_history = None
    vol_history = None
    log(model_info)

print("\n".join(_messages))
