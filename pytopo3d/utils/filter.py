"""
Filter utilities for 3D topology optimization.

This module contains functions for building spatial density filters.
"""

from typing import Tuple, Union

import numpy as np
import scipy.sparse as sp
from scipy.spatial import cKDTree  # Import cKDTree

# Constants
FLOAT_EPSILON = 1e-9  # Small epsilon for robust float comparisons
DIST_EPSILON = 1e-12  # Small epsilon to avoid sqrt of zero

# Check if CuPy is available for GPU acceleration
try:
    import cupy as cp
    import cupyx.scipy.sparse as cusp

    HAS_CUPY = True
except ImportError:
    HAS_CUPY = False
    cp = None
    cusp = None


def build_filter(
    nelx: int, nely: int, nelz: int, rmin: float
) -> Tuple[sp.csr_matrix, np.ndarray]:
    """
    Build the density filter matrix (linear "cone" weights rmin - dist on the
    integer element lattice, as in the original top3d).

    The element ordering MUST match the optimizer's F-order ravel of the
    (nely, nelx, nelz) density array: e = iy + ix*nely + iz*nely*nelx
    (y fastest, then x, then z). An earlier version built the KD-tree
    centers z-fastest, which silently dropped most neighbor pairs whenever
    nely != nelz - the filter degenerated to (nearly) an identity and rmin
    had almost no effect on the result.

    Parameters
    ----------
    nelx, nely, nelz : int
        Number of elements in x, y, z directions.
    rmin : float
        Filter radius in elements. Values <= 1 yield an identity filter
        (each element only sees itself).

    Returns
    -------
    tuple
        (H, Hs) - filter matrix (CSR format) and row sums for normalization.
    """
    nele = nelx * nely * nelz
    diag_idx = np.arange(nele)

    if rmin <= FLOAT_EPSILON:
        # Degenerate radius: identity filter (original code produced an
        # all-zero H here, which zeroed the whole design after normalizing).
        H = sp.identity(nele, format="csr")
        return H, np.ones(nele)

    # Element centers on the integer lattice, in optimizer element order
    # (y fastest): meshgrid gives shape (nely, nelx, nelz), F-ravel matches
    # the density array's ravel(order="F").
    iy, ix, iz = np.meshgrid(
        np.arange(nely), np.arange(nelx), np.arange(nelz), indexing="ij"
    )
    centers = np.column_stack((
        ix.ravel(order="F"),
        iy.ravel(order="F"),
        iz.ravel(order="F"),
    )).astype(np.float64)

    # All element pairs closer than rmin (query_pairs returns each pair
    # once with i < j; distances equal to rmin get weight 0 and are cut).
    tree = cKDTree(centers)
    pairs = tree.query_pairs(rmin, output_type="ndarray")
    if len(pairs):
        dist = np.linalg.norm(centers[pairs[:, 0]] - centers[pairs[:, 1]], axis=1)
        weights = rmin - dist
        keep = weights > FLOAT_EPSILON
        pi, pj, weights = pairs[keep, 0], pairs[keep, 1], weights[keep]
    else:
        pi = pj = np.empty(0, dtype=np.intp)
        weights = np.empty(0)

    # Symmetric off-diagonal entries + self-weight rmin on the diagonal.
    rows = np.concatenate([pi, pj, diag_idx])
    cols = np.concatenate([pj, pi, diag_idx])
    vals = np.concatenate([weights, weights, np.full(nele, rmin)])
    H = sp.coo_matrix((vals, (rows, cols)), shape=(nele, nele)).tocsr()

    Hs = np.array(H.sum(axis=1)).flatten()
    Hs[Hs == 0] = 1.0

    return H, Hs


def apply_filter(
    H: Union[sp.csr_matrix, "cusp.csr_matrix"],
    x: Union[np.ndarray, "cp.ndarray"],
    Hs: Union[np.ndarray, "cp.ndarray"],
    shape: Tuple[int, int, int],
    use_gpu: bool = False,
) -> Union[np.ndarray, "cp.ndarray"]:
    """
    Apply density filter to an array (either on CPU or GPU).

    Parameters
    ----------
    H : scipy.sparse.csr_matrix or cupyx.scipy.sparse.csr_matrix
        Filter matrix
    x : ndarray or cupy.ndarray
        Density array to filter (3D array)
    Hs : ndarray or cupy.ndarray
        Row sums for normalization
    shape : tuple(int, int, int)
        Shape of the 3D array (nely, nelx, nelz)
    use_gpu : bool
        Whether to use GPU acceleration if available

    Returns
    -------
    ndarray or cupy.ndarray
        Filtered density array with the same shape as input, returns same type as input
    """
    nely, nelx, nelz = shape
    
    # Check if inputs are already on GPU
    # HAS_CUPY must be checked first: when CuPy is not installed, cp/cusp
    # are None and the isinstance checks below would fail.
    input_on_gpu = HAS_CUPY and (
        isinstance(x, cp.ndarray) or 
        isinstance(H, cusp.csr_matrix) or 
        isinstance(Hs, cp.ndarray)
    )
    
    # Determine whether to use GPU based on inputs and use_gpu flag
    use_gpu_for_calc = (use_gpu and HAS_CUPY) or input_on_gpu
    
    if use_gpu_for_calc:
        # Transfer data to GPU if not already there
        if not isinstance(H, cusp.csr_matrix):
            H_gpu = cusp.csr_matrix((cp.asarray(H.data), 
                                    cp.asarray(H.indices), 
                                    cp.asarray(H.indptr)),
                                   shape=H.shape)
        else:
            H_gpu = H
            
        if not isinstance(x, cp.ndarray):
            x_flat_gpu = cp.asarray(x.ravel(order='F'))
        else:
            x_flat_gpu = x.ravel(order='F')
            
        if not isinstance(Hs, cp.ndarray):
            Hs_gpu = cp.asarray(Hs)
        else:
            Hs_gpu = Hs
        
        # Perform filtering on GPU
        filtered_flat_gpu = H_gpu @ x_flat_gpu / Hs_gpu
        
        # Only return to CPU if input was from CPU and we're not enforcing GPU output
        should_return_to_cpu = not isinstance(x, cp.ndarray) and not use_gpu
        
        if should_return_to_cpu:
            filtered_flat = cp.asnumpy(filtered_flat_gpu)
            filtered = filtered_flat.reshape(shape, order='F')
            return filtered
        else:
            # Keep on GPU
            filtered_gpu = filtered_flat_gpu.reshape(shape, order='F')
            return filtered_gpu
    else:
        # CPU version
        if HAS_CUPY and isinstance(x, cp.ndarray):
            x_flat = cp.asnumpy(x).ravel(order='F')
        else:
            x_flat = x.ravel(order='F')
            
        filtered_flat = H @ x_flat / Hs
        filtered = filtered_flat.reshape(shape, order='F')
        return filtered


# -------- Original Slow Implementation (for reference) --------
# def build_filter_slow(nelx, nely, nelz, rmin):
#     nele = nelx * nely * nelz
#     rminCeil = int(np.ceil(rmin))
#     iH_list = []
#     jH_list = []
#     sH_list = []
#     for k1 in range(1, nelz + 1):
#         for i1 in range(1, nelx + 1):
#             for j1 in range(1, nely + 1):
#                 e1 = (k1 - 1) * nelx * nely + (i1 - 1) * nely + (j1 - 1)
#                 for k2 in range(
#                     max(k1 - rminCeil + 1, 1), min(k1 + rminCeil - 1, nelz) + 1
#                 ):
#                     for i2 in range(
#                         max(i1 - rminCeil + 1, 1), min(i1 + rminCeil - 1, nelx) + 1
#                     ):
#                         for j2 in range(
#                             max(j1 - rminCeil + 1, 1), min(j1 + rminCeil - 1, nely) + 1
#                         ):
#                             e2 = (k2 - 1) * nelx * nely + (i2 - 1) * nely + (j2 - 1)
#                             dist = np.sqrt(
#                                 (i1 - i2) ** 2 + (j1 - j2) ** 2 + (k1 - k2) ** 2
#                             )
#                             val = rmin - dist
#                             if val > 0.0:
#                                 iH_list.append(e1)
#                                 jH_list.append(e2)
#                                 sH_list.append(val)
#     iH_arr = np.array(iH_list, dtype=int)
#     jH_arr = np.array(jH_list, dtype=int)
#     sH_arr = np.array(sH_list, dtype=float)
#     H = sp.coo_matrix((sH_arr, (iH_arr, jH_arr)), shape=(nele, nele)).tocsr()
#     Hs = np.array(H.sum(axis=1)).flatten()
#     return H, Hs
