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

import contextlib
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


@contextlib.contextmanager
def quiet_console():
    """Silence log output to the terminal, but never to a file.

    A solve prints a line per iteration, which would bury the installer's own
    output. Detaching root's handlers is not enough: pytopo3d's get_logger()
    attaches a StreamHandler(sys.stdout) to each named logger at import time,
    bound to the real stdout before any redirect this script does. So walk
    every logger that exists and pull its console handlers, putting them back
    afterwards. FileHandler subclasses StreamHandler and is deliberately
    spared, so topo_runner.log still records everything for diagnosis.
    """
    saved = []
    loggers = [logging.getLogger()]
    loggers += [lg for lg in logging.Logger.manager.loggerDict.values()
                if isinstance(lg, logging.Logger)]
    for lg in loggers:
        for h in list(lg.handlers):
            if (isinstance(h, logging.StreamHandler)
                    and not isinstance(h, logging.FileHandler)):
                lg.removeHandler(h)
                saved.append((lg, h))
    try:
        yield
    finally:
        for lg, h in saved:
            lg.addHandler(h)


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


def write_test_model(d, extra=None):
    """A box domain with a support slab at x-min and three load regions at
    x-max - one of every geometry kind the components can now emit (solid,
    curve, point), so a fresh install exercises each voxelization rule."""
    import trimesh

    def box(extents, translate):
        m = trimesh.creation.box(extents=extents)
        m.apply_translation(translate)
        return m

    box([10.0, 4.0, 4.0], [5.0, 2.0, 2.0]).export(
        os.path.join(d, "domain_mesh.stl"))
    box([0.4, 4.0, 4.0], [0.2, 2.0, 2.0]).export(
        os.path.join(d, "support_mesh_0.stl"))
    box([0.4, 4.0, 4.0], [9.8, 2.0, 2.0]).export(
        os.path.join(d, "load_mesh_0.stl"))

    cfg = {
        "nelx": 10, "nely": 4, "nelz": 4,
        "bounds_min": [0.0, 0.0, 0.0],
        "bounds_max": [10.0, 4.0, 4.0],
        "voxel_size": 1.0,
        "volfrac": 0.3,
        "domain_mesh": "domain_mesh.stl",
        "supports": [{"kind": "volume", "mesh": "support_mesh_0.stl"}],
        "loads": [
            {"kind": "volume", "mesh": "load_mesh_0.stl",
             "force": [0.0, 0.0, -1.0]},
            {"kind": "curve", "polyline": [[9.5, 0.5, 3.5], [9.5, 3.5, 3.5]],
             "force": [0.0, 0.0, -1.0]},
            {"kind": "point", "points": [[9.5, 2.0, 0.5]],
             "force": [0.0, 0.0, -1.0]},
        ],
    }
    if extra:
        cfg.update(extra)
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

    d = tempfile.mkdtemp(prefix="diatom_selftest_")
    keep = os.environ.get("DIATOM_SELFTEST_KEEP")
    try:
        cfg_path = write_test_model(d)
        try:
            # main() prints a "PREVIEW DONE:" line for Grasshopper to read;
            # swallow it so the installer output stays tidy. The log file
            # beside the config keeps the full detail either way.
            with quiet_console(), open(os.devnull, "w") as devnull:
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
        die("The test supports voxelized to 0 cells - the containment "
            "query is not working correctly.", MISSING_HINT)
    loads = counts.get("loads") or []
    if len(loads) != 3 or not all(ld.get("cells") for ld in loads):
        die("The test load regions did not all voxelize - the solid, curve "
            "and point rules are not all working correctly.", MISSING_HINT)
    # A point must land on exactly one cell: that is the whole reason the
    # typed rules exist, so a regression here should fail the install check.
    if loads[2]["cells"] != 1:
        die("The test point load voxelized to %d cells instead of 1 - the "
            "point rule is not working correctly." % loads[2]["cells"],
            MISSING_HINT)
    ok("test model voxelizes correctly (%d cells, %d fixed, "
       "loads solid/curve/point = %d/%d/%d)"
       % (counts["active"], counts["support"],
          loads[0]["cells"], loads[1]["cells"], loads[2]["cells"]))


def check_linear_solver():
    """Prove the linear solver actually solves, rather than merely returning.

    Every iteration of a solve is a K u = F system, and the CPU solver is
    monkey-patched in at runtime (PyTorch CG when available, SciPy CG or
    PyPardiso otherwise). If that ever returns a wrong-but-finite vector -
    a plausible way for a torch API change to fail - the run still completes
    and still writes a mesh; it is just not the optimum, and nothing about
    the output announces it. Checking that ||Ax - b|| / ||b|| is actually
    small is the only way to catch that from the outside.
    """
    import numpy as np
    import scipy.sparse as sp
    import topo_runner

    with quiet_console():
        name = topo_runner.install_fast_solver()
    import pytopo3d.utils.solver as solver_mod
    solve = solver_mod.solvers["cpu"]

    # A symmetric, diagonally dominant (so positive definite) sparse system,
    # which is what an assembled stiffness matrix looks like to CG.
    rng = np.random.default_rng(0)
    n = 500
    A = sp.random(n, n, density=0.01, random_state=0, format="csr")
    A = (A + A.T).tocsr() + sp.eye(n, format="csr") * 10.0
    A = sp.csr_matrix(A)
    b = rng.standard_normal(n)

    try:
        with quiet_console():
            x = np.asarray(solve(A, b), dtype=float).ravel()
    except Exception as e:
        die("The linear solver (%s) raised on a test system: %s" % (name, e),
            "This usually means a package version changed underneath Diatom. "
            + MISSING_HINT)

    if x.shape != (n,) or not np.all(np.isfinite(x)):
        die("The linear solver (%s) returned a malformed result." % name,
            MISSING_HINT)
    residual = float(np.linalg.norm(A @ x - b) / np.linalg.norm(b))
    if not np.isfinite(residual) or residual > 1e-6:
        die("The linear solver (%s) returned a WRONG answer: relative "
            "residual %.3g, expected under 1e-6." % (name, residual),
            "Solves would appear to succeed while producing structures that "
            "are not actually optimal. Re-running install.sh is safe; if it "
            "persists, the PyTorch version may be incompatible.")
    ok("linear solver is accurate (%s, residual %.1e)" % (name, residual))


def check_load_direction():
    """Prove a load pushes in the direction it was given.

    Every other check here would pass with the world x and y force
    components swapped: the solve converges, the residual is small, a mesh
    comes out. It is simply braced along the wrong axis - the single nastiest
    class of bug this project can have, because nothing in the output looks
    wrong. A release shipped with exactly that defect, so it is asserted now.

    The probe is a cantilever long in x with a SQUARE y-z cross-section.
    Physics fixes the ranking regardless of mesh or material: pushing along
    the beam's length is axial and far stiffer than bending it, and a square
    section bends identically about y and z. So
        compliance(x) << compliance(y) == compliance(z)
    Any axis permutation breaks one of those two relations.
    """
    import numpy as np
    import scipy.sparse as sp
    from scipy.sparse.linalg import spsolve
    from pytopo3d.utils.stiffness import lk_H8
    from pytopo3d.utils.assembly import build_edof, build_force_vector, build_supports

    nelx, nely, nelz = 12, 3, 3           # long in x, square in y-z
    nele = nelx * nely * nelz
    ndof = 3 * (nelx + 1) * (nely + 1) * (nelz + 1)
    KE = lk_H8(0.3)
    _, iK, jK = build_edof(nelx, nely, nelz)

    support = np.zeros((nely, nelx, nelz), dtype=bool); support[:, 0, :] = True
    tip = np.zeros((nely, nelx, nelz), dtype=bool); tip[:, -1, :] = True
    freedofs, _ = build_supports(nelx, nely, nelz, ndof, support)

    K = sp.coo_matrix((np.kron(np.ones(nele), KE.ravel()), (iK - 1, jK - 1)),
                      shape=(ndof, ndof)).tocsr()
    Kff = K[freedofs, :][:, freedofs]

    c = {}
    for comp, name in ((0, "x"), (1, "y"), (2, "z")):
        ff = np.zeros((nely, nelx, nelz, 3))
        ff[tip, comp] = 1.0 / int(tip.sum())
        F = build_force_vector(nelx, nely, nelz, ndof, ff)
        U = np.zeros(ndof)
        with quiet_console():
            U[freedofs] = spsolve(Kff, F[freedofs])
        c[name] = float(F @ U)

    if not all(np.isfinite(v) and v > 0 for v in c.values()):
        die("The load-direction check produced a non-physical compliance "
            "(x=%.4g y=%.4g z=%.4g)." % (c["x"], c["y"], c["z"]),
            MISSING_HINT)

    # Square section: bending about y and z must match to within 1%.
    if abs(c["y"] - c["z"]) / max(c["y"], c["z"]) > 0.01:
        die("Loads along y and z give different stiffness (%.4g vs %.4g) on a "
            "SQUARE cross-section, which is physically impossible."
            % (c["y"], c["z"]),
            "A world axis is mapped to the wrong grid axis, so solves are "
            "optimized for a load pointing somewhere other than where it was "
            "drawn. See build_force_vector's axis-convention note.")

    # Axial must be dramatically stiffer than bending; measured ~0.012 here.
    if c["x"] > 0.2 * min(c["y"], c["z"]):
        die("A load along the beam's LENGTH is not stiffer than bending it "
            "(axial %.4g vs bending %.4g)." % (c["x"], min(c["y"], c["z"])),
            "The world x force component is not reaching the x direction, so "
            "any model loaded sideways is braced along the wrong axis. See "
            "build_force_vector's axis-convention note.")

    ok("loads act along the axis they are given "
       "(axial/bending stiffness ratio %.3f)" % (c["x"] / c["z"]))


def check_solve():
    """Run a real optimization, not just the voxelizer.

    Voxelizing proves the geometry stack works; it says nothing about the
    part that does the actual work. Everything below is reached ONLY by a
    genuine solve: the monkey-patched PyTorch conjugate-gradient solver (an
    exception there kills a run outright, and torch's sparse API is the most
    likely thing to drift under a version bump), the filter build, the
    optimality-criteria update, both stopping rules, and marching cubes on
    the way out. Without this an installation can pass its self-test and
    still fail on the user's first real run - which is the single most
    annoying way for this to go wrong, because by then they blame the model.

    Kept tiny (160 elements, 825 DOF) so it costs a couple of seconds.
    """
    import numpy as np
    import topo_runner

    d = tempfile.mkdtemp(prefix="diatom_selftest_solve_")
    keep = os.environ.get("DIATOM_SELFTEST_KEEP")
    try:
        cfg_path = write_test_model(d, extra={
            "penal": 3.0,
            # exercises resolve_rmin's model-units path: 2 units / 1.0 cell
            "rmin_units": 2.0,
            "maxloop": 40,
            "tolx": 0.01,
            "iso_threshold": 0.5,
            "remove_islands": True,
        })
        try:
            with quiet_console(), open(os.devnull, "w") as devnull:
                stdout, sys.stdout = sys.stdout, devnull
                try:
                    topo_runner.main(cfg_path)
                finally:
                    sys.stdout = stdout
        except ModuleNotFoundError as e:
            die("The solver environment is missing the '%s' package."
                % (e.name or e), MISSING_HINT)
        except Exception as e:
            keep = True
            die("The optimizer failed to run: %s" % e,
                "Full log: %s" % os.path.join(d, "topo_runner.log"))

        status_path = os.path.join(d, "status.json")
        if not os.path.exists(status_path):
            keep = True
            die("The test solve produced no status file.",
                "Full log: %s" % os.path.join(d, "topo_runner.log"))
        with open(status_path) as f:
            status = json.load(f)
        if status.get("status") != "done":
            keep = True
            die("The test solve reported: %s"
                % status.get("error", "an unknown error"),
                "Full log: %s" % os.path.join(d, "topo_runner.log"))

        conv = status.get("convergence") or {}
        compliance = conv.get("final_compliance")
        if compliance is None or not np.isfinite(compliance) or compliance <= 0:
            keep = True
            die("The test solve returned a nonsensical compliance (%s), which "
                "means the linear solver is not working correctly."
                % compliance,
                "Full log: %s" % os.path.join(d, "topo_runner.log"))

        # A working optimizer separates material from void. A broken linear
        # solve typically leaves the field flat at volfrac instead.
        dens = np.load(os.path.join(d, "optimized_design.npy"))
        solid = float((dens >= 0.5).mean())
        if not 0.02 < solid < 0.95:
            keep = True
            die("The test solve produced an implausible design (%.1f%% solid "
                "at threshold) - the optimizer is not converging correctly."
                % (100 * solid),
                "Full log: %s" % os.path.join(d, "topo_runner.log"))

        stl = os.path.join(d, "optimized_design.stl")
        if not os.path.exists(stl) or os.path.getsize(stl) == 0:
            keep = True
            die("The test solve produced no result mesh - marching cubes or "
                "the STL export is not working.",
                "Full log: %s" % os.path.join(d, "topo_runner.log"))
    finally:
        if not keep:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    ok("test model solves end to end (%d iterations, %s, compliance %.4g)"
       % (conv.get("iterations", 0), conv.get("stop_reason", "?"), compliance))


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
    check_linear_solver()
    check_load_direction()
    check_solve()
    check_export()
    check_optional()
