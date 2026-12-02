"""Score the projection onto selected, original columns outside the selector timer."""

import numpy as np
from scipy import linalg
from scipy.fft import dct


def _fro(A):
    return linalg.norm(A, 'fro', check_finite=False)


def _basis(C):
    left, singular, _ = linalg.svd(C, full_matrices=False, check_finite=False)
    keep = singular > max(C.shape) * np.finfo(C.dtype).eps * singular[0]
    return left[:, keep]


def _direct(A, Q, norm):
    # Block over columns so a residual does not need a second full n-by-n array.
    total = 0.0
    for start in range(0, A.shape[1], 512):
        panel = A[:, start:start + 512]
        residual = panel - Q @ (Q.T @ panel)
        total += _fro(residual) ** 2
    return float(np.sqrt(total) / norm)


def direct_score(A, cols, norm=None):
    return _direct(A, _basis(A[:, cols]), _fro(A) if norm is None else norm)


def make_scorer(A, family, s, Vh, U=None):
    """Return relative Frobenius error using the same numerical rank cutoff throughout.

    The kernel's compact calculation is used only when its measured reduction
    error is below one part per million of the residual. An explicit projection
    on the original matrix handles smaller residuals. U is optional.
    """
    norm = _fro(A)
    eps = np.finfo(A.dtype).eps

    if family in ('low', 'high'):
        # Both matrix generators use inverse DCT-II modes as left singular
        # vectors. Parseval gives the residual as a sum over ALL left modes.
        energy = (s / norm) ** 2

        def score(cols):
            Q = _basis(A[:, cols])
            rotated = dct(Q, axis=0, norm='ortho', workers=1)
            projected = np.einsum('ij,ij->i', rotated, rotated)
            remaining = float(energy @ np.maximum(0, 1 - projected))
            if remaining < 1e-6:
                return _direct(A, Q, norm)
            return float(np.sqrt(remaining))

    elif family == 'sparse':
        gram = A.T @ A

        def score(cols):
            C = A[:, cols]
            left, singular, right = linalg.svd(C, full_matrices=False, check_finite=False)
            keep = singular > max(C.shape) * eps * singular[0]
            if not np.all(keep) or singular[-1] < 1e-4 * singular[0]:
                return _direct(A, left[:, keep], norm)
            # U_C.T A = diag(1 / s_C) V_C.T (C.T A).
            coordinates = (right @ gram[cols, :]) / singular[:, None]
            remaining = 1 - (_fro(coordinates) / norm) ** 2
            if remaining < 1e-5:
                return _direct(A, left, norm)
            return float(np.sqrt(remaining))

    elif family == 'kernel':
        # Resolve the dominant right subspace, and bound the compression error
        # by measuring ||A - (A W) W.T||_F on this matrix. Applying an
        # orthogonal residual projector to this difference cannot increase it.
        resolved = max(1, np.count_nonzero(s > eps * norm))
        W, _ = linalg.qr(Vh[:resolved].T, mode='economic', check_finite=False)
        reduced = A @ W
        truncation_sq = 0.0
        for start in range(0, A.shape[1], 512):
            rows = W[start:start + 512]
            panel = A[:, start:start + 512]
            truncation_sq += _fro(panel - reduced @ rows.T) ** 2
        uncertainty = np.sqrt(truncation_sq) + 16 * eps * norm

        def score(cols):
            Q = _basis(A[:, cols])
            residual = _fro(reduced - Q @ (Q.T @ reduced))
            if uncertainty > 1e-6 * residual:
                return _direct(A, Q, norm)
            return float(residual / norm)

    else:
        raise ValueError(f'Unknown matrix family {family!r}')
    return score
