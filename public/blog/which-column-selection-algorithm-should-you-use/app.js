'use strict';

(() => {
  const root = document.getElementById('explorer');
  const data = window.CSSP_DATA;
  if (!root || !data || root.dataset.initialized) return;
  root.dataset.initialized = 'true';
  const $ = (name) => root.querySelector('#cssp-' + name);
  const ns = 'http://www.w3.org/2000/svg';
  const colors = {
    uniform: '#a05d28',
    cpqr: '#163f5b',
    rpqr: '#277568',
    custom: '#a44962',
    randlu: '#794e91',
    arp: '#25738b',
    osinsky: '#76611d',
    svd: '#69695f',
  };
  const shapes = {
    uniform: 'square',
    cpqr: 'circle',
    rpqr: 'diamond',
    custom: 'triangle',
    randlu: 'cross',
    arp: 'plus',
    osinsky: 'hex',
  };
  const methods = {
    uniform: { short: 'Uniform', label: 'Uniform sampling' },
    cpqr: { short: 'CPQR', label: 'Column-pivoted QR' },
    rpqr: { short: 'RPQR', label: 'Randomly pivoted QR' },
    randlu: { short: 'RandLUPP', label: 'Randomised LU with partial pivoting' },
    arp: { short: 'ARP', label: 'Adaptive randomised pivoting' },
    osinsky: { short: 'Osinsky', label: 'Osinsky’s method' },
  };
  const keys = Object.keys(methods);
  const ranks = data.ranks;
  const sizes = data.sizes;
  const firstRank = ranks[0],
    lastRank = ranks.at(-1);
  const defaultRank = ranks.includes(8) ? 8 : firstRank;
  const state = {
    matrix: 'kernel',
    rank: defaultRank,
    size: sizes.includes(2000) ? 2000 : sizes[0],
    view: 'error',
    scale: 'relative',
    enabled: new Set(['uniform', 'cpqr', 'rpqr']),
    spread: false,
    svd: true,
  };
  const preset = new URLSearchParams(location.search);
  if (Object.hasOwn(data.bySize[sizes[0]].matrices, preset.get('matrix')))
    state.matrix = preset.get('matrix');
  const requestedMethods = (preset.get('methods') || '').split(',');
  const matchingMethods = keys.filter((key) => requestedMethods.includes(key));
  if (matchingMethods.length) state.enabled = new Set(matchingMethods);
  const requestedRank = Number(preset.get('rank'));
  if (ranks.includes(requestedRank)) state.rank = requestedRank;
  $('matrix').value = state.matrix;
  $('rank').min = firstRank;
  $('rank').max = lastRank;
  $('error-scale').value = state.scale;
  $('svd').checked = state.svd;
  const matrixAt = (n) => data.bySize[n].matrices[state.matrix];
  const enabled = () => keys.filter((key) => state.enabled.has(key));
  const readoutFormats = [3, 4, 5, 6].map(
    (digits) =>
      new Intl.NumberFormat('en', { maximumSignificantDigits: digits }),
  );
  let errorDigits = 3;
  function magnitude(value, digits = 3) {
    return value > 0 && value < 0.01
      ? value.toExponential(digits - 1).replace(/(\.\d*?[1-9])0+e|\.0+e/, '$1e')
      : readoutFormats[digits - 3].format(value);
  }
  function formatValue(value) {
    if (!Number.isFinite(value)) return '—';
    if (state.view === 'time')
      return value >= 1000
        ? magnitude(value / 1000) + ' s'
        : magnitude(value) + ' ms';
    return (
      magnitude(value, errorDigits) + (state.scale === 'relative' ? '%' : '')
    );
  }
  function svgElement(parent, tag, attributes = {}, content = '') {
    const element = document.createElementNS(ns, tag);
    for (const [key, value] of Object.entries(attributes))
      element.setAttribute(key, value);
    if (content) element.textContent = content;
    parent.appendChild(element);
    return element;
  }

  function marker(svg, key, x, y, size, strokeWidth = 1.4) {
    const color = colors[key],
      shape = shapes[key],
      common = {
        fill: 'var(--cf-paper)',
        stroke: color,
        'stroke-width': strokeWidth,
      };
    if (shape === 'circle')
      return svgElement(svg, 'circle', { ...common, cx: x, cy: y, r: size });
    if (shape === 'square')
      return svgElement(svg, 'rect', {
        ...common,
        x: x - size,
        y: y - size,
        width: 2 * size,
        height: 2 * size,
      });
    if (shape === 'cross' || shape === 'plus') {
      const d = shape === 'plus' ? 'M-1 0H1M0 -1V1' : 'M-1 -1L1 1M-1 1L1 -1';
      return svgElement(svg, 'path', {
        d,
        transform: 'translate(' + x + ' ' + y + ') scale(' + size + ')',
        fill: 'none',
        stroke: color,
        'stroke-width': strokeWidth,
        'vector-effect': 'non-scaling-stroke',
      });
    }
    const coords =
      shape === 'diamond'
        ? [
            [0, -1.25],
            [1.15, 0],
            [0, 1.25],
            [-1.15, 0],
          ]
        : shape === 'triangle'
          ? [
              [0, -1.25],
              [1.17, 1],
              [-1.17, 1],
            ]
          : [
              [-0.5, -1],
              [0.5, -1],
              [1, 0],
              [0.5, 1],
              [-0.5, 1],
              [-1, 0],
            ];
    return svgElement(svg, 'polygon', {
      ...common,
      points: coords
        .map(([dx, dy]) => x + dx * size + ',' + (y + dy * size))
        .join(' '),
    });
  }
  function keyMark(key) {
    const holder = document.createElement('span');
    holder.className = 'line-key';
    holder.setAttribute('aria-hidden', 'true');
    const svg = svgElement(holder, 'svg', {
      width: 23,
      height: 10,
      viewBox: '0 0 23 10',
    });
    svgElement(svg, 'line', {
      x1: 0,
      x2: 23,
      y1: 5,
      y2: 5,
      stroke: colors[key],
      'stroke-width': 1.65,
      'stroke-dasharray': key === 'svd' ? '4 3' : 'none',
    });
    if (key !== 'svd') marker(svg, key, 11.5, 5, 2.5);
    return holder;
  }
  function makeText(tag, content, className) {
    const element = document.createElement(tag);
    element.textContent = content;
    if (className) element.className = className;
    return element;
  }

  function initMethods() {
    for (const [key, method] of Object.entries(methods)) {
      const label = document.createElement('label');
      label.className = 'method-choice';
      label.title = method.label;
      label.style.setProperty('--series', colors[key]);
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.value = key;
      input.checked = state.enabled.has(key);
      input.addEventListener('change', () => {
        if (input.checked) state.enabled.add(key);
        else state.enabled.delete(key);
        resetHover();
        render();
      });
      label.append(input, keyMark(key), document.createTextNode(method.short));
      $('method-checks').append(label);
    }
  }
  const sizePicker = $('size');
  for (const n of sizes) {
    const option = makeText(
      'option',
      n.toLocaleString('en') + ' × ' + n.toLocaleString('en'),
    );
    option.value = String(n);
    sizePicker.append(option);
  }

  function collectSeries() {
    const rankIndex = ranks.indexOf(state.rank);
    const timeView = state.view === 'time';
    const traces = [];
    for (const key of enabled()) {
      const trace = { key, values: [], lo: [], hi: [] };
      for (const n of sizes) {
        const matrix = matrixAt(n),
          method = matrix.methods[key];
        const factor = timeView
          ? 1
          : state.scale === 'relative'
            ? 100
            : matrix.norm;
        trace.values.push(method[state.view][rankIndex] * factor);
        if (timeView || method.trials > 1) {
          trace.lo.push(method[timeView ? 'timeLo' : 'lo'][rankIndex] * factor);
          trace.hi.push(method[timeView ? 'timeHi' : 'hi'][rankIndex] * factor);
        }
      }
      traces.push(trace);
    }
    if (!timeView && state.svd) {
      traces.push({
        key: 'svd',
        lo: [],
        hi: [],
        values: sizes.map((n) => {
          const matrix = matrixAt(n);
          return (
            matrix.svd[rankIndex] *
            (state.scale === 'relative' ? 100 : matrix.norm)
          );
        }),
      });
    }
    return traces;
  }

  function verticalAxis(values, relative) {
    if (!values.length)
      return { ticks: [], position: () => 0, log: false, step: 1 };
    const low = Math.min(...values),
      high = Math.max(...values);
    if (low > 0 && high / low >= 100) {
      const first = Math.floor(Math.log10(low));
      const last = Math.ceil(Math.log10(high));
      const ticks = [];
      const stride = Math.max(1, Math.ceil((last - first) / 6));
      for (let i = first; i < last; i += stride) ticks.push(10 ** i);
      ticks.push(10 ** last);
      return {
        ticks,
        log: true,
        position: (v) => (Math.log10(v) - first) / (last - first),
      };
    }
    // Expand a flat or numerically indistinguishable range into a finite interval.
    const spread = high - low;
    const padding = spread <= high * 1e-8 ? high * 0.01 || 1 : spread * 0.06;
    const bottom = Math.max(0, low - padding);
    const top =
      relative && high <= 100 ? Math.min(100, high + padding) : high + padding;
    const target = (top - bottom) / 5;
    const magnitude = 10 ** Math.floor(Math.log10(target));
    const step =
      magnitude *
      [1, 2, 2.5, 5, 10].find((multiple) => multiple * magnitude >= target);
    const start = Math.floor(bottom / step);
    const finish = Math.ceil(top / step);
    const ticks = [];
    for (let i = start; i <= finish; i++) {
      const value = Number((i * step).toPrecision(15));
      if (relative && high <= 100 && value > 100) {
        if (ticks.at(-1) !== 100) ticks.push(100);
      } else ticks.push(value);
    }
    const min = ticks[0],
      max = ticks.at(-1);
    return {
      ticks,
      step,
      log: false,
      position: (v) => (v - min) / (max - min),
    };
  }

  function errorReadoutDigits(plottedValues) {
    if (state.view === 'time' || !plottedValues.length) return 3;
    const high = Math.max(...plottedValues);
    const spread = high - Math.min(...plottedValues);
    const tolerance = high * 1e-8;
    if (spread <= tolerance || spread > 0.01 * high) return 3;
    const points = traces
      .flatMap((trace) => trace.values)
      .sort((a, b) => a - b);
    for (let digits = 3; digits < 6; digits++) {
      const first = new Map();
      const collision = points.some((value) => {
        const label = magnitude(value, digits);
        if (!first.has(label)) first.set(label, value);
        return value - first.get(label) > tolerance;
      });
      if (!collision) return digits;
    }
    return 6;
  }

  // Near-coincident values need enough precision to keep adjacent tick labels distinct.
  function tickLabel(value, axis, view, scale) {
    let unit = '',
      scaled = value,
      step = axis.step;
    if (view === 'time') {
      if (value >= 1000) {
        scaled /= 1000;
        step /= 1000;
        unit = ' s';
      } else unit = ' ms';
    } else if (scale === 'relative') unit = '%';
    let label;
    if (scaled === 0) label = '0';
    else if (axis.log)
      label =
        scaled < 0.01 || scaled >= 1e5
          ? scaled.toExponential(0)
          : String(Number(scaled.toPrecision(3)));
    else {
      const resolution = Math.max(0, Math.ceil(-Math.log10(step)) + 1);
      if (scaled < 0.01 || scaled >= 1e5) {
        const places = Math.max(
          0,
          Math.min(12, Math.ceil(Math.log10(Math.abs(scaled) / step)) + 1),
        );
        label = scaled
          .toExponential(places)
          .replace(/(\.\d*?[1-9])0+e|\.0+e/, '$1e');
      } else
        label = Number(scaled.toFixed(Math.min(15, resolution))).toString();
    }
    return label + unit;
  }

  let traces = [],
    geometry,
    hovered;
  function inspectSize(n) {
    const index = sizes.indexOf(n);
    sizePicker.value = n;
    $('values-heading').textContent =
      state.view === 'time'
        ? 'Median selection time'
        : state.scale === 'relative'
          ? 'Median relative error'
          : 'Median Frobenius error';
    const container = $('metric-chips');
    container.replaceChildren();
    for (const trace of traces) {
      const chip = document.createElement('span');
      chip.className = 'metric-chip';
      chip.append(
        keyMark(trace.key),
        document.createTextNode(
          trace.key === 'svd' ? 'SVD' : methods[trace.key].short,
        ),
        makeText('b', formatValue(trace.values[index])),
      );
      container.append(chip);
    }
    if (!traces.length)
      container.append(
        makeText('span', 'Select a method to see its measurement.'),
      );
  }

  function drawAxes(svg, wrap, values, { view, scale, unitName, context }) {
    const relative = view === 'error' && scale === 'relative';
    const w = Math.max(200, wrap.clientWidth),
      h = Math.max(180, wrap.clientHeight);
    svg.replaceChildren();
    svg.setAttribute('viewBox', '0 0 ' + w + ' ' + h);
    const axis = verticalAxis(values, relative);
    const labels = axis.ticks.map((v) => tickLabel(v, axis, view, scale));
    const widthNeeded = Math.max(0, ...labels.map((s) => s.length)) * 7 + 10;
    const x0 = Math.min(w * 0.4, Math.max(38, widthNeeded)),
      x1 = w - 20;
    const first = sizes[0],
      last = sizes.at(-1);
    const x = (n) => x0 + ((n - first) / (last - first)) * (x1 - x0);
    const shortTicks = w < 480;
    const stagger = x(sizes[1]) - x0 < (shortTicks ? 26 : 40);
    const y0 = 27,
      y1 = h - (stagger ? 55 : 41);
    const y = (v) => y1 - axis.position(v) * (y1 - y0);
    const textStyle = {
      'font-family': '-apple-system,Arial,sans-serif',
      'font-size': 12,
      fill: '#505650',
    };
    svg.setAttribute(
      'aria-label',
      unitName +
        ' ' +
        context +
        '. ' +
        (axis.log ? 'Logarithmic' : 'Linear') +
        ' vertical scale.',
    );
    svgElement(
      svg,
      'text',
      { ...textStyle, x: 2, y: 13 },
      unitName + (axis.log ? ' · log scale' : ' · linear scale'),
    );
    for (const [i, tick] of axis.ticks.entries()) {
      const py = y(tick);
      svgElement(svg, 'line', {
        x1: x0,
        x2: x1,
        y1: py,
        y2: py,
        stroke: '#d4cec3',
        'stroke-dasharray': '3 4',
      });
      svgElement(
        svg,
        'text',
        { ...textStyle, x: x0 - 7, y: py + 4, 'text-anchor': 'end' },
        labels[i],
      );
    }
    svgElement(svg, 'line', { x1: x0, x2: x1, y1, y2: y1, stroke: '#a9a294' });
    for (const [i, n] of sizes.entries()) {
      const px = x(n);
      svgElement(svg, 'line', {
        x1: px,
        x2: px,
        y1,
        y2: y1 + 4,
        stroke: '#929e90',
      });
      const label =
        shortTicks && n >= 1000 ? n / 1000 + 'k' : n.toLocaleString('en');
      svgElement(
        svg,
        'text',
        {
          ...textStyle,
          x: px,
          y: y1 + 18 + (stagger && i % 2 ? 13 : 0),
          'text-anchor': 'middle',
        },
        label,
      );
    }
    svgElement(
      svg,
      'text',
      { ...textStyle, x: (x0 + x1) / 2, y: h - 3, 'text-anchor': 'middle' },
      'Matrix size, n (n × n)',
    );
    return { x, y, x0, x1, y0, y1, textStyle };
  }

  function drawSeries(svg, key, values, x, y, pointTitle) {
    const isSvd = key === 'svd';
    const d = values
      .map((value, i) => {
        if (!Number.isFinite(value)) return '';
        const command = i > 0 && Number.isFinite(values[i - 1]) ? 'L' : 'M';
        return command + x(sizes[i]) + ' ' + y(value);
      })
      .join(' ');
    svgElement(svg, 'path', {
      d,
      fill: 'none',
      stroke: colors[key],
      'stroke-width': isSvd ? 1.6 : 2.15,
      'stroke-dasharray': isSvd ? '5 4' : 'none',
      'stroke-linejoin': 'round',
    });
    if (isSvd) return;
    values.forEach((value, i) => {
      if (!Number.isFinite(value)) return;
      const point = marker(
        svg,
        key,
        x(sizes[i]),
        y(value),
        key === 'custom' ? 4.3 : 3.3,
      );
      if (pointTitle)
        svgElement(point, 'title', {}, pointTitle(value, sizes[i]));
    });
  }

  function plotChart() {
    const svg = $('plot'),
      wrap = $('plot-wrap');
    const relative = state.view === 'error' && state.scale === 'relative';
    const values = traces.flatMap((t) =>
      state.spread ? [...t.values, ...t.lo, ...t.hi] : t.values,
    );
    errorDigits = errorReadoutDigits(values);
    const unitName =
      state.view === 'time'
        ? 'Selection time'
        : relative
          ? 'Relative error (%)'
          : 'Frobenius error';
    const context =
      'by matrix size for ' +
      matrixAt(state.size).name +
      ' at ' +
      state.rank +
      ' selected columns';
    const { x, y, x0, x1, y0, y1, textStyle } = drawAxes(svg, wrap, values, {
      view: state.view,
      scale: state.scale,
      unitName,
      context,
    });
    const vertices = (list) =>
      list.map((value, i) => x(sizes[i]) + ' ' + y(value));
    if (state.spread)
      for (const trace of traces)
        if (trace.lo.length) {
          const path =
            'M' +
            [...vertices(trace.hi), ...vertices(trace.lo).reverse()].join(
              ' L',
            ) +
            ' Z';
          svgElement(svg, 'path', {
            d: path,
            fill: colors[trace.key],
            'fill-opacity': 0.1,
          });
        }
    const guide = svgElement(svg, 'line', {
      x1: x(hovered ?? state.size),
      x2: x(hovered ?? state.size),
      y1: y0,
      y2: y1,
      stroke: '#92958e',
      'stroke-dasharray': '2 4',
    });
    geometry = { x0, x1, y0, y1, x, guide };
    for (const trace of traces) drawSeries(svg, trace.key, trace.values, x, y);
    if (!traces.length)
      svgElement(
        svg,
        'text',
        {
          ...textStyle,
          x: (x0 + x1) / 2,
          y: (y0 + y1) / 2,
          'text-anchor': 'middle',
        },
        'Select a method to compare.',
      );
  }
  function changeReadout(n) {
    inspectSize(n);
    const px = geometry.x(n);
    geometry.guide.setAttribute('x1', px);
    geometry.guide.setAttribute('x2', px);
  }
  function resetHover() {
    $('tooltip').hidden = true;
    if (hovered !== undefined) {
      hovered = undefined;
      if (geometry) changeReadout(state.size);
    }
  }
  function pointerSize(e) {
    const rect = $('plot-wrap').getBoundingClientRect();
    const px = e.clientX - rect.left,
      py = e.clientY - rect.top;
    const { x0, x1, y0, y1, x } = geometry;
    if (px < x0 - 6 || px > x1 + 6 || py < y0 - 8 || py > y1 + 8) return null;
    const n = sizes.reduce((near, n) =>
      Math.abs(x(n) - px) < Math.abs(x(near) - px) ? n : near,
    );
    return { n, px, py };
  }
  function hoverPlot(e) {
    const point = pointerSize(e),
      tooltip = $('tooltip');
    if (!point || !traces.length) {
      resetHover();
      return;
    }
    if (hovered !== point.n) {
      hovered = point.n;
      changeReadout(hovered);
      const index = sizes.indexOf(hovered);
      tooltip.replaceChildren(
        makeText('strong', 'n = ' + hovered.toLocaleString('en')),
      );
      for (const trace of traces) {
        const row = makeText(
          'span',
          trace.key === 'svd' ? 'SVD' : methods[trace.key].short,
        );
        row.append(makeText('b', formatValue(trace.values[index])));
        tooltip.append(row);
      }
    }
    tooltip.hidden = false;
    const wrap = $('plot-wrap');
    tooltip.style.left =
      Math.max(
        0,
        Math.min(point.px + 10, wrap.clientWidth - tooltip.offsetWidth),
      ) + 'px';
    tooltip.style.top =
      Math.max(
        0,
        Math.min(point.py + 10, wrap.clientHeight - tooltip.offsetHeight),
      ) + 'px';
  }
  function render() {
    resetHover();
    $('rank').value = state.rank;
    $('budget-value').textContent = state.rank;
    $('rank').setAttribute('aria-valuetext', state.rank + ' columns');
    const timeView = state.view === 'time';
    $('plot-title').textContent = timeView
      ? 'Selection time'
      : 'Projection error';
    $('error-scale-control').hidden = timeView;
    $('svd-control').hidden = timeView;
    root
      .querySelectorAll('[data-view]')
      .forEach((b) =>
        b.setAttribute('aria-pressed', b.dataset.view === state.view),
      );
    traces = collectSeries();
    const spread = $('spread');
    spread.disabled = !traces.some((trace) => trace.lo.length);
    spread.checked = state.spread && !spread.disabled;
    spread.labels[0].lastChild.textContent = timeView
      ? ' Runtime spread (min–max)'
      : ' Error spread (10th–90th percentile)';
    plotChart();
    inspectSize(state.size);
  }
  window.CSSP_PLOT = {
    colors,
    methods,
    keyMark,
    svgElement,
    drawAxes,
    drawSeries,
    magnitude,
  };
  initMethods();
  $('matrix').addEventListener('change', (e) => {
    state.matrix = e.target.value;
    render();
  });
  $('rank').addEventListener('input', (e) => {
    state.rank = Number(e.target.value);
    render();
  });
  root.querySelectorAll('[data-view]').forEach((b) =>
    b.addEventListener('click', () => {
      state.view = b.dataset.view;
      render();
    }),
  );
  $('spread').addEventListener('change', (e) => {
    state.spread = e.target.checked;
    render();
  });
  $('svd').addEventListener('change', (e) => {
    state.svd = e.target.checked;
    render();
  });
  $('error-scale').addEventListener('change', (e) => {
    state.scale = e.target.value;
    render();
  });
  function selectSize(n) {
    state.size = n;
    resetHover();
    changeReadout(state.size);
  }
  sizePicker.addEventListener('change', (e) =>
    selectSize(Number(e.target.value)),
  );
  sizePicker.addEventListener('keydown', (e) => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    const i = sizes.indexOf(state.size);
    const destination = {
      Home: 0,
      End: sizes.length - 1,
      ArrowLeft: i - 1,
      ArrowUp: i - 1,
      ArrowRight: i + 1,
      ArrowDown: i + 1,
    }[e.key];
    if (destination === undefined) return;
    e.preventDefault();
    selectSize(sizes[Math.max(0, Math.min(sizes.length - 1, destination))]);
  });
  $('plot').addEventListener('pointermove', hoverPlot);
  $('plot').addEventListener('pointerleave', resetHover);
  $('plot').addEventListener('click', (e) => {
    const point = pointerSize(e);
    if (point) selectSize(point.n);
  });
  new ResizeObserver(() => {
    resetHover();
    plotChart();
  }).observe($('plot-wrap'));
  render();
})();
