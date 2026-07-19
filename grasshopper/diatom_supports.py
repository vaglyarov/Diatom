# Diatom Supports - fixed-region definition - Rhino 8 Script-Mode
# ────────────────────────────────────────────────────────────────
# Collects the support (fully fixed / anchored) regions and emits a JSON
# spec string for the Diatom Model component. Supports only matter where
# they intersect the design domain: every grid cell touching a support
# region gets all its nodes fixed.
#
# INPUTS (add via ZUI zoom, rename; set type hint + access as noted):
#   geometry   Mesh/Brep, LIST   Fixed (anchored) regions
#
# OUTPUTS:
#   supports   str - connect to the Diatom Model `supports` input
#
# SETUP CHECKLIST:
#   • geometry: Type hint Mesh, Brep, or GeometryBase; Access = LIST.
#   • This component holds no state - it just recomputes the spec string.
#
# MIGRATING AN OLDER "Diatom Supports" ON THE CANVAS:
#   Rename the `supports` input to `geometry` and the `supports_spec`
#   output to `supports` (double-click the names), paste this script,
#   then wire `supports` -> Diatom Model `supports`.
# ────────────────────────────────────────────────────────────────

import json

import System
import Rhino.Geometry as rg
import rhinoscriptsyntax as rs
import Grasshopper

SPEC_NAME = "diatom_supports"

# Tooltips for the input params (hover text). Applied on every run, so a
# rebuilt component picks them up automatically.
INPUT_HINTS = {
    "geometry": "Fixed/anchored regions - Mesh/Brep list. Grid cells "
                "touching these regions are fully fixed. Only the part "
                "intersecting the design domain matters. Required.",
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


supports = None
_messages = []


def log(msg):
    _messages.append(str(msg))


def add_error(msg):
    log("ERROR: " + msg)
    ghenv.Component.AddRuntimeMessage(
        Grasshopper.Kernel.GH_RuntimeMessageLevel.Error, msg
    )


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
                # each input item stays ONE region
                mp = rg.MeshingParameters.Default
                joined = rg.Mesh()
                for m in rg.Mesh.CreateFromBrep(brep, mp) or []:
                    joined.Append(m)
                if joined.Faces.Count > 0:
                    meshes.append(joined)
    return meshes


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


try:
    apply_input_hints(INPUT_HINTS)
    support_meshes = to_meshes(geometry)

    if not support_meshes:
        add_error("no support geometry - connect at least one Mesh/Brep to "
                  "`geometry` (received: %s)" % describe_input(geometry))
    else:
        regions = [mesh_to_dict(m) for m in support_meshes]
        supports = json.dumps({
            "spec": SPEC_NAME,
            "version": 1,
            "regions": regions,
        })
        log("supports spec ready: %d region(s), %s faces total"
            % (len(regions), format(sum(len(r["faces"]) for r in regions), ",")))

except Exception as e:
    import traceback
    add_error("SCRIPT ERROR: %s\n%s" % (e, traceback.format_exc()))
    supports = None

print("\n".join(_messages))
