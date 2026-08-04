"""
topo_runner.py - PyTopo3D runner for Grasshopper integration
Lives in the Diatom project folder, next to the pytopo3d/ package.

Usage:
    python topo_runner.py path/to/config.json

The config.json is written by the Grasshopper script.
Results are saved back to the same folder as the config.

Config schema v2 (per-region forces): a "loads" list replaces the single
load_mesh + force_direction/force_magnitude pair. Each region carries its
own STL and force vector (|vector| = magnitude):

    "loads": [
        {"mesh": "load_mesh_0.stl", "force": [0.0, 0.0, -5.0]},
        {"mesh": "load_mesh_1.stl", "force": [1.0, 0.0, 0.0]}
    ]

v1 configs (load_mesh + force_direction/force_magnitude) still work.
"""

import base64
import sys
import json
import os
import shutil
import time
import logging
import numpy as np
import trimesh
from trimesh.proximity import closest_point
import scipy.ndimage as ndimage

# NOTE: matplotlib and imageio are imported lazily inside the visualization
# functions - they cost ~1s of startup that the fast --preview mode skips.


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt

# ── logging ────────────────────────────────────────────────────────────────
# Log file is written next to the config file (set up in main())
# For now set up a basic console logger; file handler added in main()
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)-8s - %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("topo_runner")


# ── mesh → voxel helpers ───────────────────────────────────────────────────

def voxelize_volume(mesh_path, centers):
    """Return boolean mask: True for element centers inside the mesh volume."""
    mesh = trimesh.load(mesh_path, force="mesh")
    if not mesh.is_watertight:
        mesh.fill_holes()
    return mesh.contains(centers)


def voxelize_surface(mesh_path, centers, element_size):
    """Legacy proximity test: element centers within 1.2 cells of the surface.

    Kept only for configs written before typed regions existed. It selects a
    band 2.4 cells thick, so it lands on 2 OR 3 layers of centers depending on
    where the surface falls relative to the grid - which is why it can never
    produce a 1-cell-wide line. New code goes through voxelize_region.
    """
    mesh = trimesh.load(mesh_path, force="mesh")
    _, dist, _ = closest_point(mesh, centers)
    return dist <= element_size * 1.2


# ── typed voxelization: the selection rule follows the geometry's dimension ──
#
# Every rule below snaps world points onto the cell that CONTAINS them, so the
# result is independent of where the geometry sits relative to the grid phase:
#   point   -> exactly 1 cell
#   curve   -> a 1-cell-wide digital line
#   surface -> a 1-cell-thick shell
#   volume  -> the filled interior
# A proximity radius, by contrast, is phase-dependent (see voxelize_surface).

def mask_from_points(points, coord_info, grid_shape):
    """Boolean grid mask of the cells containing `points` (world space).

    Points up to half a cell outside the grid are pulled onto the boundary
    cell (they are rounding noise on geometry that touches the domain edge);
    anything further out is dropped, so a region placed outside the domain
    voxelizes to 0 cells and is reported rather than silently clamped.
    """
    bounds_min, _, steps = coord_info
    nely, nelx, nelz = grid_shape
    nel = np.array([nelx, nely, nelz], dtype=float)

    pts = np.asarray(points, dtype=float).reshape(-1, 3)
    mask = np.zeros(grid_shape, dtype=bool)
    if len(pts) == 0:
        return mask

    # continuous cell coordinates: 0 at bounds_min, nel at bounds_max
    frac = (pts - np.asarray(bounds_min, dtype=float)) / np.asarray(steps, dtype=float)
    keep = np.all((frac >= -0.5) & (frac <= nel + 0.5), axis=1)
    if not keep.any():
        return mask

    idx = np.clip(np.floor(frac[keep]).astype(int), 0, (nel - 1).astype(int))
    # idx columns are (ix, iy, iz); the grid is indexed (iy, ix, iz)
    mask[idx[:, 1], idx[:, 0], idx[:, 2]] = True
    return mask


def voxelize_curve(polyline, coord_info, grid_shape):
    """1-cell-wide digital line through a world-space polyline.

    Samples every segment at half the SMALLEST cell dimension, so consecutive
    samples can never move more than half a cell on any axis and therefore
    cannot skip a cell.
    """
    pts = np.asarray(polyline, dtype=float).reshape(-1, 3)
    if len(pts) < 2:
        return mask_from_points(pts, coord_info, grid_shape)

    step = 0.5 * float(np.min(coord_info[2]))
    chunks = []
    for a, b in zip(pts[:-1], pts[1:]):
        seg = float(np.linalg.norm(b - a))
        n = max(1, int(np.ceil(seg / step))) if step > 0 else 1
        t = np.linspace(0.0, 1.0, n + 1)[:, None]
        chunks.append(a + t * (b - a))
    return mask_from_points(np.vstack(chunks), coord_info, grid_shape)


# Subdividing a large surface down to half-cell triangles is O(area / cell^2).
# Past this many triangles we stop refining and accept a coarser sampling
# rather than stall the run; the shell may then miss the odd cell.
_SUBDIVIDE_TRI_CAP = 2_000_000


def voxelize_mesh_surface(mesh, coord_info, grid_shape):
    """1-cell-thick shell: refine the triangles until every edge is under half
    a cell, then snap the resulting vertices (plus centroids) to their cells."""
    max_edge = 0.4 * float(np.min(coord_info[2]))
    verts, faces = np.asarray(mesh.vertices), np.asarray(mesh.faces)

    if max_edge > 0 and len(faces):
        est = float(mesh.area) / (0.5 * max_edge * max_edge) if mesh.area else 0.0
        if est > _SUBDIVIDE_TRI_CAP:
            # scale the target edge up so the refined mesh lands near the cap
            max_edge *= float(np.sqrt(est / _SUBDIVIDE_TRI_CAP))
            log.warning(
                "Surface region is very large for this grid (~%.0f triangles at "
                "half-cell sampling); refining to %.4g instead. Increase "
                "voxel_size if the load looks patchy." % (est, max_edge)
            )
        try:
            verts, faces = trimesh.remesh.subdivide_to_size(
                mesh.vertices, mesh.faces, max_edge=max_edge
            )
        except Exception as e:
            log.warning("Could not refine surface region (%s) - snapping the "
                        "original vertices only." % e)
            verts, faces = np.asarray(mesh.vertices), np.asarray(mesh.faces)

    samples = [verts]
    if len(faces):
        # centroids close the gaps left by vertices alone on wide triangles
        samples.append(verts[faces].mean(axis=1))
    return mask_from_points(np.vstack(samples), coord_info, grid_shape)


def voxelize_region(region, out_dir, centers, coord_info, grid_shape):
    """Voxelize one typed region dict into a grid mask.

    region keys: "kind" (point/curve/surface/volume) plus the geometry -
    "points", "polyline", or "mesh" (an STL filename relative to out_dir).
    A missing "kind" means a config written before typed regions existed: the
    mesh is then classified by whether it is closed.

    Returns (mask, note) where note is a human-readable string when the rule
    used was not the one the kind asked for (currently only the thin-solid
    fallback), else None.
    """
    kind = region.get("kind")

    if kind == "point":
        return mask_from_points(region.get("points", []), coord_info,
                                grid_shape), None
    if kind == "curve":
        return voxelize_curve(region.get("polyline", []), coord_info,
                              grid_shape), None

    mesh_path = os.path.join(out_dir, region["mesh"])
    mesh = trimesh.load(mesh_path, force="mesh")

    if kind is None:
        kind = "volume" if mesh.is_volume else "surface"

    if kind == "volume":
        solid = mesh
        if not solid.is_watertight:
            solid = solid.copy()
            solid.fill_holes()
        inside = solid.contains(centers).reshape(grid_shape, order="F")
        if inside.any():
            return inside, None
        # A closed solid thinner than one cell contains no element centers at
        # all. Squished boxes are the established way to model a sheet load,
        # so fall back to the surface rule instead of failing the run.
        return (voxelize_mesh_surface(mesh, coord_info, grid_shape),
                "closed but thinner than one cell - treated as a surface")

    return voxelize_mesh_surface(mesh, coord_info, grid_shape), None


def get_element_centers(nelx, nely, nelz, bounds_min, bounds_max):
    """
    Generate element center coordinates in world space.
    Returns array of shape (nely*nelx*nelz, 3) and element size.
    """
    ex = (bounds_max[0] - bounds_min[0]) / nelx
    ey = (bounds_max[1] - bounds_min[1]) / nely
    ez = (bounds_max[2] - bounds_min[2]) / nelz
    element_size = min(ex, ey, ez)

    xs = bounds_min[0] + (np.arange(nelx) + 0.5) * ex
    ys = bounds_min[1] + (np.arange(nely) + 0.5) * ey
    zs = bounds_min[2] + (np.arange(nelz) + 0.5) * ez

    # PyTopo3D internal shape: (nely, nelx, nelz)
    #   axis-0 = nely -> world Y
    #   axis-1 = nelx -> world X
    #   axis-2 = nelz -> world Z
    # meshgrid(ys, xs, zs, indexing="ij") gives shapes (nely, nelx, nelz)
    # Fortran ravel: axis-0 (Y) varies fastest - matches PyTopo3D convention
    YY, XX, ZZ = np.meshgrid(ys, xs, zs, indexing="ij")
    centers = np.column_stack([
        XX.ravel(order="F"),   # world X
        YY.ravel(order="F"),   # world Y
        ZZ.ravel(order="F"),   # world Z
    ])
    steps = np.array([ex, ey, ez])
    return centers, element_size, (np.array(bounds_min), np.array(bounds_max), steps)


# ── force field builder ────────────────────────────────────────────────────

def build_force_field(load_mask, force_dir, force_mag):
    """
    Build the (nely, nelx, nelz, 3) per-element force field expected by
    top3d(force_field=...). The total force (magnitude force_mag, direction
    force_dir) is distributed evenly over all elements in load_mask; the
    library then spreads each element's share over its 8 corner nodes.
    """
    force_dir = np.array(force_dir, dtype=float)
    norm = np.linalg.norm(force_dir)
    if norm > 1e-12:
        force_dir = force_dir / norm

    n_load = int(load_mask.sum())
    if n_load == 0:
        log.warning("No load elements found - check your load mesh.")
        return None

    force_field = np.zeros(load_mask.shape + (3,))
    force_field[load_mask] = force_dir * force_mag / n_load
    log.info(f"Load applied to {n_load} elements, "
             f"direction {force_dir.round(3)}, magnitude {force_mag}")
    return force_field


def build_force_field_multi(load_specs, centers, coord_info, grid_shape,
                            out_dir):
    """
    Build a (nely, nelx, nelz, 3) force field from per-region load specs.

    load_specs: list of typed region dicts, each carrying a "force". Each
    region's TOTAL force equals its vector (|vector| = magnitude), spread
    evenly over the cells that region voxelizes to. So ONE item is ONE
    region: a list of 20 points is 20 regions each carrying the full vector
    (20x the total), while a single point cloud of 20 points is one region
    whose vector is divided across its cells. Overlapping regions superpose,
    which concentrates the per-cell share where they cross - it does not add
    to the total.

    Returns (force_field, combined_load_mask); force_field is None when
    no region produced any load. Raises RuntimeError when a region
    voxelizes to zero elements (geometry smaller than one grid cell).
    """
    force_field = np.zeros(grid_shape + (3,))
    combined = np.zeros(grid_shape, dtype=bool)

    for i, spec in enumerate(load_specs):
        label = region_label(spec)
        v = np.asarray(spec.get("force", [0, 0, -1]), dtype=float)
        mag = float(np.linalg.norm(v))
        if mag <= 1e-12:
            log.warning(f"Load region {i} ({label}) has a zero-length force "
                        "vector - skipped.")
            continue
        mask, note = voxelize_region(spec, out_dir, centers, coord_info,
                                     grid_shape)
        if note:
            log.info(f"Load region {i} ({label}): {note}")
        n = int(mask.sum())
        if n == 0:
            raise RuntimeError(
                f"Load region {i} ({label}) voxelized to 0 elements - it is "
                "outside the domain bounding box, or smaller than one grid "
                "cell. Move it onto the domain, enlarge it, or decrease "
                "voxel_size."
            )
        if (mask & combined).any():
            log.info(f"Load region {i} overlaps a previous region - forces sum.")
        force_field[mask] += v / n
        combined |= mask
        log.info(f"Load region {i} ({label}): {n} elements, "
                 f"direction {(v / mag).round(3)}, magnitude {mag:.4g} "
                 f"({mag / n:.4g} per element)")

    if not combined.any():
        log.warning("No load elements found - check your load geometry.")
        return None, combined
    return force_field, combined


# ── shared voxelization (run + preview) ────────────────────────────────────

def build_masks(cfg, out_dir):
    """
    Voxelize the domain/void/solid/support meshes named in the config into
    grid masks. Shared verbatim between the real run and the fast
    --preview mode so the preview can never disagree with the solve.
    """
    nelx, nely, nelz = int(cfg["nelx"]), int(cfg["nely"]), int(cfg["nelz"])
    bounds_min = np.array(cfg["bounds_min"])
    bounds_max = np.array(cfg["bounds_max"])
    grid_shape = (nely, nelx, nelz)

    def mesh_path(key):
        rel = cfg.get(key)
        return os.path.join(out_dir, rel) if rel else None

    log.info(f"Building {nelx}x{nely}x{nelz} grid...")
    centers, elem_size, coord_info = get_element_centers(
        nelx, nely, nelz, bounds_min, bounds_max
    )

    domain_file = mesh_path("domain_mesh")
    if domain_file and os.path.exists(domain_file):
        log.info("Voxelizing domain mesh...")
        domain_inside = voxelize_volume(domain_file, centers)
        domain_mask = domain_inside.reshape(grid_shape, order="F")
        log.info(f"Domain: {domain_inside.sum()} / {len(centers)} elements active")
    else:
        log.info("No domain mesh - using full box.")
        domain_mask = np.ones(grid_shape, dtype=bool)

    void_mask = np.zeros(grid_shape, dtype=bool)
    void_file = mesh_path("void_mesh")
    if void_file and os.path.exists(void_file):
        log.info("Voxelizing void mesh...")
        void_inside = voxelize_volume(void_file, centers)
        void_mask = void_inside.reshape(grid_shape, order="F")
        log.info(f"Void: {void_inside.sum()} elements excluded")

    # Elements forced to remain solid (density 1) - passed to
    # top3d(solid_mask=...); they don't count toward the volume budget.
    solid_mask = np.zeros(grid_shape, dtype=bool)
    solid_file = mesh_path("solid_mesh")
    if solid_file and os.path.exists(solid_file):
        log.info("Voxelizing solid mesh...")
        solid_inside = voxelize_volume(solid_file, centers)
        solid_mask = solid_inside.reshape(grid_shape, order="F")
        log.info(f"Solid: {solid_inside.sum()} elements forced solid")

    # Passed straight to top3d(support_mask=...): all corner nodes of the
    # marked elements are fully fixed. None means the library's default
    # (left wall at x=0).
    support_specs = support_specs_from_cfg(cfg)
    support_mask = None
    if support_specs:
        log.info("Voxelizing %d support region(s)..." % len(support_specs))
        support_mask = np.zeros(grid_shape, dtype=bool)
        for i, spec in enumerate(support_specs):
            if "mesh" in spec and not os.path.exists(
                    os.path.join(out_dir, spec["mesh"])):
                log.warning("Support region %d: %s is missing - skipped."
                            % (i, spec["mesh"]))
                continue
            mask, note = voxelize_region(spec, out_dir, centers, coord_info,
                                         grid_shape)
            if note:
                log.info(f"Support region {i} ({region_label(spec)}): {note}")
            log.info("Support region %d (%s): %d elements"
                     % (i, region_label(spec), int(mask.sum())))
            support_mask |= mask
        # No error policy here, same as voxelize_load_regions: the run treats
        # a zero-cell result as fatal (see run()), the preview as a warning.
        log.info(f"Support: {int(support_mask.sum())} elements fixed")
    else:
        log.info("No support regions - using default left wall.")

    return {
        "grid_shape": grid_shape,
        "centers": centers,
        "elem_size": elem_size,
        "coord_info": coord_info,
        "domain_mask": domain_mask,
        "void_mask": void_mask,
        "solid_mask": solid_mask,
        "support_mask": support_mask,
    }


def region_label(region):
    """Short human-readable name for a region, for logs and errors."""
    kind = region.get("kind") or "mesh"
    if "mesh" in region:
        return "%s '%s'" % (kind, os.path.basename(region["mesh"]))
    if kind == "point":
        return "point (%d)" % len(region.get("points") or [])
    if kind == "curve":
        return "curve (%d vertices)" % len(region.get("polyline") or [])
    return kind


def load_specs_from_cfg(cfg, out_dir):
    """The load regions of a config as typed region dicts (each with a
    "force"). Reads the typed "loads" list, the older untyped one (no "kind",
    classified from the mesh), or the v1 single-mesh keys."""
    if cfg.get("loads"):
        return [dict(spec) for spec in cfg["loads"]]
    rel = cfg.get("load_mesh")
    if rel:
        d = np.asarray(cfg.get("force_direction", [0, -1, 0]), dtype=float)
        norm = np.linalg.norm(d)
        if norm > 1e-12:
            d = d / norm
        return [{"mesh": rel,
                 "force": list(d * float(cfg.get("force_magnitude", 1.0)))}]
    return []


def support_specs_from_cfg(cfg):
    """The support regions of a config as typed region dicts. Falls back to
    the single merged "support_mesh" of pre-typed configs."""
    if cfg.get("supports"):
        return [dict(spec) for spec in cfg["supports"]]
    rel = cfg.get("support_mesh")
    return [{"mesh": rel}] if rel else []


def voxelize_load_regions(load_specs, centers, coord_info, grid_shape, out_dir):
    """Voxelize each load region into its own mask (no error policy -
    the run treats zero-cell regions as fatal, the preview as a warning)."""
    regions = []
    for i, spec in enumerate(load_specs):
        mask, note = voxelize_region(spec, out_dir, centers, coord_info,
                                     grid_shape)
        regions.append({
            "index": i,
            "label": region_label(spec),
            "force": [float(c) for c in spec.get("force", [0, 0, -1])],
            "mask": mask,
            "n": int(mask.sum()),
            "note": note,
        })
    return regions


# ── preview mode ────────────────────────────────────────────────────────────

def _b64_centers(centers, mask, cap):
    """World-space centers of masked cells as base64 float32 xyz triples,
    strided down to at most `cap` points. Returns (b64, included, stride)."""
    idx = np.flatnonzero(mask.ravel(order="F"))
    if len(idx) == 0:
        return "", 0, 1
    stride = max(1, int(np.ceil(len(idx) / float(cap))))
    sel = idx[::stride]
    data = centers[sel].astype("<f4").tobytes()
    return base64.b64encode(data).decode("ascii"), len(sel), stride


def preview(cfg, out_dir):
    """
    Fast voxelization pass: same masks as a real run, but no FEA and no
    optimizer import. Writes preview_report.json with cell counts, setup
    warnings, and voxel centers for Grasshopper to draw markers from.
    """
    t0 = time.time()
    masks = build_masks(cfg, out_dir)
    grid_shape = masks["grid_shape"]
    centers = masks["centers"]
    steps = masks["coord_info"][2]

    domain = masks["domain_mask"]
    void = masks["void_mask"]
    solid = masks["solid_mask"]
    support = masks["support_mask"]
    active = domain & ~void

    warnings = []
    nele = int(np.prod(grid_shape))
    n_active = int(active.sum())
    n_solid = int(solid.sum())
    if n_active == 0:
        warnings.append("the domain voxelizes to 0 cells - is the domain "
                        "mesh closed? Decrease voxel_size?")
    if cfg.get("void_mesh") and int(void.sum()) == 0:
        warnings.append("void regions voxelize to 0 cells - smaller than "
                        "one grid cell?")
    if cfg.get("solid_mesh") and n_solid == 0:
        warnings.append("solid regions voxelize to 0 cells - smaller than "
                        "one grid cell?")

    # volume budget, mirroring top3d: solid cells are always material and
    # excluded from the designable region; volfrac applies to the rest
    volfrac = float(cfg.get("volfrac", 0.3))
    design_cells = int((active & ~solid).sum())
    material_cells = volfrac * design_cells + n_solid

    counts = {
        "total": nele,
        "domain": int(domain.sum()),
        "void": int(void.sum()),
        "active": n_active,
        "solid": n_solid,
        "design": design_cells,
    }

    # supports
    if support is None:
        counts["support"] = 0
        counts["support_in_domain"] = 0
        warnings.append("no support mesh - the solver would fall back to "
                        "fixing the whole x-min wall")
        support_marker = {"b64": "", "count": 0, "stride": 1}
    else:
        n_sup = int(support.sum())
        n_sup_in = int((support & active).sum())
        counts["support"] = n_sup
        counts["support_in_domain"] = n_sup_in
        if n_sup == 0:
            warnings.append("support regions voxelize to 0 cells - enlarge "
                            "them or decrease voxel_size")
        elif n_sup_in == 0:
            warnings.append("supports do not touch the design domain - the "
                            "structure would be unanchored")
        marker_mask = (support & active) if n_sup_in else support
        b64, count, stride = _b64_centers(centers, marker_mask, cap=1500)
        support_marker = {"b64": b64, "count": count, "stride": stride}

    # loads
    load_counts = []
    load_markers = []
    regions = voxelize_load_regions(
        load_specs_from_cfg(cfg, out_dir), centers,
        masks["coord_info"], grid_shape, out_dir
    )
    if not regions:
        warnings.append("no load regions - the solver would fall back to a "
                        "default tip load")
    for reg in regions:
        n_in = int((reg["mask"] & active).sum())
        load_counts.append({
            "cells": reg["n"], "in_domain": n_in, "force": reg["force"],
        })
        if reg["note"]:
            warnings.append("load region %d (%s): %s"
                            % (reg["index"], reg["label"], reg["note"]))
        if reg["n"] == 0:
            warnings.append(
                "load region %d (%s) voxelizes to 0 cells - the run would "
                "FAIL. Does it touch the domain? (The grid only covers the "
                "domain bounding box.)" % (reg["index"], reg["label"]))
        elif n_in == 0:
            warnings.append(
                "load region %d (%s) does not touch the design domain - its "
                "force would push on empty space"
                % (reg["index"], reg["label"]))
        marker_mask = (reg["mask"] & active) if n_in else reg["mask"]
        b64, count, stride = _b64_centers(centers, marker_mask, cap=400)
        load_markers.append({
            "b64": b64, "count": count, "stride": stride,
            "force": reg["force"],
        })
    counts["loads"] = load_counts

    domain_b64, domain_count, domain_stride = _b64_centers(
        centers, active, cap=20000
    )

    # The preview is where voxel_size actually gets chosen, so this is the
    # one moment the memory cost is still cheap to change.
    forecast = memory_forecast(nele)
    if forecast["fraction"] is not None and forecast["fraction"] >= 0.6:
        warnings.append(
            "this grid needs an estimated %.1f GB of the machine's %.1f GB "
            "RAM%s - raise voxel_size if that is tight (halving voxel_size "
            "costs ~8x the memory)"
            % (forecast["peak_bytes"] / 1e9, forecast["ram_bytes"] / 1e9,
               "; the run is likely to exhaust memory"
               if forecast["fraction"] >= 1.0 else ""))

    report = {
        "status": "ok",
        "elapsed_seconds": round(time.time() - t0, 1),
        "memory": forecast,
        "grid": [int(cfg["nelx"]), int(cfg["nely"]), int(cfg["nelz"])],
        "cell_size": [float(s) for s in steps],
        "voxel_size": cfg.get("voxel_size"),
        "counts": counts,
        "volume": {
            "volfrac": volfrac,
            "design_cells": design_cells,
            "material_cells": int(round(material_cells)),
        },
        "warnings": warnings,
        "markers": {
            "support": support_marker,
            "loads": load_markers,
            "domain": {"b64": domain_b64, "count": domain_count,
                       "stride": domain_stride},
        },
    }

    # atomic write - Grasshopper polls for this file
    report_path = os.path.join(out_dir, "preview_report.json")
    tmp_path = report_path + ".tmp"
    with open(tmp_path, "w") as f:
        json.dump(report, f)
    os.replace(tmp_path, report_path)
    log.info(f"Preview report written: {report_path} "
             f"({report['elapsed_seconds']}s, {len(warnings)} warning(s))")
    print(f"PREVIEW DONE:{report_path}")


# ── post-processing ────────────────────────────────────────────────────────

def remove_islands(xPhys, threshold, keep_mask=None):
    """
    Zero out disconnected blobs of material ("islands") that are not part
    of the largest connected component. Components overlapping keep_mask
    (user-forced solid regions) are always kept, even if disconnected.
    Connectivity is face-to-face (6-connected), matching what marching
    cubes at threshold 0.5 treats as one body.
    Returns (cleaned_field, n_removed_components).
    """
    solid = xPhys >= threshold
    labels, n_comp = ndimage.label(solid)
    if n_comp <= 1:
        return xPhys, 0

    counts = np.bincount(labels.ravel())
    counts[0] = 0  # background
    keep = {int(counts.argmax())}
    if keep_mask is not None and keep_mask.any():
        keep |= set(int(l) for l in np.unique(labels[keep_mask & solid]) if l != 0)

    drop = solid & ~np.isin(labels, sorted(keep))
    n_removed = n_comp - len(keep)
    if n_removed > 0:
        removed_voxels = int(drop.sum())
        total_voxels = int(solid.sum())
        log.info(f"Island removal: dropped {n_removed} disconnected "
                 f"component(s), {removed_voxels} of {total_voxels} solid "
                 f"voxels ({100.0 * removed_voxels / total_voxels:.1f}%)")
        xPhys = xPhys.copy()
        xPhys[drop] = 0.0
    return xPhys, n_removed


# ── visualization ──────────────────────────────────────────────────────────

def save_slice_visualization(xPhys, out_path, title="Optimized Design"):
    """Save XY, XZ, YZ mid-plane slice views to a PNG."""
    plt = _plt()
    nely, nelx, nelz = xPhys.shape
    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    fig.patch.set_facecolor("#0d0f12")

    slices = [
        (xPhys[:, :, nelz//2], "XY (top view, z=mid)", "x →", "y ↑"),
        (xPhys[nely//2, :, :].T, "XZ (front view, y=mid)", "x →", "z ↑"),
        (xPhys[:, nelx//2, :].T, "YZ (side view, x=mid)", "y →", "z ↑"),
    ]

    for ax, (data, label, xl, yl) in zip(axes, slices):
        ax.imshow(data, cmap="Greens", vmin=0, vmax=1,
                  origin="lower", interpolation="nearest")
        ax.set_title(label, color="white", fontsize=10)
        ax.set_xlabel(xl, color="#606880", fontsize=8)
        ax.set_ylabel(yl, color="#606880", fontsize=8)
        ax.tick_params(colors="#606880")
        for spine in ax.spines.values():
            spine.set_edgecolor("#252a35")
        ax.set_facecolor("#151820")

    fig.suptitle(title, color="#4af0a0", fontsize=13, y=1.01)
    plt.tight_layout()
    plt.savefig(out_path, dpi=150, bbox_inches="tight",
                facecolor="#0d0f12")
    plt.close()
    log.info(f"Slice visualization saved: {out_path}")


def save_iteration_gif(history, out_path, nelz, fps=8):
    """Save animated GIF of density evolution through iterations (slice views)."""
    plt = _plt()
    import imageio.v2 as imageio
    frames = []
    density_history = history["density_history"]
    iter_history = history["iteration_history"]

    for idx, xPhys in enumerate(density_history):
        nely, nelx, nelz_ = xPhys.shape
        zm = nelz_ // 2

        fig, axes = plt.subplots(1, 3, figsize=(12, 3.5))
        fig.patch.set_facecolor("#0d0f12")

        slices = [
            (xPhys[:, :, zm], "XY top"),
            (xPhys[nely//2, :, :].T, "XZ front"),
            (xPhys[:, nelx//2, :].T, "YZ side"),
        ]
        for ax, (data, label) in zip(axes, slices):
            ax.imshow(data, cmap="Greens", vmin=0, vmax=1,
                      origin="lower", interpolation="nearest")
            ax.set_title(label, color="white", fontsize=9)
            ax.set_facecolor("#151820")
            ax.tick_params(colors="#606880")
            for spine in ax.spines.values():
                spine.set_edgecolor("#252a35")

        iter_num = iter_history[idx]
        fig.suptitle(f"Iteration {iter_num}", color="#4af0a0",
                     fontsize=11, y=1.0)
        plt.tight_layout()

        # Render to numpy array - use buffer_rgba which works on all backends
        fig.canvas.draw()
        buf = np.asarray(fig.canvas.buffer_rgba())[:, :, :3].copy()
        frames.append(buf)
        plt.close()

    if frames:
        log.info(f"Saving GIF with {len(frames)} frames to {out_path}...")
        imageio.mimsave(out_path, frames, fps=fps, loop=0)
        log.info(f"Iteration GIF saved: {out_path} ({len(frames)} frames)")
    else:
        log.warning("No frames collected for GIF - history may be empty.")


def save_isometric_gif(history, out_path, disp_thres=0.5, fps=8,
                       loads_mask=None, support_mask=None, void_mask=None,
                       max_frames=60):
    """
    Save animated GIF of density evolution as isometric 3D voxel views,
    reusing pytopo3d's create_frame (Poly3DCollection rendering). Loads,
    supports and voids are overlaid in the Diatom brand colours (see
    pytopo3d.visualization.animation); cells forced solid need no overlay
    because they sit at density 1.0 and render as part of the design.
    Rendering cost grows with the number of solid voxels per frame, so
    history is strided down to at most max_frames frames (the last frame is
    always included).
    """
    from pytopo3d.visualization.animation import create_frame
    plt = _plt()
    import imageio.v2 as imageio

    density_history = history["density_history"]
    iter_history = history["iteration_history"]
    compliance_history = history["compliance_history"]
    n = len(density_history)
    if n == 0:
        log.warning("No frames collected for GIF - history may be empty.")
        return

    step = max(1, int(np.ceil(n / max_frames)))
    indices = list(range(0, n, step))
    if indices[-1] != n - 1:
        indices.append(n - 1)

    loads_arr = (loads_mask.astype(float)
                 if loads_mask is not None and loads_mask.any() else None)
    constr_arr = (support_mask.astype(float)
                  if support_mask is not None and support_mask.any() else None)
    # Only the user's keep-empty regions - NOT the optimizer's obstacle_mask,
    # which also covers everything outside the domain and would paint the
    # whole bounding box.
    void_arr = (void_mask.astype(float)
                if void_mask is not None and void_mask.any() else None)

    frames = []
    t0 = time.time()
    for idx in indices:
        # Iteration 0 stores a placeholder compliance of 0.0 - hide it
        compliance = compliance_history[idx] if iter_history[idx] > 0 else None
        fig = create_frame(
            density_history[idx],
            obstacle_mask=void_arr,
            loads_array=loads_arr,
            constraints_array=constr_arr,
            disp_thres=disp_thres,
            iteration=iter_history[idx],
            compliance=compliance,
        )
        fig.canvas.draw()
        frames.append(np.asarray(fig.canvas.buffer_rgba())[:, :, :3].copy())
        plt.close(fig)

    log.info(f"Saving GIF with {len(frames)} frames to {out_path} "
             f"(rendered in {time.time() - t0:.1f}s)...")
    imageio.mimsave(out_path, frames, fps=fps, loop=0)
    log.info(f"Iteration GIF saved: {out_path} ({len(frames)} frames)")


def export_stl(xPhys, out_path, threshold=0.5, coord_info=None, quiet=False):
    """
    Export density field as STL using marching cubes.
    coord_info: (bounds_min, bounds_max, steps) from get_element_centers.
    When provided, vertices are mapped back to world coordinates so the
    mesh lands at the correct position and scale in Rhino.
    quiet=True skips the log chatter (used by the live-preview callback).
    """
    from skimage import measure
    # xPhys shape: (nely, nelx, nelz)
    # Zero-pad one voxel on every side: material touching the grid boundary
    # would otherwise be left as an open surface by marching cubes.
    padded = np.pad(xPhys, 1, mode="constant", constant_values=0.0)
    # marching_cubes returns verts in array-index space:
    #   col-0 = axis-0 index (Y), col-1 = axis-1 index (X), col-2 = axis-2 index (Z)
    verts, faces, _, _ = measure.marching_cubes(padded, level=threshold)
    if coord_info is not None:
        bounds_min, bounds_max, steps = coord_info
        # Padded index i is element index i-1; densities live at element
        # centers bounds_min + (index + 0.5) * step, so world = (i - 0.5) * step.
        world_x = bounds_min[0] + (verts[:, 1] - 0.5) * steps[0]
        world_y = bounds_min[1] + (verts[:, 0] - 0.5) * steps[1]
        world_z = bounds_min[2] + (verts[:, 2] - 0.5) * steps[2]
        verts = np.column_stack([world_x, world_y, world_z])
    mesh = trimesh.Trimesh(vertices=verts, faces=faces)
    mesh.export(out_path)
    if not quiet:
        if not mesh.is_watertight:
            log.warning("Exported mesh is not watertight "
                        f"({len(mesh.faces)} faces) - check for degenerate geometry.")
        log.info(f"STL exported: {out_path} "
                 f"({len(mesh.faces)} faces, watertight={mesh.is_watertight})")


# ── threshold explorer support ─────────────────────────────────────────────

def save_density_json(xPhys, out_path, coord_info, threshold, drop_islands):
    """
    Write the (raw, pre-island-removal) density field in a form Grasshopper
    can decode with the Python stdlib: base64 float32, flat in F-order,
    plus the world-placement info. Powers the post-solve threshold slider.
    """
    bounds_min, _, steps = coord_info
    payload = {
        "spec": "diatom_density",
        "shape": [int(s) for s in xPhys.shape],   # (nely, nelx, nelz)
        "order": "F",
        "bounds_min": [float(v) for v in bounds_min],
        "steps": [float(v) for v in steps],
        "threshold": float(threshold),            # iso used for the result STL
        "remove_islands": bool(drop_islands),
        "data": base64.b64encode(
            xPhys.astype("<f4").ravel(order="F").tobytes()
        ).decode("ascii"),
    }
    tmp = out_path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(payload, f)
    os.replace(tmp, out_path)
    log.info(f"Density JSON saved: {out_path}")


def reexport(cfg, out_dir, threshold):
    """
    Re-run marching cubes on a finished run's density field at a new
    threshold (islands re-removed at that threshold). Writes
    reexport.stl + reexport_meta.json; no FEA, runs in seconds.
    """
    raw_path = os.path.join(out_dir, "optimized_design_raw.npy")
    if not os.path.exists(raw_path):
        raw_path = os.path.join(out_dir, "optimized_design.npy")
    if not os.path.exists(raw_path):
        raise RuntimeError("no saved density field in %s - run the "
                           "optimization first" % out_dir)
    xPhys = np.load(raw_path)

    nelx, nely, nelz = int(cfg["nelx"]), int(cfg["nely"]), int(cfg["nelz"])
    centers, _, coord_info = get_element_centers(
        nelx, nely, nelz, np.array(cfg["bounds_min"]),
        np.array(cfg["bounds_max"])
    )
    if xPhys.max() <= threshold:
        raise RuntimeError(
            "threshold %.3g is above the densest cell (%.3g) - nothing "
            "would remain" % (threshold, float(xPhys.max())))

    if bool(cfg.get("remove_islands", True)):
        # forced-solid regions survive island removal, same as in the run
        keep_mask = None
        solid_rel = cfg.get("solid_mesh")
        solid_file = os.path.join(out_dir, solid_rel) if solid_rel else None
        if solid_file and os.path.exists(solid_file):
            keep_mask = voxelize_volume(solid_file, centers).reshape(
                xPhys.shape, order="F")
        xPhys, _ = remove_islands(xPhys, threshold, keep_mask=keep_mask)

    stl_path = os.path.join(out_dir, "reexport.stl")
    export_stl(xPhys, stl_path, threshold=threshold, coord_info=coord_info)

    meta = {"status": "done", "threshold": float(threshold), "stl": stl_path}
    meta_path = os.path.join(out_dir, "reexport_meta.json")
    tmp = meta_path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(meta, f)
    os.replace(tmp, meta_path)
    print(f"REEXPORT DONE:{stl_path}")


# ── main ───────────────────────────────────────────────────────────────────

def resolve_rmin(rmin_units, rmin_voxels, elem_size):
    """Filter radius in VOXELS, which is what build_filter() wants.

    `rmin_units` (model units) is the resolution-independent way to say it:
    the filter radius sets the minimum member size, so leaving it in voxels
    means refining the grid silently shrinks it and the optimizer answers a
    different question - finer members, different topology, not the same
    shape better resolved. Measured on a real model, halving the voxel size
    with rmin fixed at 1.5 voxels raised surface area 9% and nearly tripled
    the number of holes; holding the radius at 2.25 model units instead put
    the surface area back where the coarse run had it.

    Falls back to the legacy voxel radius when `rmin_units` is absent or
    non-positive, so v1 configs behave exactly as before.
    """
    cell = float(np.mean(elem_size))
    try:
        units = float(rmin_units)
    except (TypeError, ValueError):
        units = 0.0
    if units <= 0.0:
        vox = float(rmin_voxels)
        log.info("Filter radius: %.4g voxels = %.4g model units (legacy "
                 "voxel-based rmin)" % (vox, vox * cell))
        return vox

    vox = units / cell
    log.info("Filter radius: %.4g model units = %.4g voxels (cell %.4g)"
             % (units, vox, cell))
    if vox <= 1.0:
        log.warning(
            "rmin %.4g model units is under one voxel (%.4g) - the smoothing "
            "filter is effectively OFF and thin, checkerboard-like features "
            "will appear. Raise rmin or lower the voxel size." % (units, cell))
    elif vox > 12.0:
        log.warning(
            "rmin %.4g model units is %.4g voxels - a very wide filter. "
            "Building it is slow and the result will be heavily smoothed."
            % (units, vox))
    return vox


# ── memory forecast ────────────────────────────────────────────────────────
#
# Peak RSS scales with the ELEMENT COUNT, and voxel_size gives the user
# enormous leverage over it: halving voxel_size multiplies elements by ~8, so
# one slider drag can take a run from 1 GB to 8 GB. Nothing else in Diatom
# bounds this, so forecast it and say so out loud.
#
# 40 KB/element is an empirical envelope, measured on the canopy model at
# three resolutions (peak RSS sampled at 0.4 s, so these are lower bounds on
# the true spikes):
#     29,400 elements -> 0.99 GB   (36 KB/el)
#     55,800 elements -> 2.64 GB   (50 KB/el)
#    119,320 elements -> 3.30 GB   (28 KB/el)
# It also matches what the assembly costs on paper: np.kron(stiff, KE) alone
# is 576 doubles/element (4.6 KB), the COO index arrays another ~9 KB, plus
# the CSR conversion and PyTorch's copy of K.
#
# This is a forecast, not a budget - it only ever WARNS. Blocking on it would
# risk refusing a run that would have been fine.
PEAK_BYTES_PER_ELEMENT = 40 * 1024


def physical_ram_bytes():
    """Total physical RAM in bytes, or None if it cannot be determined.

    Stdlib only, on purpose: psutil is not a Diatom dependency, and adding
    one means editing four package lists that already drift (see the
    installer notes) and re-testing against a fresh conda env.
    """
    try:
        return int(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"))
    except (AttributeError, ValueError, OSError):
        pass
    try:                                    # Windows
        import ctypes

        class _MemStatus(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong),
                        ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        st = _MemStatus()
        st.dwLength = ctypes.sizeof(_MemStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return int(st.ullTotalPhys)
    except Exception:
        pass
    return None


def memory_forecast(nele, save_gif=False, maxloop=0, gif_frequency=1):
    """Forecast peak memory for a run. Returns a dict; never raises.

    `gif` is the extra cost of GIF export, which keeps one full density
    field per recorded frame in RAM for the whole run.
    """
    nele = int(nele)
    peak = nele * PEAK_BYTES_PER_ELEMENT
    gif = 0
    if save_gif and maxloop:
        frames = int(maxloop / max(1, int(gif_frequency))) + 1
        gif = frames * nele * 8
    total = peak + gif
    ram = physical_ram_bytes()
    return {
        "elements": nele,
        "peak_bytes": total,
        "gif_bytes": gif,
        "ram_bytes": ram,
        "fraction": (float(total) / ram) if ram else None,
    }


def log_memory_forecast(fc):
    """Log the forecast, escalating to a warning as it approaches RAM."""
    gb = fc["peak_bytes"] / 1e9
    extra = (" (%.2f GB of that is the GIF history)" % (fc["gif_bytes"] / 1e9)
             if fc["gif_bytes"] > 5e7 else "")
    if not fc["ram_bytes"]:
        log.info("Estimated peak memory: ~%.1f GB%s" % (gb, extra))
        return
    ram_gb, frac = fc["ram_bytes"] / 1e9, fc["fraction"]
    msg = ("Estimated peak memory ~%.1f GB of %.1f GB RAM (%.0f%%)%s"
           % (gb, ram_gb, frac * 100, extra))
    if frac >= 1.0:
        log.warning(
            "%s. THIS RUN IS LIKELY TO EXHAUST MEMORY and leave the machine "
            "swapping. Raise voxel_size to continue - it is a cubic lever, so "
            "even a 25%% increase cuts the grid roughly in half.%s"
            % (msg, " Turning the GIF off also helps." if fc["gif_bytes"]
               > 5e8 else ""))
    elif frac >= 0.6:
        log.warning("%s. That is a large share of this machine - close other "
                    "applications, or raise voxel_size if it struggles." % msg)
    else:
        log.info("%s." % msg)


# ── linear-solver budget ───────────────────────────────────────────────────
#
# Diatom's stiffness systems are badly conditioned BY CONSTRUCTION: void
# elements carry Emin = 1e-9 while solid-mask elements carry E = 1, so the
# stiffness diagonal spans about 1e9 and Jacobi-preconditioned CG needs a lot
# of iterations. Measured on the canopy model (98x12x25 = 100,278 dof,
# diagonal ratio 4.1e9): CG converges, but only after 5,008 iterations.
#
# The old flat 3,000-iteration cap therefore failed on an ordinary model, and
# what happened next was far worse than slow. CG "failing" dropped the run
# into a DIRECT sparse solve (spsolve) - minutes of SuperLU fill-in and
# gigabytes of RAM, repeated on EVERY optimization iteration. With maxloop at
# a few hundred that is a run which never visibly starts while memory climbs,
# because Grasshopper only leaves its "voxelizing" message once iteration 1
# lands. CG iterations, by contrast, cost about 2 ms here, so the budget below
# is deliberately generous: finishing in 6,000 cheap iterations beats one
# direct solve every time.
def cg_maxiter(n):
    """Conjugate-gradient iteration budget for an n-dof system.

    Flat 20,000 across every grid Diatom realistically builds - that is 4x
    the worst case measured above, and at roughly 2 ms per iteration it caps
    a single solve at well under a minute even if it runs the budget out.
    The cube-root term only takes over past ~1e6 dof, where CG needs more
    iterations because the grid is linearly bigger, not because it is sicker.
    """
    return int(max(20_000, 200 * n ** (1.0 / 3.0)))


# Above this size a direct sparse solve is not a safety net, it is a trap:
# fill-in on a 3D grid makes it cost minutes and gigabytes per solve. The
# benchmark in install_fast_solver() already measured spsolve at 40 s for
# 52,920 dof, so keep the direct path for genuinely small systems only and
# report a diagnosable error above it instead of thrashing.
DIRECT_SOLVE_MAX_DOF = 30_000


def install_fast_solver():
    """Patch the fastest available linear solver into pytopo3d.

    Extracted from run() so tools/selftest.py can install the exact solver a
    real solve would use and check its arithmetic directly. A wrong-but-
    finite answer here is the nastiest failure mode Diatom has: the run
    completes, the mesh looks plausible, and the structure is simply not the
    optimum - so it is worth being able to test in isolation.

    Returns the name of the solver that was installed.
    """
    # ── pick the fastest available linear solver ──────────────────────
    # Benchmarked 2026-07-06 on M2 Pro, real stiffness systems
    # (40x20x20 → 52,920 dof / 60x30x30 → 172,980 dof), s per solve:
    #   SciPy spsolve (direct)        40.4 / -      too slow
    #   SciPy CG + Jacobi             0.76 / 3.34
    #   PyTorch CPU CG float64        0.33 / 1.44   ← preferred when installed
    #   PyTorch MPS CG float32        1.01 / 5.74   slower, and fp32 cannot
    #     resolve the 1e9 stiffness range (Emin=1e-9) - residual stalls ~1e-4
    #   PyPardiso                     not installable on Apple Silicon (needs
    #     Intel MKL); on Windows/Intel the library auto-selects it - keep it
    import pytopo3d.utils.solver as solver_mod
    from scipy.sparse.linalg import cg, LinearOperator

    def _scipy_cg_solver(A, b):
        diag = A.diagonal().copy()
        diag[diag == 0] = 1.0
        M = LinearOperator(A.shape, matvec=lambda x: x / diag)
        n = A.shape[0]
        x, info = cg(A, b, M=M, atol=1e-8, maxiter=cg_maxiter(n))
        if info == 0:
            return x
        # Only small systems may be finished off directly - see the note on
        # DIRECT_SOLVE_MAX_DOF. Anything larger has to fail loudly.
        if n <= DIRECT_SOLVE_MAX_DOF:
            log.warning("CG did not converge (info=%s) - finishing this "
                        "%d-dof system with a direct solve." % (info, n))
            from scipy.sparse.linalg import spsolve
            return spsolve(A, b)
        raise RuntimeError(
            "The stiffness system did not converge in %d conjugate-gradient "
            "iterations (%d dof). That normally means the model is not "
            "properly held: check that the supports are big enough to show "
            "up in the voxel grid and that they actually restrain the "
            "structure, and that the loaded material is connected to them. "
            "Increasing voxel_size (a coarser grid) also makes the system "
            "easier to solve." % (cg_maxiter(n), n)
        )

    def _torch_cg_solver(A, b):
        import torch
        A_csr = A.tocsr()
        K = torch.sparse_csr_tensor(
            torch.from_numpy(A_csr.indptr.astype(np.int64)),
            torch.from_numpy(A_csr.indices.astype(np.int64)),
            torch.from_numpy(A_csr.data),
            size=A_csr.shape,
        )
        bb = torch.from_numpy(np.asarray(b, dtype=np.float64).ravel())
        diag_np = A_csr.diagonal().copy()
        diag_np[diag_np == 0] = 1.0
        diag = torch.from_numpy(diag_np)

        # Jacobi-preconditioned CG, rel. tolerance 1e-8
        tol2 = (1e-8 * torch.linalg.norm(bb)) ** 2
        x = torch.zeros_like(bb)
        r = bb.clone()
        z = r / diag
        p = z.clone()
        rz = torch.dot(r, z)
        budget = cg_maxiter(len(bb))
        for _ in range(budget):
            Ap = torch.mv(K, p)
            alpha = rz / torch.dot(p, Ap)
            x += alpha * p
            r -= alpha * Ap
            if torch.dot(r, r) < tol2:
                return x.numpy()
            z = r / diag
            rz_new = torch.dot(r, z)
            p = z + (rz_new / rz) * p
            rz = rz_new
        # SciPy's CG is not a repeat of this loop: it stops on SciPy's own
        # looser rtol, so it can still finish a system this one gave up on.
        log.warning("PyTorch CG did not converge in %d iterations - "
                    "falling back to SciPy CG" % budget)
        return _scipy_cg_solver(A, b)

    # ORDER-SENSITIVE: torch must not be imported before numpy/scipy/trimesh.
    # conda-forge's scientific stack and the pip torch wheel each ship their
    # own libomp, and whichever loads second raises OMP Error #15 and calls
    # abort(). That kills the process outright — the except below cannot catch
    # it, because it is not a Python exception. This is safe today only
    # because numpy, trimesh and scipy are imported at module scope (top of
    # this file) and this probe runs inside run(). If those module-level
    # imports are ever made lazy, torch will start aborting on Apple Silicon
    # instead of falling back. Verified: "import torch" alone aborts in a
    # conda-forge env; "import numpy, scipy" first then torch succeeds.
    try:
        import torch  # noqa: F401 - probe availability
        import warnings
        warnings.filterwarnings("ignore", message="Sparse.*")  # CSR beta notices
        solver_mod.solvers["cpu"]      = _torch_cg_solver
        solver_mod.solvers["cpu_name"] = "PyTorch CPU CG + Jacobi (float64)"
    except ImportError:
        if "PyPardiso" not in solver_mod.solvers["cpu_name"]:
            solver_mod.solvers["cpu"]      = _scipy_cg_solver
            solver_mod.solvers["cpu_name"] = "SciPy CG + Jacobi (iterative)"
    log.info(f"Solver: {solver_mod.solvers['cpu_name']}")
    return solver_mod.solvers["cpu_name"]


def run(cfg, out_dir):
    log.info(f"Config: {json.dumps(cfg, indent=2)}")
    install_fast_solver()

    # Parameters
    nelx      = int(cfg["nelx"])
    nely      = int(cfg["nely"])
    nelz      = int(cfg["nelz"])
    volfrac   = float(cfg["volfrac"])
    penal     = float(cfg.get("penal", 3.0))
    # rmin arrives EITHER as a physical minimum-member-size in model units
    # ("rmin_units", current Configurator) or as a legacy radius in voxels
    # ("rmin", v1 configs). Resolved to voxels once the cell size is known,
    # further down - see resolve_rmin().
    rmin_units = cfg.get("rmin_units")
    rmin      = float(cfg.get("rmin", 1.5))
    maxloop   = int(cfg.get("maxloop", 200))
    tolx      = float(cfg.get("tolx", 0.01))
    force_dir = cfg.get("force_direction", [0, -1, 0])
    force_mag = float(cfg.get("force_magnitude", 1.0))
    save_gif  = bool(cfg.get("save_gif", False))  # GIF is opt-in (Diatom GIF component)
    gif_freq  = int(cfg.get("gif_frequency", 10))
    gif_style = str(cfg.get("gif_style", "isometric")).lower()
    gif_fps   = int(cfg.get("gif_fps", 8))
    threshold = float(cfg.get("iso_threshold", 0.5))
    drop_islands = bool(cfg.get("remove_islands", True))
    # World-axis characters, e.g. "y" or "xz"; empty/None means no symmetry
    symmetry  = "".join(c for c in str(cfg.get("symmetry", "") or "").lower()
                        if c in "xyz")
    bounds_min = np.array(cfg["bounds_min"])
    bounds_max = np.array(cfg["bounds_max"])
    grid_shape = (nely, nelx, nelz)

    # Mesh file paths (written by Grasshopper, relative to config)
    def mesh_path(key):
        rel = cfg.get(key)
        if rel:
            return os.path.join(out_dir, rel)
        return None

    masks = build_masks(cfg, out_dir)
    centers = masks["centers"]
    elem_size = masks["elem_size"]
    rmin = resolve_rmin(rmin_units, rmin, elem_size)
    coord_info = masks["coord_info"]
    obstacle_mask = ~masks["domain_mask"] | masks["void_mask"]
    solid_mask = masks["solid_mask"]
    support_mask_3d = masks["support_mask"]

    # Supports that voxelize to nothing are FATAL, exactly like loads.
    # build_supports() treats an all-False mask as "no supports given" and
    # silently clamps the entire x-min wall instead: the solve then completes,
    # reports success and returns a structure anchored somewhere the user
    # never asked for. An empty `supports` list is a different, legitimate
    # case - that reaches here as None and keeps the documented default.
    if support_mask_3d is not None and not support_mask_3d.any():
        raise RuntimeError(
            "Every support region voxelized to 0 elements - they are outside "
            "the domain bounding box, or smaller than one grid cell. Move "
            "them onto the domain, enlarge them, or decrease voxel_size. "
            "(Refusing to continue: the solver would otherwise fix the whole "
            "x-min wall instead and return a structure anchored in the wrong "
            "place.)"
        )

    # Grasshopper parses this line to convert the per-iteration Vol=
    # fraction (mean density over DESIGN cells) into real material volume.
    design_free = ~obstacle_mask if solid_mask is None else (~obstacle_mask & ~solid_mask)
    n_forced_solid = 0 if solid_mask is None else int(solid_mask.sum())
    log.info(f"Design cells: {int(design_free.sum())} (solid {n_forced_solid})")

    # Forecast before the first solve allocates anything, so a run that is
    # going to exhaust the machine says so while the user can still stop it.
    log_memory_forecast(memory_forecast(
        int(np.prod(masks["grid_shape"])), save_gif=save_gif,
        maxloop=maxloop, gif_frequency=gif_freq,
    ))

    # ── load mask & force field ──────────────────────────────────────
    force_field = None
    load_mask_3d = None
    load_specs_cfg = cfg.get("loads")
    if load_specs_cfg:
        # Config v2: per-region load geometry, each with its own force vector
        log.info(f"Voxelizing {len(load_specs_cfg)} load region(s)...")
        force_field, load_mask_3d = build_force_field_multi(
            load_specs_from_cfg(cfg, out_dir), centers, coord_info,
            grid_shape, out_dir
        )
    else:
        # Config v1: single joined load mesh + global direction/magnitude
        load_file = mesh_path("load_mesh")
        if load_file and os.path.exists(load_file):
            log.info("Voxelizing load mesh...")
            load_near = voxelize_surface(load_file, centers, elem_size)
            load_mask_3d = load_near.reshape(grid_shape, order="F")
            force_field = build_force_field(load_mask_3d, force_dir, force_mag)
    if force_field is None:
        log.info("No load mesh - using default tip load.")

    # ── live preview callback ────────────────────────────────────────
    # Every N iterations, write the current design as preview.stl (atomic
    # tmp+rename so Grasshopper never reads a half-written file) plus a
    # preview_meta.json iteration stamp that Grasshopper polls.
    # Default OFF: the Grasshopper solver always writes this key
    # explicitly (from a wired Diatom Live Preview component, or False
    # when none is wired). Defaulting to False here means a hand-made
    # config without the key never silently emits preview meshes.
    live_preview = bool(cfg.get("live_preview", False))
    preview_freq = max(1, int(cfg.get("preview_frequency", 10)))
    pv_stl = os.path.join(out_dir, "preview.stl")
    pv_meta = os.path.join(out_dir, "preview_meta.json")

    # Opt-in frame archive: preview.stl is a rolling file, so watching a
    # solve leaves nothing behind to animate elsewhere. Numbered by
    # ITERATION, not by frame index, so the filenames stay meaningful when
    # the run stops early or the frequency changes between runs.
    keep_frames = bool(cfg.get("preview_keep_frames", False))
    frames_dir = os.path.join(out_dir, "frames")
    if live_preview and keep_frames:
        os.makedirs(frames_dir, exist_ok=True)
        log.info(f"Keeping preview frames in {frames_dir}")

    def preview_cb(loop, x):
        # Grasshopper parses this line: cells at/above the export
        # threshold = the volume of the geometry this run would output
        # right now. Unlike the optimizer's Vol= (constraint fraction,
        # constant by design), this actually evolves iteration to
        # iteration as the design crisps up.
        log.info(f"Iter {loop:4d}: SolidCells={int((x >= threshold).sum())}")
        if not live_preview or loop % preview_freq:
            return
        # early iterations may not cross the threshold yet - no surface
        if x.max() <= threshold:
            return
        # tmp file keeps the .stl extension - trimesh picks the
        # exporter from it
        tmp = os.path.join(out_dir, "preview_tmp.stl")
        export_stl(x, tmp, threshold=threshold,
                   coord_info=coord_info, quiet=True)
        os.replace(tmp, pv_stl)
        if keep_frames:
            shutil.copyfile(
                pv_stl, os.path.join(frames_dir, "frame_%04d.stl" % loop))
        with open(pv_meta + ".tmp", "w") as f:
            json.dump({"iter": loop}, f)
        os.replace(pv_meta + ".tmp", pv_meta)

    # ── run optimizer ────────────────────────────────────────────────
    if symmetry:
        log.info(f"Symmetry constraint: mirror about {symmetry.upper()} mid-plane(s)")
    log.info("Starting topology optimization...")
    t0 = time.time()

    from pytopo3d.core.optimizer import top3d

    opt_stats = {}
    result = top3d(
        nelx=nelx, nely=nely, nelz=nelz,
        volfrac=volfrac, penal=penal, rmin=rmin,
        disp_thres=threshold,
        obstacle_mask=obstacle_mask,
        force_field=force_field,
        support_mask=support_mask_3d,
        solid_mask=solid_mask if solid_mask.any() else None,
        symmetry=symmetry or None,
        maxloop=maxloop, tolx=tolx,
        save_history=save_gif,
        history_frequency=gif_freq,
        iter_callback=preview_cb,
        stats=opt_stats,
        tol_topology=float(cfg.get("tol_topology", 2e-4)),
    )

    t1 = time.time()
    log.info(f"Optimization complete in {t1-t0:.1f}s")
    reason = opt_stats.get("stop_reason")
    if reason == "tolx":
        log.info("Converged after %d iterations (change %.4g <= tolx %.4g)."
                 % (opt_stats["iterations"], opt_stats["final_change"],
                    opt_stats["tolx"]))
    elif reason == "topology":
        log.info("Settled after %d iterations: only %.4g of the material "
                 "moved on the last iteration (<= %.4g). (change %.4g never "
                 "reached tolx %.4g, which is normal on fine grids - it is a "
                 "max over single cells, so a few flickering ones hold it up "
                 "long after the design stops moving.)"
                 % (opt_stats["iterations"],
                    opt_stats["final_topology_change"],
                    opt_stats["tol_topology"], opt_stats["final_change"],
                    opt_stats["tolx"]))
    else:
        # A truncated run leaves the design part-way to its final shape:
        # smoother, fatter and with less branching than the converged one.
        # Finer grids need MORE iterations, not just more time per iteration.
        log.warning(
            "NOT CONVERGED: stopped at maxloop %d with change %.4g (> tolx "
            "%.4g). Raise maxloop for a settled design."
            % (opt_stats.get("maxloop", maxloop),
               opt_stats.get("final_change", float("nan")),
               opt_stats.get("tolx", tolx)))

    if save_gif:
        xPhys, history = result
    else:
        xPhys = result

    # ── post-process ─────────────────────────────────────────────────
    xPhys_raw = xPhys  # pre-island-removal - other thresholds re-clean this
    if drop_islands:
        xPhys, _ = remove_islands(xPhys, threshold, keep_mask=solid_mask)

    # ── save results ─────────────────────────────────────────────────
    npy_path = os.path.join(out_dir, "optimized_design.npy")
    np.save(npy_path, xPhys)
    log.info(f"Density field saved: {npy_path}")
    raw_path = os.path.join(out_dir, "optimized_design_raw.npy")
    np.save(raw_path, xPhys_raw)

    # compact copy for Grasshopper's threshold explorer (stdlib-decodable)
    density_path = os.path.join(out_dir, "density_field.json")
    save_density_json(xPhys_raw, density_path, coord_info, threshold,
                      drop_islands)

    # Everything from here on is OUTPUT, and the solve is already paid for.
    # A failure in any of it must not cost the user the run: the mesh, the
    # picture and the GIF are each written best-effort so that status.json
    # still lands and Grasshopper still receives a result.
    stl_path = os.path.join(out_dir, "optimized_design.stl")
    if xPhys.max() <= threshold:
        # marching cubes raises when the iso level is outside the data range
        log.error(
            "iso_threshold %.3g is above the densest cell (%.3g), so no "
            "surface exists and no mesh was written. Lower iso_threshold, or "
            "raise volfrac / maxloop so the design crisps up. The density "
            "field was saved, so the Result component's threshold slider can "
            "still re-export this run." % (threshold, float(xPhys.max())))
        stl_path = None
    else:
        export_stl(xPhys, stl_path, threshold=threshold, coord_info=coord_info)

    png_path = os.path.join(out_dir, "slices.png")
    try:
        save_slice_visualization(xPhys, png_path)
    except Exception:
        log.exception("Slice picture failed - continuing")
        png_path = None

    if save_gif and history and history["density_history"]:
        gif_path = os.path.join(out_dir, "iterations.gif")
        try:
            if gif_style == "slices":
                save_iteration_gif(history, gif_path, nelz, fps=gif_fps)
            else:
                save_isometric_gif(history, gif_path, disp_thres=threshold,
                                   fps=gif_fps, loads_mask=load_mask_3d,
                                   support_mask=support_mask_3d,
                                   void_mask=masks["void_mask"])
        except ImportError:
            # install.sh lets the user decline imageio; without this guard a
            # finished solve would be reported to Grasshopper as a failure.
            log.error("GIF export needs the 'imageio' package, which is not "
                      "installed - skipping the GIF. The solve itself "
                      "finished; re-run install.sh to add imageio.")
            save_gif = False
        except Exception:
            log.exception("GIF export failed - continuing without it")
            save_gif = False

    # Write a status file so Grasshopper knows we're done
    status = {
        "status": "done",
        "stl": stl_path,
        "png": png_path,
        "gif": os.path.join(out_dir, "iterations.gif") if save_gif else None,
        "npy": npy_path,
        "density": density_path,
        "run_time_seconds": round(t1 - t0, 1),
        "convergence": opt_stats,
    }
    status_path = os.path.join(out_dir, "status.json")
    with open(status_path, "w") as f:
        json.dump(status, f, indent=2)
    log.info(f"Status written: {status_path}")
    # Grasshopper judges the outcome from status.json; this line is for the
    # console log, so say plainly when the run produced no mesh.
    print("DONE:%s" % (stl_path if stl_path else "(no mesh - see log)"))


def main(config_path, preview_mode=False, reexport_threshold=None):
    with open(config_path) as f:
        cfg = json.load(f)

    out_dir = os.path.dirname(os.path.abspath(config_path))
    preview_mode = preview_mode or str(cfg.get("mode", "")) == "preview"

    # ── log file, one per MODE ────────────────────────────────────────
    # A re-export runs in the FINISHED RUN'S OWN folder, so while every mode
    # opened "topo_runner.log" with mode="w", exporting a new threshold
    # truncated the log of the very run it was exporting - taking the grid
    # dimensions, the voxel counts and the entire iteration history with it.
    # That is not just lost diagnostics: Grasshopper parses this file for
    # progress and convergence, so a finished run's data output emptied too.
    # Only a real run may own topo_runner.log; the other modes get their own.
    # (Ordered to match the dispatch below - re-export wins over preview.)
    log_name = ("reexport.log" if reexport_threshold is not None else
                "preview.log" if preview_mode else
                "topo_runner.log")
    log_path = os.path.join(out_dir, log_name)
    file_handler = logging.FileHandler(log_path, mode="w")
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(logging.Formatter(
        "[%(asctime)s] %(levelname)-8s - %(message)s", datefmt="%H:%M:%S"
    ))
    logging.getLogger().addHandler(file_handler)

    log.info(f"Output directory: {out_dir}")
    log.info(f"Log file: {log_path}  (tail -f to monitor progress)")

    try:
        if reexport_threshold is not None:
            reexport(cfg, out_dir, float(reexport_threshold))
        elif preview_mode:
            preview(cfg, out_dir)
        else:
            run(cfg, out_dir)
    except Exception as e:
        # Surface the failure to Grasshopper via the file it polls for
        if reexport_threshold is not None:
            log.exception("Re-export failed")
            name = "reexport_meta.json"
        elif preview_mode:
            log.exception("Preview failed")
            name = "preview_report.json"
        else:
            log.exception("Run failed")
            name = "status.json"
        # A missing package reaches Grasshopper as a bare "No module named
        # 'x'", which means nothing to a non-technical user. Several of
        # trimesh's dependencies are imported lazily mid-solve, so this is
        # the first place such a gap ever shows up - say what to do about it.
        if isinstance(e, ModuleNotFoundError):
            message = ("the Python package '%s' is missing from the solver "
                       "environment. Re-run install.sh in the Diatom folder "
                       "to repair it." % (e.name or e))
        else:
            message = str(e)
        with open(os.path.join(out_dir, name), "w") as f:
            json.dump({"status": "error", "error": message}, f, indent=2)
        raise


if __name__ == "__main__":
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print("Usage: python topo_runner.py [--preview] "
              "[--reexport --threshold=0.4] path/to/config.json")
        sys.exit(1)
    rx_t = None
    if "--reexport" in flags:
        rx_t = 0.5
        for fl in flags:
            if fl.startswith("--threshold="):
                rx_t = float(fl.split("=", 1)[1])
    main(args[0], preview_mode="--preview" in flags, reexport_threshold=rx_t)
