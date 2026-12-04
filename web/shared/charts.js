// Grafik SVG buatan sendiri (garis & batang) — tanpa library pihak ketiga, lolos CSP (tanpa style inline:
// warna & huruf diatur kelas CSS `.ch-*` di base.css; geometri lewat atribut SVG).
// Nilai di sini selalu angka 0–100 (nilai/persen); `null` = tidak ada data (garis terputus, batang kosong).
const NS = "http://www.w3.org/2000/svg";

function s(tag, attrs = {}, ...kids) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined && v !== false) n.setAttribute(k, String(v));
  for (const c of kids.flat()) if (c) n.append(typeof c === "string" ? document.createTextNode(c) : c);
  return n;
}

const fmt = (v) => (Number.isInteger(v) ? String(v) : v.toFixed(1).replace(".", ","));
const isNum = (v) => typeof v === "number" && Number.isFinite(v);

function frame({ width, height, label, desc }) {
  const svg = s("svg", { viewBox: `0 0 ${width} ${height}`, class: "ch", role: "img", "aria-label": label,
    preserveAspectRatio: "xMidYMid meet" });
  svg.append(s("title", {}, label));
  if (desc) svg.append(s("desc", {}, desc));
  return svg;
}

/** Garis horizontal bantu + label sumbu-Y. `mark` = garis acuan (mis. batas naik level 80). */
function grid(svg, { x0, x1, y, ticks, mark }) {
  for (const t of ticks) {
    svg.append(s("line", { class: t === mark ? "ch-mark" : "ch-grid", x1: x0, x2: x1, y1: y(t), y2: y(t) }));
    svg.append(s("text", { class: "ch-axis", x: x0 - 6, y: y(t) + 3.5, "text-anchor": "end" }, String(t)));
  }
}

/**
 * Grafik garis: beberapa seri pada sumbu-X yang sama.
 * series = [{ name, values: (number|null)[] }] — kelas warna ch-s0, ch-s1, … menurut urutan.
 * Mengembalikan elemen <figure> berisi SVG + legenda (nama seri) agar tidak bergantung pada warna saja.
 */
export function lineChart({ labels, series, min = 40, max = 100, mark = 80, width = 560, height = 220, label = "Grafik garis",
  ticks = [50, 60, 70, 80, 90, 100] }) {
  const m = { l: 34, r: 14, t: 14, b: 28 };
  const x0 = m.l;
  const x1 = width - m.r;
  const y = (v) => m.t + (1 - (Math.min(max, Math.max(min, v)) - min) / (max - min)) * (height - m.t - m.b);
  const x = (i) => (labels.length === 1 ? (x0 + x1) / 2 : x0 + (i * (x1 - x0)) / (labels.length - 1));
  const svg = frame({ width, height, label,
    desc: series.map((se) => `${se.name}: ${se.values.map((v, i) => `${labels[i]} ${isNum(v) ? fmt(v) : "tidak ada"}`).join(", ")}`).join(". ") });
  grid(svg, { x0, x1, y, ticks, mark });
  labels.forEach((l, i) => svg.append(s("text", { class: "ch-axis", x: x(i), y: height - 8, "text-anchor": "middle" }, l)));
  series.forEach((se, si) => {
    let d = "";
    let pen = false; // true = titik sebelumnya ada → sambung; nilai kosong memutus garis
    se.values.forEach((v, i) => {
      if (!isNum(v)) { pen = false; return; }
      d += `${pen ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`;
      pen = true;
    });
    const g = s("g", { class: `ch-s${si}` });
    if (d) g.append(s("path", { class: "ch-line", d }));
    se.values.forEach((v, i) => {
      if (!isNum(v)) return;
      g.append(s("circle", { class: "ch-dot", cx: x(i).toFixed(1), cy: y(v).toFixed(1), r: 3.6 }, s("title", {}, `${se.name} · ${labels[i]}: ${fmt(v)}`)));
    });
    svg.append(g);
  });
  return withLegend(svg, series.map((se, i) => [se.name, `ch-s${i}`]));
}

/**
 * Grafik batang vertikal. items = [{ label, value (number|null), cls? }]; garis acuan `mark` (mis. 80).
 * Nilai ditulis di atas batang.
 */
export function barChart({ items, min = 0, max = 100, mark = 80, width = 560, height = 200, label = "Grafik batang",
  ticks = [0, 20, 40, 60, 80, 100] }) {
  const m = { l: 34, r: 14, t: 18, b: 28 };
  const x0 = m.l;
  const x1 = width - m.r;
  const y = (v) => m.t + (1 - (Math.min(max, Math.max(min, v)) - min) / (max - min)) * (height - m.t - m.b);
  const svg = frame({ width, height, label,
    desc: items.map((it) => `${it.label}: ${isNum(it.value) ? fmt(it.value) : "tidak ada"}`).join(", ") });
  grid(svg, { x0, x1, y, ticks: mark !== null && !ticks.includes(mark) ? [...ticks, mark].sort((a, b) => a - b) : ticks, mark });
  const slot = (x1 - x0) / Math.max(items.length, 1);
  const bw = Math.min(46, slot * 0.6);
  items.forEach((it, i) => {
    const cx = x0 + slot * (i + 0.5);
    svg.append(s("text", { class: "ch-axis", x: cx, y: height - 8, "text-anchor": "middle" }, it.label));
    if (!isNum(it.value)) return;
    const top = y(it.value);
    svg.append(s("rect", { class: `ch-bar ${it.cls || ""}`.trim(), x: (cx - bw / 2).toFixed(1), y: top.toFixed(1), width: bw.toFixed(1),
      height: Math.max(0, y(min) - top).toFixed(1), rx: 4 }, s("title", {}, `${it.label}: ${fmt(it.value)}`)));
    svg.append(s("text", { class: "ch-val", x: cx, y: Math.max(11, top - 5), "text-anchor": "middle" }, fmt(it.value)));
  });
  return withLegend(svg, []);
}

/** Batang horizontal sederhana untuk daftar peringkat: items = [{label, value, cls?, note?}]. */
export function hbarChart({ items, max = 100, width = 560, rowH = 26, label = "Grafik batang" }) {
  const lw = 130;
  const height = items.length * rowH + 6;
  const svg = frame({ width, height, label, desc: items.map((it) => `${it.label}: ${isNum(it.value) ? fmt(it.value) : "tidak ada"}`).join(", ") });
  items.forEach((it, i) => {
    const yy = i * rowH + 3;
    svg.append(s("text", { class: "ch-axis ch-name", x: lw - 8, y: yy + rowH / 2 + 1, "text-anchor": "end" }, it.label));
    svg.append(s("rect", { class: "ch-track", x: lw, y: yy + 4, width: width - lw - 44, height: rowH - 10, rx: 4 }));
    if (!isNum(it.value)) return;
    svg.append(s("rect", { class: `ch-bar ${it.cls || ""}`.trim(), x: lw, y: yy + 4, width: ((width - lw - 44) * Math.max(0, Math.min(max, it.value))) / max,
      height: rowH - 10, rx: 4 }, s("title", {}, `${it.label}: ${fmt(it.value)}`)));
    svg.append(s("text", { class: "ch-val", x: width - 40, y: yy + rowH / 2 + 1, "text-anchor": "start" }, fmt(it.value)));
  });
  return withLegend(svg, []);
}

function withLegend(svg, legend) {
  const fig = document.createElement("figure");
  fig.className = "ch-fig";
  fig.append(svg);
  if (legend.length > 1) {
    const ul = document.createElement("ul");
    ul.className = "ch-legend";
    for (const [name, cls] of legend) {
      const li = document.createElement("li");
      li.className = cls;
      const sw = document.createElement("span");
      sw.className = "ch-sw";
      sw.setAttribute("aria-hidden", "true");
      li.append(sw, document.createTextNode(name));
      ul.append(li);
    }
    fig.append(ul);
  }
  return fig;
}
