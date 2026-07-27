# Diatom Loads - per-region load definition - Rhino 8 Script-Mode
# ────────────────────────────────────────────────────────────────
# Pairs load geometry with force vectors and emits a JSON spec string
# for the Diatom Model component. Each region gets its own vector;
# the VECTOR LENGTH IS THE MAGNITUDE, so regions can carry different
# directions and strengths. Supplying one vector for many regions
# applies it to all of them.
#
# (Renamed from "Diatom Forces" - same logic, netlist-aligned ports.)
#
# INPUTS (add via ZUI zoom, rename each; set type hint + access as noted):
#   geometry   Mesh/Brep, LIST   Regions where force is applied
#   forces     Vector3d,  LIST   One vector per region (or one for all);
#                                length = magnitude
#
# ON MAGNITUDES: only the RATIOS between regions, and the directions,
# change the resulting shape. Minimum-compliance optimization under a
# volume constraint is scale-invariant in the load - scaling every vector
# by the same factor multiplies the compliance by that factor squared and
# leaves the geometry identical (verified: 1x / 3x / 20x give the same
# design to within the optimizer's 1e-3 bisection tolerance). The physics
# is dimensionless (E = 1 on unit-cube elements), so a vector of length 5
# is "five times whatever length-1 means", not 5 kN.
#
# OUTPUTS:
#   loads      str - connect to the Diatom Model `loads` input
#
# SETUP CHECKLIST:
#   • geometry: Type hint Mesh, Brep, or GeometryBase; Access = LIST.
#   • forces: Type hint Vector3d; Access = LIST.
#   • This component holds no state - it just recomputes the spec string.
#
# MIGRATING AN OLDER "Diatom Forces" ON THE CANVAS:
#   Rename the `loads` input to `geometry`, `force_vectors` to `forces`,
#   and the `forces_spec` output to `loads` (double-click the names),
#   paste this script, then wire `loads` -> Diatom Model `loads`.
# ────────────────────────────────────────────────────────────────

import json

import System
import Rhino.Geometry as rg
import rhinoscriptsyntax as rs

SPEC_NAME = "diatom_loads"

# Tooltips for the input params (hover text). Applied on every run, so a
# rebuilt component picks them up automatically.
INPUT_HINTS = {
    "geometry": "Load regions - Mesh/Brep list, one item per region. "
                "Required.",
    "forces":   "One force vector per load region (vector LENGTH = "
                "magnitude); a single vector applies to all regions. "
                "Only the RATIOS between regions and the directions "
                "affect the shape - scaling every load by the same "
                "factor gives an identical design. Required.",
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


loads = None
_messages = []


def log(msg):
    _messages.append(str(msg))


def describe_input(x):
    """Short type description of an input, for error messages."""
    try:
        if isinstance(x, (list, tuple)):
            inner = ", ".join(type(i).__name__ for i in list(x)[:4])
            return "list of [%s]" % inner
        return type(x).__name__
    except Exception:
        return "unknown"


def to_meshes(items):
    """Convert Mesh/Brep inputs (item or list) into a list of rg.Mesh."""
    if items is None:
        return []
    if isinstance(items, (list, tuple)):
        items = list(items)
    elif isinstance(items, str):
        items = [items]
    else:
        # .NET collections from list-access inputs are iterable but are not
        # Python lists - expand them; single items fall through to a 1-list
        try:
            items = list(items)
        except TypeError:
            items = [items]
    meshes = []
    for g in items:
        if g is None:
            continue
        # Inputs with no type hint pass geometry as a Guid pointing into the
        # Grasshopper document - resolve it to actual geometry first
        if isinstance(g, System.Guid):
            g = rs.coercegeometry(g)
        elif isinstance(g, str):
            try:
                g = rs.coercegeometry(System.Guid(g))
            except Exception:
                g = None
        # Unwrap Grasshopper goo containers (GH_Brep, GH_Mesh, ...)
        if g is not None and not isinstance(g, rg.GeometryBase) and hasattr(g, "Value"):
            g = g.Value
        if g is None:
            continue
        if isinstance(g, rg.Mesh):
            meshes.append(g)
        else:
            brep = None
            if isinstance(g, rg.Brep):
                brep = g
            elif isinstance(g, (rg.Surface, rg.Extrusion)):
                brep = g.ToBrep()
            elif hasattr(g, "ToBrep"):
                try:
                    brep = g.ToBrep()
                except Exception:
                    brep = None
            if brep is not None:
                # CreateFromBrep returns one mesh per face - join them so
                # each input item stays ONE load region (pairing with its
                # force vector would otherwise break)
                mp = rg.MeshingParameters.Default
                joined = rg.Mesh()
                for m in rg.Mesh.CreateFromBrep(brep, mp) or []:
                    joined.Append(m)
                if joined.Faces.Count > 0:
                    meshes.append(joined)
    return meshes


def to_vectors(items):
    """Convert the forces input into a list of [x, y, z]."""
    if items is None:
        return []
    if not isinstance(items, (list, tuple)):
        try:
            items = list(items)
        except TypeError:
            items = [items]
    vectors = []
    for v in items:
        if v is None:
            continue
        # Unwrap Grasshopper goo (GH_Vector) if the type hint was not set
        if not isinstance(v, (rg.Vector3d, rg.Point3d)) and hasattr(v, "Value"):
            v = v.Value
        if isinstance(v, (rg.Vector3d, rg.Point3d)):
            vectors.append([float(v.X), float(v.Y), float(v.Z)])
    return vectors


def mesh_to_dict(mesh):
    """Serialize an rg.Mesh into plain vertex/face lists (pure JSON)."""
    m = mesh.DuplicateMesh()
    m.Faces.ConvertQuadsToTriangles()
    m.Compact()
    verts = [[round(p.X, 6), round(p.Y, 6), round(p.Z, 6)]
             for p in m.Vertices.ToPoint3dArray()]
    faces = []
    for i in range(m.Faces.Count):
        f = m.Faces[i]
        faces.append([f.A, f.B, f.C])
    return {"vertices": verts, "faces": faces}


def add_error(msg):
    log("ERROR: " + msg)
    ghenv.Component.AddRuntimeMessage(
        Grasshopper.Kernel.GH_RuntimeMessageLevel.Error, msg
    )


def add_warning(msg):
    log("WARNING: " + msg)
    ghenv.Component.AddRuntimeMessage(
        Grasshopper.Kernel.GH_RuntimeMessageLevel.Warning, msg
    )


import Grasshopper  # noqa: E402 - used by the message helpers above

try:
    apply_input_hints(INPUT_HINTS)
    load_meshes = to_meshes(geometry)
    vectors = to_vectors(forces)

    errors = []
    if not load_meshes:
        errors.append("no load geometry - connect at least one Mesh/Brep to "
                      "`geometry` (received: %s)" % describe_input(geometry))
    if not vectors:
        errors.append("no force vectors - connect at least one Vector to "
                      "`forces` (received: %s)" % describe_input(forces))

    if not errors:
        # One vector for many regions → broadcast; otherwise require a
        # one-to-one pairing so nothing is silently dropped.
        if len(vectors) == 1 and len(load_meshes) > 1:
            vectors = vectors * len(load_meshes)
        elif len(vectors) != len(load_meshes):
            errors.append(
                "%d load region(s) but %d force vector(s) - supply one "
                "vector per region, or a single vector for all regions"
                % (len(load_meshes), len(vectors))
            )

    if errors:
        for e in errors:
            add_error(e)
    else:
        regions = []
        for i, (mesh, vec) in enumerate(zip(load_meshes, vectors)):
            mag = (vec[0] ** 2 + vec[1] ** 2 + vec[2] ** 2) ** 0.5
            if mag <= 1e-12:
                add_warning("region %d has a zero-length force vector - "
                            "the solver will skip it" % i)
            entry = mesh_to_dict(mesh)
            entry["force"] = vec
            regions.append(entry)
            log("region %d: %d faces, force [%.3g, %.3g, %.3g] "
                "(magnitude %.4g)"
                % (i, len(entry["faces"]), vec[0], vec[1], vec[2], mag))

        loads = json.dumps({
            "spec": SPEC_NAME,
            "version": 1,
            "regions": regions,
        })
        log("loads spec ready: %d region(s)" % len(regions))

except Exception as e:
    import traceback
    add_error("SCRIPT ERROR: %s\n%s" % (e, traceback.format_exc()))
    loads = None

print("\n".join(_messages))
