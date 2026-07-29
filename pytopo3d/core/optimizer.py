"""
Main optimizer for 3-D topology optimization – fixed CSR scatter version
(24 April 2025).

Changes relative to the previous refactor
-----------------------------------------
* Keep the 576 × nele COO coordinates (with duplicates) **and** build a
  mapping `dup2uniq` → CSR.data so we can scatter-add each iteration.
* Still reuse the CSR structure – no allocation inside the loop.
* Compatible with the CG + Jacobi GPU solver provided in solver.py.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, Optional, Tuple, Union

import numpy as np
import scipy.sparse as sp

# NOTE: this module deliberately imports NO matplotlib. It used to pull in
# pyplot and display_3D without using either, which dragged the plotting
# stack (and whatever backend it picked) into every solve - including the
# headless subprocess Grasshopper launches, where topo_runner._plt() is the
# only thing that selects a safe backend, and it runs later.
from pytopo3d.core.compliance import element_compliance
from pytopo3d.utils.assembly import build_edof, build_force_vector, build_supports
from pytopo3d.utils.filter import HAS_CUPY, apply_filter, build_filter
from pytopo3d.utils.logger import get_logger
from pytopo3d.utils.oc_update import optimality_criteria_update
from pytopo3d.utils.solver import get_solver
from pytopo3d.utils.stiffness import lk_H8

logger = get_logger(__name__)

if HAS_CUPY:
    import cupy as cp
    import cupyx.scipy.sparse as cusp
    logger.info("CuPy is available for GPU acceleration")
else:
    # cp/cusp must exist as names even without CuPy — every use below is
    # gated on the `gpu` flag, which is False when HAS_CUPY is False.
    cp = None
    cusp = None


# ──────────────────────────────────────────────────────────────────────────
def _make_scatter_map(i_full, j_full, ndof):
    """Memory– and speed-optimised scatter map builder."""
    linear = i_full.astype(np.int64) * ndof + j_full        # 1-D key
    uniq_lin, dup2uniq = np.unique(linear, return_inverse=True)
    i_uniq = uniq_lin // ndof
    j_uniq = uniq_lin % ndof
    return i_uniq, j_uniq, dup2uniq


# ──────────────────────────────────────────────────────────────────────────
# Symmetry: the density grid is (nely, nelx, nelz), each axis ascending in
# physical coordinates, so flipping an array axis mirrors the design about
# the domain mid-plane perpendicular to that physical axis.
_SYM_AXIS = {"x": 1, "y": 0, "z": 2}


def _symmetry_axes(symmetry):
    """'xz' → array axes [1, 2]; unknown characters are ignored."""
    axes = []
    for ch in str(symmetry or "").lower():
        ax = _SYM_AXIS.get(ch)
        if ax is not None and ax not in axes:
            axes.append(ax)
    return axes


def _symmetrize(arr, axes, xp):
    """Average `arr` with its mirror across each axis (xp = np or cp)."""
    for ax in axes:
        arr = 0.5 * (arr + xp.flip(arr, axis=ax))
    return arr


# ──────────────────────────────────────────────────────────────────────────
def top3d(
    nelx: int,
    nely: int,
    nelz: int,
    volfrac: float,
    penal: float,
    rmin: float,
    disp_thres: float,
    obstacle_mask: Optional[np.ndarray] = None,
    force_field: Optional[np.ndarray] = None,
    support_mask: Optional[np.ndarray] = None,
    solid_mask: Optional[np.ndarray] = None,
    symmetry: Optional[str] = None,
    tolx: float = 0.01,
    maxloop: int = 2000,
    save_history: bool = False,
    history_frequency: int = 10,
    use_gpu: bool = False,
    iter_callback: Optional[Callable[[int, np.ndarray], None]] = None,
    stats: Optional[Dict[str, Any]] = None,
    tol_topology: float = 2e-4,
) -> Union[np.ndarray, Tuple[np.ndarray, Dict[str, Any]]]:
    """`stats`, when a dict is passed in, is filled with how the loop ended
    (iterations, final change, and which stopping rule fired) so callers can
    tell a settled design from a truncated one.

    Two stopping rules besides `maxloop`:

    * `tolx` - the classic SIMP criterion used by top88/top3d: stop when
      `change`, the LARGEST density move of any single element, falls below
      it.
    * `tol_topology` - the *overall topological alteration*,
      `sum_e |x_e^k - x_e^(k-1)| / sum_e x_e^k <= tau`, i.e. the fraction of
      the total material that moved this iteration.

    The second exists because the first scales badly with element count, a
    limitation documented in the SEMDOT paper (Fu, Rolfe, Chiu, Wang, Huang
    & Ghabraie, 2020, arXiv:2005.09233, sec. 2.5), which proposes exactly
    this global measure in its place with tau = 0.001. `change` is a MAX over
    every element, so on a fine grid a handful of cells flickering between
    iterations pins it far above `tolx` indefinitely while the rest of the
    design sits still - measured here on a 62,640-cell model, the geometry
    was settled by iteration 38 and `change` was still 0.05 at iteration 617.
    Summing instead of maxing makes the measure reflect whether the design as
    a whole is still moving.

    The same paper warns that the BESO-style objective-function criterion
    "may cause premature termination", which a windowed-compliance rule
    tried here confirmed empirically: it stopped a run 6x early and gave up
    3.7% stiffness. Hence a design-variable measure, not an objective one.

    THE MEASURE is the paper's; THE DEFAULT TOLERANCE is not. SEMDOT's
    tau = 0.001 is set for Heaviside-projected, near-binary designs, and
    plain-SIMP densities are smooth, so the same number lands much looser.
    Calibrated against a 700-iteration reference run of a real 26,400-cell
    model with every stopping rule disabled (compliance is a minimum, so
    higher = worse):

        tau     stops at   compliance   vs reference   iterations saved
        2e-3          55       4.9151         +4.38%                92%
        1e-3          92       4.8424         +2.84%                87%
        5e-4         144       4.7798         +1.51%                79%
        2e-4         261       4.7388         +0.64%                63%   <-
        1e-4         470       4.7199         +0.24%                33%
        2e-5       never

    2e-4 is the knee: tightening further costs ~80% more iterations to buy
    0.4 more percentage points. For reference, on that same model `change`
    was still 0.013 at iteration 697 - `tolx` alone would never have fired.

    Set `tol_topology=0` to disable it and get `tolx`-only behaviour.
    """
    # ─────────────────────── setup
    gpu = HAS_CUPY and use_gpu
    if use_gpu and not HAS_CUPY:
        logger.warning("GPU requested, but CuPy not found – falling back to CPU.")
    elif gpu:
        logger.info("Using GPU acceleration with CuPy.")

    E0, Emin, nu = 1.0, 1e-9, 0.3
    nele = nelx * nely * nelz
    ndof = 3 * (nelx + 1) * (nely + 1) * (nelz + 1)

    obstacle_mask = (
        np.zeros((nely, nelx, nelz), dtype=bool)
        if obstacle_mask is None
        else obstacle_mask
    )
    if solid_mask is not None:
        overlap = int((solid_mask & obstacle_mask).sum())
        if overlap:
            logger.warning(
                f"{overlap} elements are both solid and obstacle — treating as solid."
            )
            obstacle_mask = obstacle_mask & ~solid_mask
        logger.info(f"solid (always-material) elements: {int(solid_mask.sum())}")
    # Solid elements are frozen at density 1 and, like obstacles, are not part
    # of the design domain: volfrac applies to the remaining designable region.
    design_nele = nele - obstacle_mask.sum()
    if solid_mask is not None:
        design_nele -= solid_mask.sum()
    logger.debug(f"design elements: {design_nele}/{nele}")

    # Symmetry constraint: mirror-average the design about domain mid-planes.
    # Masks are re-applied after each averaging, so an asymmetric domain/void/
    # solid region wins over the symmetry request — warn so that's not silent.
    sym_axes = _symmetry_axes(symmetry)
    if sym_axes:
        axis_names = {v: k.upper() for k, v in _SYM_AXIS.items()}
        planes = ", ".join(axis_names[ax] for ax in sym_axes)
        logger.info(f"symmetry enforced about mid-plane(s) perpendicular to: {planes}")
        for ax in sym_axes:
            masks_ok = np.array_equal(obstacle_mask, np.flip(obstacle_mask, axis=ax))
            if masks_ok and solid_mask is not None:
                masks_ok = np.array_equal(solid_mask, np.flip(solid_mask, axis=ax))
            if not masks_ok:
                logger.warning(
                    f"{axis_names[ax]}-symmetry requested, but the domain/void/"
                    f"solid regions are not symmetric about that plane - the "
                    f"result will only be as symmetric as those regions allow."
                )

    # History dict
    history = (
        {"density_history": [], "iteration_history": [], "compliance_history": []}
        if save_history
        else None
    )

    # Force / supports
    F = build_force_vector(nelx, nely, nelz, ndof, force_field)
    freedofs0, _ = build_supports(nelx, nely, nelz, ndof, support_mask)

    # Element stiffness
    KE = lk_H8(nu)
    edofMat, iK, jK = build_edof(nelx, nely, nelz)
    iK0, jK0 = iK - 1, jK - 1

    # Solver
    solver_func, solver_name = get_solver(use_gpu)
    logger.info(f"Linear solver: {solver_name}")

    # GPU transfers
    if gpu:
        KE_gpu = cp.asarray(KE)
        iK0_gpu, jK0_gpu = cp.asarray(iK0), cp.asarray(jK0)
        F_gpu = cp.asarray(F)
        freedofs0_gpu = cp.asarray(freedofs0)
        obstacle_gpu = cp.asarray(obstacle_mask)
        solid_gpu = None if solid_mask is None else cp.asarray(solid_mask)
        U_gpu = cp.zeros(ndof)

    # Filter
    H, Hs = build_filter(nelx, nely, nelz, rmin)
    if gpu:
        H_gpu = cusp.csr_matrix(
            (cp.asarray(H.data), cp.asarray(H.indices), cp.asarray(H.indptr)),
            shape=H.shape,
        )
        Hs_gpu = cp.asarray(Hs)

    # Initial design
    if gpu:
        x_gpu = cp.full((nely, nelx, nelz), volfrac)
        x_gpu[obstacle_gpu] = 0.0
        if solid_gpu is not None:
            x_gpu[solid_gpu] = 1.0
        xPhys_gpu = apply_filter(H_gpu, x_gpu, Hs_gpu, x_gpu.shape, use_gpu=True)
        xPhys_gpu[obstacle_gpu] = 0.0
        if solid_gpu is not None:
            xPhys_gpu[solid_gpu] = 1.0
    else:
        x = np.full((nely, nelx, nelz), volfrac)
        x[obstacle_mask] = 0.0
        if solid_mask is not None:
            x[solid_mask] = 1.0
        xPhys = (H * x.ravel(order="F") / Hs).reshape((nely, nelx, nelz), order="F")
        xPhys[obstacle_mask] = 0.0
        if solid_mask is not None:
            xPhys[solid_mask] = 1.0

    # ─────────────────────── sparsity pattern + scatter map
    logger.debug("Building global stiffness pattern & scatter map")
    i_unique, j_unique, dup2uniq = _make_scatter_map(iK0, jK0, ndof)

    if gpu:
        dup2uniq_gpu = cp.asarray(dup2uniq)
        K_gpu = cusp.csr_matrix(
            (cp.zeros(len(i_unique)), (cp.asarray(i_unique), cp.asarray(j_unique))),
            shape=(ndof, ndof),
        )
    else:
        K = sp.csr_matrix((np.zeros(len(i_unique)), (i_unique, j_unique)), shape=(ndof, ndof))

    # ─────────────────────── main loop
    loop, change, c_prev = 0, 1.0, np.inf
    # previous physical densities, for the topological-alteration measure
    xPhys_prev = None
    topo_change = 1.0
    stop_reason = None      # set only when the topology rule breaks the loop
    if save_history:
        history_frequency = max(history_frequency, 1)
        if gpu:
            history["density_history"].append(cp.asnumpy(xPhys_gpu))
        else:
            history["density_history"].append(xPhys.copy())
        history["iteration_history"].append(0)
        history["compliance_history"].append(0.0)

    while change > tolx and loop < maxloop:
        loop += 1
        t0 = time.time()

        # ================================================= GPU
        if gpu:
            # Element-wise stiffness coefficients
            stiff_gpu = Emin + (xPhys_gpu.ravel(order="F") ** penal) * (E0 - Emin)
            elem_vals_gpu = cp.kron(stiff_gpu, KE_gpu.ravel())  # 576×nele

            # Scatter-add into CSR.data
            K_gpu.data.fill(0.0)
            cp.add.at(K_gpu.data, dup2uniq_gpu, elem_vals_gpu)

            # Solve
            Kff_gpu = K_gpu[freedofs0_gpu, :][:, freedofs0_gpu]
            Uf_gpu = solver_func(Kff_gpu, F_gpu[freedofs0_gpu])
            U_gpu.fill(0)
            U_gpu[freedofs0_gpu] = Uf_gpu

            # Compliance & sensitivities
            ce_flat_gpu = element_compliance(U_gpu, cp.asarray(edofMat), KE_gpu)
            ce_gpu = ce_flat_gpu.reshape(nely, nelx, nelz, order="F")
            c = cp.sum((Emin + xPhys_gpu ** penal * (E0 - Emin)) * ce_gpu).item()

            dc_gpu = -penal * (E0 - Emin) * xPhys_gpu ** (penal - 1) * ce_gpu
            dv_gpu = cp.ones_like(xPhys_gpu)

            dc_gpu = apply_filter(H_gpu, dc_gpu, Hs_gpu, xPhys_gpu.shape, use_gpu=True)
            dv_gpu = apply_filter(H_gpu, dv_gpu, Hs_gpu, xPhys_gpu.shape, use_gpu=True)
            dc_gpu[obstacle_gpu] = dv_gpu[obstacle_gpu] = 0.0
            if solid_gpu is not None:
                dc_gpu[solid_gpu] = dv_gpu[solid_gpu] = 0.0
            if sym_axes:
                dc_gpu = _symmetrize(dc_gpu, sym_axes, cp)
                dv_gpu = _symmetrize(dv_gpu, sym_axes, cp)
            dv_gpu += 1e-9

            xnew_gpu, change = optimality_criteria_update(
                x_gpu,
                dc_gpu,
                dv_gpu,
                volfrac,
                H_gpu,
                Hs_gpu,
                nele,
                obstacle_gpu,
                design_nele,
                use_gpu=True,
                solid_mask=solid_gpu,
            )
            if sym_axes:
                xnew_gpu = _symmetrize(xnew_gpu, sym_axes, cp)
            xnew_gpu[obstacle_gpu] = 0.0
            if solid_gpu is not None:
                xnew_gpu[solid_gpu] = 1.0
            xPhys_gpu = apply_filter(H_gpu, xnew_gpu, Hs_gpu, xnew_gpu.shape, use_gpu=True)
            xPhys_gpu[obstacle_gpu] = 0.0
            if solid_gpu is not None:
                xPhys_gpu[solid_gpu] = 1.0
                current_vol = cp.mean(xPhys_gpu[~obstacle_gpu & ~solid_gpu]).item()
            else:
                current_vol = cp.mean(xPhys_gpu[~obstacle_gpu]).item()
            x_gpu = xnew_gpu

        # ================================================= CPU
        else:
            stiff = Emin + (xPhys.ravel(order="F") ** penal) * (E0 - Emin)
            elem_vals = np.kron(stiff, KE.ravel())
            K.data[:] = 0.0
            np.add.at(K.data, dup2uniq, elem_vals)

            Kff = K[freedofs0, :][:, freedofs0]
            Uf = solver_func(Kff, F[freedofs0])
            U = np.zeros(ndof)
            U[freedofs0] = Uf

            ce_flat = element_compliance(U, edofMat, KE)
            ce = ce_flat.reshape(nely, nelx, nelz, order="F")
            c = ((Emin + xPhys ** penal * (E0 - Emin)) * ce).sum()

            dc = -penal * (E0 - Emin) * xPhys ** (penal - 1) * ce
            dv = np.ones_like(xPhys)
            dc = (H * (dc.ravel(order="F") / Hs)).reshape((nely, nelx, nelz), order="F")
            dv = (H * (dv.ravel(order="F") / Hs)).reshape((nely, nelx, nelz), order="F")
            dc[obstacle_mask] = dv[obstacle_mask] = 0.0
            if solid_mask is not None:
                dc[solid_mask] = dv[solid_mask] = 0.0
            if sym_axes:
                dc = _symmetrize(dc, sym_axes, np)
                dv = _symmetrize(dv, sym_axes, np)
            dv += 1e-9

            xnew, change = optimality_criteria_update(
                x,
                dc,
                dv,
                volfrac,
                H,
                Hs,
                nele,
                obstacle_mask,
                design_nele,
                use_gpu=False,
                solid_mask=solid_mask,
            )
            if sym_axes:
                xnew = _symmetrize(xnew, sym_axes, np)
            xnew[obstacle_mask] = 0.0
            if solid_mask is not None:
                xnew[solid_mask] = 1.0
            xPhys = (H * xnew.ravel(order="F") / Hs).reshape((nely, nelx, nelz), order="F")
            xPhys[obstacle_mask] = 0.0
            if solid_mask is not None:
                xPhys[solid_mask] = 1.0
                current_vol = xPhys[~obstacle_mask & ~solid_mask].mean()
            else:
                current_vol = xPhys[~obstacle_mask].mean()
            x = xnew

        # ---------------------------- overall topological alteration
        # sum_e |x_e^k - x_e^(k-1)| / sum_e x_e^k  - the share of the total
        # material that shifted this iteration. Measured on xPhys, the
        # filtered field the exported geometry is actually thresholded from.
        xp = cp if gpu else np
        xPhys_now = xPhys_gpu if gpu else xPhys
        if xPhys_prev is not None:
            denom = float(xp.sum(xPhys_now))
            topo_change = (float(xp.sum(xp.abs(xPhys_now - xPhys_prev))) / denom
                           if denom > 0.0 else 0.0)
        xPhys_prev = xPhys_now.copy()

        # ------------------------------------------------ logging / history
        c_delta, c_prev = c - c_prev, c
        iter_t = time.time() - t0

        if save_history and (
            loop % history_frequency == 0 or change <= tolx or loop == maxloop
        ):
            history["density_history"].append(
                cp.asnumpy(xPhys_gpu) if gpu else xPhys.copy()
            )
            history["iteration_history"].append(loop)
            history["compliance_history"].append(c)

        logger.info(
            f"Iter {loop:4d}: Obj={c:9.4f}, ΔObj={c_delta:9.4f}, "
            f"Vol={current_vol:6.3f}, change={change:6.3f}, "
            f"dTopo={topo_change:7.5f}, time={iter_t:5.2f}s"
        )

        if iter_callback is not None:
            # a broken callback (e.g. preview export) must never kill a solve
            try:
                iter_callback(loop, cp.asnumpy(xPhys_gpu) if gpu else xPhys)
            except Exception:
                logger.exception("iter_callback failed - continuing")

        # Checked LAST, so the iteration that triggers it is fully logged and
        # handed to the callback before the loop breaks. Skips loop 1, which
        # has no previous field to compare against.
        if tol_topology > 0.0 and loop > 1 and topo_change <= tol_topology:
            stop_reason = "topology"
            logger.info(
                f"Topology settled: {topo_change:.5f} of the material moved "
                f"this iteration (<= {tol_topology}) - stopping."
            )
            break

    # ─────────────────────── final output
    if stop_reason is None:
        stop_reason = "tolx" if change <= tolx else "maxloop"
    if stats is not None:
        stats.update({
            "iterations": loop,
            "maxloop": maxloop,
            "final_change": float(change),
            "tolx": float(tolx),
            "stop_reason": stop_reason,
            "final_topology_change": float(topo_change),
            "tol_topology": float(tol_topology),
            # tolx and topology both mean "this design is settled"; maxloop
            # means "this is wherever it happened to be when the budget ran
            # out", which is a materially different thing to hand a user
            "converged": stop_reason in ("tolx", "topology"),
            "final_compliance": float(c_prev) if np.isfinite(c_prev) else None,
        })
    final_xPhys = cp.asnumpy(xPhys_gpu) if gpu else xPhys
    if save_history:
        return final_xPhys, history
    return final_xPhys