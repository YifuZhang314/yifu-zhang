"""Six column selectors used in the interactive CSSP post.

Requires NumPy and SciPy. ARP additionally uses dppy==0.3.3. All inputs are finite, dense, real matrices. Pass
the dense representation of a sparse example to reproduce the site's timings.
The return value always contains zero-based column indices in selection order.

    rng = np.random.default_rng(7)
    J = select_columns(A, 8, "cpqr", rng)
    C = A[:, J]
"""

import operator
from time import perf_counter_ns

import numpy as np
from scipy import linalg
from scipy.linalg.blas import dgemv, dger
from scipy.linalg.interpolative import interp_decomp
from scipy.linalg.lapack import dgetrf


def _lu_pivots(panel):
    """Apply partial row pivoting to an n-by-r panel and unpack the swaps."""
    if not np.isfinite(panel).all():
        raise ValueError("The pivot panel must be finite")
    _, swaps, info = dgetrf(np.array(panel, dtype=float, order="F", copy=True),
                            overwrite_a=True)
    if info < 0:
        raise ValueError(f"LAPACK rejected pivot panel argument {-info}")
    # A positive info is an exact zero pivot. GETRF still finishes the panel
    # and supplies a full swap history, including the tie at the zero pivot.
    order = np.arange(panel.shape[0])
    for i, j in enumerate(swaps):
        order[i], order[j] = order[j], order[i]
    return order[:panel.shape[1]].copy()


def _reflect_pivot(panel, j):
    """Carry a nonzero pivot column onto the first coordinate in place."""
    v = panel[:, j].copy()
    v /= linalg.norm(v, check_finite=False)
    v[0] += np.copysign(1.0, v[0])
    panel -= np.outer(v, (2.0 / (v @ v)) * (v @ panel))
    panel[1:, j] = 0.0


def _pivoted_qr(matrix, r, rng, elapsed_ms=None, start_ns=None):
    """Randomly pivoted Householder QR with squared residual-norm sampling."""
    # Keeping the full panel in Fortran order lets dger apply reflectors in
    # place without repeatedly building an m-by-n outer-product temporary.
    panel = np.array(matrix, dtype=float, order="F", copy=True)
    scale = np.max(np.abs(panel))
    if scale:
        panel /= scale
    available = np.ones(matrix.shape[1], dtype=bool)
    picks = np.empty(r, dtype=int)
    v = np.zeros(panel.shape[0])
    for k in range(r):
        trailing = panel[k:]
        weights = np.einsum("ij,ij->j", trailing, trailing)
        weights[~available] = 0.0
        if weights.max() == 0:
            # A common rescaling recovers tiny residuals whose squares
            # underflow. An exactly exhausted span can be filled arbitrarily.
            scale = np.max(np.abs(trailing))
            if scale == 0:
                picks[k:] = np.flatnonzero(available)[:r-k]
                if elapsed_ms is not None:
                    elapsed_ms[k:] = (perf_counter_ns() - start_ns) / 1e6
                break
            trailing /= scale
            weights = np.einsum("ij,ij->j", trailing, trailing)
            weights[~available] = 0.0
        j = rng.choice(weights.size, p=weights / weights.sum())
        picks[k] = j
        available[j] = False
        if elapsed_ms is not None:
            elapsed_ms[k] = (perf_counter_ns() - start_ns) / 1e6
        if k + 1 < r:
            v[:k] = 0.0
            v[k:] = trailing[:, j]
            v[k:] /= linalg.norm(v[k:], check_finite=False)
            v[k] += np.copysign(1.0, v[k])
            coefficients = dgemv(2.0 / (v[k:] @ v[k:]), panel, v, trans=1)
            dger(-1.0, v, coefficients, a=panel, overwrite_a=True)
            panel[k+1:, j] = 0.0
    return picks


def select_qr_path(A, max_r, method, rng=None):
    """Return indices and cumulative milliseconds when each pivot became known.

    RPQR computes nested index lists, so one run gives a valid
    selection for every prefix budget. Times include input validation, the
    panel copy and each pivot decision up to and including that budget.
    These are correlated timings taken along the same path.
    """
    start_ns = perf_counter_ns()
    if method != "rpqr":
        raise ValueError("Use select_columns for independently timed library CPQR")
    A = np.asarray(A)
    if A.ndim != 2 or A.dtype.kind not in "biuf":
        raise ValueError("A must be a two-dimensional real numeric array")
    r = operator.index(max_r)
    if not 0 <= r <= min(A.shape):
        raise ValueError("max_r must be between 0 and min(A.shape)")
    elapsed_ms = np.empty(r, dtype=float)
    if r == 0:
        return np.empty(0, dtype=int), elapsed_ms
    A = np.asarray_chkfinite(A, dtype=float)
    generator = np.random.default_rng(rng)
    picks = _pivoted_qr(A, r, generator, elapsed_ms, start_ns)
    return picks, elapsed_ms


def _osinsky(right, singular_values, r):
    """Osinsky's residual/remaining-leverage pivot rule, Algorithm 1.

    The SVD tail represents A - A V V.T in the orthonormal coordinates of
    the discarded left singular vectors. Column norms and all right-side
    updates to the residual are preserved in these coordinates.
    https://doi.org/10.1016/j.laa.2025.07.016
    """
    basis = right[:r].copy()
    tail = singular_values[r:]
    if tail.size and tail[0] > 0:
        tail = tail / tail[0]  # a common positive factor cancels in argmin
        residual = np.empty((tail.size, right.shape[1]), order="F")
        np.multiply(tail[:, None], right[r:], out=residual)
    else:
        residual = np.empty((0, right.shape[1]))
    picks = np.empty(r, dtype=int)
    available = np.ones(basis.shape[1], dtype=bool)
    for k in range(r):
        leverage = np.einsum("ij,ij->j", basis, basis)
        if residual.shape[0]:
            error_energy = np.einsum("ij,ij->j", residual, residual)
            # A zero-leverage column cannot extend the sampled basis.
            scores = np.full(leverage.size, np.inf)
            np.divide(error_energy, leverage, out=scores,
                      where=available & (leverage > 0))
            j = np.argmin(scores)
        else:
            # With zero SVD tail every positive-leverage pivot minimizes the
            # ratio (all numerators vanish). Choose the largest leverage so
            # roundoff on a redundant column cannot win an arbitrary zero tie.
            leverage[~available] = -np.inf
            j = np.argmax(leverage)
        picks[k] = j
        available[j] = False
        if k + 1 < r:
            _reflect_pivot(basis, j)
            if residual.shape[0]:
                dger(-1.0, residual[:, j].copy(), basis[0] / basis[0, j],
                     a=residual, overwrite_a=True)
            basis = basis[1:, :]
    return picks


def select_columns(A, r, method, rng=None):
    """Select r columns of A, with 0 <= r <= min(A.shape).

    method is one of uniform, cpqr, randlu, rpqr, arp, osinsky.
    rng is a numpy.random.Generator, a seed, or None. Each SVD-based call
    computes its own economy SVD. The two pivoted QR variants stop after r.
    """
    methods = ("uniform", "cpqr", "randlu", "rpqr", "arp", "osinsky")
    if method not in methods:
        raise ValueError(f"Unknown method {method!r}. Choose from {methods}")
    A = np.asarray(A)
    if A.ndim != 2 or A.dtype.kind not in "biuf":
        raise ValueError("A must be a two-dimensional real numeric array")
    r = operator.index(r)
    if not 0 <= r <= min(A.shape):
        raise ValueError("r must be between 0 and min(A.shape)")
    if r == 0:
        return np.empty(0, dtype=int)
    if method in ("uniform", "randlu", "rpqr", "arp"):
        rng = np.random.default_rng(rng)
    if method == "uniform":
        return rng.choice(A.shape[1], size=r, replace=False)
    A = np.asarray_chkfinite(A, dtype=float)
    if method == "randlu":
        # Fixed-rank Gaussian Rand-LUPP without oversampling.
        # https://arxiv.org/abs/2104.05877
        sketch = rng.standard_normal((r, A.shape[0])) @ A
        return _lu_pivots(sketch.T)
    if method == "cpqr":
        # The deterministic fixed-rank ID selects its skeleton using r steps
        # of column-pivoted QR. Its public call also computes interpolation
        # coefficients. The call and the copy of the selected indices are timed.
        indices, _ = interp_decomp(A, r, rand=False)
        return indices[:r].copy()
    if method == "rpqr":
        return _pivoted_qr(A, r, rng)
    _, singular_values, right = linalg.svd(A, full_matrices=False,
                                          check_finite=False)
    return select_from_svd(singular_values, right, r, method, rng)


def select_from_svd(s, Vh, r, method, rng=None):
    """Repeat a selection using an existing economy SVD for untimed accuracy trials.

    Vh holds the right singular vectors as rows, in descending singular-value
    order. Call select_columns on the original matrix for end-to-end timings.
    """
    if method not in ("arp", "osinsky"):
        raise ValueError("Only ARP and Osinsky use an SVD")
    if not 0 <= r <= len(s) or Vh.ndim != 2 or Vh.shape[0] != len(s):
        raise ValueError("The requested rank and supplied SVD dimensions must agree")
    if r == 0:
        return np.empty(0, dtype=int)
    if method == "arp":
        # A projection DPP on the leading right singular basis has the ARP
        # sequential law: each pivot is drawn by its residual leverage score.
        # https://doi.org/10.1137/24M1719189
        from dppy.exact_sampling import proj_dpp_sampler_eig_GS
        generator = np.random.default_rng(rng)
        random_state = np.random.RandomState(generator.bit_generator)
        basis = np.ascontiguousarray(Vh[:r].T)
        return np.asarray(proj_dpp_sampler_eig_GS(basis, random_state=random_state),
                          dtype=np.intp)
    return _osinsky(Vh, s, r)
