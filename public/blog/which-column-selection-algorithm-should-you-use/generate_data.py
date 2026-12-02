"""Reproduce the CSSP size sweep with NumPy, SciPy and a single BLAS thread.

For this sweep install dependencies with: python -m pip install numpy scipy threadpoolctl dppy==0.3.3
Run `python generate_data.py` alongside algorithms.py, matrices.py and scoring.py.
The optional --checkpoint-dir PATH keeps SVDs and measurements between runs.
"""
import argparse
from importlib.metadata import version
import ctypes
import hashlib
import json
import os
import platform
import random
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter, perf_counter_ns

for variable in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[variable] = "1"

import numpy as np
import scipy
from scipy import linalg


from matrices import make_matrix

SIZES = (500, 1000, 2000, 3500, 5000)
FAMILIES = ("kernel", "sparse", "low", "high")
# Stable IDs preserve the random draws and budget order of the published sweep.
METHOD_SEED_ID = {"uniform": 0, "cpqr": 2, "randlu": 3, "rpqr": 4, "arp": 5, "osinsky": 6}
METHODS = tuple(METHOD_SEED_ID)
DETERMINISTIC = {"cpqr", "osinsky"}
RANKS = tuple(range(5, 51))
SEED = 20261130
ACCURACY_TRIALS = 21
TIMING_TRIALS = 3
SOURCE = Path(__file__).resolve().parent

@contextmanager
def single_thread():
    """Set and check the BLAS/LAPACK threading mode used by this process."""
    np_blas = np.__config__.CONFIG["Build Dependencies"]["blas"]["name"].lower()
    sp_blas = scipy.__config__.CONFIG["Build Dependencies"]["blas"]["name"].lower()
    if platform.system() == "Darwin" and np_blas == sp_blas == "accelerate":
        lib = ctypes.CDLL("/System/Library/Frameworks/Accelerate.framework/Accelerate")
        previous = lib.BLASGetThreading()
        if lib.BLASSetThreading(1) != 0 or lib.BLASGetThreading() != 1:
            raise RuntimeError("Unable to set single-threaded Accelerate BLAS/LAPACK")
        try:
            yield "Apple Accelerate (single-threaded BLAS/LAPACK)"
        finally:
            lib.BLASSetThreading(previous)
    else:
        from threadpoolctl import threadpool_info, threadpool_limits
        with threadpool_limits(limits=1, user_api="blas"):
            pools = [p for p in threadpool_info() if p["user_api"] == "blas"]
            if not pools or any(p["num_threads"] != 1 for p in pools):
                raise RuntimeError("Unable to confirm single-threaded BLAS execution")
            yield ", ".join(sorted({p["internal_api"] + " " + str(p["version"]) for p in pools}))



def write_json(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, allow_nan=False, separators=(",", ":"), ensure_ascii=False),
                   encoding="utf-8")
    tmp.replace(path)


def matrix_digest(A):
    return hashlib.sha256(memoryview(A).cast("B")).hexdigest()


def svd_cache(folder, n, family):
    """Measure three dense, full economy SVDs at this size on the actual matrix."""
    prefix = folder / f"{n}-{family}"
    meta_path = prefix.with_suffix(".svd.json")
    s_path = prefix.with_suffix(".s.npy")
    vh_path = prefix.with_suffix(".vh.npy")
    name, A, description = make_matrix(family, n, SEED)
    digest = matrix_digest(A)
    if meta_path.exists() and s_path.exists() and vh_path.exists():
        info = json.loads(meta_path.read_text())
        if info["sha256"] == digest:
            return name, A, description, info, s_path, vh_path
    times = []
    for trial in range(TIMING_TRIALS):
        start = perf_counter_ns()
        checked = np.asarray_chkfinite(A, dtype=float)
        U, s, Vh = linalg.svd(checked, full_matrices=False, check_finite=False)
        elapsed = (perf_counter_ns() - start) / 1e6
        times.append(elapsed)
        del U
        if trial == 0:
            np.save(s_path, s, allow_pickle=False)
            np.save(vh_path, Vh, allow_pickle=False)
            reference = s
        else:
            np.testing.assert_array_equal(s, reference)
        del s, Vh
    info = {"sha256": digest, "timeMs": times}
    write_json(meta_path, info)
    print(f"SVD {n} {family}: {np.median(times):.1f} ms median", flush=True)
    return name, A, description, info, s_path, vh_path


def metadata(blas):
    return {
        "matrixSeed": SEED, "timingSamples": TIMING_TRIALS, "callsPerSample": 1,
        "timingSpread": "min-max", "accuracySamples": ACCURACY_TRIALS, "blasThreads": 1,
        "aggregation": "One fixed matrix per size and family. Randomized error curves show medians over 21 draws, with empirical 10th and 90th percentiles. Deterministic rules have one error value.",
        "timing": "Milliseconds on one BLAS thread. Uniform, RandLUPP and CPQR use three complete calls per point. CPQR calls SciPy's fixed-rank deterministic interp_decomp, including its column-pivoted QR, interpolation solve and index extraction. RPQR uses the observed time at each pivot decision in three runs, including setup. For ARP and Osinsky each of the three reported cost samples adds a measured full matrix SVD to a separately timed selection from that SVD. Timings use the median, with minimum–maximum bands.",
        "timed": "Includes selector setup, array checks done by the method, Gaussian sketches, or SVD preparation as applicable. Matrix generation, RNG construction, projection scoring and drawing are outside the timer.",
        "seeds": "RPQR shares its successive pivots across budgets on each run. Other methods are invoked separately at each budget. Randomized accuracy trials have independent seeds at every fixed size, family, method and budget.",
        "projection": "Relative Frobenius projection error. The numerical column rank uses max(C.shape) times machine epsilon times the top singular value of C. SVD reference values use the full matrix singular-value tail.",
        "python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__,
        "dppy": version("dppy"), "arpSampler": "DPPy's Gram-Schmidt projection-DPP sampler on the leading right singular vectors.",
        "machine": f"{platform.system()} {platform.release()} {platform.machine()}", "blas": blas,
    }


def runtime_guard(folder, protocol):
    identity = {key: protocol[key] for key in ("python", "numpy", "scipy", "machine", "blas", "blasThreads")}
    guard = folder / "svd-runtime.json"
    if guard.exists() and json.loads(guard.read_text()) != identity:
        raise ValueError("The checkpoint directory contains timings from another numerical environment.")
    write_json(guard, identity)
    signature = hashlib.sha256(json.dumps(protocol, sort_keys=True).encode())
    for filename in ("generate_data.py", "matrices.py", "algorithms.py", "scoring.py"):
        signature.update((SOURCE / filename).read_bytes())
    run = folder / ("run-" + signature.hexdigest()[:16])
    run.mkdir(exist_ok=True)
    return run


def rng_for(n, family, method, r, trial):
    return np.random.default_rng([SEED, n, FAMILIES.index(family), METHOD_SEED_ID[method], r, trial])


def indices(value, r, n):
    value = np.asarray(value)
    if (value.shape != (r,) or value.dtype.kind not in "iu" or value.min() < 0 or
            value.max() >= n or np.unique(value).size != r):
        raise ValueError(f"Invalid choice of {r} columns for size {n}: {value}")
    return value.tolist()


def fresh_observations(A, s, Vh, svd_times, n, family, destination):
    """Store raw selections, isolated stage timings, and their pairing with each SVD."""
    from algorithms import select_columns, select_from_svd, select_qr_path

    records = {}
    start = perf_counter()
    for method in METHODS:
        path = destination / f"{n}-{family}-{method}.json"
        samples = 1 if method in DETERMINISTIC else ACCURACY_TRIALS
        if path.exists():
            cells = json.loads(path.read_text())
            counts = {len(cells[str(r)]["columns"]) for r in RANKS}
            if len(counts) != 1 or not all(len(cells[str(r)]["timeMs"]) == TIMING_TRIALS for r in RANKS):
                raise ValueError("Incomplete or inconsistent observation checkpoint")
            first_trial = counts.pop()
            if first_trial == samples:
                records[method] = cells
                continue
            if not TIMING_TRIALS <= first_trial < samples:
                raise ValueError("Invalid initial accuracy sample count")
        else:
            first_trial = 0
            cells = {str(r): {"columns": [], "pivotMs": [], "timeMs": []} for r in RANKS}
            warm_rng = rng_for(n, family, method, RANKS[0], 12)
            if method in ("arp", "osinsky"):
                select_from_svd(s, Vh, RANKS[0], method, warm_rng)
            else:
                select_columns(A, RANKS[0], method, warm_rng)
        if method == "rpqr":
            for trial in range(first_trial, max(samples, TIMING_TRIALS)):
                rng = rng_for(n, family, method, 0, trial)
                path_cols, elapsed = select_qr_path(A, max(RANKS), method, rng)
                assert np.all(np.diff(elapsed) >= 0) and np.all(elapsed > 0)
                for r in RANKS:
                    record = cells[str(r)]
                    chosen = indices(path_cols[:r], r, n)
                    if trial < samples:
                        record["columns"].append(chosen)
                    elif method in DETERMINISTIC:
                        assert chosen == record["columns"][0]
                    if trial < TIMING_TRIALS:
                        record["pivotMs"].append(float(elapsed[r-1]))
                        record["timeMs"].append(float(elapsed[r-1]))
        else:
            # Interleave budgets within a method. Keep each cell's entries in
            # trial order so its median witness can be regenerated exactly.
            for trial in range(first_trial, max(samples, TIMING_TRIALS)):
                budgets = list(RANKS)
                random.Random(SEED + n + trial + METHOD_SEED_ID[method]).shuffle(budgets)
                for r in budgets:
                    rng = rng_for(n, family, method, r, trial)
                    spectral = method in ("arp", "osinsky")
                    tick = perf_counter_ns()
                    if spectral:
                        result = select_from_svd(s, Vh, r, method, rng)
                    else:
                        result = select_columns(A, r, method, rng)
                    ms = (perf_counter_ns() - tick) / 1e6
                    chosen = indices(result, r, n)
                    record = cells[str(r)]
                    if trial < samples:
                        record["columns"].append(chosen)
                    elif method in DETERMINISTIC:
                        assert chosen == record["columns"][0]
                    if trial < TIMING_TRIALS:
                        record["pivotMs"].append(ms)
                        record["timeMs"].append(ms + (svd_times[trial] if spectral else 0.0))
        write_json(path, cells)
        records[method] = cells
        print(f"  {n} {family}: measured {method}, elapsed {perf_counter()-start:.1f}s", flush=True)
    return records


def reduce_observations(A, family, s, Vh, matrix, observations, destination):
    from scoring import make_scorer, direct_score

    score = make_scorer(A, family, s, Vh)
    start = perf_counter()
    for method in METHODS:
        stats = {"trials": 1 if method in DETERMINISTIC else ACCURACY_TRIALS,
                 **{k: [] for k in ("error", "lo", "hi", "time", "timeLo", "timeHi")}}
        audit_path = destination / f"{A.shape[0]}-{family}-{method}-scores.json"
        audit = json.loads(audit_path.read_text()) if audit_path.exists() else {}
        for i, r in enumerate(RANKS):
            record = observations[method][str(r)]
            previous = audit.get(str(r), {}).get("errors", [])
            new_errors = [score(np.array(cols, dtype=np.intp)) for cols in record["columns"][len(previous):]]
            errors = np.array(previous + new_errors)
            assert errors.size == stats["trials"]
            assert np.isfinite(errors).all() and np.all(errors >= matrix["svd"][i] - 5e-11)
            assert np.all((errors >= 0) & (errors <= 1 + 5e-12))
            if method == "osinsky":
                assert errors[0]**2 <= (r+1)*matrix["svd"][i]**2 + 1e-10
            lo, median, hi = np.percentile(errors, [10, 50, 90])
            witness = int(np.argsort(errors, kind="stable")[len(errors)//2])
            assert errors[witness] == median
            if new_errors and r in (5, 16, 28, 40, 50):
                check = direct_score(A, np.array(record["columns"][witness]), matrix["norm"])
                np.testing.assert_allclose(median, check, rtol=3e-8, atol=3e-12)
            times = record["timeMs"]
            assert len(times) == TIMING_TRIALS and all(t > 0 and np.isfinite(t) for t in times)
            for k, v in dict(lo=lo, error=median, hi=hi, timeLo=min(times), time=np.median(times),
                             timeHi=max(times)).items():
                stats[k].append(float(v))
            audit[str(r)] = {"errors": errors.tolist(), "representativeTrial": witness}
        write_json(audit_path, audit)
        matrix["methods"][method] = stats
        print(f"  {A.shape[0]} {family}: scored {method}, elapsed {perf_counter()-start:.1f}s", flush=True)


def generate(cache, protocol):
    dest = runtime_guard(cache, protocol)
    print(f"Raw measured calls and accuracy records: {dest}", flush=True)
    all_sizes = {}
    for n in SIZES:
        matrices = {}
        for family in FAMILIES:
            path = dest / f"{n}-{family}-summary.json"
            if path.exists():
                matrices[family] = json.loads(path.read_text())
                continue
            print(f"Benchmarking {n} × {n} {family}", flush=True)
            name, A, description, info, sp, vp = svd_cache(cache, n, family)
            s, Vh = np.load(sp), np.load(vp)
            norm = float(linalg.norm(A, "fro"))
            np.testing.assert_allclose(linalg.norm(s), norm, rtol=1e-11)
            matrix = {
                "name": name, "description": description, "rows": n, "cols": n,
                "density": float(np.count_nonzero(A) / A.size), "norm": norm,
                "matrixSHA256": info["sha256"], "svdPrepMs": info["timeMs"],
                "svd": [float(linalg.norm(s[r:]) / norm) for r in RANKS],
                "coherence": [float(n/r * np.sum(Vh[:r]**2, axis=0).max()) for r in RANKS],
                "methods": {},
            }
            records = fresh_observations(A, s, Vh, info["timeMs"], n, family, dest)
            reduce_observations(A, family, s, Vh, matrix, records, dest)
            write_json(path, matrix)
            matrices[family] = matrix
            del A, Vh
            print(f"Completed {n} {family}", flush=True)
        np.testing.assert_allclose(matrices["low"]["svd"], matrices["high"]["svd"], rtol=1e-9, atol=2e-12)
        for i, r in enumerate(RANKS):
            low_bound = n/(16*(n//16)) * (1+max(0, r-16)/r)
            assert matrices["low"]["coherence"][i] <= low_bound + 1e-9
            assert np.isclose(matrices["high"]["coherence"][i], n/r)
        all_sizes[str(n)] = {"matrices": matrices}
    return {"sizes": list(SIZES), "ranks": list(RANKS), "trials": ACCURACY_TRIALS,
            "protocol": protocol, "bySize": all_sizes}


def main():
    import tempfile
    from contextlib import nullcontext

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint-dir", type=Path)
    args = parser.parse_args()
    context = tempfile.TemporaryDirectory() if args.checkpoint_dir is None else nullcontext(args.checkpoint_dir)
    with context as root, single_thread() as blas:
        cache = Path(root)
        cache.mkdir(exist_ok=True, parents=True)
        linalg.svd(np.eye(64), check_finite=False)
        result = generate(cache, metadata(blas))
    output = SOURCE / "data.js"
    tmp = output.with_suffix(".tmp")
    tmp.write_text("// prettier-ignore\nwindow.CSSP_DATA=" +
                   json.dumps(result, allow_nan=False, ensure_ascii=False, separators=(",", ":")) +
                   ";\n", encoding="utf-8")
    tmp.replace(output)
    print(f"Saved {output} ({output.stat().st_size:,} bytes)", flush=True)


if __name__ == "__main__":
    main()
