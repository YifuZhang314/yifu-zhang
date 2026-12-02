"""Reproducible square matrices for the CSSP benchmark, in dense float64."""

import numpy as np
from scipy.fft import dct, idct
from scipy.linalg import hadamard


def _cosine_rows(n):
    """Rows are the orthonormal DCT-II modes on n grid points."""
    return dct(np.eye(n), axis=0, norm="ortho", workers=1)


def _balanced_rows(n):
    """An orthonormal Walsh/cosine basis on 16 contiguous, nearly equal groups."""
    short, extra = divmod(n, 16)
    walsh = hadamard(16).astype(float) / 4
    sequency = np.argsort(np.count_nonzero(np.diff(walsh, axis=1), axis=1))
    mode_order = [3, 9, 2, 1, 6, 5, 0, 15, 13, 8, 7, 12, 10, 4, 14, 11]
    mixing = walsh[sequency[mode_order]]
    bases = {size: _cosine_rows(size) for size in {short, short + bool(extra)}}
    right_t = np.zeros((n, n))
    start = 0
    for g in range(16):
        size = short + (g < extra)
        cols = slice(start, start + size)
        basis = bases[size]
        # For each frequency shared by every group, mix the 16 mutually
        # orthogonal local cosine modes with the orthogonal Walsh transform.
        block = right_t[:16 * short, cols].reshape(short, 16, size)
        np.multiply(basis[:short, None, :], mixing[None, :, g, None], out=block)
        if g < extra:
            # One further local mode completes each longer group's basis.
            right_t[16 * short + g, cols] = basis[-1]
        start += size
    return right_t


def _spectral_example(family, n):
    # The same left singular basis (the inverse cosine transform) and positive,
    # strictly decreasing singular spectrum are used for the paired matrices.
    modes = np.arange(n)
    singular_values = np.exp(-modes / 5.5) + 0.012 * np.exp(-modes / 32)
    if family == "low":
        right_t = _balanced_rows(n)
        name = "Low coherence"
        description = (
            "The leading directions spread across 16 groups of nearly equal size. "
            "For the benchmark sizes, maximum leverage stays below 1.70 times "
            "the average throughout budgets 5 to 50."
        )
    else:
        rare_columns = [7, n // 3, 2 * n // 3, 7 * n // 8]
        rare_modes = [1, 4, 7, 10]
        right_t = np.zeros((n, n))
        right_t[rare_modes, rare_columns] = 1
        common_columns = np.setdiff1d(modes, rare_columns)
        common_modes = np.setdiff1d(modes, rare_modes)
        right_t[np.ix_(common_modes, common_columns)] = _cosine_rows(n - 4)
        name = "High coherence"
        description = (
            "Four important directions each occur in just one column, including "
            "column 8. The singular values and left singular vectors match the "
            "low-coherence matrix."
        )
    right_t *= singular_values[:, None]
    # IDCT-II along rows forms U diag(s) V.T without a cubic matrix product.
    A = idct(right_t, axis=0, norm="ortho", workers=1, overwrite_x=True)
    return name, np.ascontiguousarray(A), description


def make_matrix(family, n=2000, seed=20261130):
    """Return (display name, contiguous matrix, description) for one example.

    The paired spectral examples are deterministic. The random inputs use
    separate seeded streams so generating one family never affects another.
    """
    if n < 32:
        raise ValueError("n must be at least 32")
    if family in ("low", "high"):
        return _spectral_example(family, n)
    if family == "kernel":
        rng = np.random.default_rng([seed, 0])
        sites = np.linspace(0, 1, n) + rng.uniform(-0.25, 0.25, n) / (n - 1)
        diff = (sites[:, None] - sites[None, :]) / 0.065
        kernel = np.exp(-0.5 * np.square(diff))
        return "Gaussian kernel", kernel, (
            f"Each column gives Gaussian similarities to one of {n:,} sites on a "
            "line. Bandwidth is 0.065 on a unit interval. The regular grid is "
            "jittered by up to a quarter of the grid spacing."
        )
    if family == "sparse":
        rng = np.random.default_rng([seed, 1])
        topic = 8 * np.arange(n) // n
        same_topic = topic[:, None] == topic[None, :]
        present = rng.random((n, n)) < np.where(same_topic, 0.70, 0.018)
        strength = 0.8 + 0.6 * np.cos(np.linspace(0, np.pi, n))
        sparse = np.zeros((n, n))
        sparse[present] = 1 + rng.poisson(2, np.count_nonzero(present))
        sparse *= strength[None, :]
        sparse[np.diag_indices(n)] += 0.13
        return "Sparse matrix", sparse, (
            "A feature-by-document table has eight topic blocks. Entries occur "
            "with probability 0.70 within topics and 0.018 between topics, "
            "plus a small diagonal. The benchmark uses dense storage."
        )
    raise ValueError(f"Unknown matrix family {family!r}")
