'use strict';

(() => {
  const panel = document.getElementById('your-matrix');
  if (!panel) return;
  const base = new URL('./', document.currentScript.src);
  const get = (name) => document.getElementById('cssp-file-' + name);
  const picker = document.getElementById('cssp-file');
  const rank = get('rank'),
    methods = get('methods'),
    summary = get('summary');
  const run = get('run'),
    stop = get('stop'),
    status = get('status');
  const maxEntries = 25_000_000,
    maxHeader = 10_000,
    seed = 20261130;
  let current,
    checking = false,
    revision = 0,
    job,
    bundle,
    rankEdited = false;

  function emit(name, detail) {
    panel.dispatchEvent(
      new CustomEvent('cssp:file-' + name, { detail, bubbles: true }),
    );
  }
  function chosen() {
    return Array.from(
      methods.querySelectorAll('input:checked'),
      (input) => input.value,
    );
  }
  function validRank() {
    return (
      current &&
      Number.isInteger(rank.valueAsNumber) &&
      rank.valueAsNumber >= 1 &&
      rank.valueAsNumber <= Math.min(current.rows, current.cols)
    );
  }
  function buttons() {
    run.disabled =
      Boolean(job) || checking || !validRank() || chosen().length === 0;
    stop.hidden = !job;
  }
  function cancel(message) {
    if (!job) return;
    job.abort();
    job = undefined;
    status.textContent = message;
    buttons();
  }

  // Read only the bounded NPY header here. NumPy loads the actual numeric data
  // with pickle disabled inside the worker after the reader requests a comparison.
  class LocalComparisonRequired extends Error {}

  async function readHeader(file) {
    const prefix = new Uint8Array(await file.slice(0, 12).arrayBuffer());
    if (
      prefix.length < 10 ||
      prefix[0] !== 0x93 ||
      String.fromCharCode(...prefix.subarray(1, 6)) !== 'NUMPY'
    ) {
      if (file.name.toLowerCase().endsWith('.npz'))
        throw new LocalComparisonRequired(
          'SciPy sparse .npz matrices can be compared in Python.',
        );
      throw new Error('Choose one NumPy .npy matrix, saved with numpy.save.');
    }
    const major = prefix[6];
    if (
      ![1, 2, 3].includes(major) ||
      prefix[7] !== 0 ||
      (major !== 1 && prefix.length < 12)
    )
      throw new Error('Unsupported .npy format version.');
    const offset = major === 1 ? 10 : 12;
    const view = new DataView(prefix.buffer);
    const length =
      major === 1 ? view.getUint16(8, true) : view.getUint32(8, true);
    if (!length || length > maxHeader || file.size < offset + length)
      throw new Error('Incomplete or unsupported .npy header.');
    const header = new TextDecoder().decode(
      await file.slice(offset, offset + length).arrayBuffer(),
    );
    const shape = /['"]shape['"]\s*:\s*\(\s*(\d+)\s*,\s*(\d+)\s*,?\s*\)/.exec(
      header,
    );
    if (!shape)
      throw new Error(
        'Choose a two-dimensional NumPy matrix with rows and columns.',
      );
    const rows = Number(shape[1]),
      cols = Number(shape[2]);
    if (!rows || !cols)
      throw new Error('The matrix must have at least one row and one column.');
    if (!Number.isSafeInteger(rows * cols) || rows * cols > maxEntries)
      throw new LocalComparisonRequired(
        'This matrix exceeds the browser limit of 25 million entries.',
      );
    const dtype = /['"]descr['"]\s*:\s*['"][<>=|]?([biuf])(\d+)['"]/.exec(
      header,
    );
    const widths = { b: [1], i: [1, 2, 4, 8], u: [1, 2, 4, 8], f: [2, 4, 8] };
    if (!dtype || !widths[dtype[1]].includes(Number(dtype[2])))
      throw new Error(
        'Choose a real numeric matrix with Boolean, integer or floating-point entries (up to float64).',
      );
    if (offset + length + rows * cols * Number(dtype[2]) !== file.size)
      throw new Error(
        'The file length does not match a single matrix of the declared shape.',
      );
    const types = { b: 'bool', i: 'int', u: 'uint', f: 'float' };
    const type =
      dtype[1] === 'b' ? 'bool' : types[dtype[1]] + 8 * Number(dtype[2]);
    return { file, rows, cols, type };
  }
  picker.addEventListener('change', async () => {
    const rev = ++revision;
    cancel('');
    emit('clear');
    current = undefined;
    const file = picker.files[0];
    checking = Boolean(file);
    rank.removeAttribute('max');
    status.textContent = '';
    summary.textContent = file ? 'Reading matrix dimensions…' : '';
    buttons();
    if (!file) return;
    try {
      const matrix = await readHeader(file);
      if (rev !== revision) return;
      current = matrix;
      const maximum = Math.min(matrix.rows, matrix.cols);
      rank.max = String(maximum);
      const wanted =
        rankEdited && Number.isInteger(rank.valueAsNumber)
          ? rank.valueAsNumber
          : 15;
      rank.value = String(Math.max(1, Math.min(wanted, maximum)));
      summary.textContent =
        file.name +
        ' · ' +
        matrix.rows.toLocaleString('en') +
        (matrix.rows === 1 ? ' row × ' : ' rows × ') +
        matrix.cols.toLocaleString('en') +
        (matrix.cols === 1 ? ' column · ' : ' columns · ') +
        matrix.type;
    } catch (error) {
      if (rev !== revision) return;
      summary.textContent = '';
      status.textContent = error.message;
      if (error instanceof LocalComparisonRequired) {
        const link = document.createElement('a');
        link.href = new URL('cssp-matrix-tools.zip', base).href;
        link.download = 'cssp-matrix-tools.zip';
        link.textContent = 'Download the Python tool';
        status.append(' ', link, '.');
      }
    } finally {
      if (rev === revision) {
        checking = false;
        buttons();
      }
    }
  });

  function optionsChanged() {
    cancel('');
    emit('clear');
    status.textContent =
      current && !validRank()
        ? 'Choose a whole number of columns from 1 to ' +
          Math.min(current.rows, current.cols).toLocaleString('en') +
          '.'
        : chosen().length
          ? ''
          : 'Select at least one method.';
    buttons();
  }
  rank.addEventListener('input', () => {
    rankEdited = true;
    optionsChanged();
  });
  methods.addEventListener('change', optionsChanged);

  // Only the app's own static Python runtime is fetched. The File is structured-
  // cloned directly into a local worker, without serializing it to an HTTP request.
  async function loadRuntime(signal) {
    if (bundle) return bundle;
    async function asset(path) {
      const url = new URL(path, base);
      if (url.origin !== base.origin || !url.pathname.startsWith(base.pathname))
        throw new Error('Invalid Python runtime path.');
      const response = await fetch(url, { signal, credentials: 'omit' });
      if (!response.ok)
        throw new Error('Could not load the local Python runtime. Try again.');
      return response;
    }
    const manifest = await (await asset('runner-assets.json')).json();
    const entries = await Promise.all(
      Object.entries(manifest).map(async ([key, path]) => [
        key,
        await (await asset(path)).arrayBuffer(),
      ]),
    );
    signal.throwIfAborted();
    bundle = Object.fromEntries(entries);
    return bundle;
  }
  function runMethod(assets, matrix, count, method, signal, onStage) {
    return new Promise((resolve, reject) => {
      const worker = new Worker(new URL('matrix-worker.js', base), {
        type: 'module',
      });
      let timer;
      function finish(error, result) {
        clearTimeout(timer);
        signal.removeEventListener('abort', abort);
        worker.terminate();
        if (error) reject(error);
        else resolve(result);
      }
      function abort() {
        finish(new DOMException('Stopped.', 'AbortError'));
      }
      function watchdog() {
        clearTimeout(timer);
        timer = setTimeout(
          () =>
            finish(
              new Error(
                'This step exceeded five minutes. Use the local Python tool for longer runs.',
              ),
            ),
          300000,
        );
      }
      signal.addEventListener('abort', abort, { once: true });
      if (signal.aborted) {
        abort();
        return;
      }
      worker.onmessage = ({ data }) => {
        if (data?.type === 'stage') {
          watchdog();
          onStage(data.stage);
          return;
        }
        if (data?.type === 'error') {
          const error = new Error(
            String(data.message || 'Calculation failed.').slice(-1200),
          );
          error.kind = data.kind;
          finish(error);
        }
        if (data?.type !== 'result') return;
        const { pivots, rows, cols, relativeError, elapsedMs, resolutionMs } =
          data;
        if (
          rows !== matrix.rows ||
          cols !== matrix.cols ||
          !Array.isArray(pivots) ||
          pivots.length !== count ||
          new Set(pivots).size !== count ||
          !pivots.every((j) => Number.isInteger(j) && j >= 0 && j < cols) ||
          !Number.isFinite(relativeError) ||
          relativeError < 0 ||
          relativeError > 1 + 1e-9 ||
          !(
            elapsedMs === null ||
            (Number.isFinite(elapsedMs) && elapsedMs > 0)
          ) ||
          !Number.isFinite(resolutionMs) ||
          resolutionMs <= 0
        ) {
          finish(new Error('The worker returned invalid measurements.'));
        } else {
          finish(null, {
            pivots,
            rows,
            cols,
            relativeError,
            elapsedMs,
            resolutionMs,
          });
        }
      };
      worker.onerror = (event) => {
        event.preventDefault();
        finish(
          new Error(
            'The Python worker stopped. For a larger working set, use the local Python tool.',
          ),
        );
      };
      worker.onmessageerror = () =>
        finish(new Error('Could not read the worker result.'));
      watchdog();
      try {
        worker.postMessage({
          type: 'run',
          matrixFile: matrix.file,
          rank: count,
          seed,
          method,
          assets,
        });
      } catch (error) {
        finish(error);
      }
    });
  }
  run.addEventListener('click', async () => {
    if (job || !validRank() || checking) return;
    const selected = chosen();
    if (!selected.length) return;
    const matrix = current,
      count = rank.valueAsNumber;
    const task = new AbortController();
    job = task;
    emit('clear');
    buttons();
    let completed = 0;
    const failures = [];
    try {
      status.textContent = 'Loading Python and numerical libraries…';
      const assets = await loadRuntime(task.signal);
      for (const method of selected) {
        const name = window.CSSP_PLOT.methods[method].short;
        const prefix =
          name +
          ' (' +
          (completed + failures.length + 1) +
          '/' +
          selected.length +
          ')';
        let sample = 0;
        const stage = (key) => {
          if (job !== task) return;
          const phases = {
            loading: 'starting Python',
            matrix: 'reading the matrix',
            selection: 'selecting columns',
            scoring: 'measuring projection error',
            warmup: 'warming up',
            timing: 'timing selection',
          };
          if (!Object.hasOwn(phases, key)) return;
          if (key === 'warmup') sample = 0;
          status.textContent =
            prefix +
            ' · ' +
            (key === 'timing'
              ? 'timing sample ' + ++sample + ' of 3'
              : phases[key]) +
            '…';
        };
        stage('loading');
        try {
          const result = await runMethod(
            assets,
            matrix,
            count,
            method,
            task.signal,
            stage,
          );
          if (job !== task) return;
          emit('result', {
            fileName: matrix.file.name,
            method,
            rank: count,
            seed,
            ...result,
          });
          completed++;
        } catch (error) {
          if (job !== task) return;
          if (error.kind === 'matrix') throw error;
          failures.push(name + ': ' + error.message);
        }
      }
      status.textContent = failures.length
        ? 'Completed ' +
          completed +
          ' of ' +
          selected.length +
          ' methods. ' +
          failures.join(' ')
        : 'Comparison complete.';
    } catch (error) {
      if (job === task) status.textContent = error.message;
    } finally {
      task.abort();
      if (job === task) {
        job = undefined;
        buttons();
      }
    }
  });
  stop.addEventListener('click', () =>
    cancel('Stopped. Completed results are shown below.'),
  );
  window.addEventListener('pagehide', () => cancel('Stopped.'));
  if (location.hash === '#custom-method') {
    history.replaceState(
      null,
      '',
      location.pathname + location.search + '#your-matrix',
    );
    panel.scrollIntoView();
  }
  buttons();
})();
