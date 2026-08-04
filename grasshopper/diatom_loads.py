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
#   geometry   NO type hint, LIST   Regions where force is applied
#   forces     Vector3d,     LIST   One vector per region (or one for all);
#                                   length = magnitude
#
# GEOMETRY TYPES: `geometry` takes points, curves, surfaces, meshes and
# solids, mixed freely in one list. ONE item is ONE region, and the region
# type follows the item's dimension:
#   point                -> 1 voxel
#   curve / line         -> a 1-voxel-wide line
#   surface / open brep  -> a 1-voxel-thick shell
#   CLOSED brep or mesh  -> the whole enclosed volume
# To load only the skin of a closed shape, feed its faces in separately.
#
# POINT CLOUDS ARE NOT SUPPORTED - EXPLODE THEM FIRST.
# Rhino 8's Python 3 script component cannot marshal a GH_PointCloud into
# Python at all: the input conversion fails before any of this code runs, and
# Grasshopper shows the opaque
#     Parameter "geometry" type conversion failed from ... to object
# with no output. Verified on Rhino 8.34 for item, list AND tree access, and
# for both GH-generated and document-referenced clouds - there is no wiring
# that gets a cloud through, and nothing this script can catch.
# WORKAROUND: explode the cloud into points first (Grasshopper's "Explode"
# on a point cloud, or Deconstruct Point Cloud -> P) and feed those.
# NOTE THE FORCE DIFFERENCE: N exploded points are N regions, so each one
# carries the FULL vector and the total becomes N x |v|. If the cloud is your
# only load this changes nothing about the result - the optimum is invariant
# to a uniform load scale (see ON MAGNITUDES below). If you are mixing it
# with other load regions and want the cloud to behave as one region, divide
# its vector by the point count.
#
# HOW MUCH FORCE ARRIVES: each region carries its FULL vector, spread evenly
# over the voxels it covers. So a list of 20 points with |v| = 1 applies 20
# units in total (1 unit each), while ONE curve with |v| = 1 applies 1 unit
# in total, divided along its length. A point CLOUD is a single item, so it
# is one region: |v| = 1 is shared across all its points. Where two regions
# overlap their per-voxel shares add - that concentrates force at the
# crossing, it does not raise the total.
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
#   • geometry: Type hint "No type hint"; Access = LIST. A Brep or Mesh hint
#     makes Grasshopper cast before this script runs, which silently drops
#     points and curves - clear it on components made before spec v2.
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
import Rhino
import Rhino.Geometry as rg
import rhinoscriptsyntax as rs

SPEC_NAME = "diatom_loads"
SPEC_VERSION = 2   # v2 = typed regions (point/curve/surface/volume)

# Tooltips for the input params (hover text). Applied on every run, so a
# rebuilt component picks them up automatically.
INPUT_HINTS = {
    "geometry": "Load regions - points, curves, surfaces, meshes or solids, "
                "mixed freely. ONE item is ONE region: a point loads 1 voxel, "
                "a curve a 1-voxel line, a surface a 1-voxel shell, a CLOSED "
                "solid its whole interior. POINT CLOUDS ARE NOT ACCEPTED - "
                "Rhino cannot pass one into a Python component; explode the "
                "cloud into points first. Required.",
    "forces":   "One force vector per load region (vector LENGTH = "
                "magnitude); a single vector applies to all regions. "
                "Each region carries its FULL vector, so 20 separate points "
                "with |v|=1 apply 20 units in total, while one curve with "
                "|v|=1 applies 1 unit spread along it. Only the RATIOS "
                "between regions and the directions affect the shape - "
                "scaling every load by the same factor gives an identical "
                "design. Required.",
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


# ── geometry classification (kept verbatim in Loads and Supports) ─────────
#
# ONE input item is ONE region, and a region's TYPE follows the dimension of
# the geometry, so mixed lists just work - no mode switch to set:
#
#   Point / Point3d       -> "point"    exactly 1 grid cell
#   PointCloud            -> "point"    ONE region holding all its points,
#                                       BUT Rhino never delivers one - see
#                                       the header. Kept because the rule is
#                                       right if a cloud ever does arrive
#                                       (e.g. coerced from a Guid).
#   Curve / Line          -> "curve"    a 1-cell-wide line
#   Surface / open Brep   -> "surface"  a 1-cell-thick shell
#   open Mesh             -> "surface"
#   closed Brep / Mesh    -> "volume"   the filled interior
#
# Closed means solid. To act on only the skin of a closed shape, feed its
# faces in individually. A closed shape thinner than one grid cell contains
# no cell centers at all, so the runner falls back to the surface rule for
# it - squished boxes used as sheets keep working.

CURVE_FALLBACK_SEGMENTS = 200
# Cap on serialized polyline vertices. ToPolyline works to DOCUMENT
# tolerance, which is far finer than the grid needs - a plain circle comes
# out at 500+ vertices. The runner re-samples every segment to half a voxel
# anyway, so only chord DEVIATION matters here, and this cap keeps a
# pathological curve from bloating the spec string.
MAX_CURVE_VERTICES = 2000


def _doc_tolerances():
    """(absolute, angle) document tolerances, with safe defaults."""
    try:
        doc = Rhino.RhinoDoc.ActiveDoc
        return (float(doc.ModelAbsoluteTolerance),
                float(doc.ModelAngleToleranceRadians))
    except Exception:
        return 0.001, 0.0174532925


def _pt(p):
    return [round(float(p.X), 6), round(float(p.Y), 6), round(float(p.Z), 6)]


def _decimate(poly, crv):
    """Thin an over-dense polyline back to MAX_CURVE_VERTICES."""
    if len(poly) <= MAX_CURVE_VERTICES:
        return poly
    try:
        ts = crv.DivideByCount(MAX_CURVE_VERTICES - 1, True)
        if ts:
            return [_pt(crv.PointAt(t)) for t in ts]
    except Exception:
        pass
    step = int(len(poly) / float(MAX_CURVE_VERTICES)) + 1
    thinned = poly[::step]
    if thinned[-1] != poly[-1]:
        thinned.append(poly[-1])
    return thinned


def curve_to_polyline(crv):
    """A world-space polyline following `crv` to document tolerance.

    Deliberately coarse: the component cannot know the voxel size (that
    lives on Diatom Model), so the runner is what densifies this to half a
    grid cell. Only the chord DEVIATION matters here, not the spacing.
    """
    tol, ang = _doc_tolerances()
    try:
        if crv.IsLinear(tol):
            return [_pt(crv.PointAtStart), _pt(crv.PointAtEnd)]
    except Exception:
        pass
    try:
        ok, pl = crv.TryGetPolyline()
        if ok and pl is not None and pl.Count >= 2:
            return _decimate([_pt(p) for p in pl], crv)
    except Exception:
        pass
    try:
        pc = crv.ToPolyline(tol, ang, 0.0, 0.0)
        if pc is not None:
            pl = pc.ToPolyline()
            if pl is not None and pl.Count >= 2:
                return _decimate([_pt(p) for p in pl], crv)
    except Exception:
        pass
    # last resort: even division always produces something usable
    try:
        ts = crv.DivideByCount(CURVE_FALLBACK_SEGMENTS, True)
        if ts:
            return [_pt(crv.PointAt(t)) for t in ts]
    except Exception:
        pass
    return [_pt(crv.PointAtStart), _pt(crv.PointAtEnd)]


def brep_to_mesh(brep):
    """Join a Brep's per-face render meshes into one mesh, so each input
    item stays ONE region.

    NOT MeshingParameters.Default: its adaptive refinement explodes on
    thin/near-degenerate solids (a squished box meant to act as a sheet can
    mesh to 90k+ triangles from 6), which then blows up RAM in the voxelizer
    subprocess. FastRenderMesh's fixed-density meshing is immune to that and
    plenty accurate at voxel-grid resolution.
    """
    joined = rg.Mesh()
    for m in rg.Mesh.CreateFromBrep(
            brep, rg.MeshingParameters.FastRenderMesh) or []:
        joined.Append(m)
    return joined if joined.Faces.Count > 0 else None


def mesh_to_dict(mesh):
    """Serialize an rg.Mesh into plain vertex/face lists (pure JSON)."""
    m = mesh.DuplicateMesh()
    m.Faces.ConvertQuadsToTriangles()
    m.Compact()
    verts = [_pt(p) for p in m.Vertices.ToPoint3dArray()]
    faces = []
    for i in range(m.Faces.Count):
        f = m.Faces[i]
        faces.append([f.A, f.B, f.C])
    return {"vertices": verts, "faces": faces}


def _resolve(g):
    """Unwrap one raw input item down to Rhino geometry (or None)."""
    if g is None:
        return None
    # With no type hint, document geometry arrives as a Guid
    if isinstance(g, System.Guid):
        return rs.coercegeometry(g)
    if isinstance(g, str):
        try:
            return rs.coercegeometry(System.Guid(g))
        except Exception:
            return None
    # Unwrap Grasshopper goo containers (GH_Point, GH_Curve, GH_Brep, ...)
    if not isinstance(g, rg.GeometryBase) and hasattr(g, "Value"):
        g = g.Value
    return g


def as_item_list(items):
    """Normalize a LIST-access input into a plain Python list."""
    if items is None:
        return []
    if isinstance(items, (list, tuple)):
        return list(items)
    if isinstance(items, str):
        return [items]
    # Some Rhino geometry is itself IEnumerable, and the generic expansion
    # below would SHRED one such item into its parts. PointCloud enumerates
    # PointCloudItems, which classify_geometry then skips one by one, leaving
    # zero regions and a misleading "no load geometry" error. Polyline is
    # worse: it enumerates Point3ds, so ONE line load would silently become N
    # point loads, each carrying the FULL vector. Geometry and goo are always
    # ONE item; only genuine collections get expanded.
    # (Polyline is listed separately - it is a Point3dList, not GeometryBase.)
    if (isinstance(items, (rg.GeometryBase, rg.Polyline))
            or hasattr(items, "Value")):
        return [items]
    # .NET collections from list-access inputs are iterable but are not
    # Python lists - expand them; single items fall through to a 1-list
    try:
        return list(items)
    except TypeError:
        return [items]


def classify_geometry(items, log_fn=None):
    """Mixed geometry -> typed region dicts, ONE per input item."""
    regions = []
    for g in as_item_list(items):
        g = _resolve(g)
        if g is None:
            continue

        # points ------------------------------------------------------
        if isinstance(g, rg.Point3d):
            regions.append({"type": "point", "points": [_pt(g)]})
            continue
        if isinstance(g, rg.Point):
            regions.append({"type": "point", "points": [_pt(g.Location)]})
            continue
        if isinstance(g, rg.PointCloud):
            pts = [_pt(p) for p in (g.GetPoints() or [])]
            if pts:
                regions.append({"type": "point", "points": pts})
            continue

        # curves ------------------------------------------------------
        if isinstance(g, rg.Line):
            regions.append({"type": "curve",
                            "polyline": [_pt(g.From), _pt(g.To)]})
            continue
        if isinstance(g, rg.Polyline):
            if g.Count >= 2:
                regions.append({"type": "curve",
                                "polyline": [_pt(p) for p in g]})
            continue
        if isinstance(g, rg.Curve):
            poly = curve_to_polyline(g)
            if len(poly) >= 2:
                regions.append({"type": "curve", "polyline": poly})
            continue

        # surfaces and solids -----------------------------------------
        if isinstance(g, rg.Mesh):
            entry = mesh_to_dict(g)
            entry["type"] = "volume" if g.IsClosed else "surface"
            regions.append(entry)
            continue

        brep = None
        if isinstance(g, rg.Brep):
            brep = g
        elif isinstance(g, (rg.Surface, rg.Extrusion)):
            try:
                brep = g.ToBrep()
            except Exception:
                brep = None
        elif hasattr(g, "ToBrep"):
            try:
                brep = g.ToBrep()
            except Exception:
                brep = None
        if brep is not None:
            mesh = brep_to_mesh(brep)
            if mesh is not None:
                entry = mesh_to_dict(mesh)
                entry["type"] = "volume" if brep.IsSolid else "surface"
                regions.append(entry)
                continue

        if log_fn:
            log_fn("skipped an input of type %s - not a point, curve, "
                   "surface, mesh or solid" % type(g).__name__)
    return regions


def describe_regions(regions):
    """'2 point, 1 curve, 3 volume' - for the component log."""
    counts = {}
    for r in regions:
        counts[r["type"]] = counts.get(r["type"], 0) + 1
    return ", ".join("%d %s" % (counts[k], k)
                     for k in ("point", "curve", "surface", "volume")
                     if k in counts) or "none"


def describe_region_size(region):
    """'point (1)', 'curve (12 vertices)', 'surface (340 faces)'."""
    t = region.get("type", "?")
    if t == "point":
        return "point (%d)" % len(region.get("points") or [])
    if t == "curve":
        return "curve (%d vertices)" % len(region.get("polyline") or [])
    return "%s (%d faces)" % (t, len(region.get("faces") or []))


def to_regions(items):
    """Classify mixed geometry into typed region dicts - see diatom_geometry
    notes at the top of this file. ONE input item is ONE region."""
    return classify_geometry(items, log)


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
    load_regions = to_regions(geometry)
    vectors = to_vectors(forces)

    errors = []
    if not load_regions:
        errors.append("no load geometry - connect at least one point, curve, "
                      "surface, mesh or solid to `geometry` (received: %s). "
                      "If the input has a type hint set, clear it so mixed "
                      "geometry can get through."
                      % describe_input(geometry))
    if not vectors:
        errors.append("no force vectors - connect at least one Vector to "
                      "`forces` (received: %s)" % describe_input(forces))

    if not errors:
        # One vector for many regions → broadcast; otherwise require a
        # one-to-one pairing so nothing is silently dropped.
        if len(vectors) == 1 and len(load_regions) > 1:
            vectors = vectors * len(load_regions)
        elif len(vectors) != len(load_regions):
            errors.append(
                "%d load region(s) but %d force vector(s) - supply one "
                "vector per region, or a single vector for all regions"
                % (len(load_regions), len(vectors))
            )

    if errors:
        for e in errors:
            add_error(e)
    else:
        total = 0.0
        for i, (entry, vec) in enumerate(zip(load_regions, vectors)):
            mag = (vec[0] ** 2 + vec[1] ** 2 + vec[2] ** 2) ** 0.5
            if mag <= 1e-12:
                add_warning("region %d has a zero-length force vector - "
                            "the solver will skip it" % i)
            entry["force"] = vec
            total += mag
            log("region %d: %s, force [%.3g, %.3g, %.3g] (magnitude %.4g)"
                % (i, describe_region_size(entry), vec[0], vec[1], vec[2],
                   mag))

        loads = json.dumps({
            "spec": SPEC_NAME,
            "version": SPEC_VERSION,
            "regions": load_regions,
        })
        log("loads spec ready: %d region(s) [%s]"
            % (len(load_regions), describe_regions(load_regions)))
        # Each region carries its FULL vector, so this is what actually
        # reaches the model - easy to get wrong with a list of points.
        log("total applied force (sum of region magnitudes): %.4g" % total)

except Exception as e:
    import traceback
    add_error("SCRIPT ERROR: %s\n%s" % (e, traceback.format_exc()))
    loads = None

print("\n".join(_messages))
