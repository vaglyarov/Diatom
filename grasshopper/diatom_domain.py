# Diatom Domain - design domain definition - Rhino 8 Script-Mode
# ────────────────────────────────────────────────────────────────
# Defines the design domain: the volume the optimizer may fill with
# material, plus keep-empty (void) and keep-solid regions. Emits a
# geometry-only JSON spec string for the Diatom Model component.
#
# The grid does NOT live here anymore: voxel_size moved to the Diatom
# Model component, which derives the grid from this domain's bounding
# box. This component just serializes the geometry.
#
# INPUTS (add via ZUI zoom, rename each; set type hint + access as noted):
#   geometry   Mesh/Brep, ITEM   Design domain volume - ONE closed
#                                Mesh or Brep (join multiple first)
#   voids      Mesh/Brep, LIST   Keep-empty regions (optional)
#   solids     Mesh/Brep, LIST   Keep-solid regions (optional)
#
# OUTPUTS:
#   domain      str - connect to the Diatom Model `domain` input
#   info        str - domain/region readout (connect a Panel)
#   bbox_wires  Line list - domain bounding box edges (viewport preview)
#
# SETUP CHECKLIST:
#   • geometry: Type hint Mesh, Brep, or GeometryBase; ITEM access, exactly
#     one item (multiple items make GH run the script several times).
#   • voids / solids: same type hints; Access = LIST.
#   • This component holds no state - it just recomputes the spec string.
#
# MIGRATING AN OLDER "Diatom Domain" ON THE CANVAS:
#   1. Rename the `domain` input to `geometry` (double-click its name).
#   2. Remove the `voxel_size` input (minus button) - wire that slider to
#      the new Diatom Model component instead.
#   3. Rename the `domain_spec` output to `domain`; remove `sample_voxel`
#      (it lives on Diatom Model now).
#   4. Paste this script. Wire `domain` -> Diatom Model `domain`.
# ────────────────────────────────────────────────────────────────

import json

import System
import Rhino.Geometry as rg
import rhinoscriptsyntax as rs
import Grasshopper

SPEC_NAME = "diatom_domain"

# Tooltips for the input params (hover text). Applied on every run, so a
# rebuilt component picks them up automatically.
INPUT_HINTS = {
    "geometry": "Design domain volume - ONE closed Mesh or Brep (join "
                "multiple first). Any shape works, not just boxes. "
                "Required.",
    "voids":    "Keep-empty regions - Mesh/Brep list. The optimizer "
                "never puts material here. [none]",
    "solids":   "Keep-solid regions - Mesh/Brep list. Always filled with "
                "material, excluded from the volume budget. [none]",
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


domain = None
info = ""
bbox_wires = None
_messages = []


def log(msg):
    _messages.append(str(msg))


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
                # each input item stays ONE closed region
                #
                # NOT MeshingParameters.Default: its adaptive refinement
                # explodes on thin/near-degenerate solids (see diatom_loads.py
                # to_meshes for the measured blow-up). FastRenderMesh's
                # fixed-density meshing is immune to that and plenty accurate
                # for a proximity/containment test at voxel-grid resolution.
                mp = rg.MeshingParameters.FastRenderMesh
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


def join_meshes(meshes):
    """Append a list of rg.Mesh into one mesh."""
    joined = rg.Mesh()
    for m in meshes:
        joined.Append(m)
    joined.Compact()
    return joined


def bbox_edge_lines(bb):
    """The 12 edges of a BoundingBox as rg.Line (wire-only preview)."""
    c = bb.GetCorners()  # 0-3 bottom loop, 4-7 top loop
    pairs = [(0, 1), (1, 2), (2, 3), (3, 0),
             (4, 5), (5, 6), (6, 7), (7, 4),
             (0, 4), (1, 5), (2, 6), (3, 7)]
    return [rg.Line(c[a], c[b]) for a, b in pairs]


try:
    apply_input_hints(INPUT_HINTS)

    domain_meshes = to_meshes(geometry)
    void_meshes = to_meshes(voids)
    solid_meshes = to_meshes(solids)

    if not domain_meshes:
        add_error("no domain geometry - connect ONE closed Mesh/Brep to "
                  "`geometry` (received: %s)" % describe_input(geometry))
    else:
        domain_mesh = join_meshes(domain_meshes)
        bb = domain_mesh.GetBoundingBox(True)
        if not bb.IsValid:
            add_error("domain geometry has no valid bounding box")
        else:
            size = [bb.Max.X - bb.Min.X, bb.Max.Y - bb.Min.Y,
                    bb.Max.Z - bb.Min.Z]
            if min(size) <= 1e-9:
                add_warning("domain is flat along at least one axis - "
                            "topology optimization needs a volume")

            spec = {
                "spec": SPEC_NAME,
                "version": 2,
                "bounds_min": [bb.Min.X, bb.Min.Y, bb.Min.Z],
                "bounds_max": [bb.Max.X, bb.Max.Y, bb.Max.Z],
                "domain": mesh_to_dict(domain_mesh),
                "voids": [mesh_to_dict(m) for m in void_meshes],
                "solids": [mesh_to_dict(m) for m in solid_meshes],
            }
            domain = json.dumps(spec)

            # Viewport feedback: bbox wireframe
            bbox_wires = bbox_edge_lines(bb)

            lines = [
                "Domain bbox: %.4g x %.4g x %.4g model units"
                % (size[0], size[1], size[2]),
            ]
            if void_meshes:
                lines.append("Voids: %d region(s)" % len(void_meshes))
            if solid_meshes:
                lines.append("Solids: %d region(s)" % len(solid_meshes))
            lines.append("(grid resolution lives on the Diatom Model "
                         "component now - wire `domain` there)")
            info = "\n".join(lines)
            log("domain spec ready.")
            log(info)

except Exception as e:
    import traceback
    add_error("SCRIPT ERROR: %s\n%s" % (e, traceback.format_exc()))
    domain = None

print("\n".join(_messages))
