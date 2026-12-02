---
title: 'Which Column Selection Algorithm Should You Use'
description: 'Compare six ways to select columns, then try them on your own matrix. Choose a matrix family and a column budget to see how error and runtime change as the matrix grows from 500 to 5,000 rows and columns.'
showDescription: false
published: 2026-12-02
tags:
  - Numerical analysis
  - Numerical linear algebra
  - Low-rank approximation
draft: false
---

Perhaps the most important aspect of applying CUR approximation or Nyström approximation is the column selection algorithm. Given an $m\times n$ matrix $A$, how do we choose $r$ columns that approximate the column space of $A$ for use in downstream applications like CUR or Nyström? For more about CUR approximation and the column subset selection problem, see my previous posts on [CUR decomposition](../cur-decomposition/) and [column subset selection](../column-subset-selection/). In this post, we will test and compare some of the most popular methods for column subset selection.

My goal with this blog, as with my other posts, is to make it as accessible to non-specialists as possible. I will give a quick description of each algorithm, along with the [Python implementation](./algorithms.py) I used in the experiment.[^implementations] I will also look at which ones to pick depending on your goal and the type of matrix you are working with.

[^implementations]: Uniform sampling uses NumPy. RandLUPP and CPQR call SciPy, and ARP uses DPPy. For RPQR and Osinsky’s method I use the pivot rules in the cited papers, with SciPy’s BLAS routines for the matrix updates.

The methods compared in this post are:

1. **Uniform sampling.** Choose $r$ distinct columns uniformly at random.
2. **Column-pivoted QR (CPQR).** At each step of the QR factorisation, choose the column whose residual has the largest norm. This is the column least well represented by the ones we have already chosen. I take the first $r$ pivots returned by SciPy’s deterministic fixed-rank interpolative decomposition. [SciPy implementation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.linalg.interpolative.interp_decomp.html) · [Businger and Golub](https://doi.org/10.1007/BF01436084)
3. **Randomised LU with partial pivoting (RandLUPP).** Form $r$ Gaussian random linear combinations of the rows of $A$. Apply LU with partial row pivoting to the transpose of this sketch. Its pivot rows identify columns of $A$. [Dong and Martinsson](https://arxiv.org/abs/2104.05877)
4. **Randomly pivoted QR (RPQR).** At each step of the QR factorisation, choose a column at random with probability proportional to the squared norm of its residual. I recompute these norms after each Householder step so that the sampling weights remain accurate when the residuals are small. [Chen, Epperly, Tropp and Webber, Appendix B](https://doi.org/10.1002/cpa.22234)
5. **Adaptive randomised pivoting (ARP).** Take an orthonormal basis for the leading $r$-dimensional right singular subspace of $A$, then apply RPQR to the transpose of this basis. DPPy’s projection sampler implements the same sequential sampling rule. [DPPy](https://jmlr.org/papers/v20/19-179.html) · [Cortinovis and Kressner](https://doi.org/10.1137/24M1719189)
6. **Osinsky’s method.** This deterministic method uses a single SVD. Its squared Frobenius projection error is at most $r+1$ times the optimal squared rank-$r$ approximation error. [Osinsky](https://doi.org/10.1016/j.laa.2025.07.016) · [Author’s Fortran implementation](https://github.com/RodniO/Projective-volume-low-rank/blob/ccda06cf2ff82c531176da563a1837550d272836/src/ModAppr.f90#L879-L995)

## Comparing the methods

Let $C$ contain the $r$ columns we have chosen from $A$. We compare the algorithms by their runtime and their relative Frobenius norm error,

$$
\frac{\|A-CC^\dagger A\|_F}{\|A\|_F}.
$$

<link rel="stylesheet" href="./style.css">

<figure class="cssp-figure" id="explorer" aria-label="Interactive column selection experiment">
  <div class="cssp-controls">
    <div class="cssp-primary">
      <label class="cssp-field" for="cssp-matrix">Matrix family
        <select id="cssp-matrix">
          <option value="kernel">Gaussian kernel</option><option value="sparse">Sparse features</option>
          <option value="low">Low coherence</option><option value="high">High coherence</option>
        </select>
      </label>
      <div class="cssp-field cssp-slider">
        <label for="cssp-rank">target number of columns <output id="cssp-budget-value" for="cssp-rank">8</output></label>
        <input id="cssp-rank" type="range" min="5" max="50" value="8" step="1">
      </div>
    </div>
    <fieldset class="cssp-methods"><legend>Compare methods</legend><div id="cssp-method-checks"></div></fieldset>
  </div>

  <div class="cssp-plot-head">
    <strong id="cssp-plot-title">Projection error</strong>
    <div class="cssp-switch" role="group" aria-label="Plot metric">
      <button type="button" data-view="error" aria-pressed="true">Error</button>
      <button type="button" data-view="time" aria-pressed="false">Runtime</button>
    </div>
  </div>
  <div id="cssp-plot-wrap"><svg id="cssp-plot" role="img" aria-label="Median relative Frobenius projection error by matrix size"></svg><div id="cssp-tooltip" hidden></div></div>
  <div class="cssp-plot-options">
    <label id="cssp-error-scale-control" for="cssp-error-scale">Error scale
      <select id="cssp-error-scale"><option value="relative" selected>Relative (%)</option><option value="raw">Frobenius norm</option></select>
    </label>
    <label><input type="checkbox" id="cssp-spread"> Trial spread</label>
    <label id="cssp-svd-control"><input type="checkbox" id="cssp-svd" checked> SVD reference</label>
  </div>
  <div class="cssp-values">
    <div class="cssp-readout-controls">
      <label for="cssp-size">Inspect matrix size <select id="cssp-size"></select></label>
      <strong id="cssp-values-heading"></strong>
    </div>
    <div id="cssp-metric-chips"></div>
  </div>

<noscript>Enable JavaScript to interact with the figure.</noscript>
</figure>

<details class="cssp-figure cssp-file-panel" id="your-matrix" open>
  <summary>BYOM (Bring your own matrix)</summary>
  <p>Have a matrix type of your own? Choose a NumPy <code>.npy</code> file containing a real, finite matrix with &lt;25 mil entries, be it square or rectangular.</p>
  <div class="cssp-file-inputs">
    <label class="cssp-field" for="cssp-file">Matrix file
      <input id="cssp-file" type="file" accept=".npy" aria-describedby="cssp-file-summary">
    </label>
    <label class="cssp-field" for="cssp-file-rank">target number of columns
      <input id="cssp-file-rank" type="number" value="15" min="1" step="1" required>
    </label>
  </div>
  <p id="cssp-file-summary"></p>
  <fieldset class="cssp-methods"><legend>Compare methods</legend><div id="cssp-file-methods">
    <label class="method-choice"><input type="checkbox" value="uniform"> Uniform</label>
    <label class="method-choice"><input type="checkbox" value="cpqr" checked> CPQR</label>
    <label class="method-choice"><input type="checkbox" value="randlu" checked> RandLUPP</label>
    <label class="method-choice"><input type="checkbox" value="rpqr"> RPQR</label>
    <label class="method-choice"><input type="checkbox" value="arp"> ARP</label>
    <label class="method-choice"><input type="checkbox" value="osinsky"> Osinsky</label>
  </div></fieldset>
  <div class="cssp-file-actions"><button type="button" id="cssp-file-run" disabled>Compare methods</button><button type="button" id="cssp-file-stop" hidden>Stop</button></div>
  <p id="cssp-file-status" role="status" aria-live="polite" aria-atomic="true"></p>
  <div id="cssp-file-results" hidden>
    <table class="cssp-file-table">
      <caption>One seeded selection per method. Times are medians of three samples on this device. Bars scale to the largest measured value in each column.</caption>
      <thead><tr><th scope="col">Inspect method</th><th scope="col">Relative Frobenius error</th><th scope="col">Selection time</th></tr></thead>
      <tbody id="cssp-file-rows"></tbody>
    </table>
    <dl class="cssp-file-winners" id="cssp-file-winners" hidden></dl>
    <div class="cssp-file-inspect">
      <strong id="cssp-file-pivot-heading"></strong>
      <pre id="cssp-file-pivots" tabindex="0" aria-labelledby="cssp-file-pivot-heading"></pre>
      <button type="button" id="cssp-file-copy-pivots">Copy column indices</button>
      <details class="cssp-file-detail">
        <summary>Use this selection in Python</summary>
        <p>Extract the <a href="./cssp-matrix-tools.zip" download>Python tools</a> beside your matrix. Use the copied indices to recover these exact columns, or rerun the selector with the seed shown below.</p>
        <pre id="cssp-file-code" tabindex="0" aria-label="Python code for the inspected selection"></pre>
        <button type="button" id="cssp-file-copy-code">Copy Python code</button>
      </details>
      <span id="cssp-file-copy-status" role="status" aria-live="polite"></span>
    </div>
  </div>
  <noscript>Enable JavaScript to compare methods in the browser.</noscript>
</details>

<script defer src="./data.js"></script>
<script defer src="./app.js"></script>
<script defer src="./matrix-results.js"></script>
<script defer src="./matrix-tool.js"></script>
