# -*- coding: utf-8 -*-
# Diatom .ghuser builder
# ===========================================================================
# Captures the 11 Diatom script components from the live Grasshopper canvas
# and writes one .ghuser UserObject per component into ../userobjects/, so the
# toolkit appears as a "Diatom" tab on the Grasshopper ribbon with per-panel
# icons.
#
# HOW TO RUN
# ----------
# This must run INSIDE Rhino 8 (it needs the Grasshopper API):
#   * via the Rhino MCP bridge: execute_rhinoscript_python_code with this file's
#     text, OR
#   * paste it into the Rhino 8 ScriptEditor (Python) and Run.
# The canonical Diatom.gh must be OPEN on the active Grasshopper canvas first,
# with all 11 components present (matched by NickName below).
#
# WHAT IT DOES (per component)
#   1. Finds the live component by its canvas NickName.
#   2. Clones it detached (serialize -> deserialize) so the LIVE canvas is never
#      modified.
#   3. Refreshes the clone's embedded script from grasshopper/<name>.py, so the
#      .ghuser always carries the canonical repo code (not whatever drifted onto
#      the canvas). Verified by SHA1 hash.
#   4. Sets a per-component icon (assets/icons/diatom_<name>.png) as the on-canvas
#      icon override, plus the ribbon icon on the UserObject.
#   5. Writes ../userobjects/<Display Name>.ghuser with a stable identity.
#
# KEY API NOTES (learned the hard way, keep them):
#   * GH_UserObject.SaveToFile() returns False unless BOTH Guid and BaseGuid are
#     set. BaseGuid MUST be the component TYPE guid (Python3Component's
#     ComponentGuid) or GH errors "base type is missing" when instantiating.
#   * The script-text setter/getter on the Rhino 8 script component is
#     SetSource(str) / TryGetSource(out str). In IronPython, TryGetSource needs a
#     clr.StrongBox[str].
#   * GH_LooseChunk lives in GH_IO.Serialization (clr.AddReference("GH_IO")).
#
# After running, `bash install.sh` copies userobjects/*.ghuser into Grasshopper.
# ===========================================================================

from __future__ import print_function
import clr, System, hashlib, io, json, os
clr.AddReference("GH_IO")
import Grasshopper
from GH_IO.Serialization import GH_LooseChunk
from Grasshopper.Kernel import GH_UserObject, GH_Exposure

# --- component table -------------------------------------------------------
# nickname on canvas, repo .py stem, ribbon Name, canvas NickName,
# subcategory index (1..4), workflow rank within its panel (1..), description
PANELS = {1: u"1 · Setup", 2: u"2 · Model",
          3: u"3 · Solve", 4: u"4 · Output"}

COMPONENTS = [
    ("DiatomDomain",      "diatom_domain",       "Diatom Domain",       "Domain",       1, 1,
     "Design domain: the volume the optimizer may fill, plus void/solid regions. Emits a geometry JSON spec."),
    ("DiatomSupports",    "diatom_supports",     "Diatom Supports",     "Supports",     1, 2,
     "Fixed (anchored) regions - where the structure is held in place."),
    ("DiatomLoads",       "diatom_loads",        "Diatom Loads",        "Loads",        1, 3,
     "Applied loads per region - magnitude and direction of forces."),
    ("DiatomEnvironment", "diatom_environment",  "Diatom Environment",  "Environment",  1, 4,
     "Resolve Diatom project + Python paths (reads ~/.diatom/config.json)."),
    ("DiatomModel",       "diatom_model",        "Diatom Model",        "Model",        2, 1,
     "Assemble the FE model from domain/supports/loads; preview grid + conditions."),
    ("DiatomConfigurator","diatom_configurator", "Diatom Configurator", "Configurator", 2, 2,
     "Aggregate solver settings (volume fraction, penalty, filters, iterations)."),
    ("DiatomSolver",      "diatom_solver",       "Diatom Solver",       "Solver",       3, 1,
     "Run the PyTopo3D topology optimization and return the result."),
    ("DiatomLivePreview",  "diatom_live_preview","Diatom Live Preview", "Live Preview", 3, 2,
     "Live in-run preview settings - show the mesh evolving during a solve."),
    ("DiatomResult",      "diatom_result",       "Diatom Result",       "Result",       4, 1,
     "Post-solve result explorer - threshold the density field into a mesh."),
    ("DiatomData",        "diatom_data",         "Diatom Data",         "Data",         4, 2,
     "Unpack the raw run data (densities, compliance history, paths)."),
    ("DiatomGIFExport",   "diatom_gif",          "Diatom GIF",          "GIF",          4, 3,
     "Iteration GIF recording settings - save an animation of the optimization."),
]

CATEGORY = "Diatom"
EXPOSURE_BY_RANK = {}  # 1->primary, 2->secondary, ...


def _resolve_repo():
    # Prefer the installer's config, then this file's own location. There is
    # deliberately no hardcoded fallback: a wrong guess would write .ghuser
    # files into somebody else's folder.
    try:
        cfg = os.path.join(os.path.expanduser("~"), ".diatom", "config.json")
        if os.path.isfile(cfg):
            with io.open(cfg, "r", encoding="utf-8") as f:
                pd = json.load(f).get("project_dir", "")
            if pd and os.path.isfile(os.path.join(pd, "topo_runner.py")):
                return pd
    except Exception:
        pass
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        cand = os.path.dirname(here)
        if os.path.isfile(os.path.join(cand, "topo_runner.py")):
            return cand
    except Exception:
        pass
    raise Exception(
        "Could not locate the Diatom folder. Run install.sh first (it records "
        "the location in ~/.diatom/config.json), or run this script from the "
        "tools/ folder inside the repo.")


def _exposure(rank):
    if not EXPOSURE_BY_RANK:
        for name, r in [("primary", 1), ("secondary", 2), ("tertiary", 3),
                        ("quarternary", 4), ("quinary", 5), ("senary", 6)]:
            val = getattr(GH_Exposure, name, None)
            if val is not None:
                EXPOSURE_BY_RANK[r] = val
    return EXPOSURE_BY_RANK.get(rank, GH_Exposure.primary)


def _norm(s):
    return "\n".join(l.rstrip() for l in s.replace("\r\n", "\n").replace("\r", "\n").split("\n")).rstrip()


def _get_src(comp):
    # TryGetSource has an `out` parameter, and the two Rhino script hosts
    # surface it differently: IronPython needs an explicit clr.StrongBox,
    # while CPython (python3, which is what Rhino 8 runs) returns a plain
    # (ok, source) tuple and REJECTS a StrongBox argument outright. Support
    # both, or this builder dies on the host it is normally run from.
    try:
        got = comp.TryGetSource()
    except TypeError:
        box = clr.StrongBox[str]("")
        return (box.Value or "") if comp.TryGetSource(box) else ""
    if isinstance(got, tuple):
        ok, src = got
        return (src or "") if ok else ""
    return ""


def _sha(s):
    return hashlib.sha1(_norm(s).encode("utf-8")).hexdigest()[:8]


def _stable_guid(seed):
    b = hashlib.sha1(("diatom.userobject::" + seed).encode("utf-8")).digest()[:16]
    return System.Guid(System.Array[System.Byte](bytearray(b)))


def build():
    repo = _resolve_repo()
    gh_dir = os.path.join(repo, "grasshopper")
    icon_dir = os.path.join(repo, "assets", "icons")
    out_dir = os.path.join(repo, "userobjects")
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)

    doc = Grasshopper.Instances.ActiveCanvas.Document
    if doc is None:
        raise RuntimeError("No active Grasshopper document - open Diatom.gh first.")

    by_nick = {}
    for o in doc.Objects:
        nk = getattr(o, "NickName", None)
        if nk:
            by_nick.setdefault(nk, []).append(o)

    print("Repo:  %s" % repo)
    print("Out:   %s" % out_dir)
    print("Building %d UserObjects...\n" % len(COMPONENTS))
    print("%-20s %-9s %-8s %s" % ("component", "code", "params", "file"))
    print("-" * 70)

    results = []
    for nick, stem, name, canvas_nick, panel_idx, rank, desc in COMPONENTS:
        matches = by_nick.get(nick, [])
        if len(matches) != 1:
            print("%-20s MISSING/DUPLICATE on canvas (count=%d) - SKIPPED"
                  % (nick, len(matches)))
            results.append((name, False))
            continue
        comp = matches[0]

        py_path = os.path.join(gh_dir, stem + ".py")
        with io.open(py_path, "r", encoding="utf-8") as f:
            repo_src = f.read()
        repo_hash = _sha(repo_src)
        canvas_hash = _sha(_get_src(comp))

        # detached clone so the live canvas is never touched
        chunk = GH_LooseChunk("DiatomUserObject")
        comp.Write(chunk)
        clone = System.Activator.CreateInstance(comp.GetType())
        clone.Read(chunk)

        clone.SetSource(repo_src)                       # bake canonical repo code
        clone_hash = _sha(_get_src(clone))
        if clone_hash != repo_hash:
            print("%-20s ERROR: source refresh mismatch (%s != %s)"
                  % (nick, clone_hash, repo_hash))
            results.append((name, False))
            continue

        icon_path = os.path.join(icon_dir, stem + ".png")
        if os.path.isfile(icon_path):
            clone.SetIconOverride(System.Drawing.Bitmap(icon_path))
        clone.NickName = canvas_nick

        uo = GH_UserObject()
        uo.SetDataFromObject(clone)
        uo.BaseGuid = comp.ComponentGuid               # the Python3Component TYPE guid
        uo.Guid = _stable_guid(stem)                   # stable, unique per component
        uo.Description.Name = name
        uo.Description.NickName = canvas_nick
        uo.Description.Category = CATEGORY
        uo.Description.SubCategory = PANELS[panel_idx]
        uo.Description.Description = desc
        if os.path.isfile(icon_path):
            uo.Icon = System.Drawing.Bitmap(icon_path)
        uo.Exposure = _exposure(rank)
        uo.Path = os.path.join(out_dir, name + ".ghuser")
        saved = uo.SaveToFile()

        drift = "refreshed" if canvas_hash != repo_hash else "in-sync"
        ok = bool(saved) and os.path.isfile(uo.Path)
        results.append((name, ok))
        print("%-20s %-9s %-8s %s"
              % (canvas_nick, drift, "%d/%d" % (clone.Params.Input.Count, clone.Params.Output.Count),
                 os.path.basename(uo.Path) if ok else "FAILED"))

    print("-" * 70)
    good = sum(1 for _, ok in results if ok)
    print("Done: %d/%d saved to %s" % (good, len(results), out_dir))
    if good != len(results):
        print("WARNING: some components failed - see above.")
    return results


if __name__ == "__main__":
    build()
