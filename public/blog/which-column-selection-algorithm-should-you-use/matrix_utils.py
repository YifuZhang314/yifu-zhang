"""Common float64 input preparation and dense CSSP projection error."""

from math import frexp, hypot

import numpy as np
from scipy import linalg
from scipy.linalg.blas import dnrm2


def prepare_values(values):
    """Convert dense values (or sparse.data) to finite C-order binary64.

    A C-contiguous float64 input, including a read-only memmap, is reused when
    possible. Only extreme magnitudes are scaled, by one power of two shared
    by every entry. This preserves column identities and relative errors in
    exact arithmetic. No column is normalized separately.
    """
    source = np.asarray(values)
    dtype = source.dtype
    if not (dtype.kind in "biu" and dtype.itemsize <= 8 or
            dtype.kind == "f" and dtype.itemsize in (2, 4, 8)):
        raise ValueError("Use a real Boolean, integer or float16/32/64 numeric array.")
    A = np.asarray(source, dtype=np.float64, order="C")
    if not A.size:
        return A
    low, high = float(A.min()), float(A.max())
    if not np.isfinite(low) or not np.isfinite(high):
        raise ValueError("The matrix contains NaN or infinity. Use finite entries.")
    largest = max(abs(low), abs(high))
    exponent = frexp(largest)[1]
    # Leave a margin for square norms and products accumulated over many rows.
    if -450 <= exponent <= 450:
        return A
    shift = min(450, max(-450, exponent)) - exponent
    with np.errstate(under="ignore"):
        scaled = np.ldexp(A, shift)
    if shift < 0 and np.count_nonzero(scaled) != np.count_nonzero(A):
        raise ValueError("The range of nonzero magnitudes is too wide for a "
                         "common float64 scaling. Inspect the smallest and largest entries.")
    return scaled


def relative_projection_error(A, pivots):
    """Score original columns of prepared dense A, using the blog's SVD cutoff.

    The zero matrix returns 0 by the exact-reconstruction convention. Blocked
    residuals and scaled Euclidean norm accumulation avoid squaring an already
    tiny residual. Projection is performed in double precision.
    """
    selected = A[:, pivots]
    largest = max(abs(float(selected.min())), abs(float(selected.max())))
    if largest == 0:
        return 0.0 if not np.any(A) else 1.0
    # A globally tiny selected block can still span an important direction.
    # Scale the entire block together to evaluate its relative rank criterion.
    exponent = frexp(largest)[1]
    if exponent < -450 or exponent > 450:
        with np.errstate(under="ignore"):
            selected = np.ldexp(selected, -exponent)
    left, singular, _ = linalg.svd(selected, full_matrices=False, check_finite=False)
    keep = singular > max(selected.shape) * np.finfo(float).eps * singular[0]
    Q = np.asfortranarray(left[:, keep])
    matrix_norm = residual_norm = 0.0
    width = max(1, min(512, 1_000_000 // A.shape[0]))
    for start in range(0, A.shape[1], width):
        panel = A[:, start:start + width]
        residual = panel - Q @ (Q.T @ panel)
        matrix_norm = hypot(matrix_norm, dnrm2(np.ravel(panel, order="K")))
        residual_norm = hypot(residual_norm, dnrm2(np.ravel(residual, order="K")))
    error = residual_norm / matrix_norm
    if not np.isfinite(error):
        raise ValueError("Could not resolve the projection error in double precision.")
    # An orthogonal projection cannot increase the Frobenius norm. Roundoff can
    # raise the measured ratio a few ulps above one for an almost orthogonal fit.
    return min(1.0, error)
