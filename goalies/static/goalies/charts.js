// Tiny dependency-free SVG chart helpers (works offline).
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const PALETTE = ["#1f4e9c", "#c0392b", "#1e8449", "#8e44ad", "#d68910", "#17a589"];
  let tipEl = null;
  function tip() {
    if (!tipEl) { tipEl = document.createElement("div"); tipEl.className = "tip"; document.body.appendChild(tipEl); }
    return tipEl;
  }
  function showTip(e, html) { const t = tip(); t.innerHTML = html; t.style.display = "block";
    t.style.left = (e.clientX + 12) + "px"; t.style.top = (e.clientY + 12) + "px"; }
  function hideTip() { tip().style.display = "none"; }
  function el(name, attrs, parent) {
    const n = document.createElementNS(NS, name);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  const fmt = (v, d = 2) => (v < 0 ? "−" : "+") + Math.abs(v).toFixed(d);
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  /**
   * series: [{name, color, band:[[x,lo,hi]], line:[[x,y]], dash:bool, dots:[[x,y,r,label]]}]
   * opts: {W,H,ylabel,xfmt,yfmt,zero:true,xticks}
   */
  function bandChart(svg, series, opts = {}) {
    const W = opts.W || 760, H = opts.H || 340, L = 50, R = 14, T = 18, B = 30;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.classList.add("chart"); svg.innerHTML = "";
    let xs = [], ys = [];
    series.forEach(s => {
      (s.band || []).forEach(p => { xs.push(p[0]); ys.push(p[1], p[2]); });
      (s.line || []).forEach(p => { xs.push(p[0]); ys.push(p[1]); });
      (s.dots || []).forEach(p => { if (p[1] !== null) { xs.push(p[0]); ys.push(p[1]); } });
    });
    if (!xs.length) return;
    let x0 = Math.min(...xs), x1 = Math.max(...xs); if (x0 === x1) { x0 -= 1; x1 += 1; }
    let lo = Math.min(...ys, opts.zero === false ? Infinity : 0), hi = Math.max(...ys, opts.zero === false ? -Infinity : 0);
    const step = opts.ystep || niceStep(hi - lo);
    lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
    const X = v => L + (v - x0) / (x1 - x0) * (W - L - R), Y = v => T + (hi - v) / (hi - lo) * (H - T - B);
    for (let v = lo; v <= hi + 1e-9; v += step) {
      el("line", { class: "grid", x1: L, x2: W - R, y1: Y(v), y2: Y(v) }, svg);
      el("text", { x: L - 6, y: Y(v) + 4, "text-anchor": "end" }, svg).textContent = (opts.yfmt || (a => (Math.abs(a) < 1e-9 ? 0 : a).toFixed(step < 1 ? 1 : 0)))(v);
    }
    if (opts.zero !== false && lo < 0 && hi > 0) el("line", { class: "zero", x1: L, x2: W - R, y1: Y(0), y2: Y(0) }, svg);
    if (opts.xstep) {
      for (let x = Math.ceil(x0 / opts.xstep) * opts.xstep; x <= x1 + 1e-9; x += opts.xstep)
        el("text", { x: X(x), y: H - 10, "text-anchor": "middle" }, svg).textContent = (opts.xfmt || String)(x + 0);
    } else {
      const span = x1 - x0, every = span > 14 ? 2 : 1;
      for (let x = Math.ceil(x0); x <= x1; x++) if ((x - Math.ceil(x0)) % every === 0)
        el("text", { x: X(x), y: H - 10, "text-anchor": "middle" }, svg).textContent = (opts.xfmt || String)(x);
    }
    if (opts.xlabel) el("text", { x: W - R, y: H - 22, "text-anchor": "end" }, svg).textContent = opts.xlabel;
    if (opts.ylabel) el("text", { x: L, y: 11 }, svg).textContent = opts.ylabel;
    series.forEach((s, i) => {
      const c = s.color || PALETTE[i % PALETTE.length];
      if (s.band && s.band.length) {
        const pts = s.band.map(p => X(p[0]) + "," + Y(p[2])).concat(s.band.slice().reverse().map(p => X(p[0]) + "," + Y(p[1])));
        el("polygon", { points: pts.join(" "), fill: c, opacity: s.bandOpacity || 0.15 }, svg);
      }
      if (s.line && s.line.length) {
        const d = s.line.map((p, k) => (k ? "L" : "M") + X(p[0]) + "," + Y(p[1])).join(" ");
        el("path", { d, fill: "none", stroke: c, "stroke-width": s.width || 2.5, "stroke-dasharray": s.dash ? "6 4" : "" }, svg);
      }
      (s.dots || []).forEach(p => {
        if (p[1] === null) return;
        const dot = el("circle", { cx: X(p[0]), cy: Y(p[1]), r: p[2] || 3.5, fill: s.dotColor || css("--dot") || "#888", opacity: .85 }, svg);
        if (p[3]) { dot.addEventListener("mousemove", e => showTip(e, p[3])); dot.addEventListener("mouseleave", hideTip); }
      });
    });
    // hover crosshair with values of every series at nearest x
    if (opts.hover) {
      const guide = el("line", { x1: 0, x2: 0, y1: T, y2: H - B, stroke: css("--mut"), "stroke-dasharray": "3 3", opacity: 0 }, svg);
      const hit = el("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "transparent" }, svg);
      hit.addEventListener("mousemove", e => {
        const box = svg.getBoundingClientRect();
        const vx = x0 + ((e.clientX - box.left) / box.width * W - L) / (W - L - R) * (x1 - x0);
        const x = Math.round(vx);
        guide.setAttribute("x1", X(x)); guide.setAttribute("x2", X(x)); guide.setAttribute("opacity", .6);
        const html = opts.hover(x);
        if (html) showTip(e, html); else hideTip();
      });
      hit.addEventListener("mouseleave", () => { guide.setAttribute("opacity", 0); hideTip(); });
      svg.querySelectorAll("circle").forEach(cn => svg.appendChild(cn)); // dots above hit area
    }
    return { X, Y };
  }

  function niceStep(range) {
    const raw = range / 6, p = Math.pow(10, Math.floor(Math.log10(raw || 1))), n = raw / p;
    return (n < 1.5 ? 1 : n < 3 ? 2 : n < 7 ? 5 : 10) * p;
  }

  function histogram(svg, edges, counts, opts = {}) {
    const W = opts.W || 760, H = opts.H || 260, L = 40, R = 14, T = 14, B = 34;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.classList.add("chart"); svg.innerHTML = "";
    const x0 = edges[0], x1 = edges[edges.length - 1], mx = Math.max(...counts), tot = counts.reduce((a, b) => a + b, 0);
    const X = v => L + (v - x0) / (x1 - x0) * (W - L - R), Y = v => T + (1 - v / mx) * (H - T - B);
    counts.forEach((c, i) => {
      const mid = (edges[i] + edges[i + 1]) / 2;
      const col = opts.colorBy ? opts.colorBy(mid) : css("--blue");
      const r = el("rect", { x: X(edges[i]) + 1, y: Y(c), width: Math.max(1, X(edges[i + 1]) - X(edges[i]) - 2), height: Y(0) - Y(c), fill: col, opacity: .75 }, svg);
      r.addEventListener("mousemove", e => showTip(e, `${edges[i].toFixed(1)} to ${edges[i + 1].toFixed(1)}: <b>${(100 * c / tot).toFixed(1)}%</b>`));
      r.addEventListener("mouseleave", hideTip);
    });
    const step = niceStep(x1 - x0);
    for (let v = Math.ceil(x0 / step) * step; v <= x1; v += step)
      el("text", { x: X(v), y: H - 16, "text-anchor": "middle" }, svg).textContent = v.toFixed(0);
    if (x0 < 0 && x1 > 0) el("line", { class: "zero", x1: X(0), x2: X(0), y1: T, y2: H - B }, svg);
    if (opts.xlabel) el("text", { x: (L + W - R) / 2, y: H - 2, "text-anchor": "middle" }, svg).textContent = opts.xlabel;
  }

  // Horizontal interval bars (forest plot): rows [{label, mean, lo, hi, href}]
  function forest(svg, rows, opts = {}) {
    const W = opts.W || 760, rowH = 20, T = 16, B = 26, L = opts.L || 60, R = 14;
    const H = T + B + rows.length * rowH;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.classList.add("chart"); svg.innerHTML = "";
    let lo = Math.min(0, ...rows.map(r => r.lo)), hi = Math.max(0, ...rows.map(r => r.hi));
    const step = niceStep(hi - lo); lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
    const X = v => L + (v - lo) / (hi - lo) * (W - L - R);
    for (let v = lo; v <= hi + 1e-9; v += step) {
      el("line", { class: "grid", x1: X(v), x2: X(v), y1: T, y2: H - B }, svg);
      el("text", { x: X(v), y: H - 8, "text-anchor": "middle" }, svg).textContent = fmt(v, step < 1 ? 1 : 0);
    }
    el("line", { class: "zero", x1: X(0), x2: X(0), y1: T, y2: H - B }, svg);
    rows.forEach((r, i) => {
      const y = T + i * rowH + rowH / 2;
      const c = r.mean >= 0 ? css("--green") : css("--red");
      el("text", { x: L - 8, y: y + 4, "text-anchor": "end" }, svg).textContent = r.label;
      el("line", { x1: X(r.lo), x2: X(r.hi), y1: y, y2: y, stroke: c, "stroke-width": 4, opacity: .4, "stroke-linecap": "round" }, svg);
      const d = el("circle", { cx: X(r.mean), cy: y, r: 4.5, fill: c }, svg);
      d.addEventListener("mousemove", e => showTip(e, `<b>${r.label}</b><br>${fmt(r.mean)} (80%: ${fmt(r.lo)} to ${fmt(r.hi)})`));
      d.addEventListener("mouseleave", hideTip);
    });
    if (opts.xlabel) el("text", { x: L, y: 11 }, svg).textContent = opts.xlabel;
  }

  function sortableTable(table) {
    const ths = table.querySelectorAll("thead th");
    ths.forEach((th, i) => th.addEventListener("click", () => {
      const asc = th.classList.contains("sorted") && !th.classList.contains("asc");
      ths.forEach(t => t.classList.remove("sorted", "asc"));
      th.classList.add("sorted"); if (asc) th.classList.add("asc");
      const body = table.tBodies[0], rows = Array.from(body.rows);
      const val = r => { const c = r.cells[i]; const v = c.dataset.v !== undefined ? c.dataset.v : c.textContent.trim();
        const n = parseFloat(v); return isNaN(n) ? (v === "" || v === "—" ? null : v.toLowerCase()) : n; };
      rows.sort((a, b) => { const x = val(a), y = val(b);
        if (x === null) return 1; if (y === null) return -1;
        return (x < y ? -1 : x > y ? 1 : 0) * (asc ? 1 : -1); });
      rows.forEach(r => body.appendChild(r));
    }));
  }

  window.GC = { bandChart, histogram, forest, sortableTable, fmt, PALETTE, showTip, hideTip };
})();
