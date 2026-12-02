"""Published column selectors on a reader's dense .npy matrix in WebAssembly."""

import json
import os
from time import perf_counter_ns

import numpy as np
from numpy.lib import format as npy_format

from algorithms import select_columns
from matrix_utils import prepare_values, relative_projection_error


def load_matrix(filename):
    with open(filename, "rb") as stream:
        version = npy_format.read_magic(stream)
        if version == (1, 0):
            read_header = npy_format.read_array_header_1_0
        elif version in ((2, 0), (3, 0)):
            # v2 and v3 have the same length prefix; supported dtype names
            # are ASCII. Structured dtypes are rejected before data are read.
            read_header = npy_format.read_array_header_2_0
        else:
            raise ValueError("Use a NumPy .npy file (format version 1, 2 or 3).")
        header_start = stream.tell()
        width = 2 if version == (1, 0) else 4
        size_bytes = stream.read(width)
        if len(size_bytes) != width or int.from_bytes(size_bytes, "little") > 10_000:
            raise ValueError("Invalid or oversized .npy header (10,000-byte limit).")
        stream.seek(header_start)
        shape, _, dtype = read_header(stream, max_header_size=10_000)
        if len(shape) != 2 or any(d <= 0 for d in shape):
            raise ValueError("Use one two-dimensional matrix with nonempty axes.")
        entries = shape[0] * shape[1]
        if entries > 25_000_000:
            raise ValueError("This browser comparison supports up to 25 million entries.")
        if not (dtype.kind in "biu" and dtype.itemsize <= 8 or
                dtype.kind == "f" and dtype.itemsize in (2, 4, 8)):
            raise ValueError("Use real Boolean, integer or float16/32/64 entries in .npy format.")
        if stream.tell() + entries * dtype.itemsize != os.fstat(stream.fileno()).st_size:
            raise ValueError("The .npy header and file length disagree. Save one complete matrix.")
        stream.seek(0)
        A = np.load(stream, allow_pickle=False, max_header_size=10_000)
    return prepare_values(A)


def clock_tick_ns():
    ticks = []
    previous = perf_counter_ns()
    while len(ticks) < 8:
        now = perf_counter_ns()
        if now > previous:
            ticks.append(now - previous)
            previous = now
    return min(ticks)


def measure(A, rank, method, seed, repeats):
    rng = np.random.default_rng(seed)
    outputs = [None] * repeats
    start = perf_counter_ns()
    for i in range(repeats):
        outputs[i] = select_columns(A, rank, method, rng)
    duration = perf_counter_ns() - start
    for J in outputs:
        if (J.shape != (rank,) or J.dtype.kind not in "iu" or np.min(J) < 0
                or np.max(J) >= A.shape[1] or np.unique(J).size != rank):
            raise ValueError(f"{method} did not return {rank} distinct, valid column indices.")
    return duration, outputs[0]


def compare_matrix(filename, method, rank, seed, stage):
    A = load_matrix(filename)
    rows, cols = A.shape
    if not 1 <= rank <= min(rows, cols):
        raise ValueError(f"Choose a rank between 1 and {min(rows, cols)} for this matrix.")
    A.setflags(write=False)
    stage("warmup")
    tick = clock_tick_ns()
    # The representative pivot list always comes from this one fixed-seed call.
    _, J = measure(A, rank, method, seed, 1)
    repeats = 1
    target = max(2_000_000, 8 * tick)
    samples = []
    for i in range(3):
        stage("timing")
        elapsed, _ = measure(A, rank, method, seed + i + 1, repeats)
        # Use the warmed cost to decide whether this operation needs batching.
        # The first actual sample is taken afresh after any calibration.
        if i == 0 and elapsed < target:
            while elapsed < target and repeats < 1024:
                repeats *= 2
                elapsed, _ = measure(A, rank, method, seed, repeats)
            elapsed, _ = measure(A, rank, method, seed + 1, repeats)
        samples.append(elapsed)
    median = sorted(samples)[1]
    unit = 1_000_000 * repeats
    stage("scoring")
    return json.dumps({"rows": rows, "cols": cols, "pivots": J.tolist(),
                       "relativeError": relative_projection_error(A, J),
                       "elapsedMs": median / unit if median >= 2 * tick else None,
                       "resolutionMs": 2 * tick / unit}, allow_nan=False)
