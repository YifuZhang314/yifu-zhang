/* A local dedicated worker runs one published selector on a reader-provided matrix. */
(() => {
  'use strict';
  let phase = 'loading';
  const stage = (value) => {
    phase = value;
    self.postMessage({ type: 'stage', stage: value });
  };
  const decoder = new TextDecoder();
  // This origin is a lookup key for the vendored files. Every lookup is served
  // from the postMessage buffers. Nothing is sent to a server.
  const assetRoot = 'https://cssp-assets.invalid/';
  const scriptBlob = (bytes) =>
    URL.createObjectURL(new Blob([bytes], { type: 'text/javascript' }));

  async function run({ matrixFile, method, rank, seed, assets }) {
    stage('loading');
    self.fetch = async (request) => {
      const url = new URL(
        typeof request === 'string' ? request : (request.url ?? request.href),
      );
      const name = url.pathname.slice(1);
      if (
        url.origin !== new URL(assetRoot).origin ||
        !Object.hasOwn(assets, name)
      )
        throw new TypeError(
          'Network access is unavailable in the selector worker.',
        );
      const mime = name.endsWith('.wasm')
        ? 'application/wasm'
        : 'application/octet-stream';
      return new Response(assets[name], { headers: { 'Content-Type': mime } });
    };

    const loaderURL = scriptBlob(assets['pyodide.js']);
    const moduleURL = scriptBlob(assets['pyodide.asm.mjs']);
    await import(loaderURL);
    const { default: createPyodideModule } = await import(moduleURL);
    const python = await self.loadPyodide({
      indexURL: assetRoot,
      packageBaseUrl: assetRoot,
      lockFileContents: JSON.parse(decoder.decode(assets['pyodide-lock.json'])),
      createPyodideModule,
      stdout: () => {},
      stderr: () => {},
      jsglobals: Object.create(null),
    });
    await python.loadPackage(['numpy', 'scipy'], { messageCallback: () => {} });
    URL.revokeObjectURL(moduleURL);
    URL.revokeObjectURL(loaderURL);
    // DPPy 0.3.3 (MIT): https://pypi.org/project/dppy/0.3.3/. The original
    // wheel includes its license. The projection sampler needs NumPy and SciPy.
    const wheel = 'dppy-0.3.3-py3-none-any.whl';
    for (const name of ['algorithms.py', 'matrix_utils.py', wheel])
      python.FS.writeFile(name, new Uint8Array(assets[name]));
    python.runPython(
      "import sys; sys.path.insert(0, 'dppy-0.3.3-py3-none-any.whl')",
    );
    python.runPython(decoder.decode(assets['matrix-core.py']));
    stage('matrix');
    if (!(matrixFile instanceof Blob) || matrixFile.size > 200_010_012)
      throw new Error(
        'Choose one .npy matrix with at most 25 million entries.',
      );
    if (!Number.isSafeInteger(rank) || !Number.isSafeInteger(seed) || seed < 0)
      throw new Error('The selected rank or seed is invalid.');
    // WORKERFS reads slices of the original File on demand. Keep the supplied
    // filename out of the filesystem, and avoid a second full input-file copy.
    python.FS.mkdir('/input');
    python.FS.mount(
      python.FS.filesystems.WORKERFS,
      {
        blobs: [{ name: 'matrix.npy', data: matrixFile }],
      },
      '/input',
    );
    const compare = python.globals.get('compare_matrix');
    try {
      const result = JSON.parse(
        compare('/input/matrix.npy', method, rank, seed, stage),
      );
      self.postMessage({ type: 'result', ...result });
    } finally {
      compare.destroy();
      python.FS.unmount('/input');
    }
  }

  self.onmessage = async ({ data }) => {
    if (data?.type !== 'run') return;
    self.onmessage = null;
    try {
      await run(data);
    } catch (error) {
      // The last line of a Python traceback contains the exception and reason.
      const message = String(error.message || error)
        .trim()
        .split('\n')
        .at(-1);
      self.postMessage({
        type: 'error',
        kind: phase === 'loading' || phase === 'matrix' ? 'matrix' : 'method',
        message: message.slice(0, 1200),
      });
    }
  };
})();
