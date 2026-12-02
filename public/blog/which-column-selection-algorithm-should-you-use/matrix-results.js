'use strict';

(() => {
  const panel = document.getElementById('your-matrix');
  if (!panel) return;
  const $ = (id) => panel.querySelector('#cssp-file-' + id);
  const names = new Map(
    [...$('methods').querySelectorAll('input')].map((input) => [
      input.value,
      input.labels[0].textContent.trim(),
    ]),
  );
  const records = new Map();
  const rows = new Map();
  let inspected = null;

  function number(value) {
    if (value === 0) return '0';
    if (value < 0.001) return Number(value.toPrecision(4)).toExponential();
    return new Intl.NumberFormat('en', { maximumSignificantDigits: 4 }).format(
      value,
    );
  }
  const percent = (value) => number(100 * value) + '%';
  const duration = (ms) => {
    if (ms >= 1000) return number(ms / 1000) + ' s';
    if (ms < 1) return number(ms * 1000) + ' µs';
    return number(ms) + ' ms';
  };
  function pythonString(name) {
    // Use Python's eight-digit escape for non-BMP code points in file names.
    return JSON.stringify(name).replace(/[^\x20-\x7e]/gu, (ch) => {
      const point = ch.codePointAt(0);
      return point <= 0xffff
        ? '\\u' + point.toString(16).padStart(4, '0')
        : '\\U' + point.toString(16).padStart(8, '0');
    });
  }
  function showSelection(method) {
    const record = records.get(method);
    inspected = method;
    $('copy-status').textContent = '';
    const indices = '[' + record.pivots.join(', ') + ']';
    $('pivot-heading').textContent =
      names.get(method) + ' · column indices (zero-based)';
    $('pivots').textContent = indices;
    $('code').textContent = [
      'import numpy as np',
      'from algorithms import select_columns',
      'from matrix_utils import prepare_values',
      '',
      'original = np.load(' +
        pythonString(record.fileName) +
        ', allow_pickle=False, mmap_mode="r")',
      'J = ' + indices,
      'C = original[:, J]  # Exact columns selected in the browser',
      '',
      'A = prepare_values(original)  # Dense float64 in C order',
      'J_rerun = select_columns(A, ' +
        record.rank +
        ', ' +
        pythonString(method) +
        ', rng=' +
        record.seed +
        ')',
    ].join('\n');
  }
  function upsertRow(record) {
    let row = rows.get(record.method);
    if (!row) {
      row = document.createElement('tr');
      const heading = document.createElement('th');
      heading.scope = 'row';
      const input = document.createElement('input');
      input.type = 'radio';
      input.name = 'cssp-file-inspect';
      input.value = record.method;
      input.checked = inspected === record.method;
      input.addEventListener('change', () => {
        if (input.checked) showSelection(record.method);
      });
      const label = document.createElement('label');
      label.append(input, document.createTextNode(names.get(record.method)));
      heading.append(label);
      row.append(
        heading,
        document.createElement('td'),
        document.createElement('td'),
      );
      $('rows').append(row);
      rows.set(record.method, row);
    }
    const [, errorCell, timeCell] = row.cells;
    errorCell.textContent = percent(record.relativeError);
    errorCell.title = String(record.relativeError * 100) + '%';
    timeCell.textContent =
      record.elapsedMs === null
        ? '< ' + duration(record.resolutionMs)
        : duration(record.elapsedMs);
    timeCell.title =
      record.elapsedMs === null
        ? 'Below the browser timing threshold of ' +
          record.resolutionMs +
          ' ms per call.'
        : String(record.elapsedMs) + ' ms';
  }
  function recommendation(label, matches, measurement) {
    const term = document.createElement('dt');
    term.textContent = label;
    const value = document.createElement('dd');
    const list = new Intl.ListFormat('en', {
      style: 'long',
      type: 'conjunction',
    });
    value.textContent =
      list.format(matches.map((entry) => names.get(entry.method))) +
      ' · ' +
      measurement;
    $('winners').append(term, value);
  }
  function showComparisons() {
    const recordsArray = [...records.values()];
    const maxError = Math.max(
      ...recordsArray.map((entry) => entry.relativeError),
    );
    const maxTime = Math.max(
      ...recordsArray.map((entry) => entry.elapsedMs ?? 0),
    );
    for (const entry of recordsArray) {
      const [, errorCell, timeCell] = rows.get(entry.method).cells;
      const errorFraction = maxError > 0 ? entry.relativeError / maxError : 0;
      const timeFraction = maxTime > 0 ? (entry.elapsedMs ?? 0) / maxTime : 0;
      errorCell.style.setProperty('--bar-width', 100 * errorFraction + '%');
      timeCell.style.setProperty('--bar-width', 100 * timeFraction + '%');
    }
    const winners = $('winners');
    winners.replaceChildren();
    winners.hidden = records.size < 2;
    if (winners.hidden) return;
    const leastError = Math.min(
      ...recordsArray.map((entry) => entry.relativeError),
    );
    recommendation(
      'Lowest measured error',
      recordsArray.filter((entry) => entry.relativeError === leastError),
      percent(leastError),
    );
    const resolved = recordsArray.filter((entry) => entry.elapsedMs !== null);
    if (resolved.length) {
      const quickest = Math.min(...resolved.map((entry) => entry.elapsedMs));
      const label =
        resolved.length < records.size
          ? 'Shortest resolved time'
          : 'Fastest measured';
      recommendation(
        label,
        resolved.filter((entry) => entry.elapsedMs === quickest),
        duration(quickest),
      );
    } else {
      const term = document.createElement('dt');
      term.textContent = 'Selection time';
      const value = document.createElement('dd');
      value.textContent = 'All timings are below the reporting threshold.';
      winners.append(term, value);
    }
  }
  panel.addEventListener('cssp:file-clear', () => {
    records.clear();
    rows.clear();
    inspected = null;
    $('results').hidden = true;
    $('winners').replaceChildren();
    $('rows').replaceChildren();
    for (const id of ['pivot-heading', 'pivots', 'code', 'copy-status'])
      $(id).textContent = '';
  });
  panel.addEventListener('cssp:file-result', ({ detail }) => {
    if (
      !detail ||
      !names.has(detail.method) ||
      typeof detail.fileName !== 'string' ||
      !Number.isSafeInteger(detail.seed) ||
      detail.seed < 0 ||
      !Number.isInteger(detail.rank) ||
      detail.rank < 1 ||
      !Number.isInteger(detail.rows) ||
      !Number.isInteger(detail.cols) ||
      detail.rank > Math.min(detail.rows, detail.cols) ||
      !Array.isArray(detail.pivots) ||
      detail.pivots.length !== detail.rank ||
      new Set(detail.pivots).size !== detail.rank ||
      !detail.pivots.every(
        (j) => Number.isInteger(j) && j >= 0 && j < detail.cols,
      ) ||
      !Number.isFinite(detail.relativeError) ||
      detail.relativeError < 0 ||
      !Number.isFinite(detail.resolutionMs) ||
      detail.resolutionMs <= 0 ||
      (detail.elapsedMs !== null &&
        (!Number.isFinite(detail.elapsedMs) || detail.elapsedMs <= 0))
    )
      return;
    records.set(detail.method, detail);
    if (inspected === null || inspected === detail.method)
      showSelection(detail.method);
    upsertRow(detail);
    showComparisons();
    $('results').hidden = false;
  });

  async function copy(id, message) {
    const element = $(id);
    const source = element.textContent;
    try {
      await navigator.clipboard.writeText(source);
      if (element.textContent === source)
        $('copy-status').textContent = message;
    } catch {
      if (element.textContent !== source) return;
      element.focus();
      const selection = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(element);
      selection.removeAllRanges();
      selection.addRange(range);
      $('copy-status').textContent =
        'Text selected. Use your usual Copy shortcut.';
    }
  }
  $('copy-pivots').addEventListener('click', () =>
    copy('pivots', 'Column indices copied.'),
  );
  $('copy-code').addEventListener('click', () =>
    copy('code', 'Python code copied.'),
  );
})();
