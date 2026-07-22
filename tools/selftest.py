"""
selftest.py - prove a Diatom installation can actually solve.

Run by install.sh / install.ps1 at the end of an installation, and safe to
run yourself at any time to diagnose a broken environment:

    ~/.diatom/<the python recorded there> tools/selftest.py

Why this exists: importing every package Diatom names is NOT enough to
prove the install works. trimesh imports rtree and networkx *lazily*, deep
inside mesh.contains() and closest_point() - so an environment missing them
imports cleanly, installs "successfully", and then fails on the user's
first solve with a bare "No module named 'rtree'". This script therefore
runs the real voxelization pipeline on a synthetic box instead of just
importing things.

Exit code 0 = the installation can solve. Non-zero = it cannot, with a
plain-language reason.
"""

import json
import logging
import os
import sys
import tempfile

# The Diatom project folder: passed by the installers, else inferred from
# this script's location (tools/ sits next to topo_runner.py).
DIATOM_DIR = os.environ.get("DIATOM_DIR") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))
)
sys.path.insert(0, DIATOM_DIR)


def ok(msg):
    print("   %s ✓" % msg)


def info(msg):
    print("   %s" % msg)


def die(msg, hint=None):
    print("\n❌ %s" % msg)
    if hint:
        print("   %s" % hint)
    sys.exit(1)


MISSING_HINT = ("Re-run install.sh in the Diatom folder - it will offer to "
                "install whatever is missing.")


def check_imports():
    """Everything the solver imports up front."""
    try:
        import matplotlib  # noqa: F401
        import numpy  # noqa: F401
        import scipy  # noqa: F401
        import skimage  # noqa: F401
        import trimesh  # noqa: F401
    except ImportError as e:
        die("A core package is missing: %s" % e, MISSING_HINT)
    try:
        import pytopo3d.core.optimizer  # noqa: F401
    except ImportError as e:
        die("The solver package could not be imported: %s" % e,
            "Is tools/ still inside the Diatom folder, next to "
            "topo_runner.py? (looked in %s)" % DIATOM_DIR)
    ok("core packages + solver import cleanly")


def write_test_model(d):
    """A box domain, a support slab at x-min and a load slab at x-max -
    the same three region kinds a real definition feeds the solver."""
    import trimesh

    def box(extents, translate):
        m = trimesh.creation.box(extents=extents)
        m.apply_translation(translate)
        return m

    box([10.0, 4.0, 4.0], [5.0, 2.0, 2.0]).export(
        os.path.join(d, "domain_mesh.stl"))
    box([0.4, 4.0, 4.0], [0.2, 2.0, 2.0]).export(
        os.path.join(d, "support_mesh.stl"))
    box([0.4, 4.0, 4.0], [9.8, 2.0, 2.0]).export(
        os.path.join(d, "load_mesh_0.stl"))

    cfg = {
        "nelx": 10, "nely": 4, "nelz": 4,
        "bounds_min": [0.0, 0.0, 0.0],
        "bounds_max": [10.0, 4.0, 4.0],
        "voxel_size": 1.0,
        "volfrac": 0.3,
        "domain_mesh": "domain_mesh.stl",
        "support_mesh": "support_mesh.stl",
        "loads": [{"mesh": "load_mesh_0.stl", "force": [0.0, 0.0, -1.0]}],
    }
    cfg_path = os.path.join(d, "config.json")
    with open(cfg_path, "w") as f:
        json.dump(cfg, f, indent=2)
    return cfg_path


def check_pipeline():
    """Run topo_runner's --preview mode end to end.

    Preview shares build_masks() verbatim with a real solve, so this
    exercises mesh.contains() (rtree), closest_point() (rtree) and
    fill_holes() (networkx) - every lazily-imported dependency on the
    voxelization path.
    """
    import topo_runner

    # topo_runner logs progress to the console and, once main() starts, to a
    # topo_runner.log beside the config. Detach the console handler for the
    # duration: a raw traceback helps nobody here, and this script reports
    # any failure itself. The log file keeps the full detail.
    root = logging.getLogger()
    console = [h for h in root.handlers if isinstance(h, logging.StreamHandler)]
    for h in console:
        root.removeHandler(h)

    d = tempfile.mkdtemp(prefix="diatom_selftest_")
    keep = os.environ.get("DIATOM_SELFTEST_KEEP")
    try:
        cfg_path = write_test_model(d)
        try:
            # main() prints a "PREVIEW DONE:" line for Grasshopper to read;
            # swallow it so the installer output stays tidy.
            with open(os.devnull, "w") as devnull:
                stdout, sys.stdout = sys.stdout, devnull
                try:
                    topo_runner.main(cfg_path, preview_mode=True)
                finally:
                    sys.stdout = stdout
        except ModuleNotFoundError as e:
            die("The solver environment is missing the '%s' package."
                % (e.name or e), MISSING_HINT)
        except Exception as e:
            keep = True
            die("The test model failed to voxelize: %s" % e,
                "Full log: %s" % os.path.join(d, "topo_runner.log"))

        report_path = os.path.join(d, "preview_report.json")
        if not os.path.exists(report_path):
            die("The test run produced no preview report.", MISSING_HINT)
        with open(report_path) as f:
            report = json.load(f)
    finally:
        for h in console:
            root.addHandler(h)
        if not keep:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    if report.get("status") != "ok":
        die("The test run reported: %s" % report.get("error", "unknown error"),
            MISSING_HINT)
    counts = report.get("counts", {})
    if not counts.get("active"):
        die("The test box voxelized to 0 cells - the mesh geometry engine "
            "is not working correctly.", MISSING_HINT)
    if not counts.get("support"):
        die("The test supports voxelized to 0 cells - the nearest-surface "
            "query is not working correctly.", MISSING_HINT)
    loads = counts.get("loads") or []
    if not loads or not loads[0].get("cells"):
        die("The test load region voxelized to 0 cells - the "
            "nearest-surface query is not working correctly.", MISSING_HINT)
    ok("test model voxelizes correctly (%d cells, %d fixed, %d loaded)"
       % (counts["active"], counts["support"], loads[0]["cells"]))


def check_export():
    """Laplacian smoothing on export is the one networkx path the preview
    does not reach (it needs vertex adjacency, which trimesh builds with
    networkx)."""
    import trimesh

    try:
        mesh = trimesh.creation.box(extents=[1.0, 1.0, 1.0])
        trimesh.smoothing.filter_laplacian(mesh, iterations=1, lamb=0.5)
    except ModuleNotFoundError as e:
        die("The solver environment is missing the '%s' package, needed to "
            "smooth exported meshes." % (e.name or e), MISSING_HINT)
    ok("mesh export + smoothing works")


def check_optional():
    """Neither of these blocks a solve - report and move on."""
    try:
        import torch  # noqa: F401
        ok("fast PyTorch solver available")
    except ImportError:
        info("PyTorch not installed - the slower SciPy fallback will be used")
    try:
        import imageio  # noqa: F401
        ok("GIF export available")
    except ImportError:
        info("imageio not installed - the GIF component is disabled")


if __name__ == "__main__":
    check_imports()
    check_pipeline()
    check_export()
    check_optional()
