// Tampilan dashboard pemantauan Tahfidz (tahap 4), dipakai bersama PWA guru dan admin web (mode baca).
// Semua DOM lewat `el` (teks dari server selalu text node). Angka sudah dihitung server — di sini hanya ditampilkan.
import { BULAN, el } from "./format.js";
import { barChart, lineChart } from "./charts.js";

export const PRED = { mumtaz: "Mumtaz", jayyid: "Jayyid", maqbul: "Maqbul", rasib: "Rasib" };
export const angka = (v) => (v === null || v === undefined ? "–" : Number(v).toFixed(2).replace(".", ","));
export const persen = (v) => (v === null || v === undefined ? "–" : `${Number(v).toFixed(v % 1 === 0 ? 0 : 1).replace(".", ",")}%`);
const MEDAL = ["🥇", "🥈", "🥉"];

export function chip(pred, cls = "") {
  return pred ? el("span", { class: `dash-chip dash-chip-${pred} ${cls}`.trim() }, PRED[pred]) : null;
}

/** "91,50 Mumtaz" */
function nilai(n, digits = 2) {
  if (!n || n.nilai === null || n.nilai === undefined) return el("span", { class: "muted" }, "–");
  return el("span", {}, Number(n.nilai).toFixed(digits).replace(".", ","), " ", chip(n.predikat));
}

const NAIK = {
  ya: ["✅", "Memenuhi"],
  belum_ujian: ["⚠️", "Belum ujian"],
  tidak: ["❌", "Belum memenuhi"],
};
const GAGAL = { ujian: "ujian", ziyadah: "ziyadah", murajaah: "murajaah", kehadiran: "kehadiran" };

function naikCell(m) {
  const [ico, text] = NAIK[m.naik.status];
  const why = m.naik.status === "tidak" ? `gagal: ${m.naik.gagal.map((g) => GAGAL[g]).join(", ")}` : null;
  const tip = m.naik.syarat.map((s) => `${s.lulus === null ? "…" : s.lulus ? "✓" : "✗"} ${s.label}`).join("\n");
  return el("span", { class: "naik", title: tip }, `${ico} `, m.naik.status === "ya" ? null : el("span", { class: "sr-only" }, text),
    why ? el("span", { class: "why" }, why) : m.naik.status === "belum_ujian" ? el("span", { class: "why" }, "belum ujian") : null);
}

// --- kartu ringkas & papan peringkat ---------------------------------------------------------------

function statCard(k, v, s) {
  return el("div", { class: "dash-stat" }, el("div", { class: "k" }, k), el("div", { class: "v" }, v), s ? el("div", { class: "s" }, s) : null);
}

function avgStat(k, n, extra) {
  return statCard(k, n.nilai === null ? "–" : [angka(n.nilai), " ", chip(n.predikat)], extra);
}

export function ringkasCards(r) {
  return el("div", { class: "dash-stats" },
    statCard("Murid", String(r.murid), `${r.pertemuan} pertemuan bulan ini`),
    statCard("Kehadiran", persen(r.hadir_pct), "hadir ÷ (hadir+izin+alpa)"),
    avgStat("Rata-rata ziyadah", r.ziyadah),
    avgStat("Rata-rata murajaah", r.murajaah),
    statCard("Ujian selesai", `${r.ujian_selesai}/${r.ujian_total}`, r.belum_ujian ? `${r.belum_ujian} belum ujian` : "semua sudah ujian"),
    statCard("Siap naik level", String(r.siap_naik), "memenuhi 4 syarat"));
}

const BOARDS = [["ujian", "Ujian terbaik"], ["ziyadah", "Ziyadah terbaik"], ["murajaah", "Murajaah terbaik"], ["level", "Level tertinggi"]];

function board(title, list, kind, { withKelas = false } = {}) {
  return el("section", { class: "dash-board" }, el("h3", {}, title),
    list.length
      ? el("ol", {}, list.map((b) => el("li", {},
        el("span", { class: "rk" }, String(b.rank)),
        el("span", { class: "nm" }, b.nama, withKelas && b.kelas ? el("small", {}, ` · ${b.kelas}`) : null),
        el("span", { class: "val" }, kind === "level" ? `Lv ${b.nilai}` : angka(b.nilai)))))
      : el("p", { class: "none" }, "Belum ada nilai."));
}

export function boards(papan) {
  return el("div", { class: "dash-boards" }, BOARDS.map(([k, t]) => board(t, papan[k] || [], k)));
}

function podium(d) {
  const top = d.overall_top;
  if (!top.length) return null;
  return el("p", { class: "dash-podium" },
    el("span", { class: "lead" }, d.sementara ? "Overall sementara" : "Overall"),
    top.map((t) => el("span", {}, `${MEDAL[t.peringkat - 1] || `${t.peringkat}.`} ${t.nama} `, el("b", {}, angka(t.overall)))),
    d.sementara ? el("span", { class: "dash-chip dash-chip-info" }, "sementara — belum ada ujian") : null);
}

// --- tabel peringkat -------------------------------------------------------------------------------

const hadirText = (h) => `${h.H}/${h.penyebut}`;
const COLS = [
  { key: "peringkat", label: "#", cls: "c-rk", get: (m) => m.peringkat, text: (m) => (m.peringkat ?? "–"), asc: true },
  { key: "nama", label: "Murid", cls: "c-nm", get: (m) => m.nama.toLowerCase(), asc: true, nameCol: true },
  { key: "level", label: "Lv", cls: "c-lv num", get: (m) => m.level, label_m: "Level" },
  { key: "hadir", label: "Hadir", cls: "c-hd", get: (m) => m.hadir.pct, label_m: "Kehadiran" },
  { key: "ujian", label: "Ujian", cls: "c-uj", get: (m) => m.ujian.nilai, label_m: "Ujian" },
  { key: "ziyadah", label: "Ziyadah", cls: "c-zy", get: (m) => m.ziyadah.nilai, label_m: "Ziyadah" },
  { key: "murajaah", label: "Murajaah", cls: "c-mr", get: (m) => m.murajaah.nilai, label_m: "Murajaah" },
  { key: "overall", label: "Overall", cls: "c-ov num", get: (m) => m.overall ?? null, label_m: "Overall" },
  { key: "naik", label: "Naik", cls: "c-nk", get: (m) => ({ ya: 3, belum_ujian: 2, tidak: 1 })[m.naik.status], label_m: "Naik level" },
];

function cellFor(col, m) {
  switch (col.key) {
    case "peringkat": return m.peringkat ? String(m.peringkat) : "–";
    case "nama": return [el("button", { class: "nm-btn", type: "button" }, m.nama),
      m.overall_mode === "belum_ujian" ? el("span", { class: "sub" }, "belum ujian") : null];
    case "level": return String(m.level);
    case "hadir": return [hadirText(m.hadir), el("span", { class: "sub" }, `${persen(m.hadir.pct)}${m.hadir.S ? ` · S${m.hadir.S}` : ""}`)];
    case "ujian": return nilai(m.ujian, 1);
    case "ziyadah": return nilai(m.ziyadah, 1);
    case "murajaah": return nilai(m.murajaah, 1);
    case "overall": return m.overall === null ? el("span", { class: "muted" }, "–")
      : [angka(m.overall), m.overall_mode === "sementara" ? el("span", { class: "sub" }, "sementara") : null];
    case "naik": return naikCell(m);
    default: return "";
  }
}

export function muridTable(rows, onMurid) {
  let sort = { key: null, dir: 1 }; // null = urutan server (peringkat overall)
  const origin = new Map(rows.map((m, i) => [m.murid_id, i]));
  const tbody = el("tbody");
  const ths = new Map();

  function sorted() {
    if (!sort.key) return rows;
    const col = COLS.find((c) => c.key === sort.key);
    return [...rows].sort((a, b) => {
      const va = col.get(a);
      const vb = col.get(b);
      if ((va === null || va === undefined) !== (vb === null || vb === undefined)) return va === null || va === undefined ? 1 : -1;
      if (va === vb || va === null || va === undefined) return origin.get(a.murid_id) - origin.get(b.murid_id);
      return (va < vb ? -1 : 1) * sort.dir;
    });
  }

  function draw() {
    tbody.replaceChildren(...sorted().map((m) => {
      const tr = el("tr", { class: "dash-row" + (m.overall_mode === "belum_ujian" ? " belum" : ""), tabindex: "0" },
        COLS.map((c) => el("td", { class: c.cls, "data-label": c.label_m || null }, cellFor(c, m))));
      tr.addEventListener("click", () => onMurid(m.murid_id));
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === tr) onMurid(m.murid_id); });
      return tr;
    }));
    for (const [k, th] of ths) th.setAttribute("aria-sort", sort.key === k ? (sort.dir === 1 ? "ascending" : "descending") : "none");
  }

  const head = el("tr", {}, COLS.map((c) => {
    const th = el("th", { scope: "col", class: c.cls }, el("button", { class: "sort", type: "button", title: `Urutkan menurut ${c.label}` }, c.label));
    ths.set(c.key, th);
    th.firstChild.addEventListener("click", () => {
      // Klik pertama: nilai tertinggi dulu (nama & peringkat: A→Z / 1→n); klik lagi membalik; ketiga: kembali ke bawaan.
      const first = c.asc ? 1 : -1;
      if (sort.key !== c.key) sort = { key: c.key, dir: first };
      else if (sort.dir === first) sort = { key: c.key, dir: -first };
      else sort = { key: null, dir: 1 };
      draw();
    });
    return th;
  }));
  draw();
  return el("div", { class: "dash-scroll" }, el("table", { class: "dash-table" }, el("thead", {}, head), tbody));
}

/** Blok modul umum (tahap 6): kartu ringkas, rata-rata per kolom predikat, tabel murid. Tanpa peringkat. */
export function umumSection(u, { judul = true } = {}) {
  const nodes = [];
  if (judul) nodes.push(el("h2", { class: "dash-h" }, "Modul umum"));
  nodes.push(el("div", { class: "dash-stats" },
    statCard("Murid", String(u.murid), `${u.pertemuan} pertemuan bulan ini`),
    statCard("Kehadiran", persen(u.hadir_pct), "hadir ÷ (hadir+izin+alpa)"),
    u.kolom.map((k) => statCard(`Rata-rata ${k.label}`, k.rata.nilai === null ? "–" : [angka(k.rata.nilai), " ", chip(k.rata.predikat)],
      `${k.murid_ternilai} murid dinilai`)),
    u.kolom_kelas.map((k) => statCard(`${k.label} (kelas)`, k.nilai === null ? "–" : [angka(k.nilai), " ", chip(k.predikat)],
      `${k.n} pertemuan`))));
  if (!u.pertemuan) nodes.push(el("p", { class: "dash-note" }, "Belum ada pertemuan modul umum pada bulan ini."));
  else if (!u.baris.length) nodes.push(el("p", { class: "dash-note" }, "Belum ada murid aktif di kelas ini."));
  else {
    nodes.push(el("div", { class: "dash-scroll" }, el("table", { class: "dash-table dash-umum" },
      el("thead", {}, el("tr", {},
        el("th", { scope: "col", class: "c-nm" }, el("span", { class: "sort" }, "Murid")),
        el("th", { scope: "col", class: "c-hd" }, el("span", { class: "sort" }, "Hadir")),
        u.kolom.map((k) => el("th", { scope: "col" }, el("span", { class: "sort" }, k.label))),
        el("th", { scope: "col", class: "num" }, el("span", { class: "sort" }, "Terisi")))),
      el("tbody", {}, u.baris.map((m) => el("tr", { class: "dash-row static" },
        el("td", { class: "c-nm", "data-label": "" }, el("b", {}, m.nama)),
        el("td", { class: "c-hd", "data-label": "Kehadiran" }, `${m.hadir.H}/${m.hadir.penyebut}`,
          el("span", { class: "sub" }, `${persen(m.hadir.pct)}${m.hadir.S ? ` · S${m.hadir.S}` : ""}`)),
        u.kolom.map((k) => el("td", { "data-label": k.label }, m.nilai[k.key] ? nilai(m.nilai[k.key]) : el("span", { class: "muted" }, "–"))),
        el("td", { class: "num", "data-label": "Terisi" }, String(m.terisi))))))));
    nodes.push(el("p", { class: "dash-note" }, "Kolom bertipe predikat dirata-rata dengan bobot Mumtaz 90, Jayyid 80, Maqbul 70, Rasib 50. "
      + "Kelas modul umum tidak ikut peringkat."));
  }
  return nodes;
}

/** Dashboard kelas lengkap (§5.2): kartu ringkas, baris overall, 4 papan, tabel bisa diurutkan. Kelas modul umum
 *  (d.tahfidz === false) hanya menampilkan blok umum. */
export function renderDashboard(d, { onMurid }) {
  if (d.tahfidz === false) return el("div", { class: "dash" }, umumSection(d.umum, { judul: false }));
  return el("div", { class: "dash" },
    ringkasCards(d.ringkasan),
    podium(d),
    boards(d.papan),
    d.murid.length
      ? [muridTable(d.murid, onMurid),
        el("p", { class: "dash-note" }, "Klik judul kolom untuk mengurutkan, klik baris untuk melihat detail murid. "
          + "Skor overall (30% ujian + 30% ziyadah + 30% murajaah + 10% kehadiran) hanya dipakai untuk urutan; "
          + "nilai akhir bulan tetap tiga nilai terpisah. Murid yang belum ujian ditaruh di bawah tanpa peringkat.")]
      : el("p", { class: "dash-note" }, "Belum ada murid aktif di kelas ini."),
    d.umum ? umumSection(d.umum) : null);
}

/** Peringkat lintas kelas Tahfidz (admin): overall + 4 papan, 10 teratas. */
export function renderLintas(l) {
  const p = l.peringkat;
  const sets = [["Overall", p.overall, "overall"], ["Ujian", p.ujian, "ujian"], ["Ziyadah", p.ziyadah, "ziyadah"],
    ["Murajaah", p.murajaah, "murajaah"], ["Level", p.level, "level"]];
  return el("div", { class: "dash-lintas" }, sets.map(([title, list, kind]) => board(
    kind === "overall" && l.sementara ? "Overall (sementara)" : title, list, kind, { withKelas: true })));
}

// --- detail murid -----------------------------------------------------------------------------------

const shortPeriod = (p) => BULAN[Number(p.slice(5)) - 1].slice(0, 3);

export function syaratList(naik) {
  const text = { ujian: (s) => (s.lulus === null ? "belum ujian" : angka(s.nilai)), ziyadah: (s) => angka(s.nilai),
    murajaah: (s) => angka(s.nilai), kehadiran: (s) => `${s.nilai} kali` };
  return el("ul", { class: "dash-syarat" }, naik.syarat.map((s) => el("li", {},
    el("span", { class: s.lulus === null ? "wait" : s.lulus ? "ok" : "no", "aria-hidden": "true" }, s.lulus === null ? "…" : s.lulus ? "✓" : "✗"),
    el("span", {}, `${s.label} — `, el("b", {}, text[s.kode](s)), s.lulus === null ? "" : s.lulus ? " (memenuhi)" : " (belum)"))));
}

function calendar(p) {
  const [y, m] = p.period.split("-").map(Number);
  const days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const lead = (new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 6) % 7; // Senin = 0
  const byDay = new Map();
  for (const k of p.kalender) {
    const d = Number(k.date.slice(8));
    if (!byDay.has(d)) byDay.set(d, []);
    byDay.get(d).push(k);
  }
  const cells = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"].map((h) => el("div", { class: "dow" }, h));
  for (let i = 0; i < lead; i++) cells.push(el("div", { class: "day blank" }));
  for (let d = 1; d <= days; d++) {
    const ks = byDay.get(d) || [];
    cells.push(el("div", { class: "day" }, el("b", {}, String(d)),
      ks.map((k) => el("span", { class: `st ${k.status || ""}`, title: `${k.session_name}${k.mode === "tajwid" ? " · Tajwid & Tahsin" : ""}: `
        + `${({ H: "Hadir", S: "Sakit", I: "Izin", A: "Alpa" })[k.status] || "belum diabsen"}` }, k.status || "?"))));
  }
  return el("div", {}, el("div", { class: "dash-cal", role: "img",
    "aria-label": `Kalender kehadiran ${p.period_label}: ${p.kalender.map((k) => `${Number(k.date.slice(8))} ${k.status || "belum diabsen"}`).join(", ") || "tidak ada pertemuan"}` }, cells),
  el("p", { class: "dash-legend" }, el("span", {}, "H hadir"), el("span", {}, "S sakit"), el("span", {}, "I izin"), el("span", {}, "A alpa"),
    el("span", {}, "? belum diabsen")));
}

/** Bagian profil murid: stat, syarat naik level, riwayat level, grafik, ujian, kalender. */
export function profilSections(p) {
  const r = p.rekap;
  const nodes = [];
  if (r) {
    nodes.push(el("div", { class: "dash-stats" },
      statCard("Peringkat overall", r.peringkat ? `${r.peringkat} dari ${p.jumlah_murid}` : "–",
        r.overall_mode === "belum_ujian" ? "belum ujian" : r.overall_mode === "sementara" ? `sementara · skor ${angka(r.overall)}` : `skor ${angka(r.overall)} (hanya untuk urutan)`),
      statCard("Nilai ujian", r.ujian.nilai === null ? "–" : [angka(r.ujian.nilai), " ", chip(r.ujian.predikat)], "bulan ini"),
      avgStat("Rata-rata ziyadah", r.ziyadah, `${r.ziyadah.n} setoran${p.ringkasan && r.ziyadah.n ? ` · ${p.ringkasan.ziyadah.jumlah}` : ""}`),
      avgStat("Rata-rata murajaah", r.murajaah, r.murajaah.pr !== null || r.murajaah.ulang !== null
        ? `PR ${angka(r.murajaah.pr)} · ulang ${angka(r.murajaah.ulang)}${p.ringkasan ? ` · ${p.ringkasan.murajaah.jumlah}` : ""}` : "belum ada nilai"),
      statCard("Kehadiran", persen(r.hadir.pct), `H${r.hadir.H} · S${r.hadir.S} · I${r.hadir.I} · A${r.hadir.A}`),
      statCard("Naik level", NAIK[r.naik.status][0] + " " + NAIK[r.naik.status][1], `Level ${p.murid.level}`)));
    nodes.push(el("section", { class: "dash-section" }, el("h3", {}, "Syarat naik level (bulan ini)"), syaratList(r.naik)));
  }
  const b = p.bulanan;
  const two = el("div", { class: "dash-two" });
  two.append(el("section", { class: "dash-section" }, el("h3", {}, "Nilai per bulan"),
    b.some((x) => x.ziyadah !== null || x.murajaah !== null || x.ujian !== null)
      ? lineChart({ labels: b.map((x) => shortPeriod(x.period)), label: "Nilai ziyadah, murajaah, dan ujian per bulan",
        series: [{ name: "Ziyadah", values: b.map((x) => x.ziyadah) }, { name: "Murajaah", values: b.map((x) => x.murajaah) },
          { name: "Ujian", values: b.map((x) => x.ujian) }] })
      : el("p", { class: "dash-note" }, "Belum ada nilai pada 6 bulan terakhir.")));
  const rw = p.ujian.riwayat;
  two.append(el("section", { class: "dash-section" },
    el("h3", {}, "Ujian akhir bulan"),
    rw.length
      ? [barChart({ items: rw.slice(-8).map((u) => ({ label: shortPeriod(u.period), value: u.nilai, cls: u.nilai >= 80 ? "" : "warn" })),
        label: "Nilai ujian akhir bulan", width: 360, height: 190 }),
      el("p", { class: "dash-note" }, "Rata-rata ujian lintas bulan: ", el("b", {}, angka(p.ujian.rata)), " ", chip(p.ujian.predikat),
        ` (${rw.length} ujian)`)]
      : el("p", { class: "dash-note" }, "Belum ada ujian akhir bulan.")));
  nodes.push(two);
  const two2 = el("div", { class: "dash-two" });
  two2.append(el("section", { class: "dash-section" }, el("h3", {}, `Kalender kehadiran — ${p.period_label}`), calendar(p)));
  two2.append(el("section", { class: "dash-section" }, el("h3", {}, "Riwayat level"),
    p.level_riwayat.length
      ? el("ul", { class: "dash-level" }, p.level_riwayat.map((x) => el("li", {},
        el("span", { class: "when" }, x.date), el("b", {}, x.awal ? `Level ${x.ke}` : `Level ${x.dari ?? "?"} → ${x.ke}`),
        el("span", { class: "muted small" }, x.alasan))))
      : el("p", { class: "dash-note" }, "Belum ada catatan perubahan level."),
    el("p", { class: "dash-note" }, "Daftar ini memuat level awal dan perubahan manual oleh admin. Kenaikan otomatis akan tercatat setelah raport bulanan difinalisasi.")));
  nodes.push(two2);
  return nodes;
}
