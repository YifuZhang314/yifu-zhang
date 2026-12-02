"""Compare CSSP methods locally on a dense NumPy .npy or SciPy CSR/CSC .npz file.

Examples:
  python compare_matrix.py matrix.npy --rank 15 --methods cpqr randlu
  python compare_matrix.py sparse_matrix.npz --rank 15 --json

Install NumPy and SciPy. Install dppy==0.3.3 for the ARP method.
Keep algorithms.py, matrix_utils.py and scoring.py beside this script.
"""

import argparse
import json
import math
import sys
from importlib.util import find_spec
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from zipfile import BadZipFile

import numpy as np
from scipy import linalg, sparse
from scipy.linalg.blas import dnrm2

from algorithms import _lu_pivots, select_columns
from matrix_utils import prepare_values, relative_projection_error


DENSE_METHODS = ("uniform", "cpqr", "rpqr", "randlu", "arp", "osinsky")
SPARSE_METHODS = ("uniform", "randlu", "colnorm")
LABELS = {"uniform": "Uniform sampling", "cpqr": "CPQR", "rpqr": "RPQR",
          "randlu": "RandLUPP", "arp": "ARP", "osinsky": "Osinsky",
          "colnorm": "Largest column norms"}
WORK_BYTES = 16 * 1024**2


def load_matrix(path):
    if path.suffix.lower() == ".npy":
        value = np.load(path, allow_pickle=False, mmap_mode="r")
        if value.ndim != 2 or min(value.shape) == 0:
            raise ValueError("Expected a nonempty two-dimensional array.")
        return prepare_values(value), "dense"
    if path.suffix.lower() != ".npz":
        raise ValueError("Use a dense NumPy .npy file or SciPy CSR/CSC .npz file.")
    value = sparse.load_npz(path)
    if value.format not in ("csr", "csc") or value.ndim != 2 or min(value.shape) == 0:
        raise ValueError("The .npz must contain a nonempty 2-D SciPy CSR or CSC matrix.")
    value.check_format(full_check=True)
    storage = value.format
    # Normalize stored values before converting format or summing duplicate coordinates.
    value.data = prepare_values(value.data)
    matrix = value.tocsc(copy=False)
    matrix.sum_duplicates()
    matrix.eliminate_zeros()
    if not np.isfinite(matrix.data).all():
        raise ValueError("Summing duplicate sparse entries exceeded float64 range.")
    return matrix, storage


def vector_norm(values):
    return float(dnrm2(values)) if values.size else 0.0


def sparse_select(A, r, method, rng):
    m, n = A.shape
    if method == "uniform":
        return rng.choice(n, r, replace=False)
    if method == "colnorm":
        norms = np.zeros(n)
        for j in np.flatnonzero(np.diff(A.indptr)):
            norms[j] = vector_norm(A.data[A.indptr[j]:A.indptr[j + 1]])
        return np.argsort(-norms, kind="stable")[:r]
    # Draw complete successive sketch rows. Changing the block width preserves
    # the sequence of Gaussian variates used by the dense implementation.
    batch = max(1, WORK_BYTES // (8 * (m + n)))
    panel = np.empty((n, r), dtype=np.float64, order="F")
    transpose = A.T
    for start in range(0, r, batch):
        end = min(r, start + batch)
        G = rng.standard_normal((end - start, m))
        panel[:, start:end] = transpose @ G.T
    return _lu_pivots(panel)


def all_columns_error(A, norm):
    """Tail discarded by the original SVD cutoff when every column was chosen."""
    m, n = A.shape
    if n == 1:
        return float(m * np.finfo(float).eps >= 1)
    active, row_numbers = np.unique(A.indices, return_inverse=True)
    compressed = sparse.csc_matrix((A.data, row_numbers, A.indptr), shape=(len(active), n))
    rows = compressed.tocsr()
    # Stream the occupied rows into a triangular factor. Empty rows contribute
    # no energy but the original number of rows still determines the rank cutoff.
    batch = max(1, min(rows.shape[0] // 2, WORK_BYTES // (8 * n)))
    R = np.empty((0, n))
    for start in range(0, rows.shape[0], batch):
        block = rows[start:start + batch].toarray()
        R = linalg.qr(np.vstack((R, block)), mode="r", check_finite=False)[0][:n]
    singular = linalg.svdvals(R, check_finite=False)
    cutoff = max(m, n) * np.finfo(float).eps * singular[0]
    return vector_norm(singular[singular <= cutoff]) / norm


def sparse_error(A, pivots, norm):
    if norm == 0:
        return 0.0
    m, n = A.shape
    if len(pivots) == n:
        return all_columns_error(A, norm)
    columns = A[:, pivots]
    active = np.unique(columns.indices)
    if active.size == 0:
        return 1.0
    # The selected column space vanishes on rows outside its support. The
    # original m, not the compressed row count, sets the numerical rank cutoff.
    row_numbers = np.searchsorted(active, columns.indices)
    C = sparse.csc_matrix((columns.data, row_numbers, columns.indptr),
                          shape=(active.size, len(pivots))).toarray()
    largest = max(abs(float(C.min())), abs(float(C.max())))
    exponent = math.frexp(largest)[1]
    if exponent < -450 or exponent > 450:
        C = np.ldexp(C, -exponent)
    U, singular, _ = linalg.svd(C, full_matrices=False, check_finite=False)
    cutoff = max(m, len(pivots)) * np.finfo(float).eps * singular[0]
    Q = np.ascontiguousarray(U[:, singular > cutoff])
    del C, U
    error = 0.0
    inside = A
    if active.size < m:
        # Compress support by stored entries, including in matrices whose row
        # dimension is much larger than nnz. Fancy row slicing of CSC can
        # otherwise allocate an integer array the length of that dimension.
        positions = np.searchsorted(active, A.indices)
        np.minimum(positions, active.size - 1, out=positions)
        within = active[positions] == A.indices
        counts = np.empty(A.nnz + 1, dtype=A.indptr.dtype)
        counts[0] = 0
        np.cumsum(within, out=counts[1:])
        inside = sparse.csc_matrix((A.data[within], positions[within], counts[A.indptr]),
                                   shape=(active.size, n))
        del positions, counts
        for start in range(0, A.nnz, 262144):
            end = start + 262144
            outside = A.data[start:end][~within[start:end]]
            error = math.hypot(error, vector_norm(outside))
        del within
    nonempty = np.flatnonzero(np.diff(inside.indptr))
    batch = max(1, min(256, n // 2, WORK_BYTES // (24 * active.size)))
    for start in range(0, nonempty.size, batch):
        block = inside[:, nonempty[start:start + batch]]
        coefficients = block.T @ Q
        captured_sq = np.einsum("ij,ij->i", coefficients, coefficients)
        original_sq = np.asarray(block.multiply(block).sum(axis=0)).ravel()
        remaining_sq = original_sq - captured_sq
        # Subtract energies only when the residual is well separated from
        # zero. Direct subtraction in the other columns preserves small errors.
        direct = remaining_sq <= 0.1 * original_sq
        error = math.hypot(error, math.sqrt(float(remaining_sq[~direct].sum())))
        if np.any(direct):
            residual = block[:, direct].toarray()
            residual -= Q @ coefficients[direct].T
            error = math.hypot(error, vector_norm(residual.ravel(order="K")))
    return min(1.0, error / norm)


def compare(A, storage, r, methods, seed, repeats):
    is_sparse = sparse.issparse(A)
    if not 1 <= r <= min(A.shape):
        raise ValueError(f"Rank must be between 1 and {min(A.shape)} for this matrix.")
    if repeats < 1 or seed < 0:
        raise ValueError("Repeats must be positive and the seed nonnegative.")
    supported = SPARSE_METHODS if is_sparse else DENSE_METHODS
    defaults = methods is None
    methods = list(supported if defaults else dict.fromkeys(methods))
    unsupported = [name for name in methods if name not in supported]
    if unsupported:
        raise ValueError(f"{', '.join(unsupported)} unavailable for {storage} input. "
                         f"Choose from: {', '.join(supported)}.")
    skipped = {}
    if "arp" in methods and find_spec("dppy") is None:
        message = "Install dppy==0.3.3 to run ARP."
        if not defaults:
            raise ValueError(message)
        methods.remove("arp")
        skipped["arp"] = message
    norm = vector_norm(A.data) if is_sparse else None
    selector = sparse_select if is_sparse else select_columns
    results = []
    for method in methods:
        pivots = np.asarray(selector(A, r, method, np.random.default_rng(seed)))
        if (pivots.shape != (r,) or pivots.dtype.kind not in "iu" or
                np.unique(pivots).size != r or np.any(pivots < 0) or np.any(pivots >= A.shape[1])):
            raise ValueError(f"{method} did not return {r} distinct valid pivots.")
        samples = []
        for _ in range(repeats):
            rng = np.random.default_rng(seed)
            start = perf_counter_ns()
            measured = selector(A, r, method, rng)
            samples.append((perf_counter_ns() - start) / 1e6)
            if not np.array_equal(measured, pivots):
                raise ValueError(f"{method} produced different pivots with the same seed.")
        error = (sparse_error(A, pivots, norm) if is_sparse
                 else relative_projection_error(A, pivots))
        if not np.isfinite(error):
            raise ValueError(f"Projection error for {method} could not be resolved in float64.")
        results.append({"method": method, "selection_ms": median(samples),
                        "relative_error": float(error), "pivots": pivots.tolist()})
    return {"shape": list(A.shape), "storage": storage, "rank": r, "seed": seed,
            "repeats": repeats, "skipped": skipped, "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Timing is the median of complete selection calls after one warm-up, using
the same seed for each call. Matrix preparation and projection scoring are
outside the timer. Relative error is a fraction in JSON, with 0 defined for
the zero matrix. NumPy memory-maps native dense float64 C-order .npy input
when possible. Dense factorizations can allocate full-matrix workspaces.

The sparse path keeps CSR/CSC data sparse. RandLUPP needs a dense n-by-r
sketch and at least one Gaussian row of length m. Scoring uses a dense basis
on the rows touched by the r selected columns (up to m-by-r) and streams
the other columns in blocks. Selecting all n columns uses O(n^2) QR workspace.
Use a modest rank for large matrices. Timings reflect your machine and BLAS.""")
    parser.add_argument("matrix", type=Path, help="dense .npy or SciPy sparse CSR/CSC .npz")
    parser.add_argument("--rank", "-r", type=int, help="column budget (default: 15, or the smaller matrix dimension)")
    parser.add_argument("--methods", nargs="+", metavar="METHOD",
                        help="dense: " + " ".join(DENSE_METHODS) + "; sparse: " + " ".join(SPARSE_METHODS))
    parser.add_argument("--seed", type=int, default=20261130)
    parser.add_argument("--repeats", type=int, default=3, help="number of timed calls per method (default: 3)")
    parser.add_argument("--json", action="store_true", help="write machine-readable results to stdout")
    args = parser.parse_args()
    try:
        A, storage = load_matrix(args.matrix)
        r = min(15, *A.shape) if args.rank is None else args.rank
        report = compare(A, storage, r, args.methods, args.seed, args.repeats)
    except (ValueError, TypeError, OSError, BadZipFile, EOFError, MemoryError,
            ImportError, np.linalg.LinAlgError) as exc:
        parser.exit(2, f"compare_matrix: {exc or type(exc).__name__}\n")
    if args.json:
        print(json.dumps(report, allow_nan=False))
        return
    print(f"{A.shape[0]} × {A.shape[1]} {storage} matrix, rank {r}, seed {args.seed}.")
    print(f"Median of {args.repeats} timed calls after one warm-up; pivots are zero-based.")
    for row in report["results"]:
        print(f"{LABELS[row['method']]}  {row['selection_ms']:.5g} ms  "
              f"{100 * row['relative_error']:.6g}% relative error  pivots {row['pivots']}")
    for name, reason in report["skipped"].items():
        print(f"Skipped {name}: {reason}", file=sys.stderr)


if __name__ == "__main__":
    main()
